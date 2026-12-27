import ssl
import threading

import paramiko
import pytest

from core import ssh_files
from core.ftp_client import EncryptionChosen, FTPClient
from core.ftps_client import FTPSClient
from core.login import Address, Login, split_address
from core.remote_client import AuthError, Cancelled, RemoteError
from core.sftp_client import SFTPClient
from core.webdav_client import PlainWebDAVClient, WebDAVClient
from tests.conftest import POSIX, agree
from tools import ftp_server, sftp_server, webdav_server
from tools.sftp_server import _Auth

HOST = "127.0.0.1"


class Script:
    def __init__(self, **answers):
        self.answers = {kind: list(found) for kind, found in answers.items()}
        self.asked = []

    def __call__(self, kind, **info):
        self.asked.append((kind, info))
        queue = self.answers.get(kind)
        return queue.pop(0) if queue else agree(kind) if kind not in self.answers else None

    def count(self, kind):
        return sum(k == kind for k, _ in self.asked)


@pytest.fixture(scope="module")
def key(tmp_path_factory):
    path = tmp_path_factory.mktemp("key") / "id"
    paramiko.RSAKey.generate(2048).write_private_key_file(str(path))
    return path


@pytest.fixture(scope="module")
def locked_key(key):
    path = key.with_name("kilitli")
    paramiko.RSAKey.from_private_key_file(str(key)).write_private_key_file(str(path), password="parola")
    return path


@pytest.fixture
def key_port(root, key):
    trusted = paramiko.RSAKey.from_private_key_file(str(key))

    class KeyOnly(_Auth):
        def get_allowed_auths(self, username):
            return "publickey"

        def check_auth_publickey(self, username, offered):
            ok = username == "demo" and offered == trusted
            return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

        def check_auth_password(self, *a):
            return paramiko.AUTH_FAILED
    listener = sftp_server.start_server(root, auth=KeyOnly)
    yield listener.getsockname()[1]
    listener.close()


def answer(user="demo", password="demo", key="", save=True):
    return {"user": user, "password": password, "key": key, "passphrase": "", "save": save}


def test_missing_and_wrong_password_are_asked_until_right(server):
    make, port = server
    if make(None).uploads_whole:
        pytest.skip("giriş tarayıcıdan yapılıyor")
    ask = Script(login=[answer(password="yanlis"), answer()])
    with make(ask) as c:
        c.connect(HOST, port)
        assert [f.name for f in c.list_dir("/")] == ["Belgeler", "a.txt"]
        assert (c.login.user, c.login.password, c.login.save) == ("demo", "demo", True)
    messages = [info["message"] for kind, info in ask.asked if kind == "login"]
    assert len(messages) == 2 and "yanlış" in messages[1]
    assert ask.count("host") <= 1 and ask.count("plain") <= 1


def test_wrong_password_without_window_fails(root):
    port = ftp_server.start_server(root).address[1]
    with pytest.raises(AuthError, match="yanlış"):
        FTPClient().connect(HOST, port, "demo", "yanlis")


def test_unknown_host_once_always_and_refused(sftp_port, ssh):
    known = ssh / "known_hosts"
    ask = Script(host=[None])
    with pytest.raises(Cancelled):
        SFTPClient(ask).connect(HOST, sftp_port, "demo", "demo")
    ask, login = Script(host=["once"]), Login("demo", "demo")
    for _ in range(2):
        with SFTPClient(ask) as c:
            c.connect(HOST, sftp_port, login=login)
    assert ask.count("host") == 1 and not known.exists()
    ask = Script(host=["always"])
    for _ in range(2):
        with SFTPClient(ask) as c:
            c.connect(HOST, sftp_port, "demo", "demo")
    assert ask.count("host") == 1 and known.read_text().startswith(f"[{HOST}]:{sftp_port} ssh-rsa ")
    assert not POSIX or known.stat().st_mode & 0o777 == 0o600
    with SFTPClient() as c:
        c.connect(HOST, sftp_port, "demo", "demo")
    with pytest.raises(RemoteError, match="güvenilmedi"):
        known.unlink()
        SFTPClient().connect(HOST, sftp_port, "demo", "demo")


def test_changed_host_key(sftp_port, ssh):
    ssh.mkdir()
    known = ssh / "known_hosts"
    other = paramiko.RSAKey.generate(2048)
    old = f"# benim notum\n[{HOST}]:{sftp_port} ssh-rsa {other.get_base64()}"
    known.write_text(old)
    with pytest.raises(RemoteError, match="farklı"):
        SFTPClient().connect(HOST, sftp_port, "demo", "demo")
    ask = Script(host=["always"])
    for _ in range(2):
        with SFTPClient(ask) as c:
            c.connect(HOST, sftp_port, "demo", "demo")
    assert ask.count("host") == 1 and ask.asked[0][1]["changed"]
    assert known.read_text().startswith(old + "\n")


def test_known_hosts_forms(tmp_path):
    key = paramiko.RSAKey.generate(2048)
    line = f"ssh-rsa {key.get_base64()}"
    hashed = paramiko.HostKeys.hash_host("a.com")
    path = tmp_path / "kh"
    path.write_text(f"bozuk\n\n{hashed}   {line} not\nb.com,10.0.0.1 {line}\n*.okul.edu {line}\n@revoked c.com {line}\nd.com ssh-rsa !!\n")
    for host, found in (("a.com", 1), ("10.0.0.1", 1), ("x.okul.edu", 1), ("c.com", 0), ("d.com", 0), ("e.com", 0)):
        assert len(ssh_files.known_keys(host, [path, tmp_path / "yok"])) == found, host


def test_key_login(key_port, key):
    with SFTPClient(agree) as c:
        c.connect(HOST, key_port, login=Login("demo", key=str(key)))
        assert c.list_dir("/")
    ask = Script(login=[answer(password="", key=str(key))])
    with SFTPClient(ask) as c:
        c.connect(HOST, key_port, "demo", "yanlis")
        assert c.list_dir("/") and ask.count("login") == 1


def test_locked_key_asks_its_password(key_port, locked_key):
    ask, login = Script(secret=["yanlis", "parola"]), Login("demo", key=str(locked_key) + ".pub")
    for _ in range(2):
        with SFTPClient(ask) as c:
            c.connect(HOST, key_port, login=login)
    assert ask.count("secret") == 2 and login.passphrase == "parola"
    with pytest.raises(Cancelled):
        SFTPClient(Script(secret=[None])).connect(HOST, key_port, login=Login("demo", key=str(locked_key)))


def test_file_that_is_not_a_key(key_port, tmp_path):
    bad = tmp_path / "x.ppk"
    bad.write_text("PuTTY-User-Key-File-3: ssh-ed25519")
    with pytest.raises(RemoteError, match="PuTTYgen"):
        SFTPClient(agree).connect(HOST, key_port, login=Login("demo", key=str(bad)))
    with pytest.raises(RemoteError, match="açılamadı"):
        SFTPClient(agree).connect(HOST, key_port, login=Login("demo", key=str(tmp_path / "yok")))


def test_ssh_config_and_default_key(key_port, key, ssh):
    ssh.mkdir()
    (ssh / "config").write_text(f"Host okul\n HostName {HOST}\n Port {key_port}\n User demo\n IdentityFile {key}\n")
    ask = Script(login=[None])
    with SFTPClient(ask) as c:
        c.connect("okul", 22)
        assert c.list_dir("/") and c.login.user == "demo" and not ask.count("login")
    (ssh / "config").unlink()
    (ssh / "id_rsa").write_bytes(key.read_bytes())
    with SFTPClient(agree) as c:
        c.connect(HOST, key_port, "demo")
        assert c.list_dir("/")


def test_strict_server_is_asked_for_login_once(sftp_port, monkeypatch):
    real, asked = paramiko.auth_handler.AuthHandler._parse_service_request, []

    def strict(self, message):
        asked.append(self.transport)
        assert asked.count(self.transport) == 1
        return real(self, message)
    monkeypatch.setattr(paramiko.auth_handler.AuthHandler, "_parse_service_request", strict)
    with SFTPClient(agree) as c:
        c.connect(HOST, sftp_port, "demo", "demo")
        assert c.home() == "/" and len(asked) == 1


def test_code_after_password(root):
    class TwoSteps(_Auth):
        step = "password"

        def get_allowed_auths(self, username):
            return self.step

        def check_auth_password(self, username, password):
            if password != "demo":
                return paramiko.AUTH_FAILED
            self.step = "keyboard-interactive"
            return paramiko.AUTH_PARTIALLY_SUCCESSFUL

        def check_auth_interactive(self, username, submethods):
            return paramiko.InteractiveQuery("Doğrulama", "", ("Şifre: ", False), ("Kod: ", True))

        def check_auth_interactive_response(self, responses):
            return paramiko.AUTH_SUCCESSFUL if responses == ["demo", "123456"] else paramiko.AUTH_FAILED
    listener = sftp_server.start_server(root, auth=TwoSteps)
    port = listener.getsockname()[1]
    ask = Script(secret=["123456"])
    with SFTPClient(ask) as c:
        c.connect(HOST, port, "demo", "demo")
        assert c.list_dir("/")
    assert ask.asked[-1][1]["text"] == "Kod:" and not ask.asked[-1][1]["hidden"]
    with pytest.raises(Cancelled):
        SFTPClient(Script(secret=[None])).connect(HOST, port, "demo", "demo")
    listener.close()


def test_plain_ftp_offers_encryption(root, cert, tmp_path):
    port = ftp_server.start_server(root, cert=cert).address[1]
    login = Login("demo", "demo")
    ask = Script(plain=["encrypt"])
    with pytest.raises(EncryptionChosen):
        FTPClient(ask).connect(HOST, port, login=login)
    assert ask.asked[0][1]["can_encrypt"]
    with FTPSClient(agree, tmp_path / "c.json") as c:
        c.connect(HOST, port, login=login)
        assert c.list_dir("/")


@pytest.mark.parametrize("make, start", [
    (FTPClient, lambda root: ftp_server.start_server(root).address[1]),
    (PlainWebDAVClient, lambda root: webdav_server.start_server(root).server_port)])
def test_plain_connection_warns_once(root, make, start):
    port, login = start(root), Login("demo", "demo")
    ask = Script(plain=["continue"])
    for _ in range(2):
        with make(ask) as c:
            c.connect(HOST, port, login=login)
    assert ask.count("plain") == 1 and not ask.asked[0][1]["can_encrypt"]
    with pytest.raises(Cancelled):
        make(Script(plain=[None])).connect(HOST, port, "demo", "demo")


def test_anonymous_ftp(root):
    server = ftp_server.start_server(root)
    server.handler.authorizer.add_anonymous(str(root))
    ask = Script()
    with FTPClient(ask) as c:
        c.connect(HOST, server.address[1], "anonymous")
        assert c.list_dir("/") and not c.can_chmod and not ask.asked


@pytest.mark.parametrize("secure", [False, True])
def test_active_ftp(root, cert, tmp_path, secure):
    port = ftp_server.start_server(root, cert=cert if secure else None).address[1]
    with (FTPSClient(agree, tmp_path / "c.json") if secure else FTPClient(agree)) as c:
        c.connect(HOST, port, login=Login("demo", "demo", active=True))
        assert [f.name for f in c.list_dir("/")] == ["Belgeler", "a.txt"]


def test_changed_certificate_is_asked(root, cert, tmp_path):
    port, known = ftp_server.start_server(root, cert=cert).address[1], tmp_path / "c.json"
    known.write_text(f'{{"{HOST}:{port}": "SHA256:eski"}}')
    ask = Script(host=[None])
    with pytest.raises(Cancelled):
        FTPSClient(ask, known).connect(HOST, port, "demo", "demo")
    assert ask.asked[0][1]["changed"]


def test_webdav_with_own_certificate(root, cert, tmp_path):
    server, known = webdav_server.start_server(root), tmp_path / "c.json"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    with pytest.raises(RemoteError, match="güvenilmedi"):
        WebDAVClient(None, known).connect(HOST, server.server_port, "demo", "demo")
    ask = Script(host=["always"])
    for _ in range(2):
        with WebDAVClient(ask, known) as c:
            c.connect(HOST, server.server_port, "demo", "demo")
            c._http.close()
            assert [f.name for f in c.list_dir("/")] == ["Belgeler", "a.txt"]
            c._http.close()
            c._http.trusted = "SHA256:baska"
            with pytest.raises(RemoteError, match="değişti"):
                c.list_dir("/")
    assert ask.count("host") == 1 and not ask.count("plain")


@pytest.mark.parametrize("text, protocol, expected", [
    ("ornek.com", "SFTP", Address("ornek.com")),
    ("ssh ali@10.0.0.5", "SFTP", Address("10.0.0.5", user="ali")),
    ("sftp://ali:gi%40z@ornek.com:2222/ev/ali", "FTP", Address("ornek.com", "SFTP", "ali", "gi@z", 2222, "/ev/ali")),
    ("ftp://mirror.ch/a b/", "SFTP", Address("mirror.ch", "FTP", folder="/a b/")),
    ("ornek.com:2222", "SFTP", Address("ornek.com", port=2222)),
    ("[fe80::1]:22", "SFTP", Address("fe80::1", port=22)),
    ("fe80::1", "SFTP", Address("fe80::1")),
    ("https://a@bulut.com:8443/dav/u", "SFTP", Address("bulut.com/dav/u", "WebDAV", "a", port=8443)),
    ("bulut.com/dav/a@b.com", "WebDAV", Address("bulut.com/dav/a@b.com")),
    ("ftp://", "SFTP", Address("", "FTP")),
])
def test_split_address(text, protocol, expected):
    assert split_address(text, protocol) == expected


def test_questions_in_two_threads_do_not_mix(sftp_port):
    ask, login, errors = Script(host=["always", "always"]), Login("demo", "demo"), []

    def go():
        try:
            with SFTPClient(ask) as c:
                c.connect(HOST, sftp_port, login=login)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
