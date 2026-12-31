"""The Events view as a timeline: `causes.layout.event_timeline` drawn and made clickable."""

from __future__ import annotations

import html
from dataclasses import dataclass, replace

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QFrame, QToolTip

from causes import theme
from causes.document import ProjectDocument
from causes.event_time import event_time, from_wall, seconds, to_wall
from causes.layout.event_timeline import (
    LABEL_HEIGHT,
    EventBox,
    EventTimeline,
    PlacedEvent,
    Tick,
    gap_text,
    layout_events,
    scale_limits,
    ticks,
)
from causes.markdown_render import summary_line

LABEL_MAX = 190
RULER = 34  # the strip of dates along the bottom
MARKER = 6.0  # radius
PAD = 7
ZOOM_STEP = 1.25


@dataclass
class _Shown:
    title: str
    detail: str
    color: str
    upcoming: bool
    tip: str


def ruler_texts(marks: list[Tick], now: float | None) -> list[Tick]:
    """`marks` with room made for the "now" tag: a tick beside it loses its text, and the
    date or year under it moves on to the next one."""
    out, carried = [], ""
    for m in marks:
        if now is not None and abs(m.x - now) <= 36:
            own = abs(m.x - now) < 1
            carried = carried if own else m.context or carried
            out.append(replace(m, text="", context=m.context if own else ""))
        else:
            out.append(replace(m, context=m.context or carried))
            carried = ""
    return out


class EventTimelineView(QAbstractScrollArea):
    eventSelected = Signal(int)
    eventActivated = Signal(int)
    deleteRequested = Signal()
    menuRequested = Signal(QPoint)  # global position; the event under it is selected

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.doc: ProjectDocument | None = None
        self.line: EventTimeline | None = None
        self.current: int | None = None
        # As on the diagram: stay fitted until zoomed by hand; Fit turns it back on.
        self.auto_fit = True
        self._scale = 1.0
        self._boxes: list[EventBox] = []
        self._shown: dict[int, _Shown] = {}
        self._now: float | None = None
        self._press: QPoint | None = None
        self._pressed: int | None = None  # the event a click began on
        self._grab = QPoint()
        self._panning = False
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        if (mgr := theme.manager()) is not None:
            mgr.changed.connect(self.viewport().update)

    # ----- content --------------------------------------------------------- #

    def _fonts(self) -> tuple[QFont, QFont]:
        title, detail = QFont(self.font()), QFont(self.font())
        title.setBold(True)
        detail.setPointSizeF(max(7.0, detail.pointSizeF() - 1))
        return title, detail

    def set_events(self, doc: ProjectDocument | None, event_ids: list[int]) -> None:
        """Show these events of `doc`, keeping the zoom unless it's fitted."""
        self.doc = doc
        was = {b.id: b.at for b in self._boxes}
        self._boxes, self._shown = [], {}
        title_font, detail_font = self._fonts()
        fm, fd = QFontMetricsF(title_font), QFontMetricsF(detail_font)
        for i in event_ids:
            event, category = doc.events[i], doc.event_category(i)
            upcoming = doc.is_event_upcoming(i)
            room = LABEL_MAX - 2 * PAD
            title = fm.elidedText(event.title, Qt.TextElideMode.ElideRight, room)
            when = event_time(event.happened_at)
            detail = fd.elidedText(f"{when} · {category.name}", Qt.TextElideMode.ElideRight, room)
            tip = [event.title, f"{when} · {category.name}" + " · upcoming" * upcoming,
                   summary_line(event.description)]
            tip = "<br>".join(html.escape(part) for part in tip if part)
            self._shown[i] = _Shown(title, detail, category.color, upcoming, tip)
            width = max(fm.horizontalAdvance(title), fd.horizontalAdvance(detail)) + 2 * PAD
            self._boxes.append(EventBox(i, seconds(event.happened_at), width))
        any_upcoming = any(s.upcoming for s in self._shown.values())
        self._now = seconds(doc.now()) if any_upcoming else None
        self.relayout()
        if any(b.id == self.current and was.get(b.id, b.at) != b.at for b in self._boxes):
            self.set_current(self.current)  # its time changed: follow it

    def _gap(self) -> float | None:
        return self.doc.project.event_gap_hours * 3600.0 or None

    def relayout(self) -> None:
        """Place everything again, keeping the time in the middle where it is."""
        half = self.viewport().width() / 2
        middle = None
        if self.line is not None and not self.auto_fit:
            middle = self.line.time_at(self.horizontalScrollBar().value() + half)
        if not self._boxes:
            self.line = None
        else:
            fit, highest = scale_limits(self._boxes, self._gap(), self._now,
                                        self.viewport().width())
            self._scale = fit if self.auto_fit else min(max(self._scale, fit), highest)
            self.line = layout_events(self._boxes, self._gap(), self._scale, self._now)
        self._update_scrollbars()
        if middle is not None and self.line is not None:
            self.horizontalScrollBar().setValue(round(self.line.x_at(middle) - half))
        self.viewport().update()

    def _update_scrollbars(self) -> None:
        w, h = self.viewport().width(), self.viewport().height() - RULER
        width, height = (self.line.width, self.line.above + self.line.below + 24) \
            if self.line else (0, 0)
        for bar, size, page in ((self.horizontalScrollBar(), width, w),
                                (self.verticalScrollBar(), height, h)):
            centered = bar.maximum() and (bar.value() + bar.pageStep() / 2) / \
                (bar.maximum() + bar.pageStep())
            bar.setPageStep(max(1, page))
            bar.setSingleStep(40)
            bar.setRange(0, max(0, round(size - page)))
            if bar is self.verticalScrollBar():  # else keep the line in view
                share = centered or (self.line.above + 12) / height if self.line else 0
                bar.setValue(round(share * (bar.maximum() + page) - page / 2))

    # ----- coordinates ------------------------------------------------------ #

    def origin(self) -> QPointF:
        """Where x = 0 on the line is, in the viewport."""
        free = self.viewport().height() - RULER
        height = self.line.above + self.line.below + 24
        y = self.line.above + 12 - self.verticalScrollBar().value()
        if height < free:
            y = self.line.above + 12 + (free - height) / 2
        return QPointF(-self.horizontalScrollBar().value(), y)

    def label_rect(self, event_id: int) -> QRectF:
        """An event's label, in the viewport."""
        p = next(p for p in self.line.events if p.id == event_id)
        return self._rect(p)

    def _rect(self, p: PlacedEvent) -> QRectF:
        o = self.origin()
        return QRectF(o.x() + p.x, o.y() + p.top, p.width, LABEL_HEIGHT)

    def marker_pos(self, event_id: int) -> QPointF:
        p = next(p for p in self.line.events if p.id == event_id)
        return self.origin() + QPointF(p.x, 0)

    def event_at(self, pos: QPoint, click: bool = False) -> int | None:
        """The event drawn at `pos`. Where markers overlap, each `click` gives the next."""
        if self.line is None or pos.y() >= self.viewport().height() - RULER:
            return None
        point = QPointF(pos)
        for p in self.line.events:
            if self._rect(p).contains(point):
                return p.id
        o = self.origin()
        if abs(o.y() - pos.y()) > MARKER + 3:
            return None
        near = [p.id for p in sorted(self.line.events, key=lambda p: abs(o.x() + p.x - pos.x()))
                if abs(o.x() + p.x - pos.x()) <= MARKER + 3]
        if self.current in near:
            return near[(near.index(self.current) + click) % len(near)]
        return near[0] if near else None

    # ----- zoom, pan, selection --------------------------------------------- #

    def fit(self) -> None:
        self.auto_fit = True
        self.relayout()

    def zoom(self, factor: float, at_x: float | None = None) -> None:
        """Zoom around a viewport position (default: the middle)."""
        if self.line is None:
            return
        at_x = self.viewport().width() / 2 if at_x is None else at_x
        bar = self.horizontalScrollBar()
        time = self.line.time_at(at_x + bar.value())
        self.auto_fit = False
        self._scale *= factor
        self.relayout()
        bar.setValue(round(self.line.x_at(time) - at_x))

    def set_current(self, event_id: int | None) -> None:
        self.current = event_id
        if event_id in self._shown:
            r = self.label_rect(event_id).adjusted(-MARKER - 4, -6, 10, 6)
            view = QRectF(0, 0, self.viewport().width(), self.viewport().height() - RULER)
            for bar, low, high, end in (
                    (self.horizontalScrollBar(), r.left(), r.right(), view.right()),
                    (self.verticalScrollBar(), r.top(), r.bottom(), view.bottom())):
                if low < 0:
                    bar.setValue(bar.value() + round(low))
                elif high > end:
                    bar.setValue(bar.value() + round(high - end))
        self.viewport().update()

    def _step(self, delta: int) -> None:
        ids = [p.id for p in self.line.events] if self.line else []
        if ids:
            i = ids.index(self.current) + delta if self.current in ids else 0
            self.eventSelected.emit(ids[min(max(i, 0), len(ids) - 1)])

    # ----- input ------------------------------------------------------------ #

    def keyPressEvent(self, e) -> None:
        key = e.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self._step(-1 if key == Qt.Key.Key_Left else 1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.current in self._shown:
            self.eventActivated.emit(self.current)
        elif key == Qt.Key.Key_Delete and self.current in self._shown:
            self.deleteRequested.emit()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(ZOOM_STEP)
        elif key == Qt.Key.Key_Minus:
            self.zoom(1 / ZOOM_STEP)
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e) -> None:
        turn = e.angleDelta()
        if abs(turn.x()) > abs(turn.y()) or e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - (turn.x() or turn.y()))
        elif turn.y():
            # A touchpad sends many small turns; a mouse wheel's notch is 120.
            self.zoom(ZOOM_STEP ** (turn.y() / 120), e.position().x())
        e.accept()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
            self._pressed = self.event_at(self._press, click=True)
            self._grab = QPoint(self.horizontalScrollBar().value(),
                                self.verticalScrollBar().value())
            self._panning = False

    def mouseMoveEvent(self, e) -> None:
        pos = e.position().toPoint()
        if self._press is None:
            over = self.event_at(pos) is not None
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over
                                      else Qt.CursorShape.OpenHandCursor)
            return
        moved = pos - self._press
        if self._panning or moved.manhattanLength() >= QApplication.startDragDistance():
            self._panning = True
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self.horizontalScrollBar().setValue(self._grab.x() - moved.x())
            self.verticalScrollBar().setValue(self._grab.y() - moved.y())

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        self._press = None
        if self._panning:
            self._pressed = None
        elif self._pressed is not None:
            self.eventSelected.emit(self._pressed)
        self.mouseMoveEvent(e)  # the cursor

    def mouseDoubleClickEvent(self, e) -> None:
        # The first click may have scrolled, so open what it was on, not what's here now.
        if e.button() == Qt.MouseButton.LeftButton and self._pressed is not None:
            self.eventActivated.emit(self._pressed)

    def contextMenuEvent(self, e) -> None:
        if (hit := self.event_at(e.pos())) is not None:
            self.eventSelected.emit(hit)
            self.menuRequested.emit(e.globalPos())

    def viewportEvent(self, e) -> bool:
        if e.type() == e.Type.ToolTip:
            hit = self.event_at(e.pos())
            QToolTip.showText(e.globalPos(), self._shown[hit].tip if hit is not None else "",
                              self.viewport())
            return True
        return super().viewportEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.relayout()

    # ----- drawing ----------------------------------------------------------- #

    def paintEvent(self, _event) -> None:
        t = theme.current()
        p = QPainter(self.viewport())
        area = self.viewport().rect()
        p.fillRect(area, QColor(t.base))
        if self.line is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        o, line = self.origin(), self.line
        plot = QRect(0, 0, area.width(), area.height() - RULER)
        marks = ticks(line, -o.x(), -o.x() + area.width(), to_wall, from_wall)
        _title, detail_font = self._fonts()

        p.setClipRect(plot)
        p.setPen(QPen(QColor(t.border), 1))
        for m in marks:
            p.drawLine(QPointF(o.x() + m.x, 0), QPointF(o.x() + m.x, plot.bottom()))
        self._paint_line(p, o, t, detail_font)
        visible = [e for e in line.events
                   if -MARKER <= o.x() + e.x + e.width and o.x() + e.x <= area.width() + MARKER]
        for e in visible:  # all poles first: labels may cover them, never the reverse
            pen = QPen(QColor(self._shown[e.id].color), 1.5)
            p.setPen(pen)
            edge = e.top + LABEL_HEIGHT if e.above else e.top
            p.drawLine(o + QPointF(e.x, 0), o + QPointF(e.x, edge))
        for e in visible:
            self._paint_label(p, e, t)
        for e in sorted(visible, key=lambda e: e.id == self.current):
            self._paint_marker(p, o + QPointF(e.x, 0), e.id, t)
        self._paint_ruler(p, area, o, marks, t, detail_font)

    def _paint_line(self, p: QPainter, o: QPointF, t: theme.Theme, font: QFont) -> None:
        line, muted = self.line, QColor(t.muted)
        solid, dashed = QPen(muted, 2), QPen(muted, 2, Qt.PenStyle.DashLine)
        end = line.segments[-1].x1 + 12
        split = line.now_x if line.now_x is not None else end
        for x0, x1, pen in ((line.segments[0].x0 - 12, split, solid), (split, end, dashed)):
            if x1 > x0:
                p.setPen(pen)
                p.drawLine(o + QPointF(max(x0, -o.x() - 20), 0),
                           o + QPointF(min(x1, -o.x() + self.viewport().width() + 20), 0))
        p.setFont(font)
        for a, b in line.breaks():
            mid = o.x() + (a.x1 + b.x0) / 2
            if not -100 < mid < self.viewport().width() + 100:
                continue
            p.fillRect(QRectF(mid - 7, o.y() - 8, 14, 16), QColor(t.base))
            p.setPen(solid)
            for dx in (-5, 3):
                p.drawLine(QPointF(mid + dx - 3, o.y() + 8), QPointF(mid + dx + 3, o.y() - 8))
            p.setPen(muted)
            p.drawText(QRectF(mid - 48, o.y() + 8, 96, 16), Qt.AlignmentFlag.AlignCenter,
                       gap_text(b.start - a.end))
        if line.now_x is not None:
            p.setPen(QPen(QColor(t.accent), 1.5))
            x = o.x() + line.now_x
            p.drawLine(QPointF(x, 0), QPointF(x, self.viewport().height()))

    def _paint_label(self, p: QPainter, e: PlacedEvent, t: theme.Theme) -> None:
        r, s = self._rect(e), self._shown[e.id]
        chosen = e.id == self.current
        p.setPen(QPen(QColor(t.accent if chosen else t.border), 2 if chosen else 1))
        p.setBrush(QColor(t.card))
        p.drawRoundedRect(r, 3, 3)
        p.fillRect(QRectF(r.left() - 1, r.top(), 3, r.height()), QColor(s.color))
        title, detail = self._fonts()
        title.setItalic(s.upcoming)
        inner = r.adjusted(PAD, 2, 0, -2)
        p.setFont(title)
        p.setPen(QColor(t.text))
        p.drawText(inner, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, s.title)
        p.setFont(detail)
        p.setPen(QColor(t.muted))
        p.drawText(inner, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, s.detail)

    def _paint_marker(self, p: QPainter, at: QPointF, event_id: int, t: theme.Theme) -> None:
        s = self._shown[event_id]
        if event_id == self.current:
            p.setPen(QPen(QColor(t.accent), 2))
            p.setBrush(QColor(t.base))
            p.drawEllipse(at, MARKER + 3, MARKER + 3)
        # Upcoming: hollow, in the category's color.
        p.setPen(QPen(QColor(s.color), 2.5) if s.upcoming else QPen(QColor(t.base), 1))
        p.setBrush(QColor(t.base) if s.upcoming else QColor(s.color))
        p.drawEllipse(at, MARKER - s.upcoming, MARKER - s.upcoming)

    def _paint_ruler(self, p: QPainter, area: QRect, o: QPointF, marks, t: theme.Theme,
                     font: QFont) -> None:
        strip = QRect(0, area.height() - RULER, area.width(), RULER)
        p.setClipRect(area)
        p.fillRect(strip, QColor(t.alt_base))
        p.setPen(QColor(t.border))
        p.drawLine(strip.topLeft(), strip.topRight())
        p.setFont(font)
        center = Qt.AlignmentFlag.AlignCenter
        now = o.x() + self.line.now_x if self.line.now_x is not None else None
        for m in ruler_texts(marks, self.line.now_x):
            x = o.x() + m.x
            p.setPen(QColor(t.text))
            p.drawText(QRectF(x - 43, strip.top() + 2, 86, 15), center, m.text)
            p.setPen(QColor(t.muted))
            p.drawText(QRectF(x - 43, strip.top() + 17, 86, 15), center, m.context)
        if now is not None:
            box = QRectF(now - 17, strip.top() + 2, 34, 15)
            p.fillRect(box, QColor(t.accent))
            p.setPen(QColor("#ffffff"))
            p.drawText(box, center, "now")
