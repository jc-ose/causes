"""Offers to record evidence after a level change or a task closure (spec §4). No Qt.

An offer carries the pre-filled entry. `ProjectDocument` decides when one appears and
goes away; `views/evidence_bar.py` shows it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from causes.domain import Task

_SPECIAL = re.compile(r"([\\`*_\[\]<>|~&])")
_BLOCK_START = re.compile(r"^([#+=:-])")  # heading, list, underline, rule or table
_LIST_NUMBER = re.compile(r"^(\d+)([.)])")
_NBSP = "\u00a0"  # Markdown drops ordinary leading spaces, or reads them as code


@dataclass(frozen=True)
class EvidenceOffer:
    message: str
    title: str
    body: str
    bone_ids: tuple[int, ...]  # causes that may receive the entry
    level_id: int | None = None  # the level that was chosen, or…
    task_id: int | None = None  # …the task that was closed


def level_offer(old: str, new: str, bone_id: int, level_id: int) -> EvidenceOffer:
    title = f"Level changed: {old} → {new}"
    body = f"**Level:** {escape_inline(old)} → {escape_inline(new)}\n\n## Details\n\n"
    return EvidenceOffer(title, title, body, (bone_id,), level_id=level_id)


def task_offer(task: Task, closed: str, causes: Sequence[int],
               linked: Iterable[int]) -> EvidenceOffer:
    """`closed` is the closing time as shown; `linked` are all the task's bones."""
    title = f"Task closed: {task.title}"
    cells = (closed, escape_inline(task.assignee or "") or "—", task.due_date or "—",
             "Yes" if task.critical else "No", ", ".join(f"[[bone:{b}]]" for b in linked))
    parts = [f"[[task:{task.id}]]",
             "| Closed | Assignee | Due | Critical | Bones |\n"
             "|---|---|---|---|---|\n"
             f"| {' | '.join(cells)} |"]
    if task.notes.strip():
        parts.append(quote_plain(task.notes))
    parts.append("## Details\n\n")
    return EvidenceOffer(title, title, "\n\n".join(parts), tuple(causes), task_id=task.id)


def escape_inline(text: str) -> str:
    """Plain text on one line of Markdown, shown exactly as typed (table cells too)."""
    return _SPECIAL.sub(r"\\\1", " ".join(text.split()))


def quote_plain(text: str) -> str:
    """Plain text as a Markdown quote that shows it as typed, line breaks included.

    Nothing in it takes effect: no formatting, links, or `[[task:new]]` lines that
    would create tasks when the entry is saved.
    """
    lines = [line.expandtabs(4).rstrip() for line in text.strip("\n").splitlines()]
    quoted = []
    for i, line in enumerate(lines):
        if not line:
            quoted.append(">")
            continue
        content = line.lstrip()
        indent = _NBSP * (len(line) - len(content))
        content = _SPECIAL.sub(r"\\\1", content)
        content = _BLOCK_START.sub(r"\\\1", content)
        content = _LIST_NUMBER.sub(r"\1\\\2", content)
        line_break = "\\" if any(lines[i + 1:i + 2]) else ""  # not before a blank or the end
        quoted.append(f"> {indent}{content}{line_break}")
    return "\n".join(quoted)
