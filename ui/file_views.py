"""Soldaki (bilgisayar) ve sağdaki (sunucu) dosya listeleri: sıralama, arama, sürükle-bırak."""
import os
import unicodedata

from PySide6.QtCore import QDir, QItemSelectionModel, QMimeData, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (QAbstractItemView, QFileSystemModel, QTreeView, QTreeWidget,
                               QTreeWidgetItem)

from ui.icons import file_icon

REMOTE_MIME = "application/x-otterftp-remote"


def searchable(text):
    return unicodedata.normalize("NFC", text.replace("İ", "i").replace("ı", "i")).lower()


def human_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def local_paths(mime):
    paths = [os.path.normpath(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    return [path for path in paths if os.path.basename(path)]


def has_remote(mime):
    return mime.hasFormat(REMOTE_MIME)


class DropMixin:
    """Sürükle-bırak ortak kodu."""

    def _setup_drop(self):
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if self._accepts(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    dragMoveEvent = dragEnterEvent


class FileViewMixin(DropMixin):
    """İki dosya listesinin ortak özellikleri: arama, gizli dosyalar, klavye."""

    _search = ""
    show_hidden = False

    def _setup_view(self):
        self._setup_drop()
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setSortingEnabled(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sortByColumn(0, Qt.SortOrder.AscendingOrder)

    def set_show_hidden(self, show):
        self.show_hidden = show
        self._apply_search()

    def _is_hidden_file(self, name):
        return False

    def search(self, text):
        self._search = searchable(text.strip())
        self._apply_search()

    def _apply_search(self):
        model, root = self.model(), self.rootIndex()
        for row in range(model.rowCount(root)):
            index = model.index(row, 0, root)
            name = index.data()
            hidden = self._search not in searchable(name) or self._is_hidden_file(name)
            if hidden != self.isRowHidden(row, root):
                self.setRowHidden(row, root, hidden)
                if hidden:
                    self.selectionModel().select(
                        index, QItemSelectionModel.SelectionFlag.Deselect | QItemSelectionModel.SelectionFlag.Rows)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.doubleClicked.emit(self.currentIndex())
        elif event.key() == Qt.Key.Key_Backspace:
            self.go_up.emit()
        else:
            super().keyPressEvent(event)


class LocalModel(QFileSystemModel):
    """Bilgisayardaki dosyalar. QFileSystemModel klasörü kendisi izler, değişiklik olunca liste yenilenir."""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return file_icon(self.fileName(index), self.isDir(index))
        if role == Qt.ItemDataRole.DisplayRole and index.column() == 1:
            return "" if self.isDir(index) else human_size(self.size(index))
        if role == Qt.ItemDataRole.DisplayRole and index.column() == 3:
            return self.lastModified(index).toString("dd.MM.yyyy HH:mm")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        return super().data(index, role)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ("Ad", "Boyut", "Tür", "Değiştirilme")[section]
        return super().headerData(section, orientation, role)


class LocalView(FileViewMixin, QTreeView):
    remote_dropped = Signal()
    go_up = Signal()

    def __init__(self):
        super().__init__()
        self._setup_view()

    def setModel(self, model):
        super().setModel(model)
        model.rowsInserted.connect(self._apply_search)

    def set_show_hidden(self, show):
        filters = QDir.Filter.AllEntries | QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot
        self.model().setFilter(filters | QDir.Filter.Hidden if show else filters)
        super().set_show_hidden(show)

    def selected_paths(self):
        root = self.rootIndex()
        return [self.model().filePath(i) for i in self.selectionModel().selectedRows()
                if not self.isRowHidden(i.row(), root)]

    def _accepts(self, mime):
        return has_remote(mime)

    def dropEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted():
            self.remote_dropped.emit()


class RemoteItem(QTreeWidgetItem):
    def __init__(self, f):
        super().__init__([f.name, "" if f.is_dir else human_size(f.size),
                          f"{f.modified:%d.%m.%Y %H:%M}" if f.modified else "", f.permissions])
        self.file = f
        self.setIcon(0, file_icon(f.name, f.is_dir))

    def __lt__(self, other):
        """Sıralama kuralı: klasörler hep üstte kalır."""
        a, b, view = self.file, other.file, self.treeWidget()
        ascending = view.header().sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
        if a.is_dir != b.is_dir:
            return a.is_dir == ascending
        column = view.sortColumn()
        if column == 1 and a.size != b.size:
            return a.size < b.size
        if column == 2 and a.modified != b.modified:
            return (a.modified.timestamp() if a.modified else 0) < (b.modified.timestamp() if b.modified else 0)
        if column == 3 and a.permissions != b.permissions:
            return a.permissions < b.permissions
        return a.name.lower() < b.name.lower()


class RemoteView(FileViewMixin, QTreeWidget):
    files_dropped = Signal(list)
    go_up = Signal()

    def __init__(self):
        super().__init__()
        self.setHeaderLabels(["Ad", "Boyut", "Değiştirilme", "İzinler"])
        self._setup_view()

    def show_files(self, files, kept):
        self.setSortingEnabled(False)
        self.clear()
        items = [RemoteItem(f) for f in files]
        self.addTopLevelItems(items)
        self.setSortingEnabled(True)
        for item in items:
            if item.file.name in kept:
                item.setSelected(True)
                self.scrollToItem(item)
        self._apply_search()

    def _is_hidden_file(self, name):
        return name.startswith(".") and not self.show_hidden

    def items(self):
        return [self.topLevelItem(i) for i in range(self.topLevelItemCount())]

    def selected_files(self):
        return [item.file for item in self.selectedItems() if not item.isHidden()]

    def _accepts(self, mime):
        return bool(local_paths(mime))

    def startDrag(self, actions):
        mime = QMimeData()
        mime.setData(REMOTE_MIME, b"1")
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.selectedItems()[0].icon(0).pixmap(32, 32))
        drag.exec(Qt.DropAction.CopyAction)

    def dropEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted():
            self.files_dropped.emit(local_paths(event.mimeData()))
