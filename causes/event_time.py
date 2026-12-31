"""Event times: stored in UTC, entered and shown to the minute in the project's time zone.

A zone is an IANA name such as "UTC" or "Europe/London"; empty means the computer's own.

Uses Qt's clock conversions rather than Python's, which can fail on Windows for dates
before 1970 (e.g. when a machine was installed).
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache

from PySide6.QtCore import QDate, QDateTime, QLocale, Qt, QTime, QTimeZone

DISPLAY = "yyyy-MM-dd HH:mm"


@lru_cache
def _zone(name: str) -> QTimeZone:
    zone = QTimeZone(name.encode())
    # A name this computer doesn't know: UTC is at least the same everywhere.
    return zone if zone.isValid() else QTimeZone(b"UTC")


def zone_label(name: str) -> str:
    """What to call the zone; empty for the computer's own."""
    if name and not QTimeZone(name.encode()).isValid():
        return f"UTC ({name} is unknown here)"
    return name.replace("_", " ")


def zone_choices() -> list[tuple[str, str]]:
    """(name, text to search and show) of every zone that is a place."""
    now, locale = QDateTime.currentDateTimeUtc(), QLocale(QLocale.Language.English)
    out = []
    for raw in QTimeZone.availableTimeZoneIds():
        name = bytes(raw).decode()
        if "/" not in name or name.startswith(("Etc/", "SystemV/")):
            continue
        zone = QTimeZone(raw)
        ahead = zone.offsetFromUtc(now) // 60
        offset = f"UTC{'-' if ahead < 0 else '+'}{abs(ahead) // 60:02}:{abs(ahead) % 60:02}"
        long = zone.displayName(QTimeZone.TimeType.StandardTime, QTimeZone.NameType.LongName,
                                locale)
        known = f", {long}" if long and not long.startswith(("UTC", "GMT+", "GMT-")) else ""
        out.append((name, f"{zone_label(name)}  ({offset} now{known})"))
    return sorted(out)


def now_in(zone: str = "") -> QDateTime:
    now = QDateTime.currentDateTime()
    return now.toTimeZone(_zone(zone)) if zone else now


def to_local(iso: str, zone: str = "") -> QDateTime:
    """The time on the clock of `zone`."""
    utc = QDateTime.fromString(iso, Qt.DateFormat.ISODateWithMs)
    return utc.toTimeZone(_zone(zone)) if zone else utc.toLocalTime()


def _on_clock(date: QDate, time: QTime, zone: str) -> QDateTime:
    return QDateTime(date, time, _zone(zone)) if zone else QDateTime(date, time)


def wall_to_utc(date: QDate, time: QTime, zone: str = "") -> str:
    """A date and time read off the clock of `zone`, as stored, with the seconds dropped.

    A time the clocks skipped in spring becomes the one an hour later. The result can have
    seconds: some zones' offsets did, long ago.
    """
    local = _on_clock(date, QTime(time.hour(), time.minute()), zone)
    return local.toUTC().toString("yyyy-MM-ddTHH:mm:ss") + ".000Z"


def to_utc(local: QDateTime, zone: str = "") -> str:
    return wall_to_utc(local.date(), local.time(), zone)


def event_time(iso: str, zone: str = "") -> str:
    return to_local(iso, zone).toString(DISPLAY)


def named_event_time(iso: str, zone: str = "") -> str:
    """With the zone's name, for where nothing nearby says it."""
    return event_time(iso, zone) + (f" {zone_label(zone)}" if zone else "")


# For the event timeline, which works in seconds since 1970 and clock times.

def seconds(iso: str) -> float:
    return QDateTime.fromString(iso, Qt.DateFormat.ISODateWithMs).toMSecsSinceEpoch() / 1000


def to_wall(secs: float, zone: str = "") -> datetime:
    ms = round(secs * 1000)
    local = (QDateTime.fromMSecsSinceEpoch(ms, _zone(zone)) if zone
             else QDateTime.fromMSecsSinceEpoch(ms))
    d, t = local.date(), local.time()
    return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second())


def from_wall(wall: datetime, zone: str = "") -> float:
    local = _on_clock(QDate(wall.year, wall.month, wall.day), QTime(wall.hour, wall.minute), zone)
    return local.toMSecsSinceEpoch() / 1000
