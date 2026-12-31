"""Drawing the event timeline, for the screen and for exports alike.

`EventArt` holds what to draw: each event's flag, wrapped and measured, and the placed
timeline. `paint` draws it with any painter, at any origin, in any theme.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, replace
from datetime import date

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QTextLayout, QTextOption

from causes import theme
from causes.document import ProjectDocument
from causes.event_time import event_time, from_wall, seconds, to_wall, zone_label
from causes.layout.event_timeline import (
    LABEL_HEIGHT,
    EventBox,
    EventTimeline,
    PlacedEvent,
    Tick,
    break_width,
    gap_text,
    layout_events,
    ticks,
)
from causes.markdown_render import summary_line

FLAG_MAX = 190  # px wide; longer text wraps
RULER = 34  # the strip of dates along the bottom
MARKER = 6.0  # radius
DATE_WIDTH = 74  # px for "2026-11-02" on the strip
PAD = 7
ROOM = FLAG_MAX - 2 * PAD  # for text
TOP_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop


@dataclass
class Flag:
    title: str  # broken into lines, as is the detail
    detail: str
    color: str
    upcoming: bool
    tip: str
    title_height: float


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
    # Dates too close together to write in full: "Nov 2" for 2026-11-02.
    dated = [i for i, m in enumerate(out) if len(m.context) == 10]
    close = {i for a, b in zip(dated, dated[1:], strict=False)
             if out[b].x - out[a].x < DATE_WIDTH for i in (a, b)}
    for i in close:
        day = date.fromisoformat(out[i].context)
        out[i] = replace(out[i], context=f"{day:%b} {day.day}")
    return out


def wrapped(font: QFont, text: str) -> str:
    """`text` with line breaks so that it fits a flag: between words, or inside one that is
    too long for a line, such as a part number."""
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    # Positions count UTF-16 units, so slice that: an emoji is one character but two units.
    raw, lines = text.encode("utf-16-le"), []
    layout.beginLayout()
    while (line := layout.createLine()).isValid():
        line.setLineWidth(ROOM)
        start = line.textStart()
        part = raw[2 * start:2 * (start + line.textLength())]
        lines.append(part.decode("utf-16-le", "replace").rstrip())
    layout.endLayout()
    return "\n".join(lines)


class EventArt:
    def __init__(self, doc: ProjectDocument | None, event_ids: list[int], font: QFont) -> None:
        self.line: EventTimeline | None = None
        self.boxes: list[EventBox] = []
        self.flags: dict[int, Flag] = {}
        self.title_font, self.detail_font = QFont(font), QFont(font)
        self.title_font.setBold(True)
        self.detail_font.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        self.upcoming_font = QFont(self.title_font)
        self.upcoming_font.setItalic(True)
        self.zone = doc.project.event_time_zone if doc else ""
        for i in event_ids:
            event, category = doc.events[i], doc.event_category(i)
            upcoming = doc.is_event_upcoming(i)
            detail = f"{event_time(event.happened_at, self.zone)} · {category.name}"
            tip = [event.title, detail + " · upcoming" * upcoming,
                   summary_line(event.description)]
            tip = "<br>".join(html.escape(part) for part in tip if part)
            title_font = self.upcoming_font if upcoming else self.title_font
            title, detail = wrapped(title_font, event.title), wrapped(self.detail_font, detail)
            a = QFontMetricsF(title_font).size(0, title)
            b = QFontMetricsF(self.detail_font).size(0, detail)
            self.flags[i] = Flag(title, detail, category.color, upcoming, tip, a.height())
            self.boxes.append(EventBox(
                i, seconds(event.happened_at),
                min(max(a.width(), b.width()) + 2 * PAD, FLAG_MAX),
                max(a.height() + b.height() + 4, LABEL_HEIGHT)))
        self.any_upcoming = any(f.upcoming for f in self.flags.values())
        self.now = (seconds(doc.now()) if self.any_upcoming and doc.project.show_now
                    else None)

    def place(self, gap: float | None, scale: float, width: float) -> None:
        """`width`: what the timeline would fit in, which says how wide breaks are."""
        self.line = layout_events(self.boxes, gap, scale, self.now,
                                  break_width(self.boxes, gap, self.now, width))

    # ----- drawing ----------------------------------------------------------- #

    def paint(self, p: QPainter, area: QRect, o: QPointF, t: theme.Theme,
              current: int | None = None, clip: bool = True) -> None:
        """Draw what falls within `area`, which starts at (0, 0), with time 0 at `o`.

        Without `clip`, the caller has made `area` big enough for everything.
        """
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        line = self.line
        plot = QRect(0, 0, area.width(), area.height() - RULER)
        marks = ticks(line, -o.x(), -o.x() + area.width(),
                      lambda secs: to_wall(secs, self.zone),
                      lambda wall: from_wall(wall, self.zone))
        if clip:
            p.setClipRect(plot)
        p.setPen(QPen(QColor(t.border), 1))
        for m in marks:
            p.drawLine(QPointF(o.x() + m.x, 0), QPointF(o.x() + m.x, plot.bottom()))
        self._paint_line(p, area, o, t)
        visible = [e for e in line.events
                   if -MARKER <= o.x() + e.x + e.width and o.x() + e.x <= area.width() + MARKER]
        for e in visible:  # all poles first: labels may cover them, never the reverse
            p.setPen(QPen(QColor(self.flags[e.id].color), 1.5))
            edge = e.top + e.height if e.above else e.top
            p.drawLine(o + QPointF(e.x, 0), o + QPointF(e.x, edge))
        for e in visible:
            self._paint_flag(p, o, e, t, e.id == current)
        for e in sorted(visible, key=lambda e: e.id == current):
            self._paint_marker(p, o + QPointF(e.x, 0), self.flags[e.id], t, e.id == current)
        if clip:
            p.setClipRect(area)
        self._paint_ruler(p, area, o, marks, t)

    def _paint_line(self, p: QPainter, area: QRect, o: QPointF, t: theme.Theme) -> None:
        line, muted = self.line, QColor(t.muted)
        solid, dashed = QPen(muted, 2), QPen(muted, 2, Qt.PenStyle.DashLine)
        end = line.segments[-1].x1 + 12
        split = line.now_x if line.now_x is not None else end
        for x0, x1, pen in ((line.segments[0].x0 - 12, split, solid), (split, end, dashed)):
            if x1 > x0:
                p.setPen(pen)
                p.drawLine(o + QPointF(max(x0, -o.x() - 20), 0),
                           o + QPointF(min(x1, -o.x() + area.width() + 20), 0))
        p.setFont(self.detail_font)
        for a, b in line.breaks():
            mid = o.x() + (a.x1 + b.x0) / 2
            if not -100 < mid < area.width() + 100:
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
            p.drawLine(QPointF(x, 0), QPointF(x, area.height() - RULER))

    def _paint_flag(self, p: QPainter, o: QPointF, e: PlacedEvent, t: theme.Theme,
                    chosen: bool) -> None:
        r, f = QRectF(o.x() + e.x, o.y() + e.top, e.width, e.height), self.flags[e.id]
        p.setPen(QPen(QColor(t.accent if chosen else t.border), 2 if chosen else 1))
        p.setBrush(QColor(t.card))
        p.drawRoundedRect(r, 3, 3)
        p.fillRect(QRectF(r.left() - 1, r.top(), 3, r.height()), QColor(f.color))
        p.setFont(self.upcoming_font if f.upcoming else self.title_font)
        p.setPen(QColor(t.text))
        p.drawText(QRectF(r.left() + PAD, r.top() + 2, ROOM, f.title_height), TOP_LEFT, f.title)
        p.setFont(self.detail_font)
        p.setPen(QColor(t.muted))
        top = r.top() + 2 + f.title_height
        p.drawText(QRectF(r.left() + PAD, top, ROOM, r.bottom() - top), TOP_LEFT, f.detail)

    def _paint_marker(self, p: QPainter, at: QPointF, f: Flag, t: theme.Theme,
                      chosen: bool) -> None:
        if chosen:
            p.setPen(QPen(QColor(t.accent), 2))
            p.setBrush(QColor(t.base))
            p.drawEllipse(at, MARKER + 3, MARKER + 3)
        # Upcoming: hollow, in the category's color.
        p.setPen(QPen(QColor(f.color), 2.5) if f.upcoming else QPen(QColor(t.base), 1))
        p.setBrush(QColor(t.base) if f.upcoming else QColor(f.color))
        p.drawEllipse(at, MARKER - f.upcoming, MARKER - f.upcoming)

    def _paint_ruler(self, p: QPainter, area: QRect, o: QPointF, marks: list[Tick],
                     t: theme.Theme) -> None:
        strip = QRect(0, area.height() - RULER, area.width(), RULER)
        p.fillRect(strip, QColor(t.alt_base))
        p.setPen(QColor(t.border))
        p.drawLine(strip.topLeft(), strip.topRight())
        p.setFont(self.detail_font)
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
        if self.zone:  # last, at the right: over any date that has scrolled there
            fm = QFontMetricsF(self.detail_font)
            name = fm.elidedText(zone_label(self.zone), Qt.TextElideMode.ElideRight, 140)
            width = max(fm.horizontalAdvance(name), fm.horizontalAdvance("Times in")) + 16
            left = area.width() - width
            p.fillRect(QRectF(left, strip.top() + 1, width, RULER - 1), QColor(t.alt_base))
            p.setPen(QColor(t.muted))
            for dy, text in ((2, "Times in"), (17, name)):
                p.drawText(QRectF(left, strip.top() + dy, width - 8, 15),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
