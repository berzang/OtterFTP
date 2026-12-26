"""Deneme için küçük bir WebDAV sunucusu."""
import os
import posixpath
import re
import shutil
import sys
import threading
from base64 import b64encode
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

USER = PASSWORD = "demo"
TOKEN = "Basic " + b64encode(f"{USER}:{PASSWORD}".encode()).decode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    root = None

    def log_message(self, *args):
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        if self.headers.get("Authorization") != TOKEN:
            self.close_connection = True
            self._reply(401, headers={"WWW-Authenticate": 'Basic realm="OtterFTP"'})
            return False
        return True

    def _real(self, url):
        path = posixpath.normpath("/" + unquote(urlsplit(url).path))
        return self.root / path.lstrip("/")

    def _reply(self, status, body=b"", headers=None):
        self.send_response(status)
        for name, value in ({"Content-Length": str(len(body))} | (headers or {})).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _entry(self, path):
        info, folder = path.stat(), path.is_dir()
        name = "" if path == self.root else path.relative_to(self.root).as_posix()
        href = quote(f"/{name}/" if folder and name else f"/{name}")
        size = "" if folder else f"<D:getcontentlength>{info.st_size}</D:getcontentlength>"
        return (f"<D:response><D:href>{escape(href)}</D:href><D:propstat><D:prop>"
                f"<D:resourcetype>{'<D:collection/>' if folder else ''}</D:resourcetype>{size}"
                f"<D:getlastmodified>{formatdate(info.st_mtime, usegmt=True)}</D:getlastmodified>"
                "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = self._real(self.path)
        if not path.exists():
            return self._reply(404)
        paths = [path] + (list(path.iterdir()) if path.is_dir() and self.headers.get("Depth") != "0" else [])
        body = "".join(self._entry(p) for p in paths if p.exists())
        self._reply(207, f'<?xml version="1.0"?><D:multistatus xmlns:D="DAV:">{body}</D:multistatus>'.encode(),
                    {"Content-Type": "application/xml"})

    def do_GET(self):
        path = self._real(self.path)
        if not path.is_file():
            return self._reply(404)
        size = path.stat().st_size
        match = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        start = int(match[1]) if match else 0
        if match and start >= size:
            return self._reply(416)
        self.send_response(206 if match else 200)
        self.send_header("Content-Length", str(size - start))
        if match:
            self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            shutil.copyfileobj(f, self.wfile)

    def do_PUT(self):
        path, left = self._real(self.path), int(self.headers.get("Content-Length", 0))
        if not path.parent.is_dir() or path.is_dir():
            self.close_connection = True
            return self._reply(409)
        existed = path.exists()
        with path.open("wb") as f:
            while left and (block := self.rfile.read(min(left, 256 * 1024))):
                f.write(block)
                left -= len(block)
        if left:
            self.close_connection = True
        else:
            if "X-OC-Mtime" in self.headers:
                os.utime(path, (int(self.headers["X-OC-Mtime"]),) * 2)
            self._reply(204 if existed else 201)

    def do_MKCOL(self):
        path = self._real(self.path)
        if path.exists():
            return self._reply(405)
        if not path.parent.is_dir():
            return self._reply(409)
        path.mkdir()
        self._reply(201)

    def _needs_slash(self, path):
        if path.is_dir() and not self.path.endswith("/"):
            self._reply(301, headers={"Location": self.path + "/"})
            return True
        return False

    def do_DELETE(self):
        path = self._real(self.path)
        if self._needs_slash(path):
            return
        if not path.exists() or path == self.root:
            return self._reply(404)
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        self._reply(204)

    def do_MOVE(self):
        source, target = self._real(self.path), self._real(self.headers["Destination"])
        if not source.exists():
            return self._reply(404)
        if self._needs_slash(source):
            return
        existed = target.exists()
        if existed and self.headers.get("Overwrite") == "F":
            return self._reply(412)
        os.replace(source, target)
        self._reply(204 if existed else 201)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), OSError):
            super().handle_error(request, client_address)


def start_server(root, port=0):
    handler = type("Handler", (Handler,), {"root": Path(root).resolve()})
    server = Server(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
