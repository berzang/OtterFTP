"""QPainter ile elle çizilen parçalar: karşılama resmi ve ilerleme çubuğu."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from core.transfer import FAILED, WAITING
from ui import theme
from ui.icons import picture


class Emblem(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(100)
        self.setMaximumHeight(170)

    def paintEvent(self, event):
        size = min(self.width(), self.height())
        image = picture("bust", round(size * self.devicePixelRatioF()))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size), image,
                     QRectF(image.rect()))


class ProgressBar(QWidget):
    def __init__(self):
        super().__init__()
        self.state, self.percent = WAITING, 0
        self.setMinimumHeight(30)
        self.setAccessibleName("İlerleme")

    def set(self, state, percent):
        if (state, percent) != (self.state, self.percent):
            self.state, self.percent = state, percent
            self.setToolTip(f"%{percent}")
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        failed = self.state == FAILED
        box = QRectF(2, self.height() / 2 - 3, self.width() - 52, 6)
        p.setBrush(theme.color("danger_soft" if failed else "line"))
        p.drawRoundedRect(box, 3, 3)
        if self.percent:
            box.setWidth(max(6, box.width() * self.percent / 100))
            p.setBrush(theme.color("danger" if failed else "water"))
            p.drawRoundedRect(box, 3, 3)
        p.setPen(theme.color("muted"))
        p.drawText(QRectF(self.width() - 44, 0, 42, self.height()),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"%{self.percent}")
