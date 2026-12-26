"""Deneme için SFTP sunucusu (paramiko)."""
import os
import socket
import threading
from pathlib import Path

import paramiko

USER = PASSWORD = "demo"


class _Auth(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        ok = (username, password) == (USER, PASSWORD)
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED


def _status(func, *args):
    try:
        func(*args)
        return paramiko.SFTP_OK
    except OSError as e:
        return paramiko.SFTPServer.convert_errno(e.errno)


class _Handle(paramiko.SFTPHandle):
    def stat(self):
        return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))


def _files_in(root: Path):
    class Files(paramiko.SFTPServerInterface):
        def _real(self, path):
            return str(root) + self.canonicalize(path)

        def list_folder(self, path):
            try:
                return [
                    paramiko.SFTPAttributes.from_stat(e.stat(follow_symlinks=False), e.name)
                    for e in os.scandir(self._real(path))
                ]
            except OSError as e:
                return paramiko.SFTPServer.convert_errno(e.errno)

        def _attrs(self, func, path):
            try:
                return paramiko.SFTPAttributes.from_stat(func(self._real(path)))
            except OSError as e:
                return paramiko.SFTPServer.convert_errno(e.errno)

        def stat(self, path):
            return self._attrs(os.stat, path)

        def lstat(self, path):
            return self._attrs(os.lstat, path)

        def open(self, path, flags, attr):
            try:
                fd = os.open(self._real(path), flags, 0o644)
            except OSError as e:
                return paramiko.SFTPServer.convert_errno(e.errno)
            mode = "r+b" if flags & os.O_RDWR else "wb" if flags & os.O_WRONLY else "rb"
            handle = _Handle(flags)
            handle.readfile = handle.writefile = os.fdopen(fd, mode)
            return handle

        def remove(self, path):
            return _status(os.remove, self._real(path))

        def rename(self, old, new):
            if os.path.exists(self._real(new)):
                return paramiko.SFTP_FAILURE
            return _status(os.rename, self._real(old), self._real(new))

        def posix_rename(self, old, new):
            return _status(os.replace, self._real(old), self._real(new))

        def chattr(self, path, attr):
            return _status(paramiko.SFTPServer.set_file_attr, self._real(path), attr)

        def mkdir(self, path, attr):
            return _status(os.mkdir, self._real(path))

        def rmdir(self, path):
            return _status(os.rmdir, self._real(path))

    return Files


def start_server(root, port=0, host_key=None, auth=_Auth):
    root = Path(root).resolve()
    host_key = host_key or paramiko.RSAKey.generate(2048)
    listener = socket.create_server(("127.0.0.1", port))

    def handle(conn):
        transport = paramiko.Transport(conn)
        transport.add_server_key(host_key)
        transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _files_in(root))
        try:
            transport.start_server(server=auth())
        except (paramiko.SSHException, OSError, EOFError):
            transport.close()

    def accept():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return listener
