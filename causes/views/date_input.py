"""Let people type dates into date fields the way they are shown.

After "2026" Qt moves on to the month by itself, and the "-" typed next would then skip
it. This swallows a separator that only repeats a move Qt has just made.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QDateTimeEdit

SEPARATORS = "-/. :"


class _TypedDates(QObject):
    def __init__(self, edit: QDateTimeEdit) -> None:
        super().__init__(edit)
        self._section = None  # where the last digit was typed

    def eventFilter(self, edit: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.text():
            previous, self._section = self._section, None
            if event.text().isdigit():
                self._section = edit.currentSection()
            elif event.text() in SEPARATORS:
                return previous is not None and edit.currentSection() != previous
        elif event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            self._section = None
        return False


def typed_dates[E: QDateTimeEdit](edit: E) -> E:
    """Returns `edit`, to wrap where it's created."""
    edit.installEventFilter(_TypedDates(edit))
    return edit
