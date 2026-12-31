"""Reading typed or pasted lists for *Bulk add…*: causes, tasks and events. No Qt.

Nothing here touches the project. Each reader returns one `Line` per non-blank line, in
order, and the dialog shows them before anything is added. A reader never guesses past what
it can show: a line it can't read keeps its reason in `error`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

ORDERS = {"mdy": "month/day/year", "dmy": "day/month/year"}
YEARS = range(1900, 3000)  # what the event editor allows


@dataclass(frozen=True)
class Line:
    number: int  # of the line in the text, from 0
    title: str = ""
    depth: int = 0  # causes: 0 goes directly under the chosen parent
    done: bool = False  # tasks
    when: datetime | None = None  # events: a time on the project's clock, or UTC if `utc`
    utc: bool = False
    timed: bool = True  # events: whether a time was given
    error: str | None = None


# =========================================================================== #
# Shared
# =========================================================================== #

_BULLET = re.compile(r"([-*+\uf0b7\uf0a7•◦▪▫‣·●○■□–—])\s+")
_HAND = "-*+–—"  # bullets people type; the others come from an editor's list button
_RULE = re.compile(r"[-*+\uf0b7\uf0a7•◦▪▫‣·●○■□–—_=\s]*")  # a bullet with no text, or a drawn line
_NUMBER = re.compile(r"\(?(\d{1,3}(?:\.\d{1,3})*)([.)]?)\s+(?=\S)")
_LETTER = re.compile(r"\(?[A-Za-z]\)\s+(?=\S)")
_CHECKBOX = re.compile(r"\[( |x|X)?\]\s*")


def _lines(text: str) -> list[tuple[int, int, str]]:
    """(line number, indent, text) for each line that says something."""
    out = []
    for n, raw in enumerate(text.split("\n")):
        raw = re.sub("[\u200b\u2060\ufeff\r]", "", raw).replace("\u00a0", " ")
        # What Word's deeper bullets and lettered items turn into.
        raw = re.sub(r"^(\s*)o\t", r"\1◦ ", raw)
        raw = re.sub(r"^(\s*)§\t", r"\1▪ ", raw)
        raw = re.sub(r"^(\s*)\(?[A-Za-z]{1,4}[.)]\t", r"\1", raw).expandtabs(4)
        body = raw.strip()
        if not _RULE.fullmatch(body):
            out.append((n, len(raw) - len(raw.lstrip()), body))
    return out


def _tidy(title: str) -> str:
    return " ".join(title.split())


# =========================================================================== #
# Causes
# =========================================================================== #


def read_causes(text: str) -> list[Line]:
    """An indented list. Deeper than the line above means a sub-cause of it."""
    lines, outline = _own_outline(_lines(text))
    split = []
    bullets = []
    for n, indent, body in lines:
        if m := _BULLET.match(body):
            body = body[m.end():]
        bullets.append(m[1] if m else "-")
        split.append((n, indent, body, _NUMBER.match(body)))
    if len({indent for _, indent, _, _ in split}) == 1 and not set(bullets) & set(_HAND):
        # Word leaves the indents out, but uses another bullet for each level.
        levels = list(dict.fromkeys(bullets))
        split = [(n, levels.index(b), body, m)
                 for (n, _, body, m), b in zip(split, bullets, strict=True)]
    numbered = outline or _is_numbered(split)
    # A numbered list without indents: 1.2.3 is still below 1.2.
    by_number = numbered and len({indent for _, indent, _, _ in split}) == 1
    out: list[Line] = []
    open_: list[int] = []  # the indents of the lines this one could be below
    for n, indent, body, m in split:
        place = m[1].count(".") if by_number and m else indent
        while open_ and open_[-1] >= place:
            open_.pop()
        if m and (numbered or m[2] or m[1].count(".") > 1):
            body = body[m.end():]
        else:
            body = _LETTER.sub("", body, count=1) if _LETTER.match(body) else body
        if outline:  # its level and status
            body = body.rpartition(" — ")[0] or body
        out.append(Line(n, _tidy(body), len(open_)))
        open_.append(place)
    return out


def _own_outline(lines: list) -> tuple[list, bool]:
    """Drop the project name and problem from the app's own *Copy outline* text."""
    first = next((i for i, (_, _, body) in enumerate(lines) if re.match(r"- \d+ ", body)), None)
    if first not in (1, 2) or lines[first][0] <= lines[first - 1][0] + 1 or \
            (first == 2 and not lines[1][2].startswith("Problem: ")) or \
            not all(re.match(r"- \d+(\.\d+)* ", body) for _, _, body in lines[first:]):
        return lines, False
    return lines[first:], True


def _is_numbered(split: list) -> bool:
    """Whether numbers like "1.2" at the start are numbering, not part of the text
    ("1.5 bar too low"): every line has one, and they count up like an outline."""
    if len(split) < 2 or not all(m for *_, m in split):
        return False
    numbers = [[int(p) for p in m[1].split(".")] for *_, m in split]
    if not any(len(num) > 1 for num in numbers):
        return False  # "3 pumps failed", "4 valves failed"
    for a, b in zip(numbers, numbers[1:], strict=False):
        same = b[:-1] == a[:len(b) - 1] and len(b) <= len(a) and b[-1] == a[len(b) - 1] + 1
        if not same and b != [*a, 1]:
            return False
    return True


# =========================================================================== #
# Tasks
# =========================================================================== #


def read_tasks(text: str) -> list[Line]:
    """One task per line. "[x]" marks it done."""
    out = []
    for n, _, body in _lines(text):
        for marker in (_BULLET, _NUMBER, _LETTER):
            m = marker.match(body)
            if m and (marker is not _NUMBER or m[2]):
                body = body[m.end():]
        done = False
        if m := _CHECKBOX.match(body):
            done, body = (m[1] or " ") in "xX", body[m.end():]
        if body:
            out.append(Line(n, _tidy(body), done=done))
    return out


# =========================================================================== #
# Events
# =========================================================================== #

_MONTHS = {name: i for i, name in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MONTH_NAME = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
               r"aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_MONTH = rf"(?P<mon>{_MONTH_NAME})\.?"
_DAY = r"(?P<d>\d{1,2})(?:st|nd|rd|th)?"
_WEEKDAY = r"(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\.?,?\s+)?"
_DATES = [re.compile(_WEEKDAY + p, re.I) for p in (
    r"(?P<y>\d{4})(?P<sep>[-/.])(?P<m>\d{1,2})(?P=sep)(?P<d>\d{1,2})(?=T\d|\W|$)",
    r"(?P<a>\d{1,2})(?P<sep>[-/.])(?P<b>\d{1,2})(?P=sep)(?P<y>\d{4}|\d{2})(?!\w)",
    rf"{_DAY}[-\s]+{_MONTH},?[-\s]+(?P<y>\d{{4}})(?!\w)",
    rf"{_MONTH}\s+{_DAY},?\s+(?P<y>\d{{4}})(?!\w)")]
_TIME = re.compile(
    r"(?P<iso>T)?(?P<h>\d{1,2})(?::(?P<min>\d{2})(?P<s>:\d{2}(?:[.,]\d+)?)?)?"
    r"(?P<half>\s*[ap](?:\.m\.|m))?(?P<zone>Z|[+-]\d{2}:?\d{2})?(?!\w|:\d)", re.I)
_NO_YEAR = re.compile(rf"{_WEEKDAY}(?:\d{{1,2}}[/.]\d{{1,2}}|\d{{1,2}}(?:st|nd|rd|th)?[-\s]+"
                      rf"{_MONTH_NAME}|{_MONTH_NAME}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?)"
                      r"(?![\w/-]|\.\d)", re.I)


def read_events(text: str, order: str = "mdy") -> list[Line]:
    """"date: title" or "date time: title" on each line. `order` reads 03/04/2026."""
    out = []
    for n, _, body in _lines(text):
        body = _BULLET.sub("", body, count=1) if _BULLET.match(body) else body
        line = _event(n, body, order)
        if line.error and (m := _NUMBER.match(body)) and m[2] and \
                _date_match(body[m.end():]):  # "1. 2026-12-03: …"
            line = _event(n, body[m.end():], order)
        out.append(line)
    return out


def _date_match(body: str) -> re.Match | None:
    return next((m for p in _DATES if (m := p.match(body))), None)


def _event(n: int, body: str, order: str) -> Line:
    def bad(why: str) -> Line:
        return Line(n, _tidy(body), error=why)

    m = _date_match(body)
    if m is None:
        return bad("The date needs a year" if _NO_YEAR.match(body)
                   else "Doesn't start with a date")
    day = _date(m, order)
    if isinstance(day, str):
        return bad(day)
    rest = body[m.end():]
    when, timed, utc = datetime(day.year, day.month, day.day), False, False
    gap = re.match(r"(?=T\d)|\s*[,:]?\s*(?:at\s+)?", rest, re.I)
    t = _TIME.match(rest, gap.end())
    if t and (t["min"] or t["half"]) and (gap.end() or t["iso"]):
        when, timed = _with_time(when, t), True
        if when is None:
            return bad(f"“{t[0].strip()}” isn't a time")
        zone, end = t["zone"], t.end()
        if zone and not (t["iso"] or t["s"]):  # "14:30-15:00 …" isn't an offset
            zone, end = None, t.start("zone")
        if zone:
            utc = True
            if zone not in "zZ":
                ahead = timedelta(hours=int(zone[1:3]), minutes=int(zone[-2:]))
                when += -ahead if zone[0] == "+" else ahead
        rest = rest[end:]
    title = _tidy(re.sub(r"^\s*[:,;|–—-]?\s*", "", rest))
    if not title:
        return bad("Needs a title after the date")
    return Line(n, title, when=when, utc=utc, timed=timed)


def _date(m: re.Match, order: str) -> date | str:
    """The date, or what's wrong with it."""
    parts = m.groupdict()
    said = m[0].strip()
    year = int(parts["y"])
    if len(parts["y"]) == 2:
        year += 2000 if year < 70 else 1900
    if parts.get("mon"):
        month, day = _MONTHS[parts["mon"][:3].lower()], int(parts["d"])
    elif parts.get("a"):
        month, day = int(parts["a"]), int(parts["b"])
        if order == "dmy":
            month, day = day, month
        if month > 12 >= day:
            return f"“{said}” isn't a date when read as {ORDERS[order]}"
    else:
        month, day = int(parts["m"]), int(parts["d"])
    try:
        found = date(year, month, day)
    except ValueError:
        return f"“{said}” isn't a date"
    return found if year in YEARS else f"The year must be {YEARS[0]} to {YEARS[-1]}"


def _with_time(when: datetime, t: re.Match) -> datetime | None:
    hour, minute = int(t["h"]), int(t["min"] or 0)
    if t["half"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if t["half"].strip()[0] in "pP" else 0)
    if hour > 23 or minute > 59:
        return None
    return when.replace(hour=hour, minute=minute)
