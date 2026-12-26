"""WebDAV: HTTP üzerinden dosya yönetimi (PROPFIND, PUT, GET, MOVE, DELETE istekleri)."""
import http.client
import os
import ssl
from base64 import b64encode
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

from core import trust
from core.http_tools import BLOCK, LOST, receive
from core.remote_client import (TIMEOUT, AuthError, RemoteClient, RemoteError, RemoteFile, clean_listing,
                                explain, find_server)

PROPERTIES = (b'<?xml version="1.0"?><propfind xmlns="DAV:"><prop><resourcetype/>'
              b'<getcontentlength/><getlastmodified/></prop></propfind>')
STATUS = {
    403: "Bu işlem için iznin yok.",
    404: "Dosya veya klasör bulunamadı.",
    405: "Bu adda bir öğe zaten var ya da sunucu bu işleme izin vermiyor.",
    409: "Üst klasör bulunamadı.",
    412: "Bu adda bir öğe zaten var.",
    413: "Dosya bu sunucu için çok büyük.",
    423: "Dosya sunucuda kilitli.",
    507: "Hedefte yer kalmadı.",
}


def check(response, *allowed):
    status = response.status
    if status in allowed:
        return
    if status == 401:
        raise AuthError("Giriş başarısız: kullanıcı adı veya şifre yanlış.")
    if 300 <= status < 400:
        raise RemoteError(f"Sunucu başka bir adrese yönlendiriyor: {response.getheader('Location')}")
    raise RemoteError(STATUS.get(status, f"Sunucu bu işlemi yapamadı. ({status} {response.reason})"))


def parse_entry(node):
    """Sunucunun XML yanıtındaki bir kaydı RemoteFile'a çevirir."""
    path = unquote(urlsplit(node.findtext("{DAV:}href", "").strip()).path)
    values = {}
    for block in node.iter("{DAV:}propstat"):
        if " 200 " in block.findtext("{DAV:}status", "") + " ":
            values.update({p.tag: p for p in block.find("{DAV:}prop")})
    kind = values.get("{DAV:}resourcetype")
    is_dir = kind is not None and kind.find("{DAV:}collection") is not None
    size = getattr(values.get("{DAV:}getcontentlength"), "text", None)
    date = getattr(values.get("{DAV:}getlastmodified"), "text", None)
    modified = parsedate_to_datetime(date).astimezone().replace(tzinfo=None) if date else None
    return path.rstrip("/"), RemoteFile(posix_name(path), is_dir, int(size or 0), modified)


def posix_name(path):
    return path.rstrip("/").rpartition("/")[2]


class TrustedConnection(http.client.HTTPSConnection):
    trusted = None

    def connect(self):
        super().connect()
        if self.trusted and trust.fingerprint(self.sock) != self.trusted:
            self.close()
            raise RemoteError("Sunucunun sertifikası değişti. Bağlantı güvenlik için kesildi.")


class WebDAVClient(RemoteClient):
    can_chmod = False
    scheme = "https"
    default_port = 443

    def __init__(self, ask=None, known_certs=trust.KNOWN_CERTS):
        super().__init__(ask)
        self._known_certs = known_certs
        self._http, self._root = None, ""

    def _open(self, host, port=443):
        login = self.login
        with self._translate_errors():
            url = urlsplit(host if "://" in host else f"//{host}")
            name, port = url.hostname or "", url.port or port
            find_server(name, port)
            self._http = self._reach(name, port)
            self._root = unquote(url.path).rstrip("/")
            address = f"[{name}]" if ":" in name else name
            self._base = f"{self.scheme}://{address}" + (f":{port}" if port != self.default_port else "")
            token = b64encode(f"{login.user}:{login.password}".encode()).decode()
            self._login = {"Authorization": f"Basic {token}"} if login.user and not login.anonymous else {}
        self.home()

    def _reach(self, name, port):
        connection = TrustedConnection(name, port, timeout=TIMEOUT, context=trust.checked_context())
        try:
            connection.connect()
        except ssl.SSLCertVerificationError:
            connection = TrustedConnection(name, port, timeout=TIMEOUT, context=trust.unchecked_context())
            try:
                connection.connect()
                found = trust.fingerprint(connection.sock)
                trust.check_certificate(self._ask, self.login, f"{name}:{port}", found, self._known_certs)
                connection.trusted = found
            except BaseException:
                connection.close()
                raise
        return connection

    def close(self):
        if self._http:
            self._http.close()
        self._http = None

    @contextmanager
    def _translate_errors(self):
        try:
            yield
        except BaseException as e:
            if self._http:
                self._http.close()
            if isinstance(e, (http.client.HTTPException, OSError, ElementTree.ParseError, ValueError)):
                raise RemoteError(explain(e)) from e
            raise

    def _url(self, path):
        return quote(self._root + path) or "/"

    def _send(self, method, path, headers=None, body=None):
        if self._http is None:
            raise RemoteError("Önce bir sunucuya bağlan.")
        self._http.request(method, self._url(path), body, self._login | (headers or {}))
        return self._http.getresponse()

    def _do(self, method, path, *allowed, headers=None):
        with self._translate_errors():
            response = self._send(method, path, headers)
            response.read()
            moved = urlsplit(response.getheader("Location", "")).path
            if 300 <= response.status < 400 and unquote(moved) == f"{self._root}{path}/":
                if "Destination" in (headers or {}):
                    headers = headers | {"Destination": headers["Destination"] + "/"}
                response = self._send(method, path + "/", headers)
                response.read()
            check(response, *allowed)

    def _entries(self, path, depth):
        folder = path.rstrip("/") + "/" if depth else path
        headers = {"Depth": str(depth), "Content-Type": "application/xml"}
        with self._translate_errors():
            try:
                response = self._send("PROPFIND", folder, headers, PROPERTIES)
            except LOST:
                self._http.close()
                response = self._send("PROPFIND", folder, headers, PROPERTIES)
            body = response.read()
            if path == "/" and response.status in (200, 400, 404, 405, 501):
                raise RemoteError("Bu adreste WebDAV bulunamadı. Adresin tam yolunu yazdığından emin ol.")
            check(response, 207)
            return [parse_entry(node) for node in ElementTree.fromstring(body).iter("{DAV:}response")]

    def home(self):
        self._entries("/", 0)
        return "/"

    def list_dir(self, path):
        own = (self._root + path).rstrip("/")
        entries = self._entries(path, 1)
        if any(p == own and not f.is_dir for p, f in entries):
            raise RemoteError("Bu bir klasör değil.")
        return clean_listing(f for p, f in entries if p != own)

    def upload(self, local, remote, progress=None, offset=0):
        with self._translate_errors(), open(local, "rb") as source:
            total = os.path.getsize(local)

            def blocks():
                done = 0
                while block := source.read(BLOCK):
                    yield block
                    done += len(block)
                    if progress:
                        progress(done, total)
            try:
                response = self._send("PUT", remote, {
                    "Content-Length": str(total), "X-OC-Mtime": str(int(os.path.getmtime(local)))}, blocks())
            except LOST:
                response = self._http.getresponse()
            response.read()
            check(response, 200, 201, 204)
        if self._entries(remote, 0)[0][1].size != total:
            raise RemoteError("Dosya sunucuya eksik yazıldı.")

    def download(self, remote, local, progress=None, offset=0):
        with self._translate_errors():
            response = self._send("GET", remote, {"Range": f"bytes={offset}-"} if offset else None)
            if response.status == 416:
                response.read()
                offset = 0
                response = self._send("GET", remote)
            if response.status not in (200, 206):
                response.read()
            check(response, 200, 206)
            receive(response, local, offset, progress)

    def mkdir(self, path):
        self._do("MKCOL", path, 201)

    def delete_file(self, path):
        self._do("DELETE", path, 200, 204)

    def delete_dir(self, path):
        if self.list_dir(path):
            raise RemoteError("Klasör boş değil.")
        self.delete_file(path)

    def _move(self, old, new, overwrite):
        self._do("MOVE", old, 201, 204,
                 headers={"Destination": self._base + self._url(new), "Overwrite": overwrite})

    def rename(self, old, new):
        self._move(old, new, "F")

    def replace(self, old, new):
        self._move(old, new, "T")

    def chmod(self, path, mode):
        raise RemoteError("WebDAV izin değiştirmeyi desteklemiyor.")


class PlainWebDAVClient(WebDAVClient):
    scheme = "http"
    default_port = 80

    def _reach(self, name, port):
        self._warn_plain(name)
        return http.client.HTTPConnection(name, port, timeout=TIMEOUT)
