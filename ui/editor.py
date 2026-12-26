"""Sunucudaki dosyayı bilgisayardaki editörde açar, kaydedildiğini fark edince haber verir."""
import os
import posixpath
import tempfile
from dataclasses import dataclass

from PySide6.QtCore import QMimeDatabase, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from core.remote_client import local_name


def stamp(path):
    try:
        info = os.stat(path)
        return info.st_mtime_ns, info.st_size
    except OSError:
        return None


def show(path):
    if QMimeDatabase().mimeTypeForFile(path).inherits("application/x-desktop"):
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


@dataclass
class Session:
    """Editörde açık bir dosya. Damgalar (tarih, boyut) değişikliği anlamak için tutulur."""

    local: str
    synced: tuple
    seen: tuple
    tried: tuple


class Editor(QObject):
    changed = Signal(str, str)

    def __init__(self):
        super().__init__()
        self._folder = tempfile.TemporaryDirectory(prefix="otterftp-")
        self._sessions = {}
        self.timer = QTimer(self, interval=700)
        self.timer.timeout.connect(self._check)
        self.timer.start()

    def new_path(self, remote):
        return os.path.join(tempfile.mkdtemp(dir=self._folder.name), local_name(posixpath.basename(remote)))

    def open(self, remote, local):
        now = stamp(local)
        self._sessions[remote] = Session(local, now, now, now)
        return show(local)

    def reopen_unsaved(self, remote):
        session = self._sessions.get(remote)
        return session is not None and self._is_unsaved(session) and show(session.local)

    def _check(self):
        """Zamanlayıcı ile çalışır: dosya değişmiş ve yazılması bitmişse 'changed' sinyali verir."""
        if QApplication.activeModalWidget():
            return
        for remote, session in self._sessions.items():
            now = stamp(session.local)
            if now is None:
                continue
            if now == session.seen and now != session.tried:
                self.changed.emit(remote, session.local)
                return
            session.seen = now

    def begin(self, remote):
        session = self._sessions[remote]
        session.tried = session.seen
        return session.seen

    def finish(self, remote, saved):
        self._sessions[remote].synced = saved

    @staticmethod
    def _is_unsaved(session):
        return stamp(session.local) not in (None, session.synced)

    def unsaved(self):
        return [posixpath.basename(r) for r, s in self._sessions.items() if self._is_unsaved(s)]

    def clear(self):
        self._sessions.clear()

    def close(self):
        self.timer.stop()
        self.clear()
        self._folder.cleanup()
