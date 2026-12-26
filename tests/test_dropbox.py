import json
import os
import threading
import urllib.request
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from core import config, dropbox_client, dropbox_login, transfer
from core.dropbox_client import DropboxClient
from core.dropbox_login import AUTHORIZE
from core.login import Login
from core.remote_client import AuthError, Cancelled, RemoteError
from storage.bookmarks import Bookmark, BookmarkStore
from tests.conftest import LocalDropbox
from tests.test_window import wait
from tools import dropbox_server
from tools.dropbox_server import Refused
from ui import dialogs, questions
from ui.connect_dialog import PROTOCOLS, ConnectDialog
from ui.main_window import MainWindow


@pytest.fixture
def server(root):
    server = dropbox_server.start_server(root)
    yield server
    server.shutdown()
    server.server_close()


def connect(server, ask=None, password="demo"):
    client = LocalDropbox(ask)
    client.connect("127.0.0.1", server.server_port, login=Login(password=password))
    return client


def visit(**query):
    with urllib.request.urlopen(f"{dropbox_login.REDIRECT}?{urlencode(query)}") as page:
        return page.read().decode()


def browser(server, seen=None, **changes):
    def ask(kind, url, arrived):
        assert kind == "browser" and url.startswith(AUTHORIZE)
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert query["client_id"] == dropbox_server.KEY and query["token_access_type"] == "offline"
        server.codes["kod"] = query["code_challenge"], query["redirect_uri"]
        with pytest.raises(HTTPError):
            visit(code="sahte", state="yanlis")
        assert not arrived.is_set()
        page = visit(**{"code": "kod", "state": query["state"]} | changes)
        assert arrived.wait(2)
        if seen is not None:
            seen.append(page)
        return "ready"
    return ask


def test_browser_login(server):
    seen = []
    with connect(server, browser(server, seen), "") as client:
        assert "Giriş tamam" in seen[0]
        assert (client.login.user, client.login.password) == (dropbox_server.EMAIL, "demo")
        assert [f.name for f in client.list_dir("/")] == ["Belgeler", "a.txt"]
    with connect(server, lambda *a, **k: pytest.fail("yeniden sorulmamalı")):
        pass


def test_revoked_login_asks_again(server):
    seen = []
    with connect(server, browser(server, seen), "iptal edilmis"):
        assert len(seen) == 1
    with pytest.raises(AuthError, match="Yeniden giriş"):
        connect(server, None, "iptal edilmis")


def test_giving_up_frees_the_port(server):
    for _ in range(2):
        with pytest.raises(Cancelled):
            connect(server, lambda kind, **info: None, "")


def test_missing_key_is_explained(server, monkeypatch):
    monkeypatch.setattr(config, "DROPBOX_KEY", "")
    with pytest.raises(RemoteError, match="uygulama anahtarı"):
        connect(server, lambda *a, **k: None, "")


def test_expired_token_is_renewed(server):
    with connect(server) as client:
        server.tokens.clear()
        assert client.list_dir("/")
        client._expires = 0
        assert client.list_dir("/")
        assert server.calls.count("/oauth2/token") == 3


def test_big_file_goes_in_pieces(server, root, tmp_path, monkeypatch):
    monkeypatch.setattr(dropbox_client, "CHUNK", 1000)
    source = tmp_path / "b.bin"
    with connect(server) as client:
        for size in (0, 1, 999, 1000, 1001, 2000, 2001, 5500):
            source.write_bytes(os.urandom(size))
            os.utime(source, (1_600_000_000, 1_600_000_000))
            seen = []
            client.upload(str(source), "/şarkı \x7f.bin", lambda *p: seen.append(p))
            saved = root / "şarkı \x7f.bin"
            assert saved.read_bytes() == source.read_bytes() and saved.stat().st_mtime == 1_600_000_000
            assert not size or seen[-1] == (size, size)
            assert client.list_dir("/")[-1].modified.timestamp() == 1_600_000_000


def test_busy_server_is_tried_again(server, monkeypatch, tmp_path):
    waits = []
    monkeypatch.setattr(dropbox_client.time, "sleep", waits.append)
    source = tmp_path / "x"
    source.write_text("tam")
    with connect(server) as client:
        server.trouble += [Refused(429, "too_many_requests/..", {"Retry-After": "7"}),
                           Refused(409, "path/too_many_write_operations/..")]
        client.upload(str(source), "/x")
        assert waits == [7, 2]
        assert (server.root / "x").read_text() == "tam"
        server.trouble.append(Refused(429, "too_many_requests/..", {"Retry-After": "300"}))
        with pytest.raises(RemoteError, match="yoğun"):
            client.list_dir("/")


def test_same_name_in_other_case(server, root, tmp_path):
    source = tmp_path / "A.TXT"
    source.write_text("başka", encoding="utf-8")
    with connect(server) as client:
        job = transfer.Transfer(True, str(source), "/A.TXT")
        with pytest.raises(RemoteError, match="zaten var"):
            transfer.run(client, job, lambda t: None)
        with pytest.raises(RemoteError, match="küçük harf"):
            client.rename("/a.txt", "/A.txt")
        client.upload(str(source), "/a.txt")
    assert (root / "a.txt").read_text(encoding="utf-8") == "başka"


def test_online_documents_are_skipped(server, root, tmp_path):
    (root / "Belgeler" / "not.paper").write_text("x")
    (root / "Belgeler" / "b.txt").write_text("b")
    with connect(server) as client:
        job = transfer.Transfer(False, "/Belgeler", str(tmp_path / "inen"))
        transfer.run(client, job, lambda t: None)
        with pytest.raises(RemoteError, match="sitesinde"):
            client.download("/Belgeler/not.paper", str(tmp_path / "x"))
    assert [p.name for p in (tmp_path / "inen").iterdir()] == ["b.txt"] and "1 belge" in job.detail


@pytest.mark.parametrize("status, text, message", [
    (401, "missing_scope/..", "Permissions"), (409, "path/insufficient_space/..", "yer kalmadı"),
    (409, "to/disallowed_name/..", "kabul etmiyor"), (500, "bozuk", "500")])
def test_errors(status, text, message):
    assert message in str(dropbox_client.failure(status, text))


def test_idle_connection_is_reopened(server, monkeypatch):
    with connect(server) as client:
        old = dict(client._connections)
        monkeypatch.setattr(dropbox_client, "IDLE", -1)
        assert client.list_dir("/") and client._connections != old


def test_connect_dialog(tmp_path):
    QApplication.instance() or QApplication([])
    store = BookmarkStore(tmp_path / "b.json")
    d = ConnectDialog(None, store)
    d.host.setText("ornek.com")
    d.user.setText("ali")
    d.password.setText("gizli")
    d.protocol.setCurrentText("Dropbox")
    make, host, port, login, folder, bookmark = d.values()
    assert (make, host, port, login.user, login.password) == (DropboxClient, "www.dropbox.com", 443, "", "")
    assert d.ok.isEnabled() and not d.form.isRowVisible(d.host) and not d.form.isRowVisible(d.password)
    d._save()
    store.save(Bookmark("Dropbox", "Dropbox", "www.dropbox.com", 443, "a@b.c"), "jeton")
    d._reload("Dropbox")
    assert d.values()[3].password == "jeton" and d.bookmark().name == "Dropbox"
    d.protocol.setCurrentText("SFTP")
    assert d.values()[1] == "" and d.values()[3].password == "" and d.form.isRowVisible(d.host)


def test_browser_question(monkeypatch):
    QApplication.instance() or QApplication([])
    opened, arrived = [], threading.Event()
    url = f"{AUTHORIZE}?" + urlencode({"redirect_uri": dropbox_login.REDIRECT})
    monkeypatch.setattr(questions.QDesktopServices, "openUrl", lambda u: opened.append(bytes(u.toEncoded()).decode()))

    def press(text):
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        next(b for b in box.buttons() if b.text() == text).click()

    parent = QWidget()
    QTimer.singleShot(100, lambda: press("Sayfayı yeniden aç"))
    QTimer.singleShot(500, arrived.set)
    assert questions.answer(parent, "browser", {"url": url, "arrived": arrived}) == "ready"
    assert opened == [url, url]
    arrived.clear()
    QTimer.singleShot(100, lambda: press("Vazgeç"))
    assert questions.answer(parent, "browser", {"url": url, "arrived": arrived}) is None


def test_bookmark_remembers_login(server, tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    answer = browser(server)
    asked = []
    monkeypatch.setattr(questions, "answer",
                        lambda parent, kind, info: asked.append(kind) or run_aside(answer, kind, info))
    monkeypatch.setattr(dialogs, "tell", lambda *a: pytest.fail(str(a[1:])))
    store = BookmarkStore(tmp_path / "b.json")
    bookmark = Bookmark("Dropbox", "Dropbox", "127.0.0.1", server.server_port, "")
    store.save(bookmark)
    for _ in range(2):
        bookmark = store.all()[0]
        w = MainWindow(store)
        w.open_connection(LocalDropbox, bookmark.host, bookmark.port, login=Login(bookmark.user, save=True),
                          bookmark=bookmark)
        wait(lambda: not w.busy)
        assert w.client and dropbox_server.EMAIL in w.address
        w.close()
    assert asked == ["browser"] and store.password("Dropbox") == "demo"
    assert json.loads((tmp_path / "b.json").read_text())[0]["user"] == dropbox_server.EMAIL


def test_login_is_saved_without_a_bookmark(server, tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setitem(PROTOCOLS, "Dropbox", (LocalDropbox, 443, ""))
    answer = browser(server)
    monkeypatch.setattr(questions, "answer", lambda parent, kind, info: run_aside(answer, kind, info))
    store = BookmarkStore(tmp_path / "b.json")
    for save, names in ((False, []), (True, ["Dropbox (demo@ornek.com)"]), (True, ["Dropbox (demo@ornek.com)"])):
        w = MainWindow(store)
        w.open_connection(LocalDropbox, "127.0.0.1", server.server_port, login=Login(save=save))
        wait(lambda: not w.busy)
        w.close()
        assert [b.name for b in store.all()] == names
    assert store.password(names[0]) == "demo"


def run_aside(answer, kind, info):
    found = []
    thread = threading.Thread(target=lambda: found.append(answer(kind, **info)))
    thread.start()
    thread.join()
    return found[0]
