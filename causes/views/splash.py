"""The logo: a splash screen while Causes starts, and the icon of its windows."""

from __future__ import annotations

import sys
from importlib.resources import files

from PySide6.QtCore import QElapsedTimer, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import QSplashScreen

SIZE = QSize(640, 360)
SHOWN_MS = 1200  # at least, so that a fast start doesn't just flash it


def _resource(name: str) -> str:
    return str(files("causes") / "resources" / name)


def app_icon() -> QIcon:
    return QIcon(_resource("app.ico"))


def use_own_taskbar_button() -> None:
    """On Windows, not Python's: its icon would show instead of ours."""
    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Causes.Causes")
        except (AttributeError, OSError):
            pass  # only the icon is at stake


class Splash(QSplashScreen):
    """Above the main window for a moment, without taking the keyboard. A click closes it."""

    def __init__(self) -> None:
        ratio = QGuiApplication.primaryScreen().devicePixelRatio()
        logo = QPixmap(_resource("logo.jpg")).scaled(
            SIZE * ratio, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        logo.setDevicePixelRatio(ratio)
        super().__init__(logo, Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._since = QElapsedTimer()
        self._since.start()

    def loaded(self) -> None:
        """The main window is ready: close, once this has been up long enough to see."""
        QTimer.singleShot(max(0, SHOWN_MS - self._since.elapsed()), self, self.close)

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.WindowBlocked:  # a message or question opened
            self.close()
        return super().event(e)
