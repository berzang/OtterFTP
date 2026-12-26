"""Alttaki kese panelleri."""
from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from ui.file_views import DropMixin
from ui.icons import file_icon
from ui.widgets import draw_hint


class PouchList(DropMixin, QListWidget):
    dropped = Signal(object)

    def __init__(self, accepts, hint):
        super().__init__()
        self._accepts = accepts
        self._hint = hint
        self._setup_drop()
        self.setDragEnabled(False)
        self.setIconSize(QSize(22, 22))

    def dropEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted():
            self.dropped.emit(self._accepts(event.mimeData()))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.count():
            draw_hint(self, "pouch", self._hint)


class PouchPanel(QWidget):
    transfer_requested = Signal()

    def __init__(self, title, button, hint, pouch, accepts):
        super().__init__()
        self.pouch = pouch
        self._name = title
        self._ready = False
        self.title = QLabel()
        self.list = PouchList(accepts, hint)
        self.transfer_button = QPushButton(button)
        self.transfer_button.setProperty("kind", "primary")
        self.remove_button = QPushButton("Çıkar")
        self.clear_button = QPushButton("Boşalt")
        self.transfer_button.clicked.connect(self.transfer_requested)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self.clear)
        self.list.itemSelectionChanged.connect(self._update_buttons)

        row = QHBoxLayout()
        row.addWidget(self.title, 1)
        for widget in (self.transfer_button, self.remove_button, self.clear_button):
            row.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.list)
        self.refresh()

    def set_ready(self, ready):
        self._ready = ready
        self._update_buttons()

    def add(self, items):
        self.pouch.add(items)
        self.refresh()

    def remove(self, paths):
        self.pouch.remove(paths)
        self.refresh()

    def clear(self):
        self.remove(list(self.pouch.items))

    def _remove_selected(self):
        self.remove([item.text() for item in self.list.selectedItems()])

    def refresh(self):
        self.list.clear()
        for path, is_dir in self.pouch.items.items():
            self.list.addItem(QListWidgetItem(file_icon(path, is_dir), path))
        self.title.setText(f"<b>{self._name}</b> ({len(self.pouch.items)})")
        self._update_buttons()

    def _update_buttons(self):
        filled = bool(self.pouch.items)
        self.transfer_button.setEnabled(filled and self._ready)
        self.clear_button.setEnabled(filled)
        self.remove_button.setEnabled(bool(self.list.selectedItems()))
