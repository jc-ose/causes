"""The Activity window: evidence, level, status and task changes, and events, by date."""

from __future__ import annotations

import html
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from causes import activity, theme
from causes.document import ProjectDocument
from causes.event_time import named_event_time
from causes.markdown_render import summary_line
from causes.models.bone_tree_model import local_time
from causes.views.events import event_label_fn
from causes.views.evidence import bone_label_fn
from causes.views.tasks import task_info_fn

KINDS = {"evidence": "Evidence", activity.LEVEL: "Level changes",
         activity.STATUS: "Status changes", activity.TASK: "Task changes", "event": "Events"}
TYPES = {"evidence": "Evidence", activity.LEVEL: "Level", activity.STATUS: "Status",
         activity.TASK: "Task", "event": "Event"}
KINDS_KEY, NEWEST_KEY = "activity/kinds", "activity/newest_first"
TargetRole = Qt.ItemDataRole.UserRole
KeyRole = Qt.ItemDataRole.UserRole + 1


@dataclass
class Row:
    at: str  # UTC
    kind: str
    key: tuple  # identifies the row across refreshes
    when: str
    where: str
    what: str
    who: int | None
    target: tuple | None  # ("entry", bone, entry), ("bone", id), ("task", id), ("event", id)
    tip: str = ""
    icon: QIcon | None = None


class ActivityDialog(QDialog):
    openEntry = Signal(int, int)  # bone id, entry id
    openBone = Signal(int)
    openTask = Signal(int)
    openEvent = Signal(int)

    def __init__(self, doc: ProjectDocument, settings: QSettings | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.settings = settings
        self.log = activity.ChangeLog()
        self._deleted: dict = {}  # see `ChangeLog.deleted_choices`
        self.setWindowTitle("Activity")
        self.resize(1000, 560)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        saved = settings.value(KINDS_KEY) if settings is not None else None
        chosen = saved.split(",") if isinstance(saved, str) else ["evidence"]
        self.boxes: dict[str, QCheckBox] = {}
        for kind, label in KINDS.items():
            box = QCheckBox(label)
            box.setChecked(kind in chosen)
            box.toggled.connect(self._choice_changed)
            self.boxes[kind] = box
            top.addWidget(box)
        top.addStretch(1)
        self.newest_first = QCheckBox("Newest first")
        if settings is not None:
            self.newest_first.setChecked(settings.value(NEWEST_KEY, False, type=bool))
        self.newest_first.toggled.connect(self._choice_changed)
        top.addWidget(self.newest_first)
        layout.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["When", "Type", "Cause", "What", "Who"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 140), (1, 80), (2, 260), (4, 120)):
            header.resizeSection(column, width)
        self.tree.itemActivated.connect(self._activated)
        layout.addWidget(self.tree, 1)
        self.count = QLabel()
        theme.mark(self.count, muted=True)
        layout.addWidget(self.count)
        # Many edits emit several signals, so wait for the last one; and not while hidden.
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self.refresh)
        for signal in (doc.logChanged, doc.changed, doc.tasksChanged, doc.eventsChanged,
                       doc.choicesChanged):
            signal.connect(self._later)
        self.refresh()

    def _later(self, *_args) -> None:
        if self.isVisible():
            self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()  # the project may be about to close

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def kinds(self) -> list[str]:
        return [k for k, box in self.boxes.items() if box.isChecked()]

    def _choice_changed(self, *_args) -> None:
        if self.settings is not None:
            self.settings.setValue(KINDS_KEY, ",".join(self.kinds()))
            self.settings.setValue(NEWEST_KEY, self.newest_first.isChecked())
        self.refresh()

    # ----- rows ------------------------------------------------------------ #

    def rows(self) -> list[Row]:
        doc, kinds = self.doc, self.kinds()
        label, tl, ev = bone_label_fn(doc), task_info_fn(doc), event_label_fn(doc)
        out: list[Row] = []
        if "evidence" in kinds:
            for e in doc.repo.all_log_entries():
                def text(limit: int, body: str = e.body_md) -> str:
                    return summary_line(body, label, limit, task_label=tl, event_label=ev)
                out.append(Row(
                    e.created_at, "evidence", ("evidence", e.id), local_time(e.created_at),
                    label(e.bone_id) or "", e.title or text(120) or "(empty entry)",
                    e.created_by, ("entry", e.bone_id, e.id), text(400)))
        if {activity.LEVEL, activity.STATUS, activity.TASK} & set(kinds):
            self.log.add(doc.repo.history_since(self.log.last_id, activity.ENTITIES))
            self._deleted = self.log.deleted_choices()
            for c in self.log.changes():
                out += [self._change_row(c, kind, label) for kind in c.kinds if kind in kinds]
        if "event" in kinds:
            for e in doc.events.values():
                category = doc.event_category(e.id)
                when = named_event_time(e.happened_at, doc.project.event_time_zone)
                out.append(Row(
                    e.happened_at, "event", ("event", e.id), when, "",
                    f"{category.name}: {e.title}"
                    + (" (upcoming)" if doc.is_event_upcoming(e.id) else ""),
                    e.created_by, ("event", e.id), summary_line(e.description),
                    theme.swatch(category.color)))
        out.sort(key=lambda r: r.at)
        return out

    def _change_row(self, c: activity.Change, kind: str, label: Callable) -> Row:
        doc = self.doc
        where, target, icon = "", None, None
        if c.entity == "bone":
            alive = c.entity_id in doc.tree.bones
            where = label(c.entity_id) if alive else \
                f"{self.log.names.get(('bone', c.entity_id), 'Cause')} (deleted)"
            target = ("bone", c.entity_id) if alive else None
            what = self._level_text(c) if kind == activity.LEVEL else self._arrow(
                "status", c, "status_id")
            if c.action == "move":
                what += (" (became a category)" if c.after.get("status_id") is None
                         else " (became a cause)")
            _name, color = self._choice(kind, c.after.get(f"{kind}_id"), c)
            icon = theme.swatch(color) if color else None
        elif c.entity == "task":
            task = doc.tasks.get(c.entity_id)
            if task is not None:
                target = ("task", c.entity_id)
                where = ", ".join(label(b) or "" for b in task.bone_ids)
                state = doc.task_states.get(c.after.get("state_id"))
                if state is not None and not any(
                        row >= c.id for row, _v in self._deleted.get(("task_state", state.id), [])):
                    icon = theme.state_icon(state)
            name = self.log.names.get(("task", c.entity_id), "")
            what = f"#{c.entity_id} {name}: {self._task_text(c)}"
        else:
            noun = {"level": "Level", "status": "Status", "task_state": "Task state"}[c.entity]
            to, _color = self._choice(c.entity, c.after.get("reassigned_to"), c)
            what = (f"{noun} “{c.before.get('name', '?')}” deleted; "
                    f"anything using it moved to “{to}”")
        return Row(c.at, kind, (kind, c.id), local_time(c.at), where, what, c.user_id, target,
                   what, icon)

    def _choice(self, table: str, choice_id: int | None,
                c: activity.Change) -> tuple[str, str | None]:
        """Name and color of a level, status or task state mentioned by a change: as it is
        now, or as it was when deleted."""
        if choice_id is None:
            return "none", None
        for row_id, values in self._deleted.get((table, choice_id), []):
            if row_id >= c.id:
                return values["name"], values["color"]
        current = {"level": self.doc.levels, "status": self.doc.statuses,
                   "task_state": self.doc.task_states}[table].get(choice_id)
        return (current.name, current.color) if current else ("?", None)

    def _arrow(self, table: str, c: activity.Change, key: str) -> str:
        return (f"{self._choice(table, c.before.get(key), c)[0]} → "
                f"{self._choice(table, c.after.get(key), c)[0]}")

    def _level_text(self, c: activity.Change) -> str:
        if "level_pinned" in c.changed and c.action == "update":
            if not c.after["level_pinned"]:
                return "Unpinned"
            level = c.after.get("level_id")
            return f"Pinned at {self._choice('level', level, c)[0]}" if level else "Pinned"
        return self._arrow("level", c, "level_id")

    def _task_text(self, c: activity.Change) -> str:
        if c.action in ("create", "delete"):
            return "created" if c.action == "create" else "deleted"
        parts, changed = [], c.changed
        if "state_id" in changed:
            parts.append(self._arrow("task_state", c, "state_id"))
        for key, noun in (("assignee", "assignee"), ("due_date", "due")):
            if key in changed:
                parts.append(f"{noun} {c.before.get(key) or 'none'} → {c.after[key] or 'none'}")
        if "critical" in changed:
            parts.append("marked critical" if c.after["critical"] else "no longer critical")
        if "title" in changed:
            parts.append(f"renamed from “{c.before.get('title', '?')}”")
        return "; ".join(parts)

    def refresh(self, *_args) -> None:
        self._timer.stop()
        rows, kinds = self.rows(), self.kinds()
        if self.newest_first.isChecked():
            rows.reverse()
        users = self.doc.repo.users()
        current = self.tree.currentItem()
        keep = tuple(current.data(0, KeyRole)) if current else None
        at = self.tree.verticalScrollBar().value()
        items, kept = [], None
        for r in rows:
            item = QTreeWidgetItem([r.when, TYPES[r.kind], " ".join(r.where.split()),
                                    " ".join(r.what.split()),
                                    users[r.who].display_name if r.who in users else ""])
            item.setData(0, KeyRole, r.key)
            item.setData(0, TargetRole, r.target)
            item.setToolTip(2, html.escape(r.where))
            item.setToolTip(3, html.escape(r.tip))
            if r.icon is not None:
                item.setIcon(3, r.icon)
            items.append(item)
            if r.key == keep:
                kept = item
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        self.tree.addTopLevelItems(items)
        if kept is not None:
            self.tree.setCurrentItem(kept)
        self.tree.verticalScrollBar().setValue(at)
        self.tree.setUpdatesEnabled(True)
        self.tree.setColumnHidden(1, len(kinds) == 1)  # it would say the same on every row
        self.count.setText(self._summary(rows, kinds))

    def _summary(self, rows: list[Row], kinds: list[str]) -> str:
        if not kinds:
            return "Tick what to show."
        if kinds == ["evidence"]:
            n, causes = len(rows), len({r.target[1] for r in rows})
            text = (f"{n} entr{'y' if n == 1 else 'ies'} across {causes} "
                    f"cause{'' if causes == 1 else 's'}")
        else:
            text = f"{len(rows)} row{'' if len(rows) == 1 else 's'}"
        return f"{text} · Double-click a row to open it" if rows else text

    def _activated(self, item: QTreeWidgetItem, _col: int) -> None:
        target = item.data(0, TargetRole)
        if target is None:
            return
        kind, *ids = target
        {"entry": self.openEntry, "bone": self.openBone, "task": self.openTask,
         "event": self.openEvent}[kind].emit(*ids)
