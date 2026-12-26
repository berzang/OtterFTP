"""Giriş bilgisi eksik ya da yanlışsa açılan pencere."""
import getpass

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit

from core.login import ANONYMOUS
from ui.key_field import KeyField


class LoginDialog(QDialog):
    def __init__(self, parent, host, message, login, keys):
        super().__init__(parent)
        self.setWindowTitle("Giriş")
        self.setMinimumWidth(430)
        self.keys = keys
        self.user = QLineEdit(login.user or (getpass.getuser() if keys else ""))
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.key = KeyField(login.key)
        self.anonymous = QCheckBox("Anonim giriş")
        self.save = QCheckBox("Şifreyi sakla")
        self.save.setChecked(True)
        buttons = QDialogButtonBox()
        buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole).setAutoDefault(False)
        self.ok = buttons.addButton("Giriş yap", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setProperty("kind", "primary")
        self.ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout(self)
        form.setContentsMargins(22, 20, 22, 18)
        form.setSpacing(10)
        title = QLabel(host)
        title.setObjectName("heading")
        form.addRow(title)
        form.addRow(QLabel(message, wordWrap=True))
        form.addRow("Kullanıcı", self.user)
        form.addRow("Şifre", self.password)
        form.addRow("SSH anahtarı", self.key)
        form.addRow("", self.anonymous)
        form.addRow("", self.save)
        form.addRow(buttons)
        form.setRowVisible(self.key, keys)
        form.setRowVisible(self.anonymous, not keys)
        self.user.textChanged.connect(self._changed)
        self.anonymous.toggled.connect(self._anonymous_changed)
        self.anonymous.setChecked(login.anonymous)
        self._changed()
        (self.password if self.user.text() else self.user).setFocus()

    def _changed(self):
        self.ok.setEnabled(bool(self.user.text().strip()))

    def _anonymous_changed(self, on):
        self.user.setText(ANONYMOUS if on else "")
        for field in (self.user, self.password, self.save):
            field.setEnabled(not on)

    def answer(self):
        password = "" if self.anonymous.isChecked() else self.password.text()
        return {"user": self.user.text().strip(), "password": password,
                "key": self.key.text() if self.keys else "", "passphrase": "",
                "save": self.save.isChecked() and not self.anonymous.isChecked()}
