import keyring
import pytest
from keyring.errors import KeyringError
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.ftp_client import FTPClient
from storage.bookmarks import Bookmark, BookmarkStore
from ui import dialogs
from ui.connect_dialog import ConnectDialog

OKUL = Bookmark("Okul", "FTP", "ftp.ornek.com", 2121, "ali")


@pytest.fixture
def store(tmp_path):
    return BookmarkStore(tmp_path / "ayar" / "bookmarks.json")


def test_password_goes_to_vault_not_to_file(store, vault, tmp_path):
    assert store.save(OKUL, "gizli123")
    assert store.all() == [OKUL]
    assert store.password("Okul") == "gizli123"
    assert "gizli123" not in (tmp_path / "ayar" / "bookmarks.json").read_text()
    store.delete("Okul")
    assert store.all() == [] and not vault


def test_vault_error_still_saves_bookmark(store, monkeypatch):
    def fail(*a):
        raise KeyringError
    monkeypatch.setattr(keyring, "set_password", fail)
    assert store.save(OKUL, "x") is False
    assert store.all() == [OKUL]


def test_broken_file_is_set_aside(store, tmp_path):
    store.save(OKUL)
    path = tmp_path / "ayar" / "bookmarks.json"
    path.write_text("{bozuk")
    assert store.all() == []
    assert (tmp_path / "ayar" / "bookmarks.json.bozuk").read_text() == "{bozuk"


def test_dialog(store, vault, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(dialogs, "ask", lambda *a, **k: True)
    warnings = []
    monkeypatch.setattr(dialogs, "tell", lambda parent, text: warnings.append(text))
    store.save(OKUL, "gizli")
    d = ConnectDialog(store=store)
    assert not d.ok.isEnabled() and not d.remove.isEnabled()

    d.saved.setCurrentIndex(1)
    make, host, port, login, folder, bookmark = d.values()
    assert (make, host, port, login.user, login.password) == (FTPClient, "ftp.ornek.com", 2121, "ali", "gizli")
    assert login.save and bookmark == OKUL

    d.name.setText("Yeni Okul")
    d.keep_password.setChecked(False)
    d.keep.click()
    assert [b.name for b in store.all()] == ["Yeni Okul"] and not vault
    assert d.password.text() == "gizli"

    d.saved.setCurrentIndex(0)
    d.host.setText("baska.com")
    d.name.setText("Yeni Okul")
    d.keep.click()
    assert len(warnings) == 1 and store.all()[0].host == "ftp.ornek.com"

    d.saved.setCurrentIndex(1)
    d.remove.click()
    assert store.all() == [] and d.host.text() == ""


def test_enter_connects(store):
    QApplication.instance() or QApplication([])
    d = ConnectDialog(store=store)
    d.show()
    d.host.setText("ornek.com")
    QTest.keyClick(d.host, Qt.Key.Key_Return)
    assert d.result() == ConnectDialog.DialogCode.Accepted


@pytest.mark.parametrize("typed, user, expected", [
    ("ssh ali@192.168.1.20", "", ("192.168.1.20", "ali")),
    ("ali@192.168.1.20", "veli", ("192.168.1.20", "veli")),
    (" ornek.com ", "ali", ("ornek.com", "ali")),
])
def test_pasted_ssh_address(store, typed, user, expected):
    QApplication.instance() or QApplication([])
    d = ConnectDialog(store=store)
    d.host.setText(typed)
    d.user.setText(user)
    _, host, _, login, *_ = d.values()
    assert (host, login.user) == expected
    d.protocol.setCurrentText("WebDAV")
    d.host.setText("bulut.com/dav/files/a@b.com")
    assert d.values()[1] == "bulut.com/dav/files/a@b.com"


def test_start_folder_is_saved(store):
    QApplication.instance() or QApplication([])
    d = ConnectDialog(store=store)
    d.host.setText("h")
    d.folder.setText("otter")
    d.keep.click()
    assert store.all()[0].folder == "otter" and d.folder.text() == "otter"
    d.saved.setCurrentIndex(0)
    assert d.folder.text() == ""


def test_old_bookmark_file_still_opens(store, tmp_path):
    store.save(OKUL)
    store._path.write_text('[{"name": "a", "protocol": "SFTP", "host": "h", "port": 22, "user": "u"}]')
    assert store.all()[0].folder == ""
