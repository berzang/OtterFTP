"""Aktarımlar sekmesi: durum, ilerleme ve durdur / devam et düğmeleri."""
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from core.transfer import DONE, RUNNING, WAITING
from ui.icons import icon
from ui.drawings import ProgressBar
from ui.widgets import draw_hint


class TransferView(QTreeWidget):
    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.topLevelItemCount():
            draw_hint(self, "download", "Henüz aktarım yok. Başlattıkların burada görünür.")


class TransferPanel(QWidget):
    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self._rows = {}
        self.view = TransferView()
        self.view.setObjectName("transfers")
        self.view.setRootIsDecorated(False)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setHeaderLabels(["Ad", "Durum", "İlerleme", "Hedef"])
        for column, width in enumerate((180, 250, 230)):
            self.view.setColumnWidth(column, width)
        self.view.itemSelectionChanged.connect(self._update_buttons)

        self.stop_button = QPushButton("Durdur")
        self.resume_button = QPushButton("Devam et")
        self.remove_button = QPushButton("Kaldır")
        self.clear_button = QPushButton("Bitenleri temizle")
        self.stop_button.clicked.connect(lambda: self._for_selected(manager.stop))
        self.resume_button.clicked.connect(lambda: self._for_selected(manager.start))
        self.remove_button.clicked.connect(lambda: self._for_selected(self._remove))
        self.clear_button.clicked.connect(self._clear_done)

        row = QHBoxLayout()
        row.addStretch(1)
        for button in (self.stop_button, self.resume_button, self.remove_button, self.clear_button):
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.view)
        manager.updated.connect(self._show)
        self._update_buttons()

    def _show(self, t):
        if t not in self.manager.items:
            return
        if t not in self._rows:
            item, bar = QTreeWidgetItem([t.name, "", "", ""]), ProgressBar()
            item.setIcon(0, icon("upload" if t.upload else "download", "pop"))
            self.view.addTopLevelItem(item)
            self.view.setItemWidget(item, 2, bar)
            self.view.scrollToItem(item)
            self._rows[t] = item, bar
        item, bar = self._rows[t]
        text = f"{t.state}: {t.detail}" if t.detail and t.detail != t.name else t.state
        if t.state == RUNNING and item.text(1) == WAITING:
            self.view.scrollToItem(item)
        item.setText(1, text)
        item.setText(3, t.target)
        item.setToolTip(3, t.target)
        item.setToolTip(1, text)
        bar.set(t.state, t.percent)
        if t.state != RUNNING or not self.stop_button.isEnabled():
            self._update_buttons()

    def _selected(self):
        return [t for t, (item, _) in self._rows.items() if item.isSelected()]

    def _for_selected(self, operation):
        for t in self._selected():
            operation(t)
        self._update_buttons()

    def _remove(self, t):
        if self.manager.is_active(t):
            return
        self.manager.remove(t)
        item, _ = self._rows.pop(t)
        self.view.takeTopLevelItem(self.view.indexOfTopLevelItem(item))

    def _clear_done(self):
        for t in [t for t in self._rows if t.state == DONE]:
            self._remove(t)
        self._update_buttons()

    def paint_icons(self):
        for t, (item, _) in self._rows.items():
            item.setIcon(0, icon("upload" if t.upload else "download", "pop"))

    def _update_buttons(self):
        selected = self._selected()
        active = [self.manager.is_active(t) for t in selected]
        self.stop_button.setEnabled(any(active))
        self.remove_button.setEnabled(not all(active))
        self.resume_button.setEnabled(any(not a and t.state != DONE for t, a in zip(selected, active)))
        self.clear_button.setEnabled(any(t.state == DONE for t in self._rows))
