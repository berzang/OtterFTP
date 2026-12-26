"""Ortak mesaj, soru ve seçim pencereleri."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QRadioButton, QVBoxLayout)

from core.config import APP_NAME
from ui.icons import picture


def name_list(names, limit=8):
    names = list(names)
    more = [f"... ve {len(names) - limit} öğe daha"] if len(names) > limit else []
    return "\n".join([f"•  {n if len(n) < 60 else n[:57] + '...'}" for n in names[:limit]] + more)


def _box(parent, text, detail):
    box = QMessageBox(parent)
    box.setWindowTitle(APP_NAME)
    box.setIconPixmap(picture("otter", 64))
    box.setText(f"<b>{text}</b>")
    box.setInformativeText(detail)
    return box


def _button(box, text, role, kind=""):
    button = QPushButton(text, box)
    button.setProperty("kind", kind)
    box.addButton(button, role)
    return button


def tell(parent, text, detail=""):
    box = _box(parent, text, detail)
    _button(box, "Tamam", QMessageBox.ButtonRole.AcceptRole, "primary")
    box.exec()


def ask(parent, text, detail="", action="Devam et", danger=False):
    box = _box(parent, text, detail)
    yes = _button(box, action, QMessageBox.ButtonRole.AcceptRole, "danger" if danger else "primary")
    no = _button(box, "Vazgeç", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no if danger else yes)
    box.setEscapeButton(no)
    box.exec()
    return box.clickedButton() is yes


def ask_always(parent, text, detail, actions, refuse, danger=False, check="Her zaman"):
    box = _box(parent, text, detail)
    buttons = {}
    for key, label in actions.items():
        kind = "" if buttons else "danger" if danger else "primary"
        buttons[key] = _button(box, label, QMessageBox.ButtonRole.AcceptRole, kind)
    no = _button(box, refuse, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no if danger else next(iter(buttons.values())))
    box.setEscapeButton(no)
    always = QCheckBox(check)
    box.setCheckBox(always)
    box.exec()
    return next((key for key, b in buttons.items() if b is box.clickedButton()), None), always.isChecked()


def wait(parent, text, detail, ready, actions):
    box = _box(parent, text, detail)
    buttons = {key: _button(box, label, QMessageBox.ButtonRole.ActionRole) for key, label in actions.items()}
    no = _button(box, "Vazgeç", QMessageBox.ButtonRole.RejectRole)
    box.setEscapeButton(no)
    timer = QTimer(box, interval=200)
    timer.timeout.connect(lambda: ready() and box.accept())
    timer.start()
    box.exec()
    timer.stop()
    return next((key for key, b in buttons.items() if b is box.clickedButton()), "ready" if ready() else None)


def ask_text(parent, title, label, text="", action="Tamam", hidden=False):
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    dialog.setTextValue(text)
    if hidden:
        dialog.setTextEchoMode(QLineEdit.EchoMode.Password)
    dialog.setOkButtonText(action)
    dialog.setCancelButtonText("Vazgeç")
    dialog.resize(380, dialog.height())
    if not dialog.exec():
        return None
    return dialog.textValue() if hidden else dialog.textValue().strip()


def choose(parent, text, detail, options, action="Devam"):
    dialog = QDialog(parent)
    dialog.setWindowTitle(APP_NAME)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 18)
    layout.setSpacing(10)
    layout.addWidget(QLabel(f"<b>{text}</b>"))
    layout.addWidget(QLabel(detail, textFormat=Qt.TextFormat.PlainText))
    layout.addSpacing(4)
    radios = {}
    for key, (label, hint) in options.items():
        radios[key] = QRadioButton(label)
        note = QLabel(hint)
        note.setObjectName("muted")
        note.setIndent(24)
        layout.addWidget(radios[key])
        layout.addWidget(note)
    next(iter(radios.values())).setChecked(True)
    buttons = QDialogButtonBox()
    buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole).setAutoDefault(False)
    ok = buttons.addButton(action, QDialogButtonBox.ButtonRole.AcceptRole)
    ok.setProperty("kind", "primary")
    ok.setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addSpacing(6)
    layout.addWidget(buttons)
    return next(key for key, radio in radios.items() if radio.isChecked()) if dialog.exec() else None
