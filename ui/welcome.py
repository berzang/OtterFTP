"""Bağlı değilken görünen karşılama ekranı."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui.drawings import Emblem
from ui.widgets import Card, action_button


class Welcome(Card):
    chosen = Signal(object)

    def __init__(self, connect_action):
        super().__init__()
        center = Qt.AlignmentFlag.AlignHCenter
        title = QLabel("Bir sunucuya bağlan")
        title.setObjectName("title")
        self.text = QLabel()
        self.text.setObjectName("muted")
        self.saved = QVBoxLayout()
        self.saved.setSpacing(6)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addLayout(self.saved)
        row.addStretch(1)
        self.body.addStretch(1)
        self.body.addWidget(Emblem(), 6)
        self.body.addSpacing(6)
        self.body.addWidget(title, alignment=center)
        self.body.addWidget(self.text, alignment=center)
        self.body.addSpacing(6)
        self.body.addWidget(action_button(connect_action, "primary"), alignment=center)
        self.body.addSpacing(4)
        self.body.addLayout(row)
        self.body.addStretch(1)

    def show_saved(self, bookmarks):
        while self.saved.count():
            button = self.saved.takeAt(0).widget()
            button.hide()
            button.deleteLater()
        self.text.setText("Kayıtlı olanlardan seç ya da yenisini ekle." if bookmarks else
                          "Dosyaları görmek için sunucunun adresini ve kullanıcı adını gir.")
        for bookmark in bookmarks[:4]:
            button = QPushButton(f"{bookmark.name}   ·   {bookmark.protocol}")
            button.setMinimumWidth(260)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"{bookmark.user}@{bookmark.host}:{bookmark.port}")
            button.clicked.connect(lambda _=False, b=bookmark: self.chosen.emit(b))
            self.saved.addWidget(button)
