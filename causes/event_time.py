"""Event times: stored in UTC, entered and shown in local time, to the minute.

Uses Qt's clock conversions rather than Python's, which can fail on Windows for dates
before 1970 (e.g. when a machine was installed).
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDate, QDateTime, Qt, QTime

DISPLAY = "yyyy-MM-dd HH:mm"


def to_local(iso: str) -> QDateTime:
    return QDateTime.fromString(iso, Qt.DateFormat.ISODateWithMs).toLocalTime()


def wall_to_utc(date: QDate, time: QTime) -> str:
    """A date and time read off a local clock, as stored, with the seconds dropped.

    A time the clocks skipped in spring becomes the one an hour later. The result can have
    seconds: some zones' offsets did, long ago.
    """
    local = QDateTime(date, QTime(time.hour(), time.minute()))
    return local.toUTC().toString("yyyy-MM-ddTHH:mm:ss") + ".000Z"


def to_utc(local: QDateTime) -> str:
    return wall_to_utc(local.date(), local.time())


def event_time(iso: str) -> str:
    return to_local(iso).toString(DISPLAY)


# For the event timeline, which works in seconds since 1970 and local clock times.

def seconds(iso: str) -> float:
    return QDateTime.fromString(iso, Qt.DateFormat.ISODateWithMs).toMSecsSinceEpoch() / 1000


def to_wall(secs: float) -> datetime:
    local = QDateTime.fromMSecsSinceEpoch(round(secs * 1000))
    d, t = local.date(), local.time()
    return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second())


def from_wall(wall: datetime) -> float:
    local = QDateTime(QDate(wall.year, wall.month, wall.day), QTime(wall.hour, wall.minute))
    return local.toMSecsSinceEpoch() / 1000
