"""SSH anahtarı seçme alanı: yazı kutusu ve dosya seçme düğmesi."""
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget


class KeyField(QWidget):
    def __init__(self, text=""):
        super().__init__()
        self.line = QLineEdit(text, placeholderText="Yok")
        self.line.setClearButtonEnabled(True)
        self.pick = QPushButton("Seç", autoDefault=False)
        self.pick.clicked.connect(self._pick)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.line, 1)
        row.addWidget(self.pick)

    def text(self):
        text = self.line.text().strip()
        return str(Path(text).expanduser()) if text else ""

    def setText(self, text):
        self.line.setText(text)

    def _pick(self):
        ssh = Path.home() / ".ssh"
        path, _ = QFileDialog.getOpenFileName(self, "SSH anahtarını seç", str(ssh if ssh.is_dir() else Path.home()))
        if path:
            self.line.setText(path)
