"""The Events view as a timeline: `causes.layout.event_timeline` drawn and made clickable."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QFrame, QToolTip

from causes import theme
from causes.document import ProjectDocument
from causes.layout.event_timeline import EventBox, EventTimeline, PlacedEvent, scale_limits
from causes.views.event_art import MARKER, RULER, EventArt, Flag

ZOOM_STEP = 1.25


class EventTimelineView(QAbstractScrollArea):
    eventSelected = Signal(int)
    eventActivated = Signal(int)
    deleteRequested = Signal()
    menuRequested = Signal(QPoint)  # global position; the event under it is selected

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.doc: ProjectDocument | None = None
        self.art = EventArt(None, [], self.font())
        self.current: int | None = None
        # As on the diagram: stay fitted until zoomed by hand; Fit turns it back on.
        self.auto_fit = True
        self._scale = 1.0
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

    # What's drawn: the flags, and where they are.
    @property
    def line(self) -> EventTimeline | None:
        return self.art.line

    @property
    def _boxes(self) -> list[EventBox]:
        return self.art.boxes

    @property
    def _shown(self) -> dict[int, Flag]:
        return self.art.flags

    @property
    def _now(self) -> float | None:
        return self.art.now

    def set_events(self, doc: ProjectDocument | None, event_ids: list[int]) -> None:
        """Show these events of `doc`, keeping the zoom unless it's fitted."""
        self.doc = doc
        was, line = {b.id: b.at for b in self._boxes}, self.line
        self.art = EventArt(doc, event_ids, self.font())
        self.art.line = line  # until placed again: it says which time is in the middle
        self.relayout()
        if any(b.id == self.current and was.get(b.id, b.at) != b.at for b in self._boxes):
            self.set_current(self.current)  # its time changed: follow it

    def _gap(self) -> float | None:
        return self.doc.project.event_gap_hours * 3600.0 or None

    def fit_width(self) -> int:
        """How wide the fitted timeline is: the view, or the project's limit if less."""
        width, limit = self.viewport().width(), self.doc.project.event_max_width
        return min(width, limit) if limit else width

    def _spare(self) -> float:
        """Empty space left of a timeline that is narrower than the view: it's centered."""
        used = max(self.line.width, self.fit_width())
        return max(0.0, (self.viewport().width() - used) / 2)

    def _left(self) -> float:
        """Where x = 0 on the line is, in the viewport."""
        return self._spare() - self.horizontalScrollBar().value()

    def relayout(self) -> None:
        """Place everything again, keeping the time in the middle where it is."""
        half = self.viewport().width() / 2
        middle = None
        if self.line is not None and not self.auto_fit:
            middle = self.line.time_at(half - self._left())
        if not self._boxes:
            self.art.line = None
        else:
            fit, highest = scale_limits(self._boxes, self._gap(), self._now,
                                        self.fit_width())
            self._scale = fit if self.auto_fit else min(max(self._scale, fit), highest)
            self.art.place(self._gap(), self._scale, self.fit_width())
        self._update_scrollbars()
        if middle is not None and self.line is not None:
            self.horizontalScrollBar().setValue(
                round(self.line.x_at(middle) + self._spare() - half))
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
        """Where (0, 0) on the line is, in the viewport."""
        free = self.viewport().height() - RULER
        height = self.line.above + self.line.below + 24
        y = self.line.above + 12 - self.verticalScrollBar().value()
        if height < free:
            y = self.line.above + 12 + (free - height) / 2
        return QPointF(self._left(), y)

    def label_rect(self, event_id: int) -> QRectF:
        """An event's label, in the viewport."""
        p = next(p for p in self.line.events if p.id == event_id)
        return self._rect(p)

    def _rect(self, p: PlacedEvent) -> QRectF:
        o = self.origin()
        return QRectF(o.x() + p.x, o.y() + p.top, p.width, p.height)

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
        time = self.line.time_at(at_x - self._left())
        self.auto_fit = False
        self._scale *= factor
        self.relayout()
        self.horizontalScrollBar().setValue(
            round(self.line.x_at(time) + self._spare() - at_x))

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
        if self.line is not None:
            self.art.paint(p, area, self.origin(), t, self.current)
