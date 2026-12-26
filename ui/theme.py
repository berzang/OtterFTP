"""Açık ve koyu tema: renkler ve QSS (Qt'nin CSS benzeri biçim dili)."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ui import settings

ASSETS = Path(__file__).resolve().parent.parent / "assets"
LIGHT = {"window": "#ECEBE8", "card": "#FFFFFF", "field": "#F5F4F2", "text": "#24211F", "muted": "#6F6963",
         "line": "#DEDBD6", "ink": "#C4BFB8", "hover": "#F4F3F0", "selected": "#D6E8E5",
         "accent": "#1F6F6A", "accent_hover": "#28827C", "on_accent": "#FFFFFF", "pop": "#1F6F6A",
         "water": "#3E9A93", "danger": "#B8402E", "danger_soft": "#F0D5CF"}
DARK = {"window": "#1A1918", "card": "#242221", "field": "#2E2C2A", "text": "#ECE9E4", "muted": "#A39C94",
        "line": "#383532", "ink": "#4F4A46", "hover": "#2C2A28", "selected": "#24504C",
        "accent": "#2B7F79", "accent_hover": "#35938C", "on_accent": "#FFFFFF", "pop": "#6CC3BB",
        "water": "#3E9A93", "danger": "#E27A66", "danger_soft": "#5A2E27"}
STYLE = """
QMainWindow, QDialog, QMessageBox {{ background: {window}; }}
QToolTip {{ background: {card}; color: {text}; border: 1px solid {line}; padding: 5px; }}
#title {{ font-size: 15pt; font-weight: 700; }}
#heading {{ font-size: 11pt; font-weight: 700; }}
#muted {{ color: {muted}; }}

QPushButton, QToolButton {{ background: {field}; color: {text}; border: 1px solid {ink};
    border-radius: 6px; padding: 7px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {hover}; border-color: {muted}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {pop}; }}
QPushButton:disabled, QToolButton:disabled {{ background: transparent; color: {muted}; border-color: {line}; }}
QToolButton[kind="flat"] {{ background: transparent; border-color: transparent; padding: 6px; }}
QToolButton[kind="tool"] {{ background: transparent; border-color: transparent; padding: 5px 8px; }}
QToolButton[kind="tool"]:hover, QToolButton[kind="flat"]:hover {{ background: {selected}; }}
QToolButton[kind="tool"]:focus, QToolButton[kind="flat"]:focus {{ border-color: {pop}; }}
QToolButton[kind="tool"]:disabled, QToolButton[kind="flat"]:disabled {{ background: transparent; border-color: transparent; }}
QPushButton[kind="primary"], QToolButton[kind="primary"] {{ background: {accent}; color: {on_accent};
    border-color: {accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover, QToolButton[kind="primary"]:hover {{ background: {accent_hover}; }}
QPushButton[kind="primary"]:disabled, QToolButton[kind="primary"]:disabled {{ background: transparent; color: {muted}; border-color: {line}; }}
QPushButton[kind="danger"] {{ background: {danger}; color: {card}; border-color: {danger}; font-weight: 600; }}

QLineEdit, QSpinBox, QComboBox {{ background: {field}; color: {text}; border: 1px solid {line};
    border-radius: 6px; padding: 6px 10px; selection-background-color: {accent};
    selection-color: {on_accent}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {pop}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {card}; color: {text}; border: 1px solid {line};
    selection-background-color: {selected}; selection-color: {text}; }}

QCheckBox::indicator, QRadioButton::indicator, QTreeView::indicator {{ width: 14px; height: 14px;
    border: 1px solid {muted}; border-radius: 3px; background: {field}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{ background: {accent}; border-color: {accent};
    image: url("{check}"); }}
QCheckBox::indicator:indeterminate {{ background: {muted}; border-color: {muted}; image: url("{dash}"); }}
QRadioButton::indicator {{ border-radius: 8px; }}
QRadioButton::indicator:checked {{ background: {card}; border: 4px solid {accent}; width: 8px; height: 8px; }}

QTreeView, QListWidget {{ background: transparent; color: {text}; border: none; outline: 0; }}
QTreeView::item, QListWidget::item {{ padding: 5px 2px; border: none; }}
#transfers::item {{ padding: 0 2px; height: 34px; }}
QTreeView::item:hover, QListWidget::item:hover {{ background: {hover}; }}
QTreeView::item:selected, QListWidget::item:selected {{ background: {selected}; color: {text}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {muted}; border: none;
    border-bottom: 1px solid {line}; padding: 6px 4px; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {muted}; padding: 8px 15px; border: 1px solid transparent;
    border-radius: 6px; margin-right: 4px; }}
QTabBar::tab:hover {{ background: {hover}; }}
QTabBar::tab:selected {{ background: {selected}; color: {text}; font-weight: 600; }}
QScrollBar {{ background: transparent; border: none; }}
QScrollBar:vertical {{ width: 10px; }}
QScrollBar:horizontal {{ height: 10px; }}
QScrollBar::handle {{ background: {line}; border-radius: 4px; margin: 1px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QSplitter::handle {{ background: transparent; }}
QStatusBar {{ color: {muted}; }}
QStatusBar::item {{ border: none; }}
QMenuBar {{ background: {window}; color: {text}; padding: 2px 10px; }}
QMenuBar::item {{ background: transparent; padding: 5px 10px; border-radius: 6px; }}
QMenuBar::item:selected {{ background: {selected}; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 5px 8px; }}
QMenu {{ background: {card}; color: {text}; border: 1px solid {ink}; padding: 6px; }}
QMenu::item {{ padding: 7px 24px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {selected}; }}
QMenu::item:disabled {{ color: {muted}; }}
"""
current = LIGHT


def load():
    saved = settings.get("tema")
    if saved is None:
        return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return saved == "koyu"


def save(dark):
    settings.put("tema", "koyu" if dark else "açık")


def color(name):
    return QColor(current[name])


def apply(dark):
    """Seçilen temanın renklerini bütün uygulamaya uygular."""
    global current
    current = DARK if dark else LIGHT
    role = QPalette.ColorRole
    palette = QPalette(color("window"))
    for name, roles in {
        "window": (role.Window,),
        "field": (role.Button, role.AlternateBase),
        "card": (role.Base, role.ToolTipBase),
        "text": (role.WindowText, role.Text, role.ButtonText, role.ToolTipText),
        "muted": (role.PlaceholderText,),
        "accent": (role.Highlight,),
        "pop": (role.Link,),
        "on_accent": (role.HighlightedText,),
    }.items():
        for r in roles:
            palette.setColor(r, color(name))
    for r in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, r, color("muted"))
    app = QApplication.instance()
    app.setStyle("Fusion")
    app.setPalette(palette)
    app.setStyleSheet(STYLE.format(**current, check=(ASSETS / "check.svg").as_posix(),
                                   dash=(ASSETS / "dash.svg").as_posix(),
                                   chevron=(ASSETS / "chevron.svg").as_posix()))
