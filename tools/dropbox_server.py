"""Testlerde Dropbox'ın yerine geçen sahte sunucu."""
import json
import os
import re
import secrets
import shutil
import threading
from base64 import urlsafe_b64encode
from datetime import UTC, datetime
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

KEY, REFRESH, EMAIL = "test-anahtari", "demo", "demo@ornek.com"
DATE = "%Y-%m-%dT%H:%M:%SZ"
PAGE = 2


class Refused(Exception):
    def __init__(self, status, summary, headers=None):
        super().__init__(summary)
        self.status, self.summary, self.headers = status, summary, headers or {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        self.body = self.rfile.read(size)
        if len(self.body) < size:
            self.close_connection = True
            return
        self.server.calls.append(self.path)
        try:
            if self.path == "/oauth2/token":
                return self._json(self._token({k: v[0] for k, v in parse_qs(self.body.decode()).items()}))
            if self.headers.get("Authorization", "").removeprefix("Bearer ") not in self.server.tokens:
                raise Refused(401, "expired_access_token/..")
            if self.server.trouble:
                raise self.server.trouble.pop(0)
            route = self.path.removeprefix("/2/")
            content = route.startswith(("files/upload", "files/download"))
            wanted = None if route == "files/download" else "application/octet-stream" if content else "application/json"
            if self.headers.get("Content-Type") != wanted:
                raise Refused(400, "bad content type")
            arg = json.loads(self.headers["Dropbox-API-Arg"] if content else self.body)
            answer = getattr(self, "_" + re.sub(r"\W", "_", route))(arg)
            if answer is not self:
                self._json(answer)
        except Refused as e:
            self._reply(e.status, json.dumps({"error_summary": e.summary}).encode(), e.headers)

    def _json(self, answer):
        self._reply(200, json.dumps(answer).encode())

    def _reply(self, status, body, headers=None):
        self.send_response(status)
        for name, value in ({"Content-Length": str(len(body))} | (headers or {})).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _token(self, form):
        if form.get("client_id") != KEY:
            raise Refused(400, "invalid_client: Invalid client_id")
        answer = {}
        if form["grant_type"] == "authorization_code":
            digest = urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            if self.server.codes.pop(form["code"], None) != (digest, form["redirect_uri"]):
                raise Refused(400, "invalid_grant: code verifier")
            answer["refresh_token"] = REFRESH
        elif form["refresh_token"] != REFRESH:
            raise Refused(400, "invalid_grant: refresh token is invalid or revoked")
        token = secrets.token_hex(8)
        self.server.tokens.add(token)
        return answer | {"access_token": token, "expires_in": 14400, "token_type": "bearer"}

    def _real(self, path):
        if path and not path.startswith("/") or path == "/":
            raise Refused(400, "path: did not match pattern")
        found = self.server.root
        for name in path.split("/")[1:]:
            same = [p.name for p in found.iterdir() if p.name.lower() == name.lower()] if found.is_dir() else []
            found /= same[0] if same else name
        return found

    def _existing(self, path, prefix="path"):
        real = self._real(path)
        if not real.exists():
            raise Refused(409, f"{prefix}/not_found/..")
        return real

    @staticmethod
    def _entry(path):
        if path.is_dir():
            return {".tag": "folder", "name": path.name}
        info = path.stat()
        return {".tag": "file", "name": path.name, "size": info.st_size,
                "client_modified": datetime.fromtimestamp(int(info.st_mtime), UTC).strftime(DATE),
                "is_downloadable": path.suffix != ".paper"}

    def _users_get_current_account(self, arg):
        return {"email": EMAIL}

    def _files_list_folder(self, arg, start=0):
        folder = self._existing(arg["path"])
        if not folder.is_dir():
            raise Refused(409, "path/not_folder/..")
        names = sorted(folder.iterdir())
        return {"entries": [self._entry(p) for p in names[start:start + PAGE]],
                "cursor": json.dumps([arg, start + PAGE]), "has_more": len(names) > start + PAGE}

    def _files_list_folder_continue(self, arg):
        return self._files_list_folder(*json.loads(arg["cursor"]))

    def _files_get_metadata(self, arg):
        return self._entry(self._existing(arg["path"]))

    def _commit(self, commit, data):
        target = self._real(commit["path"])
        if target.is_dir():
            raise Refused(409, "path/conflict/folder/..")
        if target.exists() and commit["mode"] == "add" and target.read_bytes() != data:
            raise Refused(409, "path/conflict/file/..")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        stamp = datetime.strptime(commit["client_modified"], DATE).replace(tzinfo=UTC).timestamp()
        os.utime(target, (stamp, stamp))
        return self._entry(target)

    def _files_upload(self, arg):
        return self._commit(arg, self.body)

    def _files_upload_session_start(self, arg):
        name = secrets.token_hex(8)
        self.server.sessions[name] = bytearray(self.body)
        return {"session_id": name}

    def _grow(self, cursor):
        data = self.server.sessions[cursor["session_id"]]
        if len(data) != cursor["offset"]:
            raise Refused(409, "incorrect_offset/..")
        data += self.body
        return data

    def _files_upload_session_append_v2(self, arg):
        self._grow(arg["cursor"])

    def _files_upload_session_finish(self, arg):
        return self._commit(arg["commit"], self._grow(arg["cursor"]))

    def _files_download(self, arg):
        path = self._existing(arg["path"])
        if path.is_dir():
            raise Refused(409, "path/not_file/..")
        if path.suffix == ".paper":
            raise Refused(409, "unsupported_file/..")
        data = path.read_bytes()
        found = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        start = int(found[1]) if found else 0
        if found and start >= len(data):
            self._reply(416, b"")
        else:
            self._reply(206 if found else 200, data[start:])
        return self

    def _files_create_folder_v2(self, arg):
        path = self._real(arg["path"])
        if path.exists():
            raise Refused(409, "path/conflict/folder/..")
        path.mkdir(parents=True)
        return {"metadata": self._entry(path)}

    def _files_delete_v2(self, arg):
        path = self._existing(arg["path"], "path_lookup")
        (shutil.rmtree if path.is_dir() else os.remove)(path)
        return {}

    def _files_move_v2(self, arg):
        source, target = self._existing(arg["from_path"], "from_lookup"), self._real(arg["to_path"])
        if target.exists():
            raise Refused(409, "to/conflict/file/..")
        source.rename(target)
        return {"metadata": self._entry(target)}


def start_server(root, port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.root, server.calls, server.trouble = Path(root).resolve(), [], []
    server.tokens, server.codes, server.sessions = set(), {}, {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
