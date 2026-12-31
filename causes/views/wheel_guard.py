"""Stop the scroll wheel from changing dropdowns and date fields.

Qt changes the value of whichever field is under the pointer, so scrolling a panel
could silently edit a bone or task. Guarded fields pass the wheel on instead, and the
panel around them scrolls. An open dropdown list still scrolls: it is its own window.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget


class _WheelGuard(QObject):
    def eventFilter(self, _watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            event.ignore()  # with True below: skip this widget, offer it to the parent
            return True
        return False


_guard: _WheelGuard | None = None


def no_wheel[W: QWidget](widget: W) -> W:
    """Make `widget` ignore the scroll wheel. Returns it, to wrap where it's created."""
    global _guard
    if _guard is None:
        _guard = _WheelGuard()
    widget.installEventFilter(_guard)
    widget.setProperty("noWheel", True)
    return widget
