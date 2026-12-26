import http.client
import os
import socket

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import config, dropbox_login, ssh_files
from core.dropbox_client import DropboxClient
from core.ftp_client import FTPClient
from core.ftps_client import FTPSClient
from core.remote_client import find_server
from core.sftp_client import SFTPClient
from core.webdav_client import PlainWebDAVClient
from tools import certificate, dropbox_server, ftp_server, sftp_server, webdav_server
from ui import main_window, settings as ui_settings

POSIX = os.name == "posix"


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.data = {}

    def get_password(self, service, name):
        return self.data.get((service, name))

    def set_password(self, service, name, password):
        self.data[service, name] = password

    def delete_password(self, service, name):
        if self.data.pop((service, name), None) is None:
            raise PasswordDeleteError


@pytest.fixture(autouse=True)
def vault():
    keyring.set_keyring(MemoryKeyring())
    return keyring.get_keyring().data


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_settings, "PATH", tmp_path / "ayarlar.ini")


@pytest.fixture(autouse=True)
def trashed(monkeypatch):
    found = []
    monkeypatch.setattr(main_window, "trash", found.append)
    return found


@pytest.fixture(autouse=True)
def ssh(tmp_path, monkeypatch):
    folder = tmp_path / "ssh"
    monkeypatch.setattr(ssh_files, "SSH_DIR", folder)
    monkeypatch.setattr(ssh_files, "OWN_KNOWN_HOSTS", tmp_path / "eski_known_hosts")
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    return folder


def agree(kind, **info):
    return {"host": "always", "plain": "continue"}.get(kind)


class LocalDropbox(DropboxClient):
    def connect(self, host, port, *args, **more):
        self.place = host, port
        super().connect(host, port, *args, **more)

    def _dial(self, server):
        find_server(*self.place)
        return http.client.HTTPConnection(*self.place, timeout=10)


@pytest.fixture(autouse=True)
def dropbox_key(monkeypatch):
    monkeypatch.setattr(config, "DROPBOX_KEY", dropbox_server.KEY)
    with socket.create_server(("localhost", 0)) as free:
        port = free.getsockname()[1]
    monkeypatch.setattr(dropbox_login, "PORT", port)
    monkeypatch.setattr(dropbox_login, "REDIRECT", f"http://localhost:{port}/")


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "server"
    (folder / "Belgeler").mkdir(parents=True)
    (folder / "a.txt").write_text("merhaba")
    return folder


@pytest.fixture(scope="session")
def cert(tmp_path_factory):
    return certificate.create(tmp_path_factory.mktemp("cert") / "cert.pem")


@pytest.fixture
def sftp_port(root):
    listener = sftp_server.start_server(root)
    yield listener.getsockname()[1]
    listener.close()


@pytest.fixture(params=["sftp", "ftp", "ftps", "webdav", "dropbox"])
def server(request, root, tmp_path, cert):
    if request.param == "sftp":
        port = request.getfixturevalue("sftp_port")
        return lambda ask: SFTPClient(ask, tmp_path / "known_hosts"), port
    if request.param == "ftps":
        return (lambda ask: FTPSClient(ask, tmp_path / "certs.json"),
                ftp_server.start_server(root, cert=cert).address[1])
    if request.param == "webdav":
        return PlainWebDAVClient, webdav_server.start_server(root).server_port
    if request.param == "dropbox":
        return LocalDropbox, dropbox_server.start_server(root).server_port
    return FTPClient, ftp_server.start_server(root).address[1]
