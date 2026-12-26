"""Dropbox: resmi HTTP API'si ile dosya işlemleri."""
import http.client
import json
import os
import time
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from urllib.parse import urlencode

from core import config, trust
from core.dropbox_login import ask_code
from core.http_tools import BLOCK, LOST, receive
from core.remote_client import (TIMEOUT, AuthError, RemoteClient, RemoteError, RemoteFile, clean_listing,
                                explain, find_server)

HOST = "www.dropbox.com"
API, CONTENT = "api.dropboxapi.com", "content.dropboxapi.com"
CHUNK = 8 * 1024 * 1024
IDLE = 30
LONGEST_WAIT = 30
DATE = "%Y-%m-%dT%H:%M:%SZ"
ERRORS = (
    ("missing_scope", "Dropbox uygulamasının izinleri eksik. App Console'daki Permissions sayfasını kontrol et."),
    ("invalid_client", "Dropbox uygulama anahtarı geçersiz."),
    ("unsupported_file", "Bu dosya indirilemiyor, yalnızca Dropbox'ın sitesinde açılıyor."),
    ("not_found", "Dosya veya klasör bulunamadı."),
    ("not_folder", "Bu bir klasör değil."),
    ("not_file", "Bu bir klasör, dosya değil."),
    ("conflict", "Bu adda bir öğe zaten var."),
    ("insufficient", "Dropbox'ta yer kalmadı."),
    ("disallowed_name|malformed_path", "Dropbox bu adı kabul etmiyor."),
    ("permission|access|restricted|suppressed|team_folder", "Bu işlem için iznin yok."),
    ("into_itself", "Bir klasör kendi içine taşınamaz."),
    ("locked", "Dosya Dropbox'ta kilitli."),
)


def summary(body):
    try:
        answer = json.loads(body)
        return str(answer.get("error_summary") or answer.get("error"))
    except (ValueError, AttributeError):
        return body.decode(errors="replace")[:200]


def failure(status, text):
    if "invalid_grant" in text or status == 401 and "missing_scope" not in text:
        return AuthError("Dropbox girişi geçersiz ya da süresi dolmuş. Yeniden giriş yapman gerekiyor.")
    if status == 429:
        return RemoteError("Dropbox şu an çok yoğun. Biraz sonra tekrar dene.")
    for patterns, message in ERRORS:
        if any(p in text for p in patterns.split("|")):
            return RemoteError(message)
    return RemoteError(f"Dropbox bu işlemi yapamadı. ({status} {text})")


def parse_entry(entry):
    if entry[".tag"] == "folder":
        return RemoteFile(entry["name"], True)
    modified = datetime.strptime(entry["client_modified"], DATE).replace(tzinfo=UTC).astimezone()
    return RemoteFile(entry["name"], False, entry["size"], modified.replace(tzinfo=None),
                      downloadable=entry.get("is_downloadable", True))


def header(arg):
    return {"Dropbox-API-Arg": json.dumps(arg).replace("\x7f", "\\u007f")}


class DropboxClient(RemoteClient):
    can_chmod = False
    uploads_whole = True

    def __init__(self, ask=None):
        super().__init__(ask)
        self._connections, self._token, self._expires, self._used = {}, None, 0, 0

    def _is_complete(self, host):
        return bool(self.login.password)

    def _ask_login(self, host, message):
        if not config.DROPBOX_KEY:
            raise RemoteError("Dropbox için uygulama anahtarı girilmemiş. (core/config.py, DROPBOX_KEY)")
        self.login.password = self._ask_token(ask_code(self._ask, config.DROPBOX_KEY))["refresh_token"]

    def _open(self, host, port):
        self._renew()
        self.login.user = self._account()["email"]

    def _ask_token(self, form):
        with self._translate_errors():
            response = self._exchange(API, "/oauth2/token", {"Content-Type": "application/x-www-form-urlencoded"},
                                      urlencode(form).encode())
            body = response.read()
            if response.status != 200:
                raise failure(response.status, summary(body))
            answer = json.loads(body)
        self._token, self._expires = answer["access_token"], time.time() + answer["expires_in"] - 120
        return answer

    def _renew(self):
        self._ask_token({"grant_type": "refresh_token", "refresh_token": self.login.password,
                         "client_id": config.DROPBOX_KEY})

    def close(self):
        self._hang_up()
        self._token = None

    def _hang_up(self):
        for connection in self._connections.values():
            connection.close()
        self._connections = {}

    @contextmanager
    def _translate_errors(self):
        try:
            yield
        except BaseException as e:
            self._hang_up()
            if isinstance(e, (http.client.HTTPException, OSError, ValueError, KeyError)):
                raise RemoteError(explain(e)) from e
            raise

    def _dial(self, server):
        find_server(server, 443)
        return http.client.HTTPSConnection(server, timeout=TIMEOUT, context=trust.checked_context())

    def _exchange(self, server, path, headers, body):
        if time.monotonic() - self._used > IDLE:
            self._hang_up()
        if server not in self._connections:
            self._connections[server] = self._dial(server)
        connection = self._connections[server]
        try:
            connection.request("POST", path, body() if callable(body) else body, headers)
        except LOST:
            pass
        response = connection.getresponse()
        self._used = time.monotonic()
        return response

    def _send(self, server, route, headers, body=None, allowed=(200,)):
        """İsteği gönderir. Dropbox meşgulse giderek artan sürelerle bekleyip yeniden dener."""
        if self._token is None:
            raise RemoteError("Önce bir sunucuya bağlan.")
        for wait in (1, 2, 4, 8, 16, None):
            if time.time() > self._expires:
                self._renew()
            with self._translate_errors():
                response = self._exchange(server, f"/2/{route}", {"Authorization": f"Bearer {self._token}"} | headers,
                                          body)
                if response.status in allowed:
                    return response
                text = summary(response.read())
            if response.status == 401 and "expired_access_token" in text and wait:
                self._expires = 0
                continue
            busy = response.status in (429, 503) or "too_many_write_operations" in text
            asked = response.getheader("Retry-After", "")
            wait = wait and max(wait, int(asked) if asked.isdecimal() else 0)
            if not busy or not wait or wait > LONGEST_WAIT:
                raise failure(response.status, text)
            time.sleep(wait)

    def _call(self, route, arg):
        response = self._send(API, route, {"Content-Type": "application/json"}, json.dumps(arg).encode())
        with self._translate_errors():
            return json.loads(response.read())

    def _account(self):
        return self._call("users/get_current_account", None)

    def home(self):
        self._account()
        return "/"

    def list_dir(self, path):
        answer = self._call("files/list_folder", {"path": path.rstrip("/")})
        entries = answer["entries"]
        while answer["has_more"]:
            answer = self._call("files/list_folder/continue", {"cursor": answer["cursor"]})
            entries += answer["entries"]
        return clean_listing(parse_entry(e) for e in entries if e[".tag"] != "deleted")

    def upload(self, local, remote, progress=None, offset=0, mode="overwrite"):
        with open(local, "rb") as source:
            info = os.fstat(source.fileno())
            size, changed = info.st_size, datetime.fromtimestamp(int(info.st_mtime), UTC)
            commit = {"path": remote, "mode": mode, "client_modified": changed.strftime(DATE)}

            def send(route, arg, start, end):
                def blocks():
                    source.seek(start)
                    done = start
                    while done < end:
                        block = source.read(min(BLOCK, end - done))
                        if not block:
                            raise RemoteError("Dosya gönderilirken değişti.")
                        yield block
                        done += len(block)
                        if progress:
                            progress(done, size)
                headers = {"Content-Type": "application/octet-stream", "Content-Length": str(end - start)}
                response = self._send(CONTENT, f"files/{route}", headers | header(arg), blocks)
                with self._translate_errors():
                    return json.loads(response.read())

            if size <= CHUNK:
                saved = send("upload", commit, 0, size)
            else:
                session = send("upload_session/start", {}, 0, CHUNK)["session_id"]
                start = CHUNK
                while size - start > CHUNK:
                    send("upload_session/append_v2", {"cursor": {"session_id": session, "offset": start}},
                         start, start + CHUNK)
                    start += CHUNK
                saved = send("upload_session/finish",
                             {"cursor": {"session_id": session, "offset": start}, "commit": commit}, start, size)
        if saved["size"] != size:
            raise RemoteError("Dosya sunucuya eksik yazıldı.")

    def upload_new(self, local, remote, progress=None):
        self.upload(local, remote, progress, mode="add")

    def download(self, remote, local, progress=None, offset=0):
        headers = header({"path": remote})
        response = self._send(CONTENT, "files/download", headers | ({"Range": f"bytes={offset}-"} if offset else {}),
                              allowed=(200, 206, 416))
        with self._translate_errors():
            if response.status == 416:
                response.read()
                response = self._send(CONTENT, "files/download", headers)
            receive(response, local, offset, progress)

    def mkdir(self, path):
        self._call("files/create_folder_v2", {"path": path})

    def delete_file(self, path):
        self._call("files/delete_v2", {"path": path})

    def delete_dir(self, path):
        if self.list_dir(path):
            raise RemoteError("Klasör boş değil.")
        self.delete_file(path)

    def rename(self, old, new):
        if old.lower() == new.lower():
            raise RemoteError("Dropbox yalnızca büyük/küçük harfi değiştirmeye izin vermiyor.")
        self._call("files/move_v2", {"from_path": old, "to_path": new})

    def replace(self, old, new):
        self._call("files/get_metadata", {"path": old})
        with suppress(RemoteError):
            self.delete_file(new)
        self.rename(old, new)

    def chmod(self, path, mode):
        raise RemoteError("Dropbox'ta dosya izni yok.")
