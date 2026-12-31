"""The logo: the splash screen and the application icon."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from causes.views import splash
from causes.views.splash import Splash, app_icon


def test_the_icon_has_a_drawing_for_each_common_size(qapp):
    sizes = {s.width() for s in app_icon().availableSizes()}
    assert {16, 24, 32, 48, 128} <= sizes
    corner = app_icon().pixmap(32, 32).toImage().pixelColor(0, 0)
    assert corner.alpha() < 128  # rounded


def test_the_splash_shows_the_logo_in_its_own_shape(qtbot):
    s = Splash()
    qtbot.addWidget(s)
    assert not s.pixmap().isNull()
    assert (s.width(), s.height()) == (640, 360)


def test_it_closes_by_itself_after_a_moment(qtbot, monkeypatch):
    monkeypatch.setattr(splash, "SHOWN_MS", 80)
    s = Splash()
    qtbot.addWidget(s)
    s.show()
    s.loaded()
    assert s.isVisible()  # a fast start would only flash it
    qtbot.waitUntil(lambda: not s.isVisible(), timeout=2000)


def test_it_never_covers_a_question(qtbot, monkeypatch):
    """E.g. "Project already open", asked while starting."""
    s = Splash()
    qtbot.addWidget(s)
    s.show()
    seen = []
    box = QMessageBox(QMessageBox.Icon.Question, "Open", "Open anyway?")
    qtbot.addWidget(box)
    QTimer.singleShot(50, lambda: (seen.append(s.isVisible()), box.reject()))
    box.exec()
    assert seen == [False]
    s.loaded()  # closed already
    assert not s.isVisible()
