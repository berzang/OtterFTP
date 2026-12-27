import ftplib
import socket
import threading
import time
from datetime import datetime

import pytest

from core import remote_client
from core.ftp_client import FTPClient, parse_list
from core.remote_client import Cancelled, RemoteError, RemoteFile, clean_listing, explain
from core.ftps_client import FTPSClient
from core.sftp_client import SFTPClient
from core.webdav_client import PlainWebDAVClient, WebDAVClient
from tests.conftest import POSIX, agree
from tools import ftp_server, sftp_server, webdav_server


@pytest.fixture
def setup(server):
    make, port = server
    return make(agree), port


@pytest.fixture
def client(setup):
    client, port = setup
    with client:
        client.connect("127.0.0.1", port, "demo", "demo")
        yield client


def test_list_puts_folders_first(client):
    files = client.list_dir(client.home())
    assert [(f.name, f.is_dir) for f in files] == [("Belgeler", True), ("a.txt", False)]
    assert files[1].size == 7
    assert abs((datetime.now() - files[1].modified).total_seconds()) < 60


def test_upload_and_download_keep_content(client, root, tmp_path):
    data = bytes(range(256)) * 1000
    source, target = tmp_path / "in.bin", tmp_path / "out.bin"
    source.write_bytes(data)
    seen = []
    for name in ("/şarkı 1.bin", "/Belgeler/b.bin"):
        client.upload(str(source), name, lambda *p: seen.append(p))
        assert seen[-1] == (len(data), len(data))
        assert (root / name[1:]).read_bytes() == data
        client.download(name, str(target), lambda *p: seen.append(p))
        assert seen[-1] == (len(data), len(data))
        assert target.read_bytes() == data


def test_mkdir_rename_delete(client, root):
    client.mkdir("/yeni")
    client.rename("/yeni", "/son")
    assert (root / "son").is_dir()
    client.delete_dir("/son")
    client.delete_file("/a.txt")
    assert [p.name for p in root.iterdir()] == ["Belgeler"]


def test_full_folder_is_not_deleted(client, root):
    (root / "Belgeler" / "x").write_text("x")
    with pytest.raises(RemoteError):
        client.delete_dir("/Belgeler")
    assert (root / "Belgeler" / "x").exists()


def test_errors_are_readable(client, tmp_path):
    with pytest.raises(RemoteError, match="bulunamadı"):
        client.list_dir("/yok")
    with pytest.raises(RemoteError, match="bulunamadı"):
        client.download("/yok", str(tmp_path / "x"))
    client.close()


def test_unreachable_server(setup):
    with pytest.raises(RemoteError, match="ulaşılamadı"):
        setup[0].connect("127.0.0.1", 1, "demo", "demo")


def test_slow_address_lookup_gives_up(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(remote_client.socket, "getaddrinfo", lambda *a, **k: release.wait(10))
    start = time.time()
    with pytest.raises(RemoteError, match="adresi bulunamadı"):
        remote_client.find_server("macbook", 22, seconds=0.2)
    release.set()
    assert time.time() - start < 2


def test_unknown_address(setup, monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror(-2, "Name or service not known")
    monkeypatch.setattr(remote_client.socket, "getaddrinfo", fail)
    with pytest.raises(RemoteError, match="adresi bulunamadı"):
        setup[0].connect("yok.invalid", 22, "demo", "demo")


def test_wrong_password(setup):
    client, port = setup
    client._ask = lambda kind, **info: agree(kind, **info)
    with pytest.raises(Cancelled):
        client.connect("127.0.0.1", port, "demo", "yanlis")


def test_not_connected(setup):
    with pytest.raises(RemoteError, match="bağlan"):
        setup[0].list_dir("/")


def test_ftp_server_without_mlsd(root):
    port = ftp_server.start_server(root, disabled=("MLSD",)).address[1]
    with FTPClient() as c:
        c.connect("127.0.0.1", port, "demo", "demo")
        assert [(f.name, f.is_dir) for f in c.list_dir("/")] == [("Belgeler", True), ("a.txt", False)]


def test_parse_list():
    now = datetime(2026, 1, 5)
    f = parse_list("-rw-r--r--   1 u g   42 Dec 30 10:15 iki kelime.txt", now)
    assert (f.name, f.size, f.modified) == ("iki kelime.txt", 42, datetime(2025, 12, 30, 10, 15))
    assert parse_list("lrwxrwxrwx 1 u g 4 Mar 1 2024 kisa -> uzun", now).name == "kisa"
    assert parse_list("total 12") is None


def test_dangerous_names_are_dropped():
    assert clean_listing([RemoteFile("../../x", False), RemoteFile("..", True)]) == []


def test_chmod(client, root):
    if not client.can_chmod or not POSIX:
        pytest.skip("protokol desteklemiyor")
    for mode in (0o600, 0o755):
        client.chmod("/a.txt", mode)
        assert (root / "a.txt").stat().st_mode & 0o777 == mode
        assert client.list_dir("/")[1].mode == mode


def test_names_are_made_safe_for_windows(monkeypatch):
    names = ("a.txt", "a:b?.txt", "..\\..\\x", "C:", "son.", "nul.txt", "CONsole", "şarkı *.mp3")
    monkeypatch.setattr(remote_client, "WINDOWS", True)
    assert [remote_client.local_name(n) for n in names] == [
        "a.txt", "a_b_.txt", ".._.._x", "C_", "son_", "_nul.txt", "CONsole", "şarkı _.mp3"]
    monkeypatch.setattr(remote_client, "WINDOWS", False)
    assert remote_client.local_name("a:b") == "a:b"


def test_different_names_never_become_the_same(monkeypatch):
    names = ["a?b.txt", "a:b.txt", "a_b.txt", "a_b (2).txt", "Rapor", "rapor", "ş", "s\u0327"]
    monkeypatch.setattr(remote_client, "WINDOWS", True)
    monkeypatch.setattr(remote_client, "CASE_BLIND", True)
    found = remote_client.local_names(names)
    assert found == remote_client.local_names(reversed(names))
    assert found["a_b.txt"] == "a_b.txt" and found["a_b (2).txt"] == "a_b (2).txt"
    assert found["a:b.txt"] == "a_b (3).txt" and found["a?b.txt"] == "a_b (4).txt"
    assert (found["Rapor"], found["rapor"]) == ("Rapor", "rapor (2)")
    assert len({remote_client.same_name(n) for n in found.values()}) == len(names)

    monkeypatch.setattr(remote_client, "WINDOWS", False)
    monkeypatch.setattr(remote_client, "CASE_BLIND", False)
    assert remote_client.local_names(names) == {n: n for n in names}


def test_ftp_reconnects_when_stop_is_not_answered(root, tmp_path, monkeypatch):
    port = ftp_server.start_server(root).address[1]
    (tmp_path / "b").write_bytes(b"x" * 1_000_000)

    def silent():
        raise TimeoutError

    def stop(*args):
        monkeypatch.setattr(c._ftp, "voidresp", silent)
        raise Cancelled("dur")
    with FTPClient() as c:
        c.connect("127.0.0.1", port, "demo", "demo")
        with pytest.raises(Cancelled):
            c.upload(str(tmp_path / "b"), "/b", stop)
        with pytest.raises(RemoteError):
            c.home()
        c.connect("127.0.0.1", port, "demo", "demo")
        assert c.home() == "/"


def test_mode_parsing():
    assert RemoteFile("x", False, permissions="-rwsr-xr-T").mode == 0o5754
    assert RemoteFile("x", False).mode is None


def test_replace_overwrites(client, root):
    client.upload(str(root / "a.txt"), "/yeni")
    (root / "eski").write_text("eski")
    client.replace("/yeni", "/eski")
    assert (root / "eski").read_text() == "merhaba" and not (root / "yeni").exists()


@pytest.fixture
def strict(client, root, monkeypatch):
    """Var olan dosyanın üzerine taşımayan sunucu. blocked içindeki adları hiç taşımaz."""
    if isinstance(client, WebDAVClient):
        pytest.skip("WebDAV üzerine taşımayı kendi yapar")
    session, error = client, RemoteError("Failure")
    if isinstance(client, SFTPClient):
        session, error = client._sftp, OSError("Failure")
    elif isinstance(client, FTPClient):
        session, error = client._ftp, ftplib.error_perm("550 Failure")
    move, blocked = session.rename, []

    def rename(old, new):
        if (root / new[1:]).exists() or any(old.endswith(name) for name in blocked):
            raise error
        return move(old, new)

    monkeypatch.setattr(session, "rename", rename)
    if isinstance(client, SFTPClient):
        monkeypatch.setattr(session, "posix_rename", rename)
    (root / "yeni").write_text("yeni")
    (root / "eski").write_text("eski")
    return client, blocked


def test_replace_on_strict_server(strict, root):
    client, _ = strict
    client.replace("/yeni", "/eski")
    assert (root / "eski").read_text() == "yeni"
    assert {p.name for p in root.iterdir()} == {"Belgeler", "a.txt", "eski"}


def test_failed_replace_puts_old_file_back(strict, root):
    client, blocked = strict
    blocked.append("yeni")
    with pytest.raises(RemoteError):
        client.replace("/yeni", "/eski")
    assert (root / "eski").read_text() == "eski" and (root / "yeni").read_text() == "yeni"
    assert {p.name for p in root.iterdir()} == {"Belgeler", "a.txt", "eski", "yeni"}


def test_failed_replace_tells_where_old_file_is(strict, root):
    client, blocked = strict
    blocked += ["yeni", ".eski"]
    with pytest.raises(RemoteError) as e:
        client.replace("/yeni", "/eski")
    kept = next(root.glob("*.eski"))
    assert kept.read_text() == "eski" and kept.name in str(e.value)


def test_ftps_certificate_trust(root, cert, tmp_path):
    port = ftp_server.start_server(root, cert=cert).address[1]
    known = tmp_path / "certs.json"
    with pytest.raises(RemoteError, match="güvenilmedi"):
        FTPSClient(None, known).connect("127.0.0.1", port, "demo", "demo")
    asked = []
    for _ in range(2):
        with FTPSClient(lambda kind, **info: asked.append(kind) or "always", known) as c:
            c.connect("127.0.0.1", port, "demo", "demo")
    assert len(asked) == 1
    known.write_text(known.read_text().replace("SHA256:", "SHA256:00"))
    with pytest.raises(RemoteError, match="farklı"):
        FTPSClient(None, known).connect("127.0.0.1", port, "demo", "demo")


def test_ftps_never_falls_back_to_plain(root, tmp_path):
    port = ftp_server.start_server(root).address[1]
    with pytest.raises(RemoteError):
        FTPSClient(agree, tmp_path / "c").connect("127.0.0.1", port, "demo", "demo")


@pytest.mark.parametrize("error, message", [
    ("Server connection dropped: ", "bağlantısı koptu"),
    ("Error reading SSH protocol banner", "SFTP ile yanıt vermedi"),
    ("550 SSL/TLS required on the control channel.", "FTPS olarak seç"),
    ('500 Command "AUTH" not understood.', "FTPS desteklemiyor"),
])
def test_connection_errors_are_explained(error, message):
    assert message in explain(OSError(error))


def test_webdav_address_with_path(root, tmp_path):
    port = webdav_server.start_server(tmp_path).server_port
    with PlainWebDAVClient() as c:
        c.connect(f"http://127.0.0.1:{port}/server/", 80, "demo", "demo")
        assert [f.name for f in c.list_dir(c.home())] == ["Belgeler", "a.txt"]
        name = "%20 #ş?.txt" if POSIX else "%20 #ş.txt"
        c.rename("/a.txt", f"/{name}")
        assert (root / name).exists()
        with pytest.raises(RemoteError, match="zaten var"):
            c.rename(f"/{name}", "/Belgeler")
        with pytest.raises(RemoteError, match="WebDAV bulunamadı"):
            c.connect(f"127.0.0.1:{port}/yok", 80, "demo", "demo")


def test_webdav_never_falls_back_to_plain(root):
    port = webdav_server.start_server(root).server_port
    with pytest.raises(RemoteError, match="protokol"):
        WebDAVClient().connect("127.0.0.1", port, "demo", "demo")
