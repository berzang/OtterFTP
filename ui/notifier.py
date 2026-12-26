"""Aktarımlar bitince sistem bildirimi gösterir (QSystemTrayIcon)."""
from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from core.config import APP_NAME
from core.transfer import DONE, FAILED
from ui.icons import picture


def summary(done, failed):
    parts = [f"{done} aktarım tamamlandı"] if done else []
    if failed:
        parts.append(f"{failed} aktarım başarısız")
    return ", ".join(parts)


class Notifier(QObject):
    """Biten aktarımları sayar, sıra boşalınca tek bir bildirim gönderir."""

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._done = self._failed = 0
        self.tray = QSystemTrayIcon(QIcon(picture("otter", 64)), self)
        self.tray.setToolTip(APP_NAME)
        self.tray.messageClicked.connect(self._show_window)
        self.tray.activated.connect(self._show_window)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def transfer_finished(self, state, queue_empty):
        self._done += state == DONE
        self._failed += state == FAILED
        if not queue_empty:
            return
        text, failed = summary(self._done, self._failed), self._failed > 0
        self._done = self._failed = 0
        # Kullanıcı zaten programa bakıyorsa bildirim gereksiz.
        if text and QApplication.activeWindow() is None:
            self.send(text, failed)

    def send(self, text, failed=False):
        kind = QSystemTrayIcon.MessageIcon.Warning if failed else QSystemTrayIcon.MessageIcon.Information
        if self.tray.isVisible():
            self.tray.showMessage(APP_NAME, text, kind)
        QApplication.alert(self._window)

    def _show_window(self, *_):
        self._window.setWindowState(self._window.windowState() & ~Qt.WindowState.WindowMinimized)
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def close(self):
        self.tray.hide()
