import os
import posixpath
import time

import pytest
from PySide6.QtCore import QLibraryInfo, QTimer, QItemSelectionModel, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QPushButton, QRadioButton

from core import remote_client
from core.ftp_client import FTPClient
from core.pouch import Pouch
from core.remote_client import RemoteError
from core.transfer import DONE, FAILED, STOPPED, Transfer
from main import Translator
from storage.bookmarks import Bookmark, BookmarkStore
from tests.conftest import POSIX, agree
from ui import dialogs, questions, theme, transfer_manager
from ui.file_views import REMOTE_MIME, human_size
from ui.main_window import MainWindow, is_filled
from ui.permissions_dialog import PermissionsDialog


def wait(condition):
    end = time.time() + 30
    while not condition():
        assert time.time() < end, "zaman aşımı"
        QApplication.processEvents()
        time.sleep(0.005)


def settled(w):
    return not (w.busy or w.transfers.is_active() or w.refresh_timer.isActive())


@pytest.fixture
def window(server, tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    make, port = server
    monkeypatch.setattr(dialogs, "ask", lambda *a, **k: True)
    monkeypatch.setattr(questions, "answer", lambda parent, kind, info: agree(kind))
    errors = []
    monkeypatch.setattr(dialogs, "tell", lambda parent, text, detail="": errors.append(detail or text))
    w = MainWindow(BookmarkStore(tmp_path / "bookmarks.json"))
    w.errors = errors
    local = tmp_path / "local"
    local.mkdir()
    w.open_local(str(local))
    w.open_connection(make, "127.0.0.1", port, "demo", "demo")
    wait(lambda: not w.busy)
    assert w.client and not errors
    yield w
    w.close()


def select(w, name):
    w.remote_view.clearSelection()
    for i in range(w.remote_view.topLevelItemCount()):
        item = w.remote_view.topLevelItem(i)
        item.setSelected(item.text(0) == name)


def test_whole_flow(window, root, tmp_path, monkeypatch):
    w = window
    assert list(w.files) == ["Belgeler", "a.txt"]

    select(w, "a.txt")
    w.download()
    wait(lambda: settled(w))
    assert (tmp_path / "local" / "a.txt").read_text() == "merhaba"

    w.open_remote("Belgeler")
    wait(lambda: settled(w))
    assert w.remote_path == "/Belgeler" and not w.files

    index = w.local_model.index(str(tmp_path / "local" / "a.txt"))
    flags = QItemSelectionModel.SelectionFlag
    w.local_view.selectionModel().select(index, flags.Select | flags.Rows)
    w.upload()
    wait(lambda: settled(w))
    assert (root / "Belgeler" / "a.txt").read_text() == "merhaba"

    monkeypatch.setattr(dialogs, "ask_text", lambda *a: "b.txt")
    select(w, "a.txt")
    w.rename()
    wait(lambda: settled(w))
    assert list(w.files) == ["b.txt"]

    select(w, "b.txt")
    w.delete()
    wait(lambda: settled(w))
    assert not w.files and not w.errors

    w.open_remote("/yok")
    wait(lambda: settled(w))
    assert len(w.errors) == 1 and w.remote_path == "/Belgeler"

    w.disconnect_server()
    assert not w.upload_action.isEnabled()


def test_queue_stop_and_resume(window, root, tmp_path):
    w, local = window, tmp_path / "local"
    data = os.urandom(200_000_000)
    (root / "buyuk.bin").write_bytes(data)
    (root / "Belgeler" / "ic.txt").write_text("ic")
    w.refresh()
    wait(lambda: settled(w))
    for name in ("buyuk.bin", "Belgeler", "a.txt"):
        select(w, name)
        w.download()
    big, folder, small = w.transfers.items
    assert w.cancel_action.isEnabled() and w.tabs.tabText(1) == "Aktarımlar (3)"
    w.transfers.stop(folder)
    assert folder.state == STOPPED
    wait(lambda: 2 < big.percent < 95)

    w.open_remote("Belgeler")
    wait(lambda: not w.busy)
    assert w.remote_path == "/Belgeler"
    w.transfers.stop(big)
    wait(lambda: settled(w))
    assert (big.state, small.state) == (STOPPED, DONE)
    assert not (local / "buyuk.bin").exists() and not (local / "Belgeler").exists()

    w.transfer_panel.view.selectAll()
    w.transfer_panel.resume_button.click()
    wait(lambda: settled(w))
    assert (local / "buyuk.bin").read_bytes() == data
    assert (local / "Belgeler" / "ic.txt").read_text() == "ic"
    w.transfer_panel.clear_button.click()
    assert not w.transfers.items and w.transfer_panel.view.topLevelItemCount() == 0
    assert not w.errors and not list(local.rglob("*otterpart"))


def test_waiting_item_restarted_before_its_turn_runs_once(window, root, tmp_path):
    w = window
    (root / "buyuk.bin").write_bytes(b"x" * 10_000_000)
    runs = []
    w.transfers.finished.connect(lambda t: runs.append(t.name))
    big = Transfer(False, "/buyuk.bin", str(tmp_path / "b"), w.connect_again)
    small = Transfer(False, "/a.txt", str(tmp_path / "s"), w.connect_again)
    w.transfers.start(big)
    w.transfers.start(small)
    w.transfers.stop(small)
    w.transfers.start(small)
    wait(lambda: settled(w))
    assert runs == ["buyuk.bin", "a.txt"]


def test_failed_transfer_can_be_retried_after_connection_loss(window, root, tmp_path):
    w = window
    t = Transfer(False, "/gec.txt", str(tmp_path / "g"), w.connect_again)
    w.transfers.start(t)
    wait(lambda: settled(w))
    assert t.state == FAILED and t.detail
    (root / "gec.txt").write_text("geldi")
    w.transfers.start(t)
    wait(lambda: settled(w))
    w.transfers._client.close()
    again = Transfer(False, "/gec.txt", str(tmp_path / "g2"), w.connect_again)
    w.transfers.start(again)
    wait(lambda: settled(w))
    assert t.state == again.state == DONE and (tmp_path / "g2").read_text() == "geldi"


def test_removed_or_closed_transfers_leave_no_parts(window, root, tmp_path):
    w = window
    (tmp_path / "b").write_bytes(b"x" * 20_000_000)
    first, second = (Transfer(True, str(tmp_path / "b"), f"/{n}", w.connect_again) for n in "12")
    w.transfers.updated.connect(lambda t: 5 < t.percent < 95 and t.cancelled.set(),
                                Qt.ConnectionType.DirectConnection)
    for t in (first, second):
        w.transfers.start(t)
        wait(lambda: settled(w))
        assert t.state == STOPPED
    assert len(list(root.glob("*otterpart"))) == (0 if w.client.uploads_whole else 2)
    assert not (root / "1").exists()
    w.transfers.remove(first)
    w.close()
    assert not list(root.glob("*otterpart"))


def test_permissions(window, root):
    w = window
    select(w, "a.txt")
    assert w.permissions_action.isEnabled() == w.client.can_chmod
    if not w.client.can_chmod:
        return
    w.change_permissions([w.files["a.txt"]], 0o600)
    wait(lambda: settled(w))
    if POSIX:
        assert (root / "a.txt").stat().st_mode & 0o777 == 0o600
        assert w.files["a.txt"].permissions == "-rw-------"


def test_permissions_dialog():
    QApplication.instance() or QApplication([])
    d = PermissionsDialog("x", [0o640])
    assert [bit for bit, box in d.boxes.items() if box.isChecked()] == [0o400, 0o200, 0o040]
    d.boxes[0o004].click()
    assert d.octal.text() == "644"
    d.octal.setText("75")
    d.octal.textEdited.emit("75")
    assert not d.ok.isEnabled()
    d.octal.setText("755")
    d.octal.textEdited.emit("755")
    assert d.boxes[0o100].isChecked() and d.change() == (0o755, 0o777)


def test_mixed_permissions_are_kept():
    QApplication.instance() or QApplication([])
    d = PermissionsDialog("2 öğe", [0o644, 0o755])
    assert d.octal.text() == "•••" and d.change() == (0o644, 0o666)
    d.boxes[0o002].click()
    assert d.change() == (0o646, 0o666)
    d.boxes[0o001].click()
    assert d.octal.text() == "••7" and d.change() == (0o647, 0o667)
    d.octal.setText("6•0")
    d.octal.textEdited.emit("6•0")
    assert d.change() == (0o640, 0o767)


def drop(view, mime):
    args = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    enter = QDragEnterEvent(QPointF(5, 5), *args)
    QApplication.sendEvent(view.viewport(), enter)
    if not enter.isAccepted():
        return False
    event = QDropEvent(QPointF(5, 5), *args)
    QApplication.sendEvent(view.viewport(), event)
    QApplication.processEvents()
    return event.isAccepted()


def test_drag_and_drop(window, root, tmp_path):
    w = window
    folder = tmp_path / "disaridan"
    folder.mkdir()
    (folder / "z.txt").write_text("z")
    urls = QMimeData()
    urls.setUrls([QUrl.fromLocalFile(f"{folder}/")])
    assert drop(w.remote_view, urls)
    wait(lambda: settled(w))
    assert (root / "disaridan" / "z.txt").read_text() == "z"

    remote = QMimeData()
    remote.setData(REMOTE_MIME, b"1")
    select(w, "a.txt")
    assert drop(w.local_view, remote)
    wait(lambda: settled(w))
    assert (tmp_path / "local" / "a.txt").read_text() == "merhaba"

    assert not drop(w.remote_view, remote)
    assert not drop(w.local_view, urls)
    web = QMimeData()
    web.setUrls([QUrl("https://ornek.com/a")])
    assert not drop(w.remote_view, web)
    assert folder.exists() and not w.errors


def test_pouch_collects_from_folders(window, root, tmp_path):
    w = window
    (root / "Belgeler" / "a.txt").write_text("ikinci")
    remote = QMimeData()
    remote.setData(REMOTE_MIME, b"1")
    select(w, "a.txt")
    assert drop(w.receive_pouch.list, remote)
    w.open_remote("Belgeler")
    wait(lambda: settled(w))
    select(w, "a.txt")
    w.add_remote_to_pouch()
    assert list(w.receive_pouch.pouch.items) == ["/a.txt", "/Belgeler/a.txt"]

    w.receive_pouch.transfer_button.click()
    wait(lambda: settled(w))
    assert (tmp_path / "local" / "a.txt").read_text() == "merhaba"
    assert (tmp_path / "local" / "a (2).txt").read_text() == "ikinci"
    assert not w.receive_pouch.pouch.items and not w.errors


def test_send_pouch_collects_and_uploads(window, root, tmp_path):
    w = window
    for name, text in (("bir", "1"), ("iki", "2")):
        (tmp_path / name / "alt").mkdir(parents=True)
        (tmp_path / name / "not.txt").write_text(text)
    urls = QMimeData()
    urls.setUrls([QUrl.fromLocalFile(str(tmp_path / n / "not.txt")) for n in ("bir", "iki")]
                 + [QUrl.fromLocalFile(f"{tmp_path}/bir/alt/")])
    assert drop(w.send_pouch.list, urls)
    assert len(w.send_pouch.pouch.items) == 3
    remote = QMimeData()
    remote.setData(REMOTE_MIME, b"1")
    assert not drop(w.send_pouch.list, remote) and not drop(w.receive_pouch.list, urls)

    w.open_remote("Belgeler")
    wait(lambda: settled(w))
    w.send_pouch.transfer_button.click()
    wait(lambda: settled(w))
    target = root / "Belgeler"
    assert (target / "not.txt").read_text() == "1"
    assert (target / "not (2).txt").read_text() == "2"
    assert (target / "alt").is_dir()
    assert not w.send_pouch.pouch.items and not w.errors


def test_pouch_buttons(window, tmp_path):
    w = window
    w.show()
    (tmp_path / "local" / "yerel.txt").write_text("y")
    path = str(tmp_path / "local" / "yerel.txt")
    flags = QItemSelectionModel.SelectionFlag
    w.local_view.selectionModel().select(w.local_model.index(path), flags.Select | flags.Rows)
    w.local_pouch_action.trigger()
    assert list(map(os.path.normpath, w.send_pouch.pouch.items)) == [path]
    select(w, "a.txt")
    w.remote_pouch_action.trigger()
    assert list(w.receive_pouch.pouch.items) == ["/a.txt"]

    w.disconnect_server()
    assert not w.receive_pouch.pouch.items and list(map(os.path.normpath, w.send_pouch.pouch.items)) == [path]
    assert not w.send_pouch.transfer_button.isEnabled()


def test_pouch_names():
    pouch = Pouch(posixpath, posixpath)
    pouch.add({"/1/a.b": False, "/2/a.b": False, "/3/a (2).b": False, "/4/d.x": True, "/5/d.x": True})
    assert [p for _, p, _ in pouch.targets("/k")] == [
        "/k/a.b", "/k/a (2).b", "/k/a (2) (2).b", "/k/d.x", "/k/d.x (2)"]


def test_pouch_names_differ_on_this_computer(monkeypatch):
    monkeypatch.setattr(remote_client, "CASE_BLIND", True)
    pouch = Pouch(posixpath, os.path)
    pouch.add({"/1/a.b": False, "/2/A.b": False})
    assert [os.path.basename(p) for _, p, _ in pouch.targets("k")] == ["a.b", "A (2).b"]


def test_selected_files_with_clashing_names(window, root, tmp_path, monkeypatch):
    if not POSIX:
        pytest.skip("bu adlar Windows'ta oluşturulamaz")
    monkeypatch.setattr(remote_client, "WINDOWS", True)
    for name in ("x:y.txt", "x?y.txt"):
        (root / name).write_text(name)
    window.refresh()
    wait(lambda: settled(window))
    window.remote_view.selectAll()
    window.download()
    wait(lambda: settled(window))
    local = tmp_path / "local"
    assert (local / "x_y.txt").read_text() == "x:y.txt" and (local / "x_y (2).txt").read_text() == "x?y.txt"


def test_edit_saves_back(window, root, monkeypatch):
    w = window
    w.editor.timer.setInterval(20)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    select(w, "a.txt")
    w.edit()
    wait(lambda: opened and settled(w))
    local = opened[0]
    assert open(local).read() == "merhaba" and w.editor.unsaved() == []

    with open(local, "w") as f:
        f.write("yeni metin")
    wait(lambda: settled(w) and (root / "a.txt").read_text() == "yeni metin")
    assert w.editor.unsaved() == [] and "kaydedildi" in w.statusBar().currentMessage()

    def broken(*args):
        raise RemoteError("koptu")
    monkeypatch.setattr(w.client, "upload", broken)
    with open(local, "w") as f:
        f.write("kaybolmasin")
    wait(lambda: w.errors and settled(w))
    assert w.errors == ["koptu"] and w.editor.unsaved() == ["a.txt"]
    monkeypatch.setattr(dialogs, "ask", lambda *a, **k: False)
    w.disconnect_server()
    assert w.client is not None and not w.close()
    select(w, "a.txt")
    w.edit()
    assert opened == [local, local] and open(local).read() == "kaybolmasin"
    monkeypatch.setattr(dialogs, "ask", lambda *a, **k: True)


def test_desktop_file_is_not_launched(window, root, monkeypatch):
    w = window
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    (root / "x.desktop").write_text("[Desktop Entry]\nType=Application\nExec=true\n")
    w.refresh()
    wait(lambda: settled(w))
    select(w, "x.desktop")
    w.edit()
    wait(lambda: settled(w))
    assert not opened and len(w.errors) == 1


def test_theme_is_remembered(window):
    before = window.dark
    window.toggle_theme()
    assert theme.load() is not before


def test_buttons_follow_selection(window):
    w = window
    w.remote_view.clearSelection()
    assert not w.download_action.isEnabled() and not w.delete_action.isEnabled()
    select(w, "Belgeler")
    assert w.download_action.isEnabled() and not w.edit_action.isEnabled()
    select(w, "a.txt")
    assert w.edit_action.isEnabled()


def test_delete_full_folder(window, root):
    w = window
    (root / "Belgeler" / "alt").mkdir()
    (root / "Belgeler" / "alt" / "x").write_text("x")
    select(w, "Belgeler")
    w.delete()
    wait(lambda: settled(w))
    assert list(w.files) == ["a.txt"] and not w.errors


def test_browsing_reconnects_after_connection_loss(window):
    w = window
    w.client.close()
    w.open_remote("Belgeler")
    wait(lambda: settled(w))
    assert w.remote_path == "/Belgeler" and not w.errors
    w.remote_up()
    wait(lambda: settled(w))
    assert [f.name for f in w._selected()] == ["Belgeler"]


def test_failed_connection_offers_form_again(window):
    w, again = window, []
    w.open_connection(FTPClient, "127.0.0.1", 1, "x", "y", lambda: again.append(1))
    wait(lambda: not w.busy)
    assert again == [1] and "ulaşılamadı" in w.errors[0] and w.client is not None


def test_sorting_keeps_folders_first(window, root):
    w = window
    (root / "b.txt").write_text("x" * 50)
    (root / "Z").mkdir()
    w.refresh()
    wait(lambda: settled(w))

    def names(column, order):
        w.remote_view.sortByColumn(column, order)
        return [i.file.name for i in w.remote_view.items()]
    up, down = Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder
    assert names(0, up) == ["Belgeler", "Z", "a.txt", "b.txt"]
    assert names(0, down) == ["Z", "Belgeler", "b.txt", "a.txt"]
    assert names(1, down)[2:] == ["b.txt", "a.txt"] and names(1, up)[2:] == ["a.txt", "b.txt"]


def test_saved_server_on_welcome_page(window, monkeypatch):
    w = window
    w.store.save(Bookmark("Okul", "FTP", "h", 21, "u"), "gizli")
    w.disconnect_server()
    assert w.remote_side.currentWidget() is w.welcome and w.welcome.saved.count() == 1
    opened = []
    monkeypatch.setattr(w, "open_connection", lambda *a, **k: opened.append((a, k["login"].user, k["bookmark"].name)))
    w.welcome.saved.itemAt(0).widget().click()
    assert opened == [((FTPClient, "h", 21), "u", "Okul")]


def test_partial_files_are_not_transferred(window, root):
    w = window
    (root / "x.otterpart").write_text("x")
    w.refresh()
    wait(lambda: settled(w))
    select(w, "x.otterpart")
    w.download()
    assert w.errors and not w.transfers.items


@pytest.mark.parametrize("danger, default", [(True, "Vazgeç"), (False, "Sil")])
def test_real_dialogs(danger, default):
    QApplication.instance() or QApplication([])
    seen = []

    def click(text):
        box = QApplication.activeModalWidget()
        buttons = {b.text(): b for b in box.buttons()}
        seen.append((set(buttons), box.defaultButton() and box.defaultButton().text()))
        buttons[text].click()
    for text, expected in (("Sil", True), ("Vazgeç", False)):
        QTimer.singleShot(50, lambda: click(text))
        assert dialogs.ask(None, "Soru", "", "Sil", danger=danger) is expected
    QTimer.singleShot(50, lambda: click("Tamam"))
    dialogs.tell(None, "Bilgi")
    assert seen[0] == ({"Sil", "Vazgeç"}, default) and seen[2][0] == {"Tamam"}


@pytest.mark.skipif(not POSIX, reason="Windows'ta C: adında klasör açılamaz")
@pytest.mark.parametrize("typed", ["C:\\Users\\Public", "C:/Users/Public", "/C:/Users/Public"])
def test_windows_paths(window, root, typed):
    w = window
    (root / "C:" / "Users" / "Public").mkdir(parents=True)
    w.open_remote("Belgeler")
    wait(lambda: settled(w))
    w.open_remote(typed)
    wait(lambda: settled(w))
    assert w.remote_path == "/C:/Users/Public" and not w.errors


def test_long_name_lists_are_shortened():
    text = dialogs.name_list([f"{i}" * 100 for i in range(10)] * 5)
    assert text.count("\n") == 8 and "42 öğe daha" in text and max(map(len, text.split("\n"))) < 70


def test_human_size():
    assert [human_size(n) for n in (5, 2048, 3 * 1024**3)] == ["5 B", "2.0 KB", "3.0 GB"]


def test_search_hides_and_deselects(window, root, tmp_path):
    w = window
    (root / "İSTANBUL.txt").write_text("x")
    w.refresh()
    wait(lambda: settled(w))
    w.remote_view.selectAll()
    w.remote_search_action.trigger()
    w.remote_card.search.setText("istan")
    assert [i.text(0) for i in w.remote_view.items() if not i.isHidden()] == ["İSTANBUL.txt"]
    assert [f.name for f in w._selected()] == ["İSTANBUL.txt"]
    w.remote_view.selectAll()
    assert [f.name for f in w._selected()] == ["İSTANBUL.txt"]
    w.refresh()
    wait(lambda: settled(w))
    assert sum(not i.isHidden() for i in w.remote_view.items()) == 1
    w.open_remote("/Belgeler")
    wait(lambda: settled(w))
    assert not w.remote_card.search.text() and not w.remote_search_action.isChecked()

    local = tmp_path / "local"
    (local / "bir.txt").write_text("1")
    w.local_card.search.setText("iki")
    (local / "iki.txt").write_text("2")
    model, view = w.local_model, w.local_view
    wait(lambda: model.rowCount(view.rootIndex()) == 2)
    view.selectAll()
    assert [os.path.basename(p) for p in view.selected_paths()] == ["iki.txt"]
    w.local_card.search.clear()
    view.selectAll()
    assert len(view.selected_paths()) == 2


def test_sync_dialog(window, root, tmp_path):
    w = window
    local = tmp_path / "local"
    (local / "yeni.txt").write_text("yeni")
    (local / "istemem.txt").write_text("x")

    def act():
        d = QApplication.activeModalWidget()
        d.ok.click()

        def finish():
            if d.changes is None:
                return QTimer.singleShot(20, finish)
            assert d.list.topLevelItemCount() == 2
            next(d.list.topLevelItem(i) for i in range(2) if d.list.topLevelItem(i).text(0) == "istemem.txt"
                 ).setCheckState(0, Qt.CheckState.Unchecked)
            assert d.ok.text() == "Eşitle (1)"
            d.ok.click()
        finish()
    QTimer.singleShot(50, act)
    w.sync_action.trigger()
    wait(lambda: settled(w))
    assert (root / "yeni.txt").read_text() == "yeni" and not (root / "istemem.txt").exists()
    assert "yeni.txt" in w.files and w.transfers.items[-1].state == DONE


def test_existing_file_prompt(window, root, tmp_path, monkeypatch, trashed):
    w, local = window, tmp_path / "local"
    (local / "a.txt").write_text("eski")
    asked = []
    monkeypatch.setattr(dialogs, "choose", lambda parent, text, names, options: asked.append(names) or answer)
    select(w, "a.txt")
    answer = None
    w.download()
    assert asked == ["•  a.txt"] and not w.transfers.items
    answer = "rename"
    w.download()
    wait(lambda: settled(w))
    assert (local / "a.txt").read_text() == "eski" and (local / "a-1.txt").read_text() == "merhaba"
    assert w.transfer_panel.view.topLevelItem(0).text(3) == str(local / "a-1.txt")
    answer = "overwrite"
    w.download()
    wait(lambda: settled(w))
    assert (local / "a.txt").read_text() == "merhaba" and trashed == [str(local / "a.txt")]


def test_empty_targets_are_not_asked(tmp_path):
    (tmp_path / "bos").mkdir()
    (tmp_path / "sifir").write_text("")
    (tmp_path / "dolu").write_text("x")
    assert [is_filled(str(tmp_path / n)) for n in ("bos", "sifir", "yok", "dolu")] == [False, False, False, True]


def test_real_choice_dialog():
    QApplication.instance() or QApplication([])

    def answer():
        box = QApplication.activeModalWidget()
        box.findChildren(QRadioButton)[1].click()
        next(b for b in box.findChildren(QPushButton) if b.text() == button).click()
    options = {"x": ("X", "x"), "y": ("Y", "y")}
    for button, expected in (("Devam", "y"), ("Vazgeç", None)):
        QTimer.singleShot(50, answer)
        assert dialogs.choose(None, "Soru", "a", options) == expected


def test_hidden_files(window, root, tmp_path):
    w = window
    (root / ".gizli").write_text("x")
    w.refresh()
    wait(lambda: settled(w))

    def shown():
        w.remote_view.selectAll()
        return [f.name for f in w._selected()]
    assert ".gizli" not in shown() and ".gizli" in w.files
    w.hidden_action.trigger()
    assert ".gizli" in shown()
    w.hidden_action.trigger()
    assert ".gizli" not in shown()


@pytest.mark.parametrize("folder, path", [
    ("Belgeler", "/Belgeler"), ("/Belgeler/", "/Belgeler"), ("~/Belgeler", "/Belgeler"), ("yok", "/"), ("", "/")])
def test_start_folder(window, folder, path):
    w = window
    make = type(w.client)
    connect = w.connect_again

    class Again(make):
        def connect(self, *args, **more):
            other = connect()
            self.__dict__.update(other.__dict__)
    w.open_connection(Again, "127.0.0.1", 1, "demo", "demo", None, folder)
    wait(lambda: not w.busy)
    assert w.remote_path == path and not w.errors
    assert ("açılamadı" in w.statusBar().currentMessage()) == (folder == "yok")


def test_lost_connection_is_retried_once(window, root, tmp_path, monkeypatch):
    w, tries = window, []
    monkeypatch.setattr(transfer_manager, "RETRY_DELAY", 0.05)

    def connect():
        tries.append(1)
        if len(tries) in failing:
            raise RemoteError("Sunucu bağlantısı koptu.")
        return w.connect_again()
    failing = {1}
    first = Transfer(False, "/a.txt", str(tmp_path / "1"), connect)
    w.transfers.start(first)
    wait(lambda: settled(w))
    assert first.state == DONE and len(tries) == 2
    w.transfers._drop()
    failing = {3, 4}
    second = Transfer(False, "/a.txt", str(tmp_path / "2"), connect)
    w.transfers.start(second)
    wait(lambda: settled(w))
    assert second.state == FAILED and len(tries) == 4


def test_menus_share_toolbar_actions(window):
    menus = {a.text().replace("&", ""): a.menu().actions() for a in window.menuBar().actions()}
    assert list(menus) == ["Dosya", "Aktarım", "Görünüm", "Yardım"]
    assert window.delete_action in menus["Dosya"] and not window.delete_action.isEnabled()
    select(window, "a.txt")
    assert window.delete_action.isEnabled()
    dark = window.dark
    window.theme_action.trigger()
    assert window.dark != dark


def test_shortcut_list_and_about(window):
    connect_keys = QKeySequence("Ctrl+N").toString(QKeySequence.SequenceFormat.NativeText)  # Mac'te ⌘N
    found = window.shortcuts()
    assert found["F5"] == "Yenile" and found[connect_keys] == "Sunucuya bağlan" and found["F1"]
    window.shortcuts_action.trigger()
    window.about_action.trigger()
    assert connect_keys in window.errors[0] and "PySide6" in window.errors[1]
    window.errors.clear()


def test_key_names_are_not_translated():
    translator = Translator()
    assert translator.load("qtbase_tr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    assert not translator.translate("QShortcut", "Esc")
    assert translator.translate("QPlatformTheme", "Cancel") == "İptal"


@pytest.mark.parametrize("fingerprint", ["SHA256:" + "A" * 43, "SHA256:" + "f" * 64])
def test_whole_fingerprint_is_visible(monkeypatch, fingerprint):
    shown = []
    monkeypatch.setattr(dialogs, "ask_always", lambda parent, text, detail, *a, **k: (shown.append(detail), ("once", False))[1])
    assert questions.ask_host(None, "sunucu", fingerprint, "anahtarı", False) == "once"
    lines = shown[0].split("Parmak izi:\n")[1].split("\n")
    assert "".join(lines) == fingerprint and max(map(len, lines)) <= 32


def test_one_notification_when_queue_ends(window, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(window.notifier, "send", lambda text, failed: sent.append((text, failed)))
    monkeypatch.setattr(QApplication, "activeWindow", lambda: None)
    for name in "12":
        (tmp_path / name).write_text(name)
        window.transfers.start(Transfer(True, str(tmp_path / name), f"/{name}", window.connect_again))
    window.transfers.start(Transfer(True, str(tmp_path / "yok"), "/yok", window.connect_again))
    wait(lambda: settled(window))
    assert sent == [("2 aktarım tamamlandı, 1 aktarım başarısız", True)]


def test_no_notification_while_window_is_in_use(window, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(window.notifier, "send", lambda *a: sent.append(a))
    monkeypatch.setattr(QApplication, "activeWindow", lambda: window)
    (tmp_path / "1").write_text("1")
    window.transfers.start(Transfer(True, str(tmp_path / "1"), "/1", window.connect_again))
    wait(lambda: settled(window))
    assert not sent
