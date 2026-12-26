"""Eşitleme penceresi: farkları listeler, kullanıcı aktarılacakları işaretler."""
import os
import posixpath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QRadioButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from core.sync import CONFLICT, selection
from core.transfer import Transfer
from ui.file_views import human_size
from ui.icons import file_icon


class SyncDialog(QDialog):
    def __init__(self, parent, local, remote, compare):
        super().__init__(parent)
        self.setWindowTitle("Klasörleri eşitle")
        self.resize(640, 480)
        self.local, self.remote, self._compare = local, remote, compare
        self.transfer, self.changes = None, None
        self.upload = QRadioButton("Sunucuyu güncelle: bilgisayardaki yenilikleri gönder")
        self.download = QRadioButton("Bilgisayarı güncelle: sunucudaki yenilikleri indir")
        self.upload.setChecked(True)
        self.message = QLabel(wordWrap=True)
        self.message.setObjectName("muted")
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Dosya", "Boyut", "Durum"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, 340)
        self.list.itemChanged.connect(self._update)

        buttons = QDialogButtonBox()
        cancel = buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setAutoDefault(False)
        self.ok = buttons.addButton("Karşılaştır", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        self.ok.setProperty("kind", "primary")
        buttons.accepted.connect(self._next)
        buttons.rejected.connect(self.reject)
        self.upload.toggled.connect(self._reset)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        for widget in (QLabel(f"Bilgisayar:  <b>{local}</b>"), QLabel(f"Sunucu:  <b>{remote}</b>"),
                       self.upload, self.download, self.list, self.message, buttons):
            layout.addWidget(widget)
        self._reset()

    def _reset(self):
        self.changes = None
        self.list.clear()
        self.message.setText("Yalnızca yeni ve değişmiş dosyalar aktarılır, hiçbir dosya silinmez.")
        self._set_waiting(False)
        self._update()

    def _set_waiting(self, waiting):
        for widget in (self.upload, self.download, self.ok):
            widget.setEnabled(not waiting)

    def _next(self):
        if self.changes is not None:
            self.transfer.only = selection(self.transfer, self.changes, self._checked())
            return self.accept()
        upload = self.upload.isChecked()
        source, target = (self.local, self.remote) if upload else (self.remote, self.local)
        self.transfer = Transfer(upload, source, target, only=set())
        self.message.setText("Klasörler karşılaştırılıyor...")
        self._set_waiting(True)
        self._compare(self.transfer, self._show, self._reset)

    def _show(self, changes):
        if self.transfer.cancelled.is_set():
            return
        self._set_waiting(False)
        self.changes = changes
        self.list.blockSignals(True)
        relpath = (os.path if self.transfer.upload else posixpath).relpath
        for step, reason in changes:
            if step.is_dir:
                continue
            name = relpath(step.source, self.transfer.source)
            item = QTreeWidgetItem([name, human_size(step.size), reason])
            item.setIcon(0, file_icon(name, False))
            item.setToolTip(0, name)
            item.setData(0, Qt.ItemDataRole.UserRole, step.source)
            item.setCheckState(0, Qt.CheckState.Unchecked if reason == CONFLICT else Qt.CheckState.Checked)
            self.list.addTopLevelItem(item)
        self.list.blockSignals(False)
        conflicts = sum(reason == CONFLICT for _, reason in changes)
        self.message.setText(
            "İki klasör zaten aynı." if not changes else
            f"{conflicts} dosyanın hedefteki hali daha yeni, bu yüzden seçilmedi. "
            "İşaretlersen üzerine yazılır." if conflicts else
            "Aktarılmasını istemediğin dosyaların işaretini kaldır.")
        self._update()

    def _checked(self):
        items = map(self.list.topLevelItem, range(self.list.topLevelItemCount()))
        return [i.data(0, Qt.ItemDataRole.UserRole) for i in items if i.checkState(0) == Qt.CheckState.Checked]

    def _update(self):
        if self.changes is None:
            self.ok.setText("Karşılaştır")
            return
        files = self._checked()
        self.ok.setText(f"Eşitle ({len(files)})")
        self.ok.setEnabled(bool(selection(self.transfer, self.changes, files)))

    def reject(self):
        if self.transfer:
            self.transfer.cancelled.set()
        super().reject()
