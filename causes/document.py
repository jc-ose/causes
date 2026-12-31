"""`ProjectDocument`: the single mutation path for an open project.

Every edit goes through a document method, which:

1. performs the change in the repository (one SQL transaction, written to disk
   immediately: FR-7.1). If a domain rule rejects it, nothing changes and
   `error` is emitted;
2. pushes an undo command onto `undo_stack` (FR-7.5); undo/redo re-run the
   same repository calls, so every undo step is written through too;
3. updates the in-memory caches and the `BoneTreeModel` with precise
   insert/move/remove notifications;
4. emits `changed`, which the diagram listens to.

Data flow is one-directional (UI → document → repository → caches/model →
views), which keeps the diagram and the editor in sync (UI-5).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from causes.domain import (
    Bone,
    BoneTree,
    Event,
    EventCategory,
    Level,
    LogEntry,
    Project,
    Status,
    StatusRole,
    Task,
    TaskState,
    category_summary,
    effective_levels,
    level_is_derived,
    numbers,
)
from causes.domain.tasks import (
    TaskCounts,
    default_state_id,
    distinct_assignees,
    done_state_id,
    is_done,
    is_overdue,
    next_state_id,
    number_sort_key,
    rolled_task_ids,
    task_sort_key,
    toggle_target,
)
from causes.domain.tasks import task_groups as _task_groups
from causes.event_time import seconds, to_local, to_utc
from causes.evidence_offer import EvidenceOffer, level_offer, task_offer
from causes.layout import LayoutNode
from causes.markdown_render import event_ids, task_ids
from causes.storage import Repository, now_utc
from causes.storage.repository import RuleError
from causes.task_markup import finalize_pending, pending_tasks

NEUTRAL_CATEGORY_COLOR = "#37474f"


class _Edit:
    """Whether one edit is currently undone. (Undo-stack positions can't tell: they stop
    growing at the undo limit.)"""

    undone = False


class _Command(QUndoCommand):
    """Undo command whose first `redo` was already performed by the document."""

    def __init__(self, text: str, redo: Callable[[], Any], undo: Callable[[], Any]) -> None:
        super().__init__(text)
        self._redo, self._undo = redo, undo
        self._skip_first = True

    def redo(self) -> None:
        if self._skip_first:
            self._skip_first = False
            return
        self._redo()

    def undo(self) -> None:
        self._undo()


class ProjectDocument(QObject):
    changed = Signal()  # anything that affects the diagram or editor
    projectChanged = Signal()
    choicesChanged = Signal()  # levels or statuses
    logChanged = Signal(int)  # bone id whose evidence log changed
    tasksChanged = Signal()  # any task, task link or task state changed
    eventsChanged = Signal()  # any event or event category changed
    evidenceOfferChanged = Signal()  # `evidence_offer` appeared, was replaced or cleared
    error = Signal(str)

    def __init__(self, repo: Repository, parent: QObject | None = None) -> None:
        super().__init__(parent)
        from causes.models.bone_tree_model import BoneTreeModel  # avoid import cycle

        self.repo = repo
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(500)
        self.today: Callable[[], date] = date.today  # injectable for tests (overdue)
        self.now: Callable[[], str] = now_utc  # likewise (upcoming events)
        self.task_rollup = False  # parent causes count their sub-causes' tasks
        self.evidence_offer: EvidenceOffer | None = None
        self._last_edit = self._offer_edit = _Edit()
        self._reload_all()
        self.model = BoneTreeModel(self)

    # ----- opening ------------------------------------------------------- #

    @classmethod
    def create(cls, path: str | Path, name: str, problem: str = "", template: str = "6M",
               display_name: str | None = None,
               levels: list[dict] | None = None,
               style_preset: str = "Default") -> ProjectDocument:
        return cls(Repository.create(path, name, problem, template, display_name, levels,
                                     style_preset=style_preset))

    @classmethod
    def open(cls, path: str | Path, display_name: str | None = None) -> ProjectDocument:
        return cls(Repository.open(path, display_name))

    def close(self) -> None:
        self.repo.close()

    @property
    def path(self) -> Path | None:
        return self.repo.path

    # ----- caches -------------------------------------------------------- #

    def _reload_all(self) -> None:
        self._reload_project()
        self._reload_choices()
        self._reload_bones()
        self._reload_tasks()
        self._reload_events()

    def _reload_events(self) -> None:
        self.event_categories: dict[int, EventCategory] = {
            c.id: c for c in self.repo.event_categories()}
        self.events: dict[int, Event] = {e.id: e for e in self.repo.events()}  # by time

    def _reload_tasks(self) -> None:
        self.task_states: dict[int, TaskState] = {s.id: s for s in self.repo.task_states()}
        self.tasks: dict[int, Task] = {t.id: t for t in self.repo.tasks()}
        self.task_links: dict[int, set[int]] = self.repo.task_links()

    def _reload_project(self) -> None:
        self.project: Project = self.repo.project()

    def _reload_choices(self) -> None:
        self.levels: dict[int, Level] = {lv.id: lv for lv in self.repo.levels()}
        self.statuses: dict[int, Status] = {st.id: st for st in self.repo.statuses()}
        self._derive()

    def _reload_bones(self) -> None:
        self.tree = BoneTree.build(self.repo.bones())
        self.log_counts = self.repo.log_entry_counts()
        self._derive()

    def _derive(self) -> None:
        if not hasattr(self, "tree"):
            return
        self.numbers = numbers(self.tree)
        self.effective = effective_levels(self.tree, self.levels, self.project.level_rollup)

    # ----- read helpers -------------------------------------------------- #

    def bone(self, bone_id: int) -> Bone:
        return self.tree.bones[bone_id]

    def ordered_levels(self) -> list[Level]:
        return sorted(self.levels.values(), key=lambda lv: lv.sort_order)

    def ordered_statuses(self) -> list[Status]:
        return sorted(self.statuses.values(), key=lambda st: st.sort_order)

    def effective_level(self, bone_id: int) -> Level | None:
        lid = self.effective.get(bone_id)
        return self.levels.get(lid) if lid is not None else None

    def level_is_derived(self, bone_id: int) -> bool:
        return level_is_derived(self.tree, bone_id, self.project.level_rollup)

    def pin_is_active(self, bone_id: int) -> bool:
        """Whether a pin is overriding the roll-up right now. Without children or with
        roll-up off there is nothing to override, so the pin isn't shown."""
        bone = self.bone(bone_id)
        return (bone.level_pinned and not bone.is_category and self.project.level_rollup
                and bool(self.tree.kids(bone_id)))

    def summary(self, category_id: int):
        return category_summary(self.tree, category_id, self.statuses)

    def log_entries(self, bone_id: int) -> list[LogEntry]:
        return self.repo.log_entries(bone_id)

    # ----- the command machinery ----------------------------------------- #

    def _run(self, text: str, do: Callable[[], Any], undo: Callable[[], Any]) -> bool:
        """Perform `do` now; on success push an undoable command."""
        try:
            # Said outright: an open editor can save its text in the middle of an undo.
            with self.repo.recording_as("edit"):
                do()
        except (RuleError, KeyError, ValueError) as exc:
            self.error.emit(str(exc) if not isinstance(exc, KeyError) else "Item not found.")
            return False
        edit = self._last_edit = _Edit()

        def redo_edit() -> None:
            with self.repo.recording_as("redo"):
                do()
            edit.undone = False
            self._check_offer()

        def undo_edit() -> None:
            with self.repo.recording_as("undo"):
                undo()
            edit.undone = True
            self._check_offer()

        self.undo_stack.push(_Command(text, redo_edit, undo_edit))
        self._check_offer()
        return True

    # ===================================================================== #
    # Evidence offers (FR-5.8, FR-9.11)
    # ===================================================================== #

    def _set_offer(self, offer: EvidenceOffer | None) -> None:
        self.evidence_offer, self._offer_edit = offer, self._last_edit
        self.evidenceOfferChanged.emit()

    def dismiss_evidence_offer(self) -> None:
        if self.evidence_offer is not None:
            self._set_offer(None)

    def _offer_task_evidence(self, task_id: int, from_bone: int | None) -> None:
        from causes.models.bone_tree_model import local_time  # avoid import cycle

        task = self.tasks[task_id]
        linked = self.sorted_bones(task.bone_ids)
        causes = [b for b in linked if not self.bone(b).is_category]
        if from_bone in causes:
            causes = [from_bone]
        elif from_bone is not None:  # rolled up from below, or listed on a category
            below = set(self.tree.walk(from_bone))
            causes = [b for b in causes if b in below] or causes
        if causes:  # categories can't hold evidence
            self._set_offer(task_offer(task, local_time(task.updated_at), causes, linked))

    def offer_causes(self) -> list[int]:
        """The bones that can still receive the offered entry."""
        offer = self.evidence_offer
        if offer is None:
            return []
        causes = [b for b in self.sorted_bones(offer.bone_ids) if not self.bone(b).is_category]
        if offer.task_id is None:
            return [b for b in causes if self.effective.get(b) == offer.level_id]
        task = self.tasks.get(offer.task_id)
        if task is None or not self.is_task_done(task.id):
            return []
        return [b for b in causes if b in task.bone_ids]

    def _check_offer(self) -> None:
        """Withdraw the offer once its change is undone or no longer true."""
        if self._offer_edit.undone or not self.offer_causes():
            self.dismiss_evidence_offer()

    # ===================================================================== #
    # Project fields
    # ===================================================================== #

    def set_project_fields(self, **fields: Any) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["old"] = self.repo.update_project(**fields)
            self._after_project()

        def undo() -> None:
            self.repo.update_project(**state["old"])
            self._after_project()

        labels = {"name": "Rename project", "level_rollup": "Change level roll-up",
                  "show_legend": "Toggle legend", "legend_position": "Move legend",
                  "show_status": "Toggle status dots",
                  "style_preset": "Change style", "problem_statement": "Edit problem statement",
                  "event_gap_hours": "Change timeline gaps",
                  "event_max_width": "Change timeline width",
                  "show_now": "Toggle the now line"}
        label = next((labels[k] for k in fields if k in labels), "Edit project")
        return self._run(label, do, undo)

    def _after_project(self) -> None:
        self._reload_project()
        self._derive()
        self.model.refresh_derived()
        self.projectChanged.emit()
        self.changed.emit()

    # ===================================================================== #
    # Bones
    # ===================================================================== #

    def add_bone(self, parent_id: int | None, title: str = "New cause",
                 index: int | None = None, **fields: Any) -> int | None:
        state: dict[str, Any] = {}

        def do() -> None:
            if "snap" in state:  # redo after undo: restore the same id
                self._restore(state["snap"])
                return
            bone = self.repo.add_bone(parent_id, title, index, **fields)
            state["id"] = bone.id
            self._model_insert(bone.parent_id, bone.position)

        def undo() -> None:
            state["snap"] = self._remove(state["id"], unpin_parent=False)

        kind = "category" if parent_id is None else "cause"
        return state["id"] if self._run(f"Add {kind}", do, undo) else None

    def add_bones(self, parent_id: int | None, items: Iterable[tuple[int, str]]
                  ) -> list[int] | None:
        """Add a list of (depth, title) after the parent's children, as one step. Depth 0 is
        directly under the parent; each item is below the nearest shallower one before it."""
        items = list(items)
        if not items:
            return []
        state: dict[str, Any] = {}
        row = len(self.tree.kids(parent_id))
        count = sum(depth == 0 for depth, _ in items)

        def do() -> None:
            with self.repo.tx():
                if "snaps" in state:  # redo: the same ids
                    for snap in state["snaps"]:
                        self.repo.restore_subtree(snap)
                else:
                    ids: list[int] = []
                    path: list[int | None] = [parent_id]
                    for depth, title in items:
                        del path[depth + 1:]
                        ids.append(self.repo.add_bone(path[-1], title).id)
                        path.append(ids[-1])
                    state["ids"] = ids
                    state["tops"] = [i for i, (depth, _) in zip(ids, items, strict=True)
                                     if depth == 0]
            self._model_insert(parent_id, row, count)

        def undo() -> None:
            with self.repo.tx():
                snaps = [self.repo.delete_bone(i, unpin_parent=False)
                         for i in reversed(state["tops"])]
            state["snaps"] = snaps[::-1]
            self.model.begin_remove(parent_id, row, count)
            self._reload_bones()
            self.model.end_remove()
            self._after_structure()

        kinds = ("category", "categories") if parent_id is None and count == len(items) else (
            "bone", "bones") if parent_id is None else ("cause", "causes")
        text = f"Add {len(items)} {kinds[len(items) != 1]}"
        return state["ids"] if self._run(text, do, undo) else None

    def delete_bone(self, bone_id: int) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["snap"] = self._remove(bone_id)

        def undo() -> None:
            self._restore(state["snap"])

        return self._run(f"Delete “{self.bone(bone_id).title}”", do, undo)

    def update_bone(self, bone_id: int, text: str | None = None, **fields: Any) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["old"] = self.repo.update_bone(bone_id, **fields)
            self._after_bone_update(bone_id)

        def undo() -> None:
            self.repo.update_bone(bone_id, **state["old"])
            self._after_bone_update(bone_id)

        return self._run(text or "Edit bone", do, undo)

    def rename_bone(self, bone_id: int, title: str) -> bool:
        title = title.strip()
        if not title or title == self.bone(bone_id).title:
            return False
        return self.update_bone(bone_id, "Rename", title=title)

    def set_description(self, bone_id: int, description: str) -> bool:
        return self.update_bone(bone_id, "Edit description", description=description)

    def set_level(self, bone_id: int, level_id: int) -> bool:
        """Set a cause's own level. For a rolled-up parent this also pins it (FR-3.7)."""
        fields: dict[str, Any] = {"level_id": level_id}
        if self.level_is_derived(bone_id) and not self.bone(bone_id).is_category:
            fields["level_pinned"] = True
        old = self.effective_level(bone_id)
        ok = self.update_bone(bone_id, f"Set level to {self.levels[level_id].name}", **fields)
        new = self.effective_level(bone_id)
        if ok and old and new and old.id != new.id:
            self._set_offer(level_offer(old.name, new.name, bone_id, new.id))
        return ok

    def set_pinned(self, bone_id: int, pinned: bool) -> bool:
        return self.update_bone(bone_id, "Pin level" if pinned else "Unpin level",
                                level_pinned=pinned)

    def set_status(self, bone_id: int, status_id: int) -> bool:
        return self.update_bone(bone_id, f"Set status to {self.statuses[status_id].name}",
                                status_id=status_id)

    def set_collapsed(self, bone_id: int, collapsed: bool) -> None:
        """Diagram view state: saved with the project but not part of undo history."""
        try:
            self.repo.update_bone(bone_id, collapsed=collapsed)
        except (RuleError, KeyError) as exc:
            self.error.emit(str(exc))
            return
        self._reload_bones()
        self.changed.emit()

    def move_bone(self, bone_id: int, new_parent: int | None, new_index: int,
                  text: str = "Move") -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            old = self.bone(bone_id)
            state["before"] = self.repo.move_bone(bone_id, new_parent, new_index)
            self._model_move(bone_id, old.parent_id, old.position)

        def undo() -> None:
            cur = self.bone(bone_id)
            self.repo.restore_placement(bone_id, state["before"])
            self._model_move(bone_id, cur.parent_id, cur.position)

        return self._run(text, do, undo)

    # Keyboard-style moves (UI-6) expressed as `move_bone`.

    def indent_target(self, bone_id: int) -> tuple[int | None, int] | None:
        """Where indent would move the bone: last child of its previous sibling."""
        b = self.bone(bone_id)
        if b.position == 0:
            return None
        prev = self.tree.kids(b.parent_id)[b.position - 1]
        return prev, len(self.tree.kids(prev))

    def outdent_target(self, bone_id: int) -> tuple[int | None, int] | None:
        """Where outdent would move the bone: next sibling of its parent."""
        b = self.bone(bone_id)
        if b.parent_id is None:
            return None
        parent = self.bone(b.parent_id)
        return parent.parent_id, parent.position + 1

    def kind_change(self, bone_id: int, new_parent: int | None) -> str | None:
        """'category' / 'cause' if moving under `new_parent` converts the bone (FR-1a.2)."""
        b = self.bone(bone_id)
        if new_parent is None and not b.is_category:
            return "category"
        if new_parent is not None and b.is_category:
            return "cause"
        return None

    def indent(self, bone_id: int) -> bool:
        target = self.indent_target(bone_id)
        return bool(target) and self.move_bone(bone_id, *target, text="Indent")

    def outdent(self, bone_id: int) -> bool:
        target = self.outdent_target(bone_id)
        return bool(target) and self.move_bone(bone_id, *target, text="Outdent")

    def move_up(self, bone_id: int) -> bool:
        b = self.bone(bone_id)
        return b.position > 0 and self.move_bone(bone_id, b.parent_id, b.position - 1, "Move up")

    def move_down(self, bone_id: int) -> bool:
        b = self.bone(bone_id)
        last = len(self.tree.kids(b.parent_id)) - 1
        return b.position < last and self.move_bone(bone_id, b.parent_id, b.position + 1,
                                                    "Move down")

    # ----- bone helpers shared by do/undo -------------------------------- #

    def _remove(self, bone_id: int, unpin_parent: bool = True):
        b = self.bone(bone_id)
        snap = self.repo.delete_bone(bone_id, unpin_parent)
        self.model.begin_remove(b.parent_id, b.position)
        self._reload_bones()
        self.model.end_remove()
        self._after_structure()
        return snap

    def _restore(self, snap) -> None:
        self.repo.restore_subtree(snap)
        root = snap["bones"][0]
        self._model_insert(root["parent_id"], root["position"])

    def _model_insert(self, parent_id: int | None, row: int, count: int = 1) -> None:
        self.model.begin_insert(parent_id, row, count)
        self._reload_bones()
        self.model.end_insert()
        self._after_structure()

    def _model_move(self, bone_id: int, old_parent: int | None, old_row: int) -> None:
        new = self.repo.bone(bone_id)
        moved = self.model.begin_move(old_parent, old_row, new.parent_id, new.position)
        self._reload_bones()
        if moved:
            self.model.end_move()
        self._after_structure()

    def _after_bone_update(self, bone_id: int) -> None:
        self._reload_bones()
        self.model.refresh_derived()
        self.changed.emit()

    def _after_structure(self) -> None:
        self._reload_tasks()  # bone deletes/restores change task links
        self.model.refresh_derived()
        self.tasksChanged.emit()
        self.changed.emit()

    # ===================================================================== #
    # Levels and statuses
    # ===================================================================== #

    def _choice_command(self, text: str, do_fn: Callable[[], Any],
                        undo_fn: Callable[[Any], Any]) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["r"] = do_fn()
            self._after_choices()

        def undo() -> None:
            undo_fn(state["r"])
            self._after_choices()

        return self._run(text, do, undo)

    def _after_choices(self) -> None:
        self._reload_choices()
        self._reload_bones()
        self._reload_tasks()
        self._reload_events()
        self.model.refresh_derived()
        self.choicesChanged.emit()
        self.tasksChanged.emit()
        self.eventsChanged.emit()
        self.changed.emit()

    def add_level(self, name: str, color: str, definition: str = "",
                  eliminated: bool = False, index: int | None = None) -> bool:
        state: dict[str, Any] = {}

        def do() -> int:
            if "snap" in state:
                self.repo.restore_choice(state["snap"])
                return state["id"]
            state["id"] = self.repo.add_level(name, color, definition, eliminated, index)
            return state["id"]

        def undo(level_id: int) -> None:
            state["snap"] = self.repo.delete_level(level_id, self._fallback_level(level_id))

        return self._choice_command(f"Add level “{name}”", do, undo)

    def update_level(self, level_id: int, **fields: Any) -> bool:
        return self._choice_command(
            "Edit level", lambda: self.repo.update_level(level_id, **fields),
            lambda old: self.repo.update_level(level_id, **old))

    def move_level(self, level_id: int, new_index: int) -> bool:
        return self._choice_command(
            "Reorder levels", lambda: self.repo.move_level(level_id, new_index),
            lambda old: self.repo.move_level(level_id, old))

    def set_default_level(self, level_id: int) -> bool:
        return self._choice_command(
            "Set default level", lambda: self.repo.set_default_level(level_id),
            lambda old: self.repo.set_default_level(old))

    def delete_level(self, level_id: int, reassign_to: int) -> bool:
        return self._choice_command(
            f"Delete level “{self.levels[level_id].name}”",
            lambda: self.repo.delete_level(level_id, reassign_to), self.repo.restore_choice)

    def add_status(self, name: str, color: str, role: StatusRole = StatusRole.ACTIVE,
                   index: int | None = None) -> bool:
        state: dict[str, Any] = {}

        def do() -> int:
            if "snap" in state:
                self.repo.restore_choice(state["snap"])
                return state["id"]
            state["id"] = self.repo.add_status(name, color, role, index=index)
            return state["id"]

        def undo(status_id: int) -> None:
            other = next(s for s in self.statuses if s != status_id)
            state["snap"] = self.repo.delete_status(status_id, other)

        return self._choice_command(f"Add status “{name}”", do, undo)

    def update_status(self, status_id: int, **fields: Any) -> bool:
        return self._choice_command(
            "Edit status", lambda: self.repo.update_status(status_id, **fields),
            lambda old: self.repo.update_status(status_id, **old))

    def move_status(self, status_id: int, new_index: int) -> bool:
        return self._choice_command(
            "Reorder statuses", lambda: self.repo.move_status(status_id, new_index),
            lambda old: self.repo.move_status(status_id, old))

    def set_default_status(self, status_id: int) -> bool:
        return self._choice_command(
            "Set default status", lambda: self.repo.set_default_status(status_id),
            lambda old: self.repo.set_default_status(old))

    def delete_status(self, status_id: int, reassign_to: int) -> bool:
        return self._choice_command(
            f"Delete status “{self.statuses[status_id].name}”",
            lambda: self.repo.delete_status(status_id, reassign_to), self.repo.restore_choice)

    def _fallback_level(self, level_id: int) -> int:
        return next(lv for lv in self.levels if lv != level_id)

    # ===================================================================== #
    # Evidence log (UI arrives in milestone 5)
    # ===================================================================== #

    def add_log_entry(self, bone_id: int, body_md: str = "", title: str | None = None,
                      index: int | None = None,
                      attachments: list[int] | None = None) -> int | None:
        """Add an entry; `attachments` are images added while it was being written."""
        state: dict[str, Any] = {}

        def do() -> None:
            if "snap" in state:
                self.repo.restore_log_entry(state["snap"])
            else:
                with self.repo.tx():
                    state["id"] = self.repo.add_log_entry(bone_id, body_md, title, index).id
                    self.repo.assign_attachments(attachments or [], state["id"])
            self._after_log(bone_id)

        def undo() -> None:
            state["snap"] = self.repo.delete_log_entry(state["id"])
            self._after_log(bone_id)

        return state["id"] if self._run("Add log entry", do, undo) else None

    def update_log_entry(self, entry_id: int, attachments: list[int] | None = None,
                         **fields: Any) -> bool:
        """Edit an entry. `attachments` (added while editing) are adopted by the entry and
        kept even if the edit is later undone, so redo never loses an image."""
        bone_id = self.repo.log_entry(entry_id).bone_id
        state: dict[str, Any] = {}

        def do() -> None:
            with self.repo.tx():
                state["old"] = self.repo.update_log_entry(entry_id, **fields)
                self.repo.assign_attachments(attachments or [], entry_id)
            self._after_log(bone_id)

        def undo() -> None:
            self.repo.update_log_entry(entry_id, **state["old"])
            self._after_log(bone_id)

        return self._run("Edit log entry", do, undo)

    def save_log_entry(self, bone_id: int, entry_id: int | None, body_md: str,
                       title: str | None, attachments: list[int] | None = None) -> int | None:
        """Save the entry editor's result (spec §4.9).

        Each ``[[task:new]]`` line becomes a real task linked to `bone_id` (done if
        it was ``[[task:new:x]]``) and the line becomes ``[[task:<id>]]``, all in one
        undo step. With no pending lines this is a plain add or update.
        """
        pending = pending_tasks(body_md)
        if not pending:
            if entry_id is None:
                return self.add_log_entry(bone_id, body_md, title, attachments=attachments)
            ok = self.update_log_entry(entry_id, attachments=attachments, body_md=body_md,
                                       title=title)
            return entry_id if ok else None

        state: dict[str, Any] = {}

        def do() -> None:
            with self.repo.tx():
                if "task_snaps" in state:  # redo: the same task ids
                    for snap in state["task_snaps"]:
                        self.repo.restore_task(snap)
                    ids = state["task_ids"]
                else:
                    todo = default_state_id(self.task_states)
                    done = done_state_id(self.task_states)
                    ids = [self.repo.add_task(t, [bone_id], state_id=done if checked else todo)
                           for t, checked in pending]
                    state["task_ids"] = ids
                body = finalize_pending(body_md, ids)
                if entry_id is None:
                    if "entry_snap" in state:
                        self.repo.restore_log_entry(state["entry_snap"])
                        self.repo.update_log_entry(state["id"], body_md=body, title=title)
                    else:
                        state["id"] = self.repo.add_log_entry(bone_id, body, title).id
                        self.repo.assign_attachments(attachments or [], state["id"])
                else:
                    state["id"] = entry_id
                    state["old"] = self.repo.update_log_entry(entry_id, body_md=body,
                                                              title=title)
                    self.repo.assign_attachments(attachments or [], entry_id)
            self._after_log(bone_id)
            self._after_tasks()

        def undo() -> None:
            with self.repo.tx():
                if entry_id is None:
                    state["entry_snap"] = self.repo.delete_log_entry(state["id"])
                else:
                    self.repo.update_log_entry(entry_id, **state["old"])
                state["task_snaps"] = [self.repo.delete_task(t) for t in state["task_ids"]]
            self._after_log(bone_id)
            self._after_tasks()

        return state["id"] if self._run("Save log entry", do, undo) else None

    def move_log_entry(self, entry_id: int, new_index: int) -> bool:
        bone_id = self.repo.log_entry(entry_id).bone_id
        state: dict[str, Any] = {}

        def do() -> None:
            state["old"] = self.repo.move_log_entry(entry_id, new_index)
            self._after_log(bone_id)

        def undo() -> None:
            self.repo.move_log_entry(entry_id, state["old"])
            self._after_log(bone_id)

        return self._run("Reorder log entries", do, undo)

    def delete_log_entry(self, entry_id: int) -> bool:
        bone_id = self.repo.log_entry(entry_id).bone_id
        state: dict[str, Any] = {}

        def do() -> None:
            state["snap"] = self.repo.delete_log_entry(entry_id)
            self._after_log(bone_id)

        def undo() -> None:
            self.repo.restore_log_entry(state["snap"])
            self._after_log(bone_id)

        return self._run("Delete log entry", do, undo)

    def _after_log(self, bone_id: int) -> None:
        self.log_counts = self.repo.log_entry_counts()
        self.model.refresh_derived()
        self.logChanged.emit(bone_id)

    # ===================================================================== #
    # Tasks
    # ===================================================================== #

    def ordered_task_states(self) -> list[TaskState]:
        return sorted(self.task_states.values(), key=lambda s: s.sort_order)

    def is_task_done(self, task_id: int) -> bool:
        return is_done(self.tasks[task_id], self.task_states)

    def is_task_overdue(self, task_id: int) -> bool:
        return is_overdue(self.tasks[task_id], self.task_states, self.today())

    def task_groups(self, bone_id: int) -> list[tuple[int, list[int]]]:
        """Tasks shown for a bone, grouped by cause where they roll up (spec §4.5)."""
        key = self._task_key
        return [(g, sorted(ids, key=key))
                for g, ids in _task_groups(self.tree, self.task_links, bone_id,
                                           self.task_rollup)]

    def sorted_bones(self, bone_ids: Iterable[int]) -> list[int]:
        """The bones that still exist, in section-number order (1.2 before 1.10)."""
        return sorted((b for b in bone_ids if b in self.tree.bones),
                      key=lambda b: number_sort_key(self.numbers.get(b, "")))

    def _task_key(self, task_id: int) -> tuple:
        return task_sort_key(self.tasks[task_id], self.task_states)

    def task_counts(self, bone_id: int) -> TaskCounts:
        """Closed and total tasks shown for a bone, including any rolled up to it."""
        ids = rolled_task_ids(self.tree, self.task_links, bone_id, self.task_rollup)
        open_ids = [t for t in ids if not self.is_task_done(t)]
        return TaskCounts(len(ids) - len(open_ids), len(ids),
                          any(self.tasks[t].critical for t in open_ids))

    def sub_cause_task_count(self, bone_id: int) -> int:
        """Tasks below a bone that aren't linked to it directly."""
        below: set[int] = set()
        for sub in self.tree.walk(bone_id):
            below |= self.task_links.get(sub, set())
        return len(below - self.task_links.get(bone_id, set()))

    def set_task_rollup(self, on: bool) -> None:
        """Count sub-causes' tasks on parent causes. An app preference: not in the
        project file, and not an undo step."""
        if on == self.task_rollup:
            return
        self.task_rollup = on
        self.model.refresh_derived()
        self.tasksChanged.emit()

    def assignees(self) -> list[str]:
        return distinct_assignees(self.tasks.values())

    def entries_referencing_task(self, task_id: int) -> list[LogEntry]:
        return [e for e in self.repo.all_log_entries()
                if task_id in task_ids(e.body_md)]

    def _after_tasks(self) -> None:
        self._reload_tasks()
        self.model.refresh_derived()
        self.tasksChanged.emit()
        self.changed.emit()

    def add_task(self, title: str, bone_ids: Iterable[int] = (), **fields: Any) -> int | None:
        bone_ids = list(bone_ids)
        state: dict[str, Any] = {}

        def do() -> None:
            if "snap" in state:  # redo: same id
                self.repo.restore_task(state["snap"])
            else:
                state["id"] = self.repo.add_task(title, bone_ids, **fields)
            self._after_tasks()

        def undo() -> None:
            state["snap"] = self.repo.delete_task(state["id"])
            self._after_tasks()

        return state["id"] if self._run("Add task", do, undo) else None

    def add_tasks(self, items: Iterable[tuple[str, bool]], bone_ids: Iterable[int] = ()
                  ) -> list[int] | None:
        """Add (title, done) tasks with the same links, as one step."""
        items, bone_ids = list(items), list(bone_ids)

        def add() -> list[int]:
            todo, done = default_state_id(self.task_states), done_state_id(self.task_states)
            return [self.repo.add_task(title, bone_ids, state_id=done if checked else todo)
                    for title, checked in items]

        return self._add_many("task", len(items), add, self.repo.delete_task,
                              self.repo.restore_task, self._after_tasks)

    def _add_many(self, noun: str, count: int, add: Callable[[], list[int]],
                  delete: Callable[[int], Any], restore: Callable[[Any], None],
                  after: Callable[[], None]) -> list[int] | None:
        if not count:
            return []
        state: dict[str, Any] = {}

        def do() -> None:
            with self.repo.tx():
                if "snaps" in state:  # redo: the same ids
                    for snap in state["snaps"]:
                        restore(snap)
                else:
                    state["ids"] = add()
            after()

        def undo() -> None:
            with self.repo.tx():
                state["snaps"] = [delete(i) for i in state["ids"]]
            after()

        text = f"Add {count} {noun}{'s' if count != 1 else ''}"
        return state["ids"] if self._run(text, do, undo) else None

    def update_task(self, task_id: int, text: str = "Edit task", **fields: Any) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["old"] = self.repo.update_task(task_id, **fields)
            self._after_tasks()

        def undo() -> None:
            self.repo.update_task(task_id, **state["old"])
            self._after_tasks()

        return self._run(text, do, undo)

    def set_task_state(self, task_id: int, state_id: int,
                       from_bone: int | None = None) -> bool:
        """`from_bone` is the bone whose task list was used, if any: evidence offered
        for closing the task goes there first."""
        was_done = self.is_task_done(task_id)
        ok = self.update_task(task_id, "Change task state", state_id=state_id)
        if ok and not was_done and self.is_task_done(task_id):
            self._offer_task_evidence(task_id, from_bone)
        return ok

    def toggle_task(self, task_id: int, from_bone: int | None = None) -> bool:
        return self.set_task_state(task_id, toggle_target(self.tasks[task_id],
                                                          self.task_states), from_bone)

    def cycle_task(self, task_id: int, from_bone: int | None = None) -> bool:
        return self.set_task_state(task_id, next_state_id(self.tasks[task_id],
                                                          self.task_states), from_bone)

    def delete_task(self, task_id: int) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["snap"] = self.repo.delete_task(task_id)
            self._after_tasks()

        def undo() -> None:
            self.repo.restore_task(state["snap"])
            self._after_tasks()

        return self._run("Delete task", do, undo)

    def link_task(self, task_id: int, bone_id: int) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            if not self.repo.link_task(task_id, bone_id):
                raise RuleError("That task is already linked to this bone.")
            self._after_tasks()

        def undo() -> None:
            state["row"] = self.repo.unlink_task(task_id, bone_id)
            self._after_tasks()

        return self._run("Link task", do, undo)

    def unlink_task(self, task_id: int, bone_id: int) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            row = self.repo.unlink_task(task_id, bone_id)
            if row is None:
                raise RuleError("That task isn't linked to this bone.")
            state["row"] = row
            self._after_tasks()

        def undo() -> None:
            self.repo.restore_link(state["row"])
            self._after_tasks()

        return self._run("Unlink task", do, undo)

    # ----- task states ---------------------------------------------------- #

    def add_task_state(self, name: str, color: str, symbol: str,
                       role: StatusRole = StatusRole.ACTIVE, index: int | None = None,
                       icon: str | None = None) -> bool:
        state: dict[str, Any] = {}

        def do() -> int:
            if "snap" in state:
                self.repo.restore_choice(state["snap"])
                return state["id"]
            state["id"] = self.repo.add_task_state(name, color, symbol, role, index, icon)
            return state["id"]

        def undo(state_id: int) -> None:
            other = next(s for s in self.task_states if s != state_id)
            state["snap"] = self.repo.delete_task_state(state_id, other)

        return self._choice_command(f"Add task state “{name}”", do, undo)

    def update_task_state(self, state_id: int, **fields: Any) -> bool:
        return self._choice_command(
            "Edit task state", lambda: self.repo.update_task_state(state_id, **fields),
            lambda old: self.repo.update_task_state(state_id, **old))

    def move_task_state(self, state_id: int, new_index: int) -> bool:
        return self._choice_command(
            "Reorder task states", lambda: self.repo.move_task_state(state_id, new_index),
            lambda old: self.repo.move_task_state(state_id, old))

    def set_default_task_state(self, state_id: int) -> bool:
        return self._choice_command(
            "Set default task state", lambda: self.repo.set_default_task_state(state_id),
            lambda old: self.repo.set_default_task_state(old))

    def delete_task_state(self, state_id: int, reassign_to: int) -> bool:
        return self._choice_command(
            f"Delete task state “{self.task_states[state_id].name}”",
            lambda: self.repo.delete_task_state(state_id, reassign_to),
            self.repo.restore_choice)

    # ===================================================================== #
    # Events
    # ===================================================================== #

    def ordered_event_categories(self) -> list[EventCategory]:
        return sorted(self.event_categories.values(), key=lambda c: c.sort_order)

    def event_category(self, event_id: int) -> EventCategory:
        return self.event_categories[self.events[event_id].category_id]

    def is_event_upcoming(self, event_id: int) -> bool:
        return self.events[event_id].happened_at > self.now()

    def entries_referencing_event(self, event_id: int) -> list[LogEntry]:
        return [e for e in self.repo.all_log_entries() if event_id in event_ids(e.body_md)]

    def _after_events(self) -> None:
        self._reload_events()
        self.eventsChanged.emit()

    def add_event(self, title: str, happened_at: str, category_id: int | None = None,
                  description: str = "") -> int | None:
        """`happened_at` is UTC (see `causes.event_time`)."""
        state: dict[str, Any] = {}

        def do() -> None:
            if "snap" in state:  # redo: same id
                self.repo.restore_event(state["snap"])
            else:
                state["id"] = self.repo.add_event(title, happened_at, category_id, description)
            self._after_events()

        def undo() -> None:
            state["snap"] = self.repo.delete_event(state["id"])
            self._after_events()

        return state["id"] if self._run("Add event", do, undo) else None

    def add_events(self, items: Iterable[tuple[str, str]], category_id: int | None = None
                   ) -> list[int] | None:
        """Add (title, time in UTC) events in one category, as one step."""
        items = list(items)
        return self._add_many(
            "event", len(items),
            lambda: [self.repo.add_event(title, when, category_id) for title, when in items],
            self.repo.delete_event, self.repo.restore_event, self._after_events)

    def update_event(self, event_id: int, text: str = "Edit event", **fields: Any) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["old"] = self.repo.update_event(event_id, **fields)
            self._after_events()

        def undo() -> None:
            self.repo.update_event(event_id, **state["old"])
            self._after_events()

        return self._run(text, do, undo)

    def times_kept_in(self, zone: str) -> dict[int, str]:
        """Event id → its time if what the clock shows now were read in `zone` instead.
        Only the events that this would move."""
        now = self.project.event_time_zone
        moved = {e.id: to_utc(to_local(e.happened_at, now), zone) for e in self.events.values()}
        return {i: t for i, t in moved.items() if seconds(t) != seconds(
            to_utc(to_local(self.events[i].happened_at, now), now))}

    def set_event_time_zone(self, zone: str, keep_typed: bool = False) -> bool:
        """Type and show event times in `zone`. The events stay at the same moments, or with
        `keep_typed` they keep what the clock shows (14:00 stays 14:00, now in `zone`)."""
        state: dict[str, Any] = {}

        def write(project: dict[str, Any], times: dict[int, str]) -> dict[int, str]:
            before = {i: self.events[i].happened_at for i in times}
            with self.repo.tx():
                state["project"] = self.repo.update_project(**project)
                for i, when in times.items():
                    self.repo.update_event(i, happened_at=when)
            self._reload_events()
            self._after_project()
            self.eventsChanged.emit()
            return before

        def do() -> None:
            state["times"] = write({"event_time_zone": zone},
                                   self.times_kept_in(zone) if keep_typed else {})

        def undo() -> None:
            write(state["project"], state["times"])

        return self._run("Change event time zone", do, undo)

    def delete_event(self, event_id: int) -> bool:
        state: dict[str, Any] = {}

        def do() -> None:
            state["snap"] = self.repo.delete_event(event_id)
            self._after_events()

        def undo() -> None:
            self.repo.restore_event(state["snap"])
            self._after_events()

        return self._run("Delete event", do, undo)

    # ----- event categories ------------------------------------------------ #

    def add_event_category(self, name: str, color: str, index: int | None = None) -> bool:
        state: dict[str, Any] = {}

        def do() -> int:
            if "snap" in state:
                self.repo.restore_choice(state["snap"])
                return state["id"]
            state["id"] = self.repo.add_event_category(name, color, index)
            return state["id"]

        def undo(category_id: int) -> None:
            other = next(c for c in self.event_categories if c != category_id)
            state["snap"] = self.repo.delete_event_category(category_id, other)

        return self._choice_command(f"Add event category “{name}”", do, undo)

    def update_event_category(self, category_id: int, **fields: Any) -> bool:
        return self._choice_command(
            "Edit event category",
            lambda: self.repo.update_event_category(category_id, **fields),
            lambda old: self.repo.update_event_category(category_id, **old))

    def move_event_category(self, category_id: int, new_index: int) -> bool:
        return self._choice_command(
            "Reorder event categories",
            lambda: self.repo.move_event_category(category_id, new_index),
            lambda old: self.repo.move_event_category(category_id, old))

    def set_default_event_category(self, category_id: int) -> bool:
        return self._choice_command(
            "Set default event category",
            lambda: self.repo.set_default_event_category(category_id),
            lambda old: self.repo.set_default_event_category(old))

    def delete_event_category(self, category_id: int, reassign_to: int) -> bool:
        return self._choice_command(
            f"Delete event category “{self.event_categories[category_id].name}”",
            lambda: self.repo.delete_event_category(category_id, reassign_to),
            self.repo.restore_choice)

    # ===================================================================== #
    # Diagram
    # ===================================================================== #

    def legend_data(self):
        """Legend content for the current project settings, or None if hidden (FR-3.5)."""
        from causes.views.legend import LegendData, LegendEntry

        if not self.project.show_legend:
            return None
        levels = [LegendEntry(lv.color, lv.name, lv.definition, lv.eliminated)
                  for lv in self.ordered_levels()]
        statuses = ([LegendEntry(st.color, st.name) for st in self.ordered_statuses()]
                    if self.project.show_status else [])
        return LegendData(levels, statuses)

    def layout_nodes(self, expanded: bool = False) -> list[LayoutNode]:
        """The bone tree as layout input: numbers, roll-up colors, status dots.

        `expanded=True` ignores collapsed state (FR-8.3 "export fully expanded").
        """

        def build(bid: int) -> LayoutNode:
            b = self.tree.bones[bid]
            level = self.effective_level(bid)
            status = self.statuses.get(b.status_id) if b.status_id else None
            color = level.color if level else NEUTRAL_CATEGORY_COLOR
            progress = None
            if b.is_category:
                summary = self.summary(bid)
                progress = (summary.done, summary.total)
            return LayoutNode(
                id=bid, title=b.title, number=self.numbers[bid],
                children=[build(k) for k in self.tree.kids(bid)],
                color=color, status_color=status.color if status else None,
                collapsed=b.collapsed and not expanded, dimmed=bool(level and level.eliminated),
                pinned=self.pin_is_active(bid),
                progress=progress,
            )

        return [build(r) for r in self.tree.roots()]
