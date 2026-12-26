"""Dosya izinleri (chmod) penceresi: kutucuklar ve 644 gibi sayı birlikte çalışır."""
from html import escape

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit,
                               QVBoxLayout)

MIXED = "•"


class PermissionsDialog(QDialog):
    def __init__(self, title, modes, parent=None, owner="", folders=False):
        super().__init__(parent)
        self.setWindowTitle("İzinler")
        self.boxes = {}
        self.octal = QLineEdit(maximumWidth=70)
        self.octal.setValidator(QRegularExpressionValidator(QRegularExpression(f"[0-7{MIXED}]{{3}}")))
        grid = QGridLayout()
        for column, name in enumerate(("Okuma", "Yazma", "Çalıştırma"), 1):
            grid.addWidget(QLabel(name), 0, column)
        for row, name in enumerate(("Sahibi", "Grubu", "Herkes")):
            grid.addWidget(QLabel(name), row + 1, 0)
            for column in range(3):
                bit = 1 << (8 - row * 3 - column)
                box = self.boxes[bit] = QCheckBox()
                states = {bool(mode & bit) for mode in modes}
                box.setCheckState(Qt.CheckState.PartiallyChecked if len(states) > 1 else
                                  Qt.CheckState.Checked if True in states else Qt.CheckState.Unchecked)
                box.clicked.connect(self._box_clicked)
                grid.addWidget(box, row + 1, column + 1)
        grid.addWidget(QLabel("Sayı"), 4, 0)
        grid.addWidget(self.octal, 4, 1, 1, 3)
        self.recursive = QCheckBox("Klasörün içindekilere de uygula")
        self.recursive.setVisible(folders)
        note = QLabel("İçerideki dosyalara çalıştırma izni eklenmez, yalnızca olanlarda kalır.", wordWrap=True)
        note.setObjectName("muted")
        note.setVisible(False)
        self.recursive.toggled.connect(note.setVisible)

        buttons = QDialogButtonBox()
        buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        self.ok = buttons.addButton("Uygula", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        self.ok.setProperty("kind", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.octal.textEdited.connect(self._octal_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        layout.addWidget(QLabel(f"<b>{escape(title)}</b>"))
        if owner:
            who = QLabel(f"Sahibi ve grubu: {owner}", textFormat=Qt.TextFormat.PlainText)
            who.setObjectName("muted")
            layout.addWidget(who)
        layout.addLayout(grid)
        layout.addWidget(self.recursive)
        layout.addWidget(note)
        layout.addWidget(buttons)
        self._show_octal()

    def change(self):
        states = {bit: box.checkState() for bit, box in self.boxes.items()}
        bits = sum(bit for bit, state in states.items() if state == Qt.CheckState.Checked)
        mask = sum(bit for bit, state in states.items() if state != Qt.CheckState.PartiallyChecked)
        return bits, mask

    def _box_clicked(self):
        self.sender().setTristate(False)
        self._show_octal()

    def _show_octal(self):
        bits, mask = self.change()
        self.octal.setText("".join(str(bits >> shift & 7) if mask >> shift & 7 == 7 else MIXED for shift in (6, 3, 0)))
        self.ok.setEnabled(True)

    def _octal_changed(self):
        complete = self.octal.hasAcceptableInput()
        self.ok.setEnabled(complete)
        if not complete:
            return
        for digit, shift in zip(self.octal.text(), (6, 3, 0)):
            if digit != MIXED:
                for bit in (4, 2, 1):
                    self.boxes[bit << shift].setTristate(False)
                    self.boxes[bit << shift].setChecked(bool(int(digit) & bit))
