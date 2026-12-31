"""A row of joined buttons, one of which is on: the mode switch and each mode's views."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QToolButton, QWidget

from causes import theme


class Switch(QWidget):
    chosen = Signal(str)  # by the user; `set` doesn't emit it

    def __init__(self, choices: list[tuple[str, str, str]], parent=None) -> None:
        """`choices`: (key, label, tooltip)."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        for key, label, tip in choices:
            button = QToolButton()
            button.setText(label)
            button.setToolTip(tip)
            button.setCheckable(True)
            theme.mark(button, switch=True)
            button.clicked.connect(lambda _=False, k=key: self.chosen.emit(k))
            self._group.addButton(button)
            self.buttons[key] = button
            layout.addWidget(button)
        self.set(choices[0][0])

    def set(self, key: str) -> None:
        self.buttons[key].setChecked(True)

    def key(self) -> str:
        return next(k for k, b in self.buttons.items() if b.isChecked())
