"""Where everything goes on the event timeline. Pure Python, no Qt.

Time runs left to right and is true to scale, except that a stretch longer than `gap` with
no events shrinks to a fixed-width break. Zooming changes the scale (pixels per second),
never the size of the text, so the layout is redone at each zoom level.

Labels hang from their marker like flags on a pole: the pole is the label's left edge and
the text runs to the right. They alternate above and below the line and take the row
nearest to it that is free. A row is as tall as its tallest label. All times are seconds
since 1970 (UTC); y is 0 on the line and grows downwards.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

BREAK_WIDTH = 96.0
MIN_BREAK_WIDTH = 60.0  # when there are too many to fit; still holds "10 days"
MARGIN = 44.0  # room for a date centered under the first event
LABEL_HEIGHT = 34.0  # with a title of one line; longer ones make it taller
LABEL_GAP = 8.0  # between labels, both ways
FIRST_ROW = 26.0  # from the line to the nearest label; break lengths are written in here
MAX_SCALE = 2.0  # px per second: two minutes apart is 240 px
MAX_WIDTH = 5e7  # keeps scroll positions within what Qt can hold
TICK_SPACING = 86.0


@dataclass(frozen=True)
class EventBox:
    """An event to place: its time and how big its label is."""

    id: int
    at: float
    width: float
    height: float = LABEL_HEIGHT


@dataclass(frozen=True)
class PlacedEvent:
    id: int
    x: float  # marker, pole and the label's left edge
    top: float
    width: float
    height: float
    row: int
    above: bool


@dataclass(frozen=True)
class Segment:
    """A stretch drawn to scale."""

    start: float
    end: float
    x0: float
    x1: float


@dataclass(frozen=True)
class EventTimeline:
    events: list[PlacedEvent]
    segments: list[Segment]
    now_x: float | None
    width: float
    above: float  # how far labels reach from the line
    below: float
    scale: float

    def breaks(self) -> list[tuple[Segment, Segment]]:
        return list(zip(self.segments, self.segments[1:], strict=False))

    def x_at(self, t: float) -> float:
        i = max(0, bisect_right([s.start for s in self.segments], t) - 1)
        seg = self.segments[i]
        if t <= seg.end or i + 1 == len(self.segments):
            return seg.x0 + (t - seg.start) * self.scale
        after = self.segments[i + 1]
        return seg.x1 + (t - seg.end) / (after.start - seg.end) * (after.x0 - seg.x1)

    def time_at(self, x: float) -> float:
        i = max(0, bisect_right([s.x0 for s in self.segments], x) - 1)
        seg = self.segments[i]
        if x <= seg.x1 or i + 1 == len(self.segments):
            return seg.start + (x - seg.x0) / self.scale
        after = self.segments[i + 1]
        return seg.end + (x - seg.x1) / (after.x0 - seg.x1) * (after.start - seg.end)


def _spans(events: Sequence[EventBox], gap: float | None,
           now: float | None) -> list[tuple[float, float]]:
    """Stretches of time to draw to scale. `now` counts as a point, so it's always on one."""
    times = sorted({e.at for e in events} | ({now} if now is not None else set()))
    spans = [[times[0], times[0]]]
    for t in times[1:]:
        if gap and t - spans[-1][1] > gap:
            spans.append([t, t])
        else:
            spans[-1][1] = t
    return [(a, b) for a, b in spans]


def _room(events: Sequence[EventBox], width: float) -> float:
    """What the margins, and labels that run past the last marker, leave of `width`."""
    return width - 2 * MARGIN - max(e.width for e in events)


def break_width(events: Sequence[EventBox], gap: float | None, now: float | None,
                width: float) -> float:
    """How wide to draw breaks so that everything fits in `width`: narrower if there are many."""
    n = len(_spans(events, gap, now))
    if n == 1:
        return BREAK_WIDTH
    return min(max((_room(events, width) - 40.0 * n) / (n - 1), MIN_BREAK_WIDTH), BREAK_WIDTH)


def scale_limits(events: Sequence[EventBox], gap: float | None, now: float | None,
                 width: float) -> tuple[float, float]:
    """(fit, max): the scale that shows every event in `width`, and the closest zoom.

    With a great many breaks nothing fits; then the to-scale parts still get a little room.
    """
    spans = _spans(events, gap, now)
    seconds = sum(b - a for a, b in spans)
    if not seconds:
        return MAX_SCALE, MAX_SCALE
    room = _room(events, width) - break_width(events, gap, now, width) * (len(spans) - 1)
    room = max(room, 10.0 * sum(b > a for a, b in spans))
    highest = min(MAX_SCALE, MAX_WIDTH / seconds)
    return min(room / seconds, highest), highest


def layout_events(events: Sequence[EventBox], gap: float | None, scale: float,
                  now: float | None = None, break_px: float = BREAK_WIDTH) -> EventTimeline:
    """`events` must not be empty. `gap` None: never break."""
    segments, x = [], MARGIN
    for start, end in _spans(events, gap, now):
        segments.append(Segment(start, end, x, x + (end - start) * scale))
        x = segments[-1].x1 + break_px
    line = EventTimeline([], segments, None, 0, 0, 0, scale)
    ordered = [(line.x_at(e.at), e) for e in sorted(events, key=lambda e: (e.at, e.id))]
    placed, reach = [], [0.0, 0.0]
    for above in (True, False):
        side = ordered[0 if above else 1::2]
        rows = _rows([(x, e.width) for x, e in side])
        heights = [0.0] * (max(rows, default=-1) + 1)
        for (_x, e), row in zip(side, rows, strict=True):
            heights[row] = max(heights[row], e.height)
        offsets = [FIRST_ROW]  # by row: from the line to its nearest edge
        for height in heights:
            offsets.append(offsets[-1] + height + LABEL_GAP)
        for (x, e), row in zip(side, rows, strict=True):
            offset = offsets[row]
            reach[not above] = max(reach[not above], offset + e.height)
            placed.append(PlacedEvent(e.id, x, -offset - e.height if above else offset,
                                      e.width, e.height, row, above))
    placed.sort(key=lambda p: (p.x, p.id))
    right = max(segments[-1].x1, *(p.x + p.width for p in placed)) + MARGIN
    return EventTimeline(placed, segments, line.x_at(now) if now is not None else None, right,
                         reach[0], reach[1], scale)


def _rows(side: list[tuple[float, float]]) -> list[int]:
    """A row for each (x, width), given left to right, so that no labels overlap.

    Works from the right, where a label can only run into ones already placed. Among the
    free rows it prefers the one whose label covers the fewest poles, then the nearest.
    """
    rows = [0] * len(side)
    lefts: list[float] = []  # by row: the left edge of the last label placed
    for i in range(len(side) - 1, -1, -1):
        x, width = side[i]
        free = [r for r, left in enumerate(lefts) if x + width + LABEL_GAP <= left]
        if not free:
            free = [len(lefts)]
            lefts.append(0)
        behind = []  # rows of later labels whose poles this label could cover
        for j in range(i + 1, len(side)):
            if side[j][0] >= x + width:
                break
            if side[j][0] > x:
                behind.append(rows[j])
        rows[i] = min(free, key=lambda r: (sum(b > r for b in behind), r))
        lefts[rows[i]] = x
    return rows


# --------------------------------------------------------------------------- #
# Dates along the bottom
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Tick:
    x: float
    text: str  # "08:00", "Nov 2", "Nov" or "2026"
    context: str = ""  # what the text leaves out, where it changes: the date or the year


_MIN, _HOUR, _DAY = 60, 3600, 86400
_STEPS = [(s, "s") for s in (_MIN, 2 * _MIN, 5 * _MIN, 15 * _MIN, 30 * _MIN, _HOUR, 3 * _HOUR,
                             6 * _HOUR, 12 * _HOUR)] + \
         [(d * _DAY, "d") for d in (1, 2, 7, 14)] + \
         [(m * 30 * _DAY, "m") for m in (1, 3, 6)] + \
         [(y * 365 * _DAY, "y") for y in (1, 2, 5, 10, 20, 50, 100)]


def _walk(wall: datetime, step: float, unit: str, to_wall, to_seconds):
    """(time, local time) on round values of the step, from the last at or before `wall`."""
    day = wall.replace(hour=0, minute=0, second=0, microsecond=0)
    if unit == "s" and step <= _HOUR:
        # Real time, so that an hour skipped or repeated by a clock change is too.
        t = to_seconds(day + timedelta(seconds=(wall - day).total_seconds() // step * step))
        while True:
            yield t, to_wall(t)
            t += step
    for w in _walk_wall(wall, day, step, unit):
        yield to_seconds(w), w


def _walk_wall(wall: datetime, day: datetime, step: float, unit: str):
    if unit == "s":
        t = day + timedelta(seconds=(wall - day).total_seconds() // step * step)
        while True:
            yield t
            t += timedelta(seconds=step)
    if unit == "d":
        days = round(step / _DAY)
        t = datetime.fromordinal(day.toordinal() - (day.toordinal() - 1) % days)
        while True:
            yield t
            t += timedelta(days=days)
    months = round(step / _DAY / 30) if unit == "m" else round(step / _DAY / 365) * 12
    index = (wall.year * 12 + wall.month - 1) // months * months
    while True:
        yield datetime(max(1, index // 12), index % 12 + 1, 1)
        index += months


def _tick_text(t: datetime, unit: str) -> tuple[str, str]:
    if unit == "s":
        return f"{t:%H:%M}", f"{t:%Y-%m-%d}"
    if unit == "d":
        return f"{t:%b} {t.day}", str(t.year)
    return (f"{t:%b}", str(t.year)) if unit == "m" else (str(t.year), "")


def ticks(line: EventTimeline, left: float, right: float,
          to_wall: Callable[[float], datetime],
          to_seconds: Callable[[datetime], float]) -> list[Tick]:
    """Ticks between two x positions, on round local times. A stretch too short for one
    is marked with the time it starts."""
    step, unit = next(((s, u) for s, u in _STEPS if s * line.scale >= TICK_SPACING), _STEPS[-1])
    out: list[Tick] = []
    for seg in line.segments:
        if seg.x1 < left or seg.x0 > right:
            continue
        first = len(out)
        last_context, last_x = None, seg.x0 - TICK_SPACING
        start = to_wall(max(seg.start, line.time_at(max(left, seg.x0))))
        for t, wall in _walk(start, step, unit, to_wall, to_seconds):
            x = seg.x0 + (t - seg.start) * line.scale
            if t > seg.end or x > right:
                break
            if t < seg.start or x < left or x < last_x + TICK_SPACING * 0.6:
                continue  # the last: clock changes and short months
            text, context = _tick_text(wall, unit)
            out.append(Tick(x, text, context if context != last_context else ""))
            last_context, last_x = context, x
        if len(out) == first and left <= seg.x0 <= right:
            out.append(Tick(seg.x0, *_tick_text(to_wall(seg.start), "s")))
    return out


def gap_text(seconds: float) -> str:
    """The length of a break, e.g. "12 days"."""
    for size, name in ((365.25 * _DAY, "year"), (30.44 * _DAY, "month"), (_DAY, "day"),
                       (_HOUR, "hour"), (_MIN, "minute")):
        n = seconds / size
        if n >= (2 if name in ("month", "day", "hour") else 1):
            shown = f"{n:.1f}".removesuffix(".0") if name == "year" else str(round(n))
            return f"{shown} {name}{'' if shown == '1' else 's'}"
    return "under a minute"
