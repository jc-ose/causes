"""Light and dark themes (UI-1).

One place owns every UI color. `ThemeManager` applies a theme to the whole app:

* an explicit Fusion `QPalette` for light or dark, so standard widgets look the
  same on every machine instead of half-following the OS;
* an app-wide stylesheet for Causes' own widgets. Widgets opt in with
  dynamic properties instead of hardcoding colors:
  ``muted`` (secondary text), ``small``, ``separator``, and ``#entryCard``
  frames with an optional ``highlight``;
* `current()` for code that draws or renders HTML itself (Markdown entries,
  the grid's category tint).

Mode is "system" (follow Windows; switches live when the OS setting changes),
"light" or "dark". The diagram canvas deliberately stays white in both modes,
like paper, so it always matches exports and the level colors keep their meaning.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QByteArray, QObject, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from causes import task_icons
from causes.domain import TaskState

MODES = ("system", "light", "dark")
SETTINGS_KEY = "appearance/theme"


@dataclass(frozen=True)
class Theme:
    name: str
    dark: bool
    window: str
    base: str  # text fields, lists
    alt_base: str
    text: str
    muted: str  # secondary text: hints, timestamps
    placeholder: str
    border: str
    card: str  # evidence cards
    accent: str  # selection, highlighted card
    link: str
    button: str
    disabled_text: str
    tooltip_base: str
    category_tint: tuple[int, int, int, int]  # grid category rows (RGBA)


LIGHT = Theme(
    name="light", dark=False,
    window="#f3f4f6", base="#ffffff", alt_base="#f6f8fa", text="#1f2328",
    muted="#5f6b74", placeholder="#8a939b", border="#d8dee4", card="#ffffff",
    accent="#2f74d0", link="#0969da", button="#eef0f3", disabled_text="#9aa3ab",
    tooltip_base="#ffffff", category_tint=(55, 71, 79, 24),
)

DARK = Theme(
    name="dark", dark=True,
    window="#1f2125", base="#26292d", alt_base="#2c2f34", text="#e6e8eb",
    muted="#9aa5ae", placeholder="#7d868e", border="#3d434a", card="#2a2d32",
    accent="#4a8fe7", link="#6cb6ff", button="#2f3338", disabled_text="#6c737a",
    tooltip_base="#2c2f34", category_tint=(255, 255, 255, 20),
)

_current: Theme = LIGHT


def current() -> Theme:
    return _current


def palette_for(t: Theme) -> QPalette:
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    roles = {
        R.Window: t.window, R.WindowText: t.text, R.Base: t.base, R.AlternateBase: t.alt_base,
        R.Text: t.text, R.Button: t.button, R.ButtonText: t.text, R.BrightText: "#ffffff",
        R.Highlight: t.accent, R.HighlightedText: "#ffffff", R.Link: t.link,
        R.LinkVisited: t.link, R.ToolTipBase: t.tooltip_base, R.ToolTipText: t.text,
        R.PlaceholderText: t.placeholder, R.Mid: t.border, R.Midlight: t.alt_base,
        R.Light: t.alt_base if t.dark else "#ffffff", R.Dark: t.border,
        R.Shadow: "#000000",
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(t.disabled_text))
    p.setColor(G.Inactive, R.Highlight, QColor(t.accent).darker(115 if t.dark else 105))
    return p


def stylesheet_for(t: Theme) -> str:
    return f"""
QLabel[muted="true"] {{ color: {t.muted}; }}
QLabel[small="true"] {{ font-size: 11px; }}
QFrame[separator="true"] {{ color: {t.border}; }}
QFrame#entryCard {{ background: {t.card}; border: 1px solid {t.border}; border-radius: 6px; }}
QFrame#entryCard[highlight="true"] {{ border: 1px solid {t.accent}; }}
QFrame#evidenceBar {{ background: {t.card}; border: 1px solid {t.accent}; border-radius: 6px; }}
QToolButton[switch="true"] {{ border: 1px solid {t.border}; border-radius: 3px;
    padding: 3px 5px; }}
QToolButton[switch="true"]:checked {{ background: {t.accent}; color: #ffffff; }}
QToolTip {{ color: {t.text}; background: {t.tooltip_base}; border: 1px solid {t.border}; }}
"""


@lru_cache(maxsize=256)
def swatch(color: str, size: int = 12) -> QIcon:
    """A rounded square in a level's, status's or category's color."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(0, 0, size, size, 3, 3)
    p.end()
    icon = QIcon(pm)
    icon.addPixmap(pm, QIcon.Mode.Selected)  # else Qt tints it on a selected row
    return icon


# 16, 18, 20 and 24 px at 100-200% display scaling, so nothing is resized and blurred.
ICON_PIXELS = (16, 18, 20, 22, 23, 24, 25, 27, 28, 30, 31, 32, 35, 36, 40, 42, 48, 64)
SELECTED_ICON_COLOR = "#ffffff"  # the text color of a selected row, in both themes


@lru_cache(maxsize=128)
def glyph_icon(symbol: str, color: str, px: int = 20) -> QIcon:
    """A task-state symbol drawn as a bold, colored icon (sharp on HiDPI screens)."""
    icon = QIcon(_glyph_pixmap(symbol, color, px))
    icon.addPixmap(_glyph_pixmap(symbol, SELECTED_ICON_COLOR, px), QIcon.Mode.Selected)
    return icon


def _glyph_pixmap(symbol: str, color: str, px: int) -> QPixmap:
    scale = 2  # draw at 2x and let Qt scale down for crisp edges
    pix = QPixmap(px * scale, px * scale)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    font = QFont()
    font.setPixelSize(round(px * scale * 0.95))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, symbol)
    painter.end()
    pix.setDevicePixelRatio(scale)
    return pix


@lru_cache(maxsize=128)
def task_icon(name: str, color: str) -> QIcon:
    """An icon from `task_icons`, in one color and at every size the app shows."""
    icon = QIcon()
    for px in ICON_PIXELS:
        icon.addPixmap(QPixmap.fromImage(task_icon_image(name, color, px)))
        icon.addPixmap(QPixmap.fromImage(task_icon_image(name, SELECTED_ICON_COLOR, px)),
                       QIcon.Mode.Selected)
    return icon


def task_icon_image(name: str, color: str, px: int) -> QImage:
    image = QImage(_task_icon_shape(name, px))
    painter = QPainter(image)
    # The files are black: keep their shape, replace the color.
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(image.rect(), QColor(color))
    painter.end()
    return image


@lru_cache(maxsize=512)
def _task_icon_shape(name: str, px: int) -> QImage:
    image = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(task_icons.svg(name)))
    inset = px / 24 if name in task_icons.OVERSIZED else 0
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(image.rect()).adjusted(inset, inset, -inset, -inset))
    painter.end()
    return image


def state_icon(state: TaskState | None, px: int = 20) -> QIcon:
    """How a task state is drawn: its icon, or its text symbol if it has none."""
    if state is None:
        return glyph_icon("☐", "#888888", px)
    if task_icons.is_icon(state.icon):
        return task_icon(state.icon, state.color)
    return glyph_icon(state.symbol, state.color, px)


def mark(widget: QWidget, **props: bool) -> QWidget:
    """Tag a widget for the theme stylesheet, e.g. ``mark(label, muted=True)``."""
    for name, value in props.items():
        widget.setProperty(name, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    return widget


def resolve(mode: str, app: QApplication | None = None) -> Theme:
    if mode == "dark":
        return DARK
    if mode == "light":
        return LIGHT
    app = app or QApplication.instance()
    scheme = app.styleHints().colorScheme() if app else Qt.ColorScheme.Unknown
    return DARK if scheme == Qt.ColorScheme.Dark else LIGHT


class ThemeManager(QObject):
    """Applies the chosen theme and re-applies it when Windows switches light/dark."""

    changed = Signal()

    def __init__(self, app: QApplication, settings: QSettings | None = None) -> None:
        super().__init__(app)
        self.app = app
        self.settings = settings
        saved = settings.value(SETTINGS_KEY, "system") if settings else "system"
        self.mode = saved if saved in MODES else "system"
        app.styleHints().colorSchemeChanged.connect(self._os_scheme_changed)
        self.apply()

    @property
    def theme(self) -> Theme:
        return _current

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(mode)
        self.mode = mode
        if self.settings is not None:
            self.settings.setValue(SETTINGS_KEY, mode)
        self.apply()

    def apply(self) -> None:
        global _current
        _current = resolve(self.mode, self.app)
        if self.app.style().name().lower() != "fusion":
            self.app.setStyle("Fusion")
        self.app.setPalette(palette_for(_current))
        self.app.setStyleSheet(stylesheet_for(_current))
        self.changed.emit()

    def _os_scheme_changed(self, *_args) -> None:
        if self.mode == "system":
            self.apply()


_manager: ThemeManager | None = None


def install(app: QApplication, settings: QSettings | None = None) -> ThemeManager:
    """Create (or replace) the app's theme manager and apply the saved mode."""
    global _manager
    if _manager is not None:
        try:
            app.styleHints().colorSchemeChanged.disconnect(_manager._os_scheme_changed)
        except (RuntimeError, TypeError):
            pass
    _manager = ThemeManager(app, settings)
    return _manager


def manager() -> ThemeManager | None:
    return _manager
