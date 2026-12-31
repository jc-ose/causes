"""What happened in the investigation, read from the project's history. No Qt.

`ChangeLog` turns history rows into `Change`s. A change that was undone leaves two rows,
the edit and its undo; both are dropped. (Rows from before schema v4 don't say which they
are, so there an undo looks like another change.)
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

LEVEL, STATUS, TASK = "level", "status", "task"
CHOICES = {"level": LEVEL, "status": STATUS, "task_state": TASK}  # table → kind
ENTITIES = ("bone", "task", *CHOICES)
_TASK_FIELDS = {"title", "state_id", "assignee", "due_date", "critical"}


@dataclass(frozen=True)
class Change:
    id: int  # of the history row
    at: str
    user_id: int | None
    entity: str  # "bone", "task" or a key of `CHOICES`
    entity_id: int
    action: str
    before: dict[str, Any]
    after: dict[str, Any]

    @property
    def kinds(self) -> list[str]:
        """The kinds of activity this row shows; none for, say, a renamed cause."""
        if self.entity in CHOICES:
            return [CHOICES[self.entity]] if self.action == "delete" else []
        if self.entity == "task":
            shown = self.action in ("create", "delete") or (
                self.action == "update" and _TASK_FIELDS & self.changed)
            return [TASK] if shown else []
        if self.action not in ("update", "move"):  # a move can turn a cause into a category
            return []
        return [kind for kind, keys in ((LEVEL, {"level_id", "level_pinned"}),
                                        (STATUS, {"status_id"})) if keys & self.changed]

    @property
    def changed(self) -> set[str]:
        return {k for k, v in self.after.items() if k not in self.before
                or _plain(self.before[k]) != _plain(v)}


def _plain(value: Any) -> Any:
    return int(value) if isinstance(value, bool) else value


@dataclass
class ChangeLog:
    """The changes still in effect, oldest first. Feed it rows as they are written."""

    last_id: int = 0
    names: dict[tuple[str, int], str] = field(default_factory=dict)  # last known; also deleted
    _live: dict[int, Change] = field(default_factory=dict)
    _done: dict[tuple, list[Change]] = field(default_factory=dict)
    _undone: dict[tuple, list[Change]] = field(default_factory=dict)

    def add(self, rows: Iterable[dict[str, Any]]) -> None:
        for r in rows:
            self.last_id = max(self.last_id, r["id"])
            change = Change(r["id"], r["at"], r["user_id"], r["entity"], r["entity_id"],
                            r["action"], json.loads(r["before_json"] or "null") or {},
                            json.loads(r["after_json"] or "null") or {})
            self._name(change)
            key = _key(change)
            done, undone = self._done.setdefault(key, []), self._undone.setdefault(key, [])
            if r["via"] == "undo" or (
                    # Only undo and redo restore things, so this one is known for old rows too.
                    r["via"] is None and change.action == "restore" and done
                    and done[-1].action == "delete"):
                if done:  # the edit it takes back
                    undone.append(done.pop())
                    self._live.pop(undone[-1].id, None)
            else:
                if r["via"] == "redo" and undone:
                    change = undone.pop()  # shown at the time it was first made
                done.append(change)
                if change.kinds:
                    self._live[change.id] = change

    def _name(self, c: Change) -> None:
        for values in (c.before, c.after):
            name = values.get("title") or values.get("name")
            if name:
                self.names[c.entity, c.entity_id] = name

    def deleted_choices(self) -> dict[tuple[str, int], list[tuple[int, dict[str, Any]]]]:
        """Deleted levels, statuses and task states: (table, id) → (history row, what it
        was), oldest first. An id can be used again, so there may be several."""
        out: dict[tuple[str, int], list[tuple[int, dict[str, Any]]]] = {}
        for c in self.changes():
            if c.entity in CHOICES and c.action == "delete":
                out.setdefault((c.entity, c.entity_id), []).append((c.id, c.before))
        return out

    def changes(self) -> list[Change]:
        return sorted(self._live.values(), key=lambda c: c.id)


def _key(c: Change) -> tuple:
    """Rows with the same key undo one another, last first."""
    if c.action == "update":
        return c.entity, c.entity_id, *sorted(c.after)
    return c.entity, c.entity_id, "exists" if c.action in ("create", "delete", "restore") \
        else c.action
