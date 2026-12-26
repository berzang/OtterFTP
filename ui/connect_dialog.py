"""Sunucuya bağlan penceresi ve desteklenen protokollerin listesi (PROTOCOLS)."""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox)

from core.dropbox_client import HOST as DROPBOX, DropboxClient
from core.ftp_client import FTPClient
from core.ftps_client import FTPSClient
from core.login import ANONYMOUS, Login, split_address
from core.sftp_client import SFTPClient
from core.webdav_client import PlainWebDAVClient, WebDAVClient
from storage.bookmarks import Bookmark, BookmarkStore
from ui import dialogs
from ui.key_field import KeyField

PROTOCOLS = {
    "SFTP": (SFTPClient, 22, "Şifre ya da SSH anahtarı yeter. ~/.ssh klasöründeki ayarların da kullanılır."),
    "FTP": (FTPClient, 21, "FTP şifreni açık metin gönderir. Mümkünse SFTP veya FTPS kullan."),
    "FTPS": (FTPSClient, 21, "Şifreli FTP. Sunucu destekliyorsa FTP yerine bunu kullan."),
    "WebDAV": (WebDAVClient, 443, "Nextcloud gibi bulutlar için. Sunucuya tam adresi yaz: "
                                  "bulut.com/remote.php/dav/files/kullanici"),
    "WebDAV (HTTP)": (PlainWebDAVClient, 80, "Şifresizdir, şifren açık gider. Yalnızca kendi ağında kullan."),
    "Dropbox": (DropboxClient, 443, "Bağlan deyince tarayıcıda Dropbox açılır, orada izin verirsin. "
                                    "Şifreni OtterFTP görmez."),
}


class ConnectDialog(QDialog):
    def __init__(self, parent=None, store=None, selected=None):
        super().__init__(parent)
        self.store = store or BookmarkStore()
        self.cloud = False
        self.setWindowTitle("Sunucuya bağlan")
        self.setMinimumWidth(460)
        self.saved = QComboBox()
        self.remove = QPushButton("Kaydı sil", autoDefault=False)
        self.protocol = QComboBox()
        self.protocol.addItems(PROTOCOLS)
        self.host = QLineEdit(placeholderText="ornek.com ya da sftp://kullanici@ornek.com/klasor")
        self.port = QSpinBox(minimum=1, maximum=65535)
        self.port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.user = QLineEdit()
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.anonymous = QCheckBox("Anonim giriş")
        self.key = KeyField()
        self.mode = QComboBox()
        self.mode.addItems(("Pasif (önerilen)", "Aktif"))
        self.folder = QLineEdit(placeholderText="Boşsa ev klasörü açılır")
        self.name = QLineEdit(placeholderText="Kaydetmek için, boş bırakılabilir")
        self.keep_password = QCheckBox("Şifreyi sakla")
        self.hint = QLabel(wordWrap=True)

        buttons = QDialogButtonBox()
        cancel = buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        self.ok = buttons.addButton("Bağlan", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        self.ok.setProperty("kind", "primary")
        self.keep = buttons.addButton("Kaydet", QDialogButtonBox.ButtonRole.ActionRole)
        self.keep.setAutoDefault(False)
        cancel.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(self.saved, 1)
        row.addWidget(self.remove)
        form = self.form = QFormLayout(self)
        form.setContentsMargins(22, 20, 22, 18)
        form.setSpacing(10)
        for label, field in (("Kayıtlı", row), ("Protokol", self.protocol), ("Sunucu", self.host),
                             ("Port", self.port), ("Kullanıcı", self.user),
                             ("Şifre", self.password), ("", self.anonymous), ("SSH anahtarı", self.key),
                             ("FTP modu", self.mode), ("Klasör", self.folder),
                             ("Kayıt adı", self.name)):
            form.addRow(label, field)
        form.addRow("", self.keep_password)
        form.addRow(self.hint)
        form.addRow(buttons)

        self.host.textChanged.connect(self._host_changed)
        self.host.editingFinished.connect(self._split_host)
        self.anonymous.toggled.connect(self._anonymous_changed)
        self.protocol.currentTextChanged.connect(self._protocol_changed)
        self.saved.currentIndexChanged.connect(self._fill)
        self.remove.clicked.connect(self._remove)
        self.keep.clicked.connect(self._save)
        self._reload(selected)
        (self.password if selected else self.host).setFocus()

    def _reload(self, selected=None):
        self.saved.blockSignals(True)
        self.saved.clear()
        self.saved.addItem("Yeni bağlantı")
        for bookmark in self.store.all():
            self.saved.addItem(bookmark.name, bookmark)
        self.saved.setCurrentIndex(max(0, self.saved.findText(selected)) if selected else 0)
        self.saved.blockSignals(False)
        self._fill()

    def _fill(self):
        b = self.saved.currentData()
        self.remove.setEnabled(b is not None)
        password = self.store.password(b.name) if b else ""
        self.protocol.setCurrentText(b.protocol if b else "SFTP")
        self._protocol_changed(self.protocol.currentText())
        if b:
            self.port.setValue(b.port)
        self.name.setText(b.name if b else "")
        self.host.setText(b.host if b else "")
        self.anonymous.setChecked(b is not None and b.user == ANONYMOUS)
        self.user.setText(b.user if b else "")
        self.folder.setText(b.folder if b else "")
        self.key.setText(b.key if b else "")
        self.mode.setCurrentIndex(int(b is not None and b.active))
        self.password.setText(password)
        self.keep_password.setChecked(b is None or bool(password))
        self._host_changed(self.host.text())

    def _host_changed(self, text):
        self.ok.setEnabled(bool(text.strip()))
        self.ok.setDefault(True)
        self.keep.setEnabled(bool(text.strip()))

    def _protocol_changed(self, name):
        _, port, hint = PROTOCOLS[name]
        self.port.setValue(port)
        self.hint.setText(hint)
        ftp, cloud = name.startswith("FTP"), name == "Dropbox"
        if cloud != self.cloud:
            self.cloud = cloud
            self.anonymous.setChecked(False)
            for field in (self.user, self.password):
                field.clear()
            self.host.setText(DROPBOX if cloud else "")
        for field in (self.host, self.port, self.user, self.password):
            self.form.setRowVisible(field, not cloud)
        self.keep_password.setText("Girişi hatırla" if cloud else "Şifreyi sakla")
        self.form.setRowVisible(self.key, name == "SFTP")
        self.form.setRowVisible(self.anonymous, name != "SFTP" and not cloud)
        self.form.setRowVisible(self.mode, ftp)
        if name == "SFTP":
            self.anonymous.setChecked(False)
        self.adjustSize()

    def _anonymous_changed(self, on):
        self.user.setText(ANONYMOUS if on else "")
        self.password.clear()
        for field in (self.user, self.password, self.keep_password):
            field.setEnabled(not on)

    def _split_host(self):
        address = split_address(self.host.text(), self.protocol.currentText())
        if address.protocol:
            self.protocol.setCurrentText(address.protocol)
        self.host.setText(address.host)
        if address.port:
            self.port.setValue(address.port)
        for field, text in ((self.user, address.user), (self.password, address.password),
                            (self.folder, address.folder)):
            if text and not field.text():
                field.setText(text)

    def _save(self):
        self._split_host()
        host, user = self.host.text(), self.user.text().strip()
        name = self.name.text().strip() or ("Dropbox" if self.cloud else f"{user}@{host}" if user else host)
        old = self.saved.currentData()
        old_name = old.name if old else None
        if name != old_name and any(b.name == name for b in self.store.all()):
            dialogs.tell(self, "Bu adla bir kayıt zaten var.")
            return
        bookmark = Bookmark(name, self.protocol.currentText(), host, self.port.value(), user,
                            self.folder.text().strip(), *self._extras())
        password = self.password.text()
        stored = self.store.save(bookmark, password if self.keep_password.isChecked() else "", old_name)
        self._reload(name)
        self.password.setText(password)
        if not stored:
            dialogs.tell(self, "Bağlantı kaydedildi ama şifre saklanamadı.")

    def _remove(self):
        name = self.saved.currentData().name
        if dialogs.ask(self, "Bu kayıt silinsin mi?", name, "Sil", danger=True):
            self.store.delete(name)
            self._reload()

    def _extras(self):
        name = self.protocol.currentText()
        return self.key.text() if name == "SFTP" else "", name.startswith("FTP") and self.mode.currentIndex() == 1

    def bookmark(self):
        b = self.saved.currentData()
        same = b and (b.protocol, b.host, b.port, b.user, b.key) == (
            self.protocol.currentText(), self.host.text(), self.port.value(), self.user.text().strip(),
            self._extras()[0])
        return b if same else None

    def values(self):
        self._split_host()
        key, active = self._extras()
        return (PROTOCOLS[self.protocol.currentText()][0], self.host.text(), self.port.value(),
                Login(self.user.text().strip(), self.password.text(), key, active=active,
                      save=self.keep_password.isChecked() and not self.anonymous.isChecked()),
                self.folder.text().strip(), self.bookmark())
