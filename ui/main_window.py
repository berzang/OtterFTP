"""Ana pencere: menüler, araç çubuğu, iki dosya listesi ve bunların işlevleri."""
import os
import platform
import posixpath
import re
from contextlib import suppress
from dataclasses import replace

from PySide6.QtCore import QByteArray, QDir, QFile, QSize, Qt, QTimer, qVersion
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QSplitter,
                               QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from core.config import APP_NAME
from core.ftp_client import EncryptionChosen
from core.ftps_client import FTPSClient
from core.login import Login
from core.pouch import Pouch
from core.remote_client import Cancelled, RemoteError, local_names
from core.sync import compare
from core.transfer import (COMPARE, DONE, FAILED, OVERWRITE, PART, RENAME, RENAME_OLD, SKIP, Transfer,
                           change_mode, delete_tree, new_mode, save)
from storage.bookmarks import Bookmark, BookmarkStore, address
from ui import dialogs, questions, settings, theme
from ui.connect_dialog import PROTOCOLS, ConnectDialog
from ui.editor import Editor
from ui.file_views import LocalModel, LocalView, RemoteView, has_remote, local_paths
from ui.icons import icon, picture
from ui.notifier import Notifier
from ui.permissions_dialog import PermissionsDialog
from ui.pouch_panel import PouchPanel
from ui.sync_dialog import SyncDialog
from ui.transfer_manager import TransferManager
from ui.transfer_panel import TransferPanel
from ui.welcome import Welcome
from ui.widgets import Card, FileCard, action_button
from ui.worker import Worker

Queued = Qt.ConnectionType.QueuedConnection
EXISTING = {
    OVERWRITE: ("Üzerine yaz", "Aynı adlı dosyaların yerine yenileri geçer, klasörler birleştirilir."),
    COMPARE: ("Karşılaştır", "Aynı olanlar ve hedefte daha yeni olanlar atlanır."),
    RENAME: ("Yeni adla aktar", "Gelen öğenin adına sayı eklenir: rapor-1.pdf"),
    RENAME_OLD: ("Eskisinin adını değiştir", "Hedefteki öğenin adına tarih eklenir, yenisi yerine geçer."),
    SKIP: ("Atla", "Hedefte olan dosyalara dokunulmaz, yalnızca eksikler aktarılır."),
}


def trash(path):
    QFile.moveToTrash(path)


def absolute(base, path):
    if re.match(r"[A-Za-z]:([\\/]|$)", path):
        path = "/" + path.replace("\\", "/")
    return posixpath.normpath(posixpath.join(base, path))


def is_filled(path):
    if os.path.isdir(path):
        with suppress(OSError), os.scandir(path) as entries:
            return any(entries)
        return True
    return os.path.lexists(path) and (not os.path.isfile(path) or os.path.getsize(path) > 0)


class MainWindow(QMainWindow):
    """Bütün parçaları birleştirir. Ağ işleri _run ile arka plana verilir, sonuç Signal ile geri gelir."""

    def __init__(self, store=None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(990, 700)
        self.resize(1180, 800)
        self.store = store or BookmarkStore()
        self.client = self.connect_again = self.on_fail = None
        self.edits = {}
        self.remote_path = "/"
        self.files = {}
        self.busy = self.connecting = False
        self.dark = theme.load()
        self.icon_owners = []

        self.worker = Worker()
        self.worker.done.connect(self._job_done)
        self.worker.failed.connect(self._job_failed)
        self.worker.question.connect(lambda kind, info, answer: answer.set_result(questions.answer(self, kind, info)))
        self.transfers = TransferManager()
        self.transfers.updated.connect(self._transfers_changed)
        self.transfers.finished.connect(self._transfer_finished)
        self.refresh_timer = QTimer(self, singleShot=True, interval=250)
        self.refresh_timer.timeout.connect(self._refresh_when_free)
        self.editor = Editor()
        self.editor.changed.connect(self._save_edited)

        self.notifier = Notifier(self)

        self._create_actions()
        self._create_views()
        self._create_layout()
        self._create_menus()
        self._paint_icons()
        self._restore_layout()
        self._show_connection()
        self.cancel_button.hide()
        self._update_state("Hazır")

    def _create_actions(self):
        """Her komut bir QAction'dır: düğme, menü, sağ tık menüsü ve kısayol aynı nesneyi paylaşır."""
        def add(text, name, slot, shortcut=None, tip=None, color="text"):
            action = QAction(text, self)
            action.triggered.connect(lambda: slot())
            action.setIconVisibleInMenu(False)
            keys = ""
            if shortcut:
                action.setShortcut(shortcut)
                keys = f" ({action.shortcut().toString()})"
            action.setToolTip((tip or text) + keys)
            self.icon_owners.append((action, name, color))
            return action

        self.connect_action = add("Sunucuya bağlan", "connect", self.connect_server, "Ctrl+N", color="on_accent")
        self.disconnect_action = add("Bağlantıyı kes", "disconnect", self.disconnect_server)
        self.give_up_action = add("Vazgeç", "stop", self.give_up, "Esc", "Bağlanmaktan vazgeç")
        self.cancel_action = add("Aktarımları durdur", "stop", self.transfers.stop_all)
        self.theme_action = add("Temayı değiştir", "moon", self.toggle_theme, tip="Açık / koyu tema")
        self.local_up_action = add("Üst klasör", "up", self.local_up)
        self.upload_action = add("Gönder", "upload", self.upload, tip="Seçilenleri sunucuya gönder",
                                 color="pop")
        self.local_pouch_action = add("Keseye at", "pouch", self.add_selected_to_pouch, "Ctrl+K",
                                      "Gönder kesesine ekle")
        self.remote_up_action = add("Üst klasör", "up", self.remote_up)
        self.refresh_action = add("Yenile", "refresh", self.refresh, "F5")
        self.sync_action = add("Eşitle", "sync", self.sync, "Ctrl+E", "Açık olan iki klasörü karşılaştır ve eşitle")
        self.local_search_action = add("Ara", "search", lambda: None, "Ctrl+F", "Bu klasörde ara")
        self.remote_search_action = add("Ara", "search", lambda: None, "Ctrl+F", "Bu klasörde ara")
        self.folder_action = add("Yeni klasör", "new_folder", self.new_folder)
        self.download_action = add("İndir", "download", self.download, tip="Seçilenleri bilgisayarına indir",
                                   color="pop")
        self.remote_pouch_action = add("Keseye at", "pouch", self.add_remote_to_pouch, "Ctrl+K",
                                       "İndir kesesine ekle")
        self.edit_action = add("Düzenle", "edit", self.edit, "F4", "Editörde aç, kaydedince geri yükle")
        self.rename_action = add("Adlandır", "rename", self.rename, "F2", "Adını değiştir")
        self.permissions_action = add("İzinler", "permissions", self.permissions)
        self.delete_action = add("Sil", "delete", self.delete, "Delete", color="danger")
        self.hidden_action = QAction("Gizli dosyaları göster", self, checkable=True, shortcut="Ctrl+H")
        self.hidden_action.toggled.connect(self.show_hidden)
        self.quit_action = add("Çık", "disconnect", self.close, "Ctrl+Q")
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.shortcuts_action = add("Klavye kısayolları", "search", self.show_shortcuts, "F1")
        self.about_action = add(f"{APP_NAME} hakkında", "search", self.show_about)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)

    def _create_views(self):
        self.local_model = LocalModel(self)
        self.local_model.setRootPath("/")
        self.local_view = LocalView()
        self.local_view.setModel(self.local_model)
        self.local_view.setColumnHidden(2, True)
        self.local_view.doubleClicked.connect(self._local_opened)
        self.local_view.remote_dropped.connect(self.download, Queued)
        self.local_view.go_up.connect(self.local_up)
        self.local_view.selectionModel().selectionChanged.connect(lambda: self._update_state())

        self.remote_view = RemoteView()
        self.remote_view.doubleClicked.connect(self._remote_opened)
        self.remote_view.files_dropped.connect(self.upload_paths, Queued)
        self.remote_view.go_up.connect(self.remote_up)
        self.remote_view.itemSelectionChanged.connect(self._update_state)

        for view, actions in (
                (self.local_view, (self.upload_action, self.local_pouch_action, self.local_up_action,
                                   self.local_search_action, self.hidden_action)),
                (self.remote_view, (self.download_action, self.remote_pouch_action, self.edit_action,
                                    self.rename_action, self.permissions_action, self.delete_action,
                                    self.folder_action, self.refresh_action,
                                    self.remote_search_action, self.hidden_action))):
            view.setIconSize(QSize(24, 24))
            view.header().setStretchLastSection(False)
            view.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            view.setColumnWidth(1, 80)
            view.setColumnWidth(3, 130)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            view.addActions(actions)
            for action in actions:
                action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.remote_view.setColumnWidth(2, 130)
        self.hidden_action.setChecked(settings.get("gizli") == "1")
        self.show_hidden(self.hidden_action.isChecked())
        self.remote_view.setColumnWidth(3, 95)

        self.send_pouch = PouchPanel(
            "Gönder kesesi", "Hepsini gönder", "Bilgisayarındaki farklı klasörlerden dosyaları buraya sürükle",
            Pouch(os.path, posixpath), local_paths)
        self.send_pouch.transfer_requested.connect(self.upload_pouch)
        self.send_pouch.list.dropped.connect(self.add_local_to_pouch, Queued)
        self.receive_pouch = PouchPanel(
            "İndir kesesi", "Hepsini indir", "Sunucudaki farklı klasörlerden dosyaları buraya sürükle",
            Pouch(posixpath, os.path), has_remote)
        self.receive_pouch.transfer_requested.connect(self.download_pouch)
        self.receive_pouch.list.dropped.connect(lambda _: self.add_remote_to_pouch(), Queued)
        self.transfer_panel = TransferPanel(self.transfers)

    def show_hidden(self, show):
        settings.put("gizli", "1" if show else "0")
        for view in (self.local_view, self.remote_view):
            view.set_show_hidden(show)

    def _create_layout(self):
        self.addActions([self.connect_action, self.sync_action, self.give_up_action])
        badge = QLabel()
        badge.setPixmap(picture("otter", 52))
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        self.connection_label = QLabel()
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(title)
        names.addWidget(self.connection_label)
        header = QHBoxLayout()
        header.setSpacing(4)
        header.addWidget(badge)
        header.addSpacing(4)
        header.addLayout(names)
        header.addSpacing(16)
        for action in (self.upload_action, self.download_action, self.sync_action, self.edit_action, self.folder_action,
                       self.rename_action, self.permissions_action, self.delete_action):
            header.addWidget(action_button(action, "tool"))
        header.addStretch(1)
        self.connect_button = action_button(self.connect_action, "primary")
        self.disconnect_button = action_button(self.disconnect_action)
        self.give_up_button = action_button(self.give_up_action)
        header.addWidget(self.give_up_button)
        header.addWidget(self.connect_button)
        header.addWidget(self.disconnect_button)
        header.addWidget(action_button(self.theme_action, text=False))

        self.local_card = FileCard("Bilgisayarım", self.local_view, self.open_local,
                                   self.local_pouch_action, [self.local_up_action],
                                   self.local_search_action)
        self.remote_card = FileCard("Sunucu", self.remote_view, self.open_remote,
                                    self.remote_pouch_action, [self.remote_up_action, self.refresh_action],
                                    self.remote_search_action)
        self.welcome = Welcome(self.connect_action)
        self.welcome.chosen.connect(self.connect_saved)
        self.remote_side = QStackedWidget()
        self.remote_side.addWidget(self.welcome)
        self.remote_side.addWidget(self.remote_card)

        def split(first, second, sizes, orientation=Qt.Orientation.Horizontal):
            splitter = QSplitter(orientation)
            splitter.setHandleWidth(8)
            splitter.setChildrenCollapsible(False)
            splitter.addWidget(first)
            splitter.addWidget(second)
            splitter.setSizes(sizes)
            return splitter

        self.tabs = QTabWidget()
        self.tabs.addTab(split(self.send_pouch, self.receive_pouch, [500, 500]), "Keseler")
        self.tabs.addTab(self.transfer_panel, "Aktarımlar")
        self.cancel_button = action_button(self.cancel_action)
        corner = QWidget()
        corner_row = QHBoxLayout(corner)
        corner_row.setContentsMargins(0, 3, 0, 0)
        corner_row.addWidget(self.cancel_button)
        self.tabs.setCornerWidget(corner)
        bottom = Card()
        bottom.body.addWidget(self.tabs)
        files = split(self.local_card, self.remote_side, [500, 600])
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 2)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addWidget(split(files, bottom, [460, 240], Qt.Orientation.Vertical), 1)
        self.setCentralWidget(page)

    def _create_menus(self):
        # Menüler yeni işlev yazmaz: araç çubuğundaki QAction nesnelerinin aynısını gösterir.
        for title, groups in (
                ("&Dosya", ((self.connect_action, self.disconnect_action),
                            (self.folder_action, self.edit_action, self.rename_action, self.permissions_action,
                             self.delete_action),
                            (self.quit_action,))),
                ("&Aktarım", ((self.upload_action, self.download_action, self.sync_action), (self.cancel_action,))),
                ("&Görünüm", ((self.refresh_action, self.hidden_action), (self.theme_action,))),
                ("&Yardım", ((self.shortcuts_action,), (self.about_action,)))):
            menu = self.menuBar().addMenu(title)
            for number, group in enumerate(groups):
                if number:
                    menu.addSeparator()
                menu.addActions(group)

    def shortcuts(self):
        """Kısayol listesini QAction'lardan üretir, böylece liste hep güncel kalır."""
        found = {}
        for action in self.findChildren(QAction):
            if not action.shortcut().isEmpty():
                keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                found.setdefault(keys, action.text().replace("&", ""))
        return found | {"Enter": "Klasörü aç / dosyayı aktar", "Backspace": "Üst klasöre çık"}

    def show_shortcuts(self):
        rows = "".join(f"<tr><td><b>{keys}</b></td><td style='padding-left:18px'>{text}</td></tr>"
                       for keys, text in self.shortcuts().items())
        dialogs.tell(self, "Klavye kısayolları", f"<table cellpadding='3'>{rows}</table>")

    def show_about(self):
        dialogs.tell(self, APP_NAME, "Cyberduck örnek alınarak Python ve PySide6 (Qt) ile yazılmış dosya aktarım "
                                     "programı.<br><br>SFTP, FTP, FTPS, WebDAV ve Dropbox destekler.<br><br>"
                                     f"Python {platform.python_version()}, Qt {qVersion()}")

    def _restore_layout(self):
        with suppress(TypeError):
            self.restoreGeometry(QByteArray(settings.get("pencere") or b""))
        folder = settings.get("klasör")
        self.open_local(folder if folder and os.path.isdir(folder) else QDir.homePath())

    def _paint_icons(self):
        for action, name, color in self.icon_owners:
            action.setIcon(icon(name, color))
        self.theme_action.setIcon(icon("sun" if self.dark else "moon"))
        self.transfer_panel.paint_icons()

    def toggle_theme(self):
        self.dark = not self.dark
        theme.save(self.dark)
        theme.apply(self.dark)
        self._paint_icons()
        self._show_connection()

    def _show_connection(self, address=None):
        if address:
            self.address = address
        online = self.client is not None
        dot = theme.current["pop" if online else "muted"]
        text = self.address if online else "Bağlı değil"
        self.connection_label.setText(
            f'<span style="color:{dot}">●</span> <span style="color:{theme.current["muted"]}">{text}</span>')
        self.setWindowTitle(f"{APP_NAME} - {self.address}" if online else APP_NAME)
        self.remote_side.setCurrentWidget(self.remote_card if online else self.welcome)
        if not online:
            self.welcome.show_saved(self.store.all())

    def _update_state(self, message=None):
        """Seçime ve bağlantıya göre hangi komutların kullanılabileceğini ayarlar."""
        free, online = not self.busy, self.client is not None
        self.give_up_button.setVisible(self.connecting)
        self.connect_button.setVisible(not (online or self.connecting))
        self.disconnect_button.setVisible(online and not self.connecting)
        ready = online and free
        local = self.local_view.selectionModel().hasSelection()
        files = self._selected()
        for action, enabled in (
                (self.connect_action, free), (self.give_up_action, self.connecting), (self.disconnect_action, ready),
                (self.cancel_action, self.transfers.is_active()),
                (self.upload_action, ready and local), (self.local_pouch_action, local),
                (self.remote_up_action, ready and self.remote_path != "/"),
                (self.refresh_action, ready), (self.folder_action, ready), (self.sync_action, ready),
                (self.download_action, ready and files), (self.remote_pouch_action, ready and files),
                (self.edit_action, ready and len(files) == 1 and not files[0].is_dir),
                (self.rename_action, ready and len(files) == 1),
                (self.permissions_action, ready and files and self.client.can_chmod),
                (self.delete_action, ready and files)):
            action.setEnabled(bool(enabled))
        self.welcome.setEnabled(free)
        self.send_pouch.set_ready(ready)
        self.receive_pouch.set_ready(ready)
        if message is not None:
            self.statusBar().showMessage(message)

    def _run(self, job, on_done, message, on_fail=None, on_late=None):
        """İşi arka planda başlatır. Bitince on_done, hata olursa on_fail çağrılır."""
        self.busy = True
        self.connecting = on_late is not None
        self.on_fail = on_fail
        self._update_state(message)
        self.worker.run(job, on_done, on_late)

    def _job_done(self, on_done, result):
        self.busy = self.connecting = False
        self._update_state("Hazır")
        on_done(result)

    def _job_failed(self, message):
        connecting = self.connecting
        self.busy = self.connecting = False
        self._update_state("İşlem başarısız" if message else "Vazgeçildi")
        if self.client is None:
            self.welcome.show_saved(self.store.all())
        if message:
            dialogs.tell(self, "Olmadı", message)
        if self.on_fail and (message or not connecting):
            self.on_fail()

    def give_up(self):
        if self.connecting:
            self.worker.abandon()

    def _can_leave_edits(self):
        names = self.editor.unsaved()
        return not names or dialogs.ask(
            self, "Kaydedilmemiş değişiklikler silinsin mi?",
            "Bu dosyaların son hali sunucuya yüklenemedi:\n\n" + dialogs.name_list(names),
            "Sil ve devam et", danger=True)

    def _forget_server(self):
        self.editor.clear()
        self.edits.clear()
        self.receive_pouch.clear()

    def connect_server(self, selected=None):
        if self._can_leave_edits():
            self._ask_connection(ConnectDialog(self, self.store, selected))

    def connect_saved(self, bookmark):
        self.open_connection(
            PROTOCOLS[bookmark.protocol][0], bookmark.host, bookmark.port,
            login=Login(bookmark.user, key=bookmark.key, active=bookmark.active, save=True),
            on_fail=lambda: self.connect_server(bookmark.name), folder=bookmark.folder, bookmark=bookmark)

    def _ask_connection(self, dialog):
        if dialog.exec():
            make, host, port, login, folder, bookmark = dialog.values()
            self.open_connection(make, host, port, login=login, on_fail=lambda: self._ask_connection(dialog),
                                 folder=folder, bookmark=bookmark)
        elif self.client is None:
            self.welcome.show_saved(self.store.all())

    def open_connection(self, make, host, port, user="", password="", on_fail=None, folder="",
                        login=None, bookmark=None):
        """Sunucuya arka planda bağlanır, başarılı olursa dosyaları gösterir."""
        login = login or Login(user, password)
        old, ticket = self.client, self.worker.ticket
        protocol = next((name for name, (kind, *_) in PROTOCOLS.items() if kind is make), "")
        self._recall(bookmark, protocol, host, port, login)

        def connect(ask=self.worker.ask):
            nonlocal make, protocol
            client = make(ask)
            try:
                client.connect(host, port, login=login)
            except EncryptionChosen:
                make, protocol = FTPSClient, "FTPS"
                return connect(ask)
            return client

        def ask(kind, **info):
            return self.worker.ask(kind, **info) if ticket == self.worker.ticket else None

        def job():
            client = connect(ask)
            try:
                return client, *self._first_folder(client, folder)
            except Exception:
                client.close()
                raise

        def connected(result):
            self._forget_server()
            self.client, path, files, missing = result
            if old:
                old.close()
            self.connect_again = connect
            self._remember(bookmark, protocol, host, port, login)
            self._show_connection(f"{login.user} ({host})" if "@" in login.user else
                                  f"{login.user}@{host}" if login.user else host)
            self._show_remote(path, files)
            self._update_state(f"Bağlandı, ama başlangıç klasörü açılamadı: {folder}" if missing
                               else f"Bağlandı: {host}")
            self.remote_view.setFocus()

        message = f"{host} sunucusuna bağlanılıyor..."
        self.welcome.text.setText(message)
        self._run(job, connected, message, on_fail, lambda late: late[0].close())

    def _recall(self, bookmark, protocol, host, port, login):
        if not login.password and not login.anonymous:
            login.password = self.store.password(
                bookmark.name if bookmark else address(protocol, host, port, login.user))
        if login.key and not login.passphrase:
            login.passphrase = self.store.password(login.key)

    def _remember(self, bookmark, protocol, host, port, login):
        if not bookmark and protocol == "Dropbox" and login.save:
            bookmark = next((b for b in self.store.all() if (b.protocol, b.user) == (protocol, login.user)), None)
            if not bookmark:
                bookmark = Bookmark(f"Dropbox ({login.user})", protocol, host, port, login.user)
                self.store.save(bookmark)
        if bookmark:
            current = replace(bookmark, protocol=protocol or bookmark.protocol, user=login.user, key=login.key)
            if current != bookmark:
                self.store.save(current, self.store.password(bookmark.name), bookmark.name)
        if login.save:
            name = bookmark.name if bookmark else address(protocol, host, port, login.user)
            self.store.remember(name, login.password)
            if login.key:
                self.store.remember(login.key, login.passphrase)

    @staticmethod
    def _first_folder(client, folder):
        home = client.home()
        if folder:
            path = absolute(home, folder.removeprefix("~").lstrip("/") if folder.startswith("~") else folder)
            with suppress(RemoteError):
                return path, client.list_dir(path), False
        return home, client.list_dir(home), bool(folder)

    def _live_client(self):
        """Bağlantı koptuysa sessizce yeniden bağlanır."""
        try:
            self.client.home()
        except RemoteError:
            fresh = self.connect_again()
            self.client.close()
            self.client = fresh
        return self.client

    def disconnect_server(self):
        if not self._can_leave_edits():
            return
        self._forget_server()
        self.client.close()
        self.client = self.connect_again = None
        self.files = {}
        self.remote_view.clear()
        self._show_connection()
        self._update_state("Bağlantı kesildi")

    def open_local(self, path):
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            return dialogs.tell(self, "Klasör bulunamadı", path)
        if path != getattr(self, "local_path", None):
            self.local_card.close_search()
        self.local_path = path
        self.local_card.path.setText(path)
        self.local_view.setRootIndex(self.local_model.index(path))
        self.local_view.clearSelection()
        self.local_up_action.setEnabled(path != os.path.dirname(path))

    def local_up(self):
        self.open_local(os.path.dirname(self.local_path))

    def _local_opened(self, index):
        if self.local_model.isDir(index):
            self.open_local(self.local_model.filePath(index))
        elif self.client:
            self.upload_paths([self.local_model.filePath(index)])

    def open_remote(self, path):
        if self.busy or self.client is None:
            return
        path = absolute(self.remote_path, path)
        self._run(lambda: self._live_client().list_dir(path),
                  lambda files: self._show_remote(path, files), "Klasör açılıyor...",
                  lambda: self.remote_card.path.setText(self.remote_path))

    def remote_up(self):
        self.open_remote(posixpath.dirname(self.remote_path))

    def refresh(self):
        self.open_remote(self.remote_path)

    def _refresh_when_free(self):
        if self.busy or QApplication.activeModalWidget():
            self.refresh_timer.start()
        elif self.client:
            self.refresh()

    def _remote_opened(self, index):
        f = self.remote_view.itemFromIndex(index).file
        if f.is_dir:
            self.open_remote(self._remote(f.name))
        elif not self.busy:
            self._receive(self._incoming([f]))

    def _show_remote(self, path, files):
        if path == self.remote_path:
            kept = {f.name for f in self._selected()}
        else:
            self.remote_card.close_search()
            kept = {posixpath.basename(self.remote_path)} if posixpath.dirname(self.remote_path) == path else ()
        self.remote_path = path
        self.remote_card.path.setText(path)
        self.files = {f.name: f for f in files}
        self.remote_view.show_files(files, kept)
        self._update_state()

    def _remote(self, name):
        return posixpath.join(self.remote_path, name)

    def _selected(self):
        return self.remote_view.selected_files()

    def _change(self, operation, message, after=None):
        """Sunucuda değişiklik yapan işlerin ortak yolu: işi yap, sonra klasörü yenile."""
        path = self.remote_path

        def job():
            client, error = self._live_client(), None
            try:
                operation(client)
            except (RemoteError, OSError) as e:
                error = e
            return client.list_dir(path), error

        def changed(result):
            files, error = result
            self._show_remote(path, files)
            if after:
                after(error)
            if error:
                dialogs.tell(self, "Olmadı", str(error))

        self._run(job, changed, message)

    def _transfers_changed(self, t):
        active = sum(map(self.transfers.is_active, self.transfers.items))
        self.cancel_action.setEnabled(active > 0)
        self.cancel_button.setVisible(active > 0)
        self.tabs.setTabText(1, f"Aktarımlar ({active})" if active else "Aktarımlar")

    def _transfer_finished(self, t):
        self.statusBar().showMessage(f"{t.state}: {t.name}")
        if t.state == FAILED:
            self.tabs.setCurrentWidget(self.transfer_panel)
        if (t.upload and t.connect is self.connect_again
                and self.remote_path in (t.target, posixpath.dirname(t.target))):
            self.refresh_timer.start()
        self.notifier.transfer_finished(t.state, not self.transfers.is_active())
        if t.state == DONE and t in self.edits:
            if not self.editor.open(self.edits.pop(t), t.target):
                dialogs.tell(self, "Dosya açılamadı", "Bilgisayarında bu dosyayı açacak bir program bulunamadı.")

    def _start_transfers(self, upload, pairs, existing):
        """Hedefte aynı adlılar varsa ne yapılacağını sorar, sonra aktarımları sıraya koyar."""
        action = dialogs.choose(self, "Bunlar hedefte zaten var", dialogs.name_list(existing),
                                EXISTING) if existing else COMPARE
        if action is None:
            return False
        self.tabs.setCurrentWidget(self.transfer_panel)
        for source, target in pairs:
            self.transfers.start(Transfer(upload, source, target, self.connect_again, action=action, discard=trash))
        return True

    def _selected_local(self):
        return self.local_view.selected_paths()

    def upload(self):
        self.upload_paths(self._selected_local())

    def upload_paths(self, paths):
        self._send([(p, self._remote(os.path.basename(p))) for p in paths])

    def upload_pouch(self):
        if self._send([job[:2] for job in self.send_pouch.pouch.targets(self.remote_path)]):
            self.send_pouch.clear()

    def _can_transfer(self, pairs):
        if any(source.endswith(PART) for source, _ in pairs):
            dialogs.tell(self, "Bu dosya henüz tamamlanmamış", "Yarım kalan aktarım dosyaları taşınamaz.")
            return False
        return self.client is not None and bool(pairs)

    def _send(self, pairs):
        if not self._can_transfer(pairs):
            return False
        names = [posixpath.basename(remote) for _, remote in pairs]
        return self._start_transfers(True, pairs, [n for n in names if n in self.files])

    def _incoming(self, files):
        names = local_names(self.files)
        return [(self._remote(f.name), os.path.join(self.local_path, names[f.name])) for f in files]

    def download(self):
        self._receive(self._incoming(self._selected()))

    def download_pouch(self):
        if self._receive([job[:2] for job in self.receive_pouch.pouch.targets(self.local_path)]):
            self.receive_pouch.clear()

    def _receive(self, pairs):
        if not self._can_transfer(pairs):
            return False
        return self._start_transfers(False, pairs, [os.path.basename(p) for _, p in pairs if is_filled(p)])

    def sync(self):
        dialog = SyncDialog(self, self.local_path, self.remote_path, self._compare)
        if dialog.exec():
            dialog.transfer.connect = self.connect_again
            dialog.transfer.discard = trash
            self.tabs.setCurrentWidget(self.transfer_panel)
            self.transfers.start(dialog.transfer)

    def _compare(self, t, on_done, on_fail):
        def job():
            try:
                return compare(self._live_client(), t)
            except Cancelled:
                return []
        self._run(job, on_done, "Klasörler karşılaştırılıyor...", on_fail)

    def add_selected_to_pouch(self):
        self.add_local_to_pouch(self._selected_local())

    def add_local_to_pouch(self, paths):
        self.send_pouch.add({path: os.path.isdir(path) for path in paths})
        self.tabs.setCurrentIndex(0)

    def add_remote_to_pouch(self):
        self.receive_pouch.add({self._remote(f.name): f.is_dir for f in self._selected()})
        self.tabs.setCurrentIndex(0)

    def edit(self):
        selected = self._selected()
        if len(selected) != 1 or selected[0].is_dir:
            return
        remote = self._remote(selected[0].name)
        if remote in self.edits.values() or self.editor.reopen_unsaved(remote):
            return
        t = Transfer(False, remote, self.editor.new_path(remote), self.connect_again)
        self.edits[t] = remote
        self.transfers.start(t)

    def _save_edited(self, remote, local):
        if self.busy or self.client is None:
            return
        name = posixpath.basename(remote)
        version = self.editor.begin(remote)

        def saved(error):
            if not error:
                self.editor.finish(remote, version)
                self._update_state(f"Sunucuya kaydedildi: {name}")
        self._change(lambda client: save(client, local, remote), f"Kaydediliyor: {name}", saved)

    def _ask_name(self, title, action, text=""):
        name = dialogs.ask_text(self, title, "Ad:", text, action)
        if not name or name == text:
            return None
        if "/" in name or name in (".", "..") or name in self.files:
            dialogs.tell(self, "Bu ad kullanılamaz", "Ad zaten var ya da geçersiz bir karakter içeriyor.")
            return None
        return name

    def new_folder(self):
        if name := self._ask_name("Yeni klasör", "Oluştur"):
            path = self._remote(name)
            self._change(lambda client: client.mkdir(path), "Klasör oluşturuluyor...")

    def rename(self):
        selected = self._selected()
        if len(selected) != 1:
            return
        old = selected[0].name
        if name := self._ask_name("Adını değiştir", "Değiştir", old):
            source, target = self._remote(old), self._remote(name)
            self._change(lambda client: client.rename(source, target), "Adı değiştiriliyor...")

    def permissions(self):
        selected = self._selected()
        if not selected:
            return
        modes = [new_mode(f, 0, 0) for f in selected]
        owners = {f.owner for f in selected}
        title = selected[0].name if len(selected) == 1 else f"{len(selected)} öğe"
        dialog = PermissionsDialog(title, modes, self, owners.pop() if len(owners) == 1 else "",
                                   any(f.is_dir for f in selected))
        if dialog.exec():
            self.change_permissions(selected, *dialog.change(), dialog.recursive.isChecked())

    def change_permissions(self, files, bits, mask=0o777, recursive=False):
        targets = [(self._remote(f.name), f) for f in files]

        def operation(client):
            for path, f in targets:
                change_mode(client, path, f, bits, mask, recursive)
        self._change(operation, "İzinler değiştiriliyor...")

    def delete(self):
        selected = self._selected()
        if not selected:
            return
        detail = dialogs.name_list(f.name for f in selected) + "\n\nBu işlem geri alınamaz."
        if any(f.is_dir for f in selected):
            detail += " Klasörler içindeki her şeyle birlikte silinir."
        if not dialogs.ask(self, "Sunucudan silinsin mi?", detail, "Sil", danger=True):
            return
        targets = [(self._remote(f.name), f.is_dir) for f in selected]

        def operation(client):
            for path, is_dir in targets:
                delete_tree(client, path, is_dir)
        self._change(operation, "Siliniyor...")

    def closeEvent(self, event):
        """Kapanırken süren iş ve kaydedilmemiş değişiklik varsa sorar, sonra her şeyi düzgün kapatır."""
        if (self.busy or self.transfers.is_active()) and not dialogs.ask(
                self, "Yine de çıkılsın mı?", "Süren işlem veya aktarım yarıda kalacak.", "Çık", danger=True):
            return event.ignore()
        if not self._can_leave_edits():
            return event.ignore()
        settings.put("pencere", self.saveGeometry())
        settings.put("klasör", self.local_path)
        self.hide()
        self.refresh_timer.stop()
        self.notifier.close()
        self.worker.silence()
        self.transfers.close()
        self.worker.stop()
        self.editor.close()
        if self.client:
            self.client.close()
        event.accept()
