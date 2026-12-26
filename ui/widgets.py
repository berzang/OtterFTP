"""Birden çok yerde kullanılan küçük arayüz parçaları."""
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QToolButton, QVBoxLayout

from ui import theme
from ui.icons import icon


def action_button(action, kind="", text=True):
    button = QToolButton()
    button.setDefaultAction(action)
    button.setProperty("kind", kind or ("" if text else "flat"))
    tool = kind == "tool"
    button.setIconSize(QSize(24, 24) if tool else QSize(18, 18))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if tool
                              else Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text
                              else Qt.ToolButtonStyle.ToolButtonIconOnly)
    return button


def draw_hint(view, name, text):
    painter = QPainter(view.viewport())
    area = view.viewport().rect().adjusted(12, 4, -12, -4)
    icon(name, "muted").paint(painter, QRect(area.center().x() - 14, area.center().y() - 32, 28, 28))
    painter.setPen(theme.color("muted"))
    painter.drawText(QRect(area.left(), area.center().y() + 2, area.width(), 40),
                     Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, text)


class Card(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(8)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(theme.color("card"))
        painter.setPen(QPen(theme.color("line"), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)


class FileCard(Card):
    def __init__(self, title, view, go, pouch, buttons, search):
        super().__init__()
        heading = QLabel(title)
        heading.setObjectName("heading")
        self.path = QLineEdit()
        self.path.setAccessibleName(f"{title} klasör yolu")
        self.path.returnPressed.connect(lambda: go(self.path.text()))
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(heading)
        row.addSpacing(6)
        row.addWidget(self.path, 1)
        row.addWidget(action_button(pouch))
        for action in buttons:
            row.addWidget(action_button(action, text=False))
        row.addWidget(action_button(search, text=False))
        self.view, self.search_action = view, search
        self.search = QLineEdit(placeholderText="Bu klasörde ara", clearButtonEnabled=True)
        self.search.setAccessibleName(f"{title} arama")
        self.search.hide()
        self.search.textChanged.connect(view.search)
        search.setCheckable(True)
        search.toggled.connect(self._toggle_search)
        close = QShortcut(QKeySequence("Esc"), self.search, context=Qt.ShortcutContext.WidgetShortcut)
        close.activated.connect(self.close_search)
        self.body.addLayout(row)
        self.body.addWidget(self.search)
        self.body.addWidget(view, 1)

    def _toggle_search(self, visible):
        self.search.setVisible(visible)
        if visible:
            self.search.setFocus()
        else:
            self.search.clear()
            self.view.setFocus()

    def close_search(self):
        self.search_action.setChecked(False)
