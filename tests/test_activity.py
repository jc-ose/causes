"""December 2026 upgrade, phase 7: Activity (docs/2026-12_planning)."""

from __future__ import annotations

import random
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from causes import activity
from causes.app import MainWindow
from causes.document import ProjectDocument
from causes.event_time import event_time
from causes.views import tasks as tasks_view
from causes.views.activity import ActivityDialog
from causes.views.tasks import TaskEditor, open_task_editor

DATA = Path(__file__).parent / "data"
ALL = ["evidence", "level", "status", "task", "event"]


@pytest.fixture(autouse=True)
def no_open_questions(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def show(doc, qtbot):
    """show("level", …) → the rows as (type, cause, what)."""
    dlg = ActivityDialog(doc)
    qtbot.addWidget(dlg)

    def run(*kinds: str) -> list[tuple[str, str, str]]:
        for kind, box in dlg.boxes.items():
            box.setChecked(kind in kinds)
        dlg.refresh()
        items = [dlg.tree.topLevelItem(i) for i in range(dlg.tree.topLevelItemCount())]
        return [tuple(item.text(c) for c in (1, 2, 3)) for item in items]

    run.dialog = dlg
    return run


def named(items: dict, name: str) -> int:
    return next(i for i, x in items.items() if x.name == name)


def cause(doc, title="c") -> int:
    return doc.add_bone(doc.tree.roots()[0], title)


# ----- what shows ------------------------------------------------------------ #

def test_only_evidence_at_first(doc, show):
    bone = cause(doc)
    doc.add_log_entry(bone, "Found it", None)
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    dlg = show.dialog
    assert dlg.kinds() == ["evidence"] and dlg.windowTitle() == "Activity"
    assert show("evidence") == [("Evidence", "1.1 c", "Found it")]
    assert dlg.tree.isColumnHidden(1) and dlg.count.text().startswith("1 entry across 1 cause")
    assert show() == [] and dlg.count.text() == "Tick what to show."


def test_level_and_status_changes(doc, show):
    bone = cause(doc)
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    doc.update_bone(bone, title="Renamed")
    doc.update_bone(bone, status_id=named(doc.statuses, "Blocked"))
    assert show("level", "status") == [
        ("Level", "1.1 Renamed", "Potential Contributor → Root Cause"),
        ("Status", "1.1 Renamed", "Not Started → Blocked")]
    assert show("status") == [("Status", "1.1 Renamed", "Not Started → Blocked")]


def test_pins(doc, show):
    bone = cause(doc)
    doc.add_bone(bone, "sub")
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    doc.set_pinned(bone, False)
    assert [r[2] for r in show("level")] == ["Pinned at Root Cause", "Unpinned"]


def test_task_changes(doc, show):
    bone = cause(doc)
    t = doc.add_task("Pull records", [bone])
    done = next(s.id for s in doc.ordered_task_states() if s.name == "Done")
    doc.update_task(t, state_id=done)
    doc.update_task(t, assignee="Ana", due_date="2027-01-05")
    doc.update_task(t, critical=True)
    doc.update_task(t, notes="not shown")
    doc.update_task(t, title="Pull all records")
    name = f"#{t} Pull all records: "
    assert show("task") == [("Task", "1.1 c", name + what) for what in (
        "created", "To do → Done", "assignee none → Ana; due none → 2027-01-05",
        "marked critical", "renamed from “Pull records”")]
    doc.delete_task(t)
    assert show("task")[-1] == ("Task", "", name + "deleted")


def test_events_sit_at_the_time_they_happened(doc, show):
    bone = cause(doc)
    doc.add_log_entry(bone, "Written today")
    past = doc.add_event("Trip", "2020-01-01T08:00:00Z", 1)
    doc.add_event("Planned", "2999-01-01T08:00:00Z")
    rows = show("evidence", "event")
    assert [r[2] for r in rows] == ["Incident: Trip", "Written today",
                                    "Other: Planned (upcoming)"]
    assert show.dialog.tree.topLevelItem(0).text(0) == event_time(
        doc.events[past].happened_at)


def test_names_of_deleted_things(doc, show):
    bone = cause(doc, "Gone")
    level = named(doc.levels, "Direct Cause")
    doc.set_level(bone, level)
    doc.update_level(level, name="Direct")
    assert show("level")[0][2] == "Potential Contributor → Direct"  # its current name
    doc.delete_level(level, named(doc.levels, "Root Cause"))
    doc.delete_bone(bone)
    assert show("level") == [
        ("Level", "Gone (deleted)", "Potential Contributor → Direct"),
        ("Level", "", "Level “Direct” deleted; anything using it moved to “Root Cause”")]


# ----- undone changes --------------------------------------------------------- #

def test_undone_changes_disappear_and_redone_ones_return(doc, show):
    bone = cause(doc)
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    t = doc.add_task("T", [bone])
    first = [(r.at, r.what) for r in show.dialog.rows()] if show("level", "task") else []
    assert len(first) == 2
    doc.undo_stack.undo()
    assert [r[0] for r in show("level", "task")] == ["Level"]
    doc.undo_stack.undo()
    assert show("level", "task") == []
    doc.undo_stack.redo()
    doc.undo_stack.redo()
    show("level", "task")
    assert [(r.at, r.what) for r in show.dialog.rows()] == first  # at their first time
    doc.delete_task(t)
    doc.undo_stack.undo()
    assert [r[2] for r in show("task")] == [f"#{t} T: created"]


@pytest.mark.parametrize("seed", range(4))
def test_the_changes_shown_add_up(doc, seed):
    """Followed one after another, the changes shown lead to how things are now."""
    rng = random.Random(seed)
    bones = [cause(doc, f"c{i}") for i in range(3)]
    tasks = [doc.add_task(f"t{i}", [bones[i]]) for i in range(2)]
    start = {("bone", b, k): getattr(doc.bone(b), k) for b in bones
             for k in ("level_id", "status_id")}
    start |= {("task", t, "state_id"): doc.tasks[t].state_id for t in tasks}
    log = activity.ChangeLog()
    for _ in range(300):
        match rng.randrange(7):
            case 6:  # may turn a cause into a category or back, or unpin a parent
                parent = rng.choice([None, doc.tree.roots()[0], *bones])
                doc.move_bone(rng.choice(bones), parent, 0)
            case 0:
                doc.set_level(rng.choice(bones), rng.choice(list(doc.levels)))
            case 1:
                doc.update_bone(rng.choice(bones), status_id=rng.choice(list(doc.statuses)))
            case 2:
                doc.update_task(rng.choice(tasks), state_id=rng.choice(list(doc.task_states)))
            case 3:
                doc.update_bone(rng.choice(bones), title=f"r{rng.random()}")
            case 4:
                for _ in range(rng.randrange(5)):
                    if doc.undo_stack.index() > 5:
                        doc.undo_stack.undo()
            case _:
                for _ in range(rng.randrange(5)):
                    doc.undo_stack.redo()
        if rng.random() < 0.3:
            log.add(doc.repo.history_since(log.last_id, activity.ENTITIES))
    log.add(doc.repo.history_since(log.last_id, activity.ENTITIES))
    now = dict(start)
    for c in log.changes():
        if c.kinds and c.action in ("update", "move"):
            for k in c.changed:
                if (c.entity, c.entity_id, k) in now:
                    assert now[c.entity, c.entity_id, k] == c.before[k]
                    now[c.entity, c.entity_id, k] = c.after[k]
    assert now == {(e, i, k): getattr(doc.bone(i) if e == "bone" else doc.tasks[i], k)
                   for e, i, k in start}


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
def test_history_from_older_versions(tmp_path, version, qtbot):
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    doc = ProjectDocument.open(path)
    dlg = ActivityDialog(doc)
    for box in dlg.boxes.values():
        box.setChecked(True)
    assert dlg.tree.topLevelItemCount() >= (version >= 3)  # v1 and v2 have only bones
    assert all("?" not in dlg.tree.topLevelItem(i).text(3)
               for i in range(dlg.tree.topLevelItemCount()))
    dlg.close()
    dlg.deleteLater()
    doc.close()


# ----- the window -------------------------------------------------------------- #

@pytest.fixture
def win(qtbot, tmp_path, settings):
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(ProjectDocument.create(tmp_path / "s.causes", "S", "P", display_name="Ana"))
    return w


def test_double_click_opens_each_kind(win, monkeypatch):
    doc = win.doc
    bone = cause(doc)
    entry = doc.add_log_entry(bone, "Found it")
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    task = doc.add_task("T", [bone])
    event = doc.add_event("Trip", "2020-01-01T08:00:00Z")
    win.show_activity()
    dlg = win.activity
    for box in dlg.boxes.values():
        box.setChecked(True)
    items = {dlg.tree.topLevelItem(i).text(1): dlg.tree.topLevelItem(i)
             for i in range(dlg.tree.topLevelItemCount())}
    assert {i.text(4) for i in items.values()} == {"Ana"}
    win.show_mode("events")
    win.clear_selection()
    dlg.tree.itemActivated.emit(items["Level"], 0)
    assert win.mode() == "causes" and win.tree.current_bone() == bone
    dlg.tree.itemActivated.emit(items["Event"], 0)
    assert win.mode() == "events" and win.events_panel.current_event() == event
    dlg.tree.itemActivated.emit(items["Evidence"], 0)
    assert win.mode() == "causes" and win.details.evidence.card_for(entry) is not None
    opened = []
    monkeypatch.setattr(tasks_view, "open_task_editor", lambda _d, t, _p: opened.append(t))
    win.activity.openTask.disconnect()
    win.activity = None
    win.show_activity()
    win.activity.openTask.emit(task)
    assert opened == [task]


def test_a_deleted_cause_has_nothing_to_open(win):
    bone = cause(win.doc)
    win.doc.set_level(bone, named(win.doc.levels, "Root Cause"))
    win.doc.delete_bone(bone)
    win.show_activity()
    win.activity.boxes["level"].setChecked(True)
    item = win.activity.tree.topLevelItem(0)
    win.activity.tree.itemActivated.emit(item, 0)
    assert item.text(2) == "c (deleted)"


def test_choices_are_remembered(win, settings, tmp_path):
    win.show_activity()
    win.activity.boxes["level"].setChecked(True)
    win.activity.boxes["evidence"].setChecked(False)
    win.activity.newest_first.setChecked(True)
    win._set_doc(ProjectDocument.create(tmp_path / "2.causes", "2"))
    assert win.activity is None
    win.show_activity()
    assert win.activity.kinds() == ["level"] and win.activity.newest_first.isChecked()
    win.activity.boxes["level"].setChecked(False)
    win._set_doc(ProjectDocument.create(tmp_path / "3.causes", "3"))
    win.show_activity()
    assert win.activity.kinds() == []


def test_it_stays_live_and_keeps_the_row(win, qtbot):
    doc = win.doc
    bone = cause(doc)
    doc.add_log_entry(bone, "one")
    doc.add_log_entry(bone, "two")
    win.show_activity()
    tree = win.activity.tree
    win.activity.boxes["status"].setChecked(True)
    tree.setCurrentItem(tree.topLevelItem(1))
    doc.add_log_entry(bone, "three")
    doc.update_bone(bone, status_id=named(doc.statuses, "Blocked"))
    qtbot.waitUntil(lambda: tree.topLevelItemCount() == 4)
    assert tree.currentItem().text(3) == "two"
    win.activity.close()
    doc.add_log_entry(bone, "four")
    qtbot.wait(5)
    assert tree.topLevelItemCount() == 4  # no work while closed
    win.show_activity()
    assert tree.topLevelItemCount() == 5


# ----- the task editor ---------------------------------------------------------- #

def test_enter_after_the_title_saves_and_closes(doc, qtbot):
    bone = cause(doc)
    t = doc.add_task("New task", [bone])
    ed = open_task_editor(doc, t, None)  # deletes itself when closed
    assert ed.close_btn.isDefault() and not ed.add_bone_btn.autoDefault()
    assert ed.focusWidget() is ed.title and ed.title.selectedText() == "New task"
    qtbot.keyClicks(ed.title, "Pull records")
    qtbot.keyClick(ed.title, Qt.Key.Key_Return)
    assert not ed.isVisible() and doc.tasks[t].title == "Pull records"


def test_enter_elsewhere_in_the_task_editor(doc, qtbot):
    bone = cause(doc)
    ed = TaskEditor(doc, doc.add_task("T", [bone]))
    qtbot.addWidget(ed)
    ed.show()
    qtbot.keyClick(ed.notes, Qt.Key.Key_Return)
    assert ed.isVisible() and ed.notes.toPlainText() == "\n"
    went = []
    ed.boneClicked.connect(went.append)
    ed.bones.setCurrentRow(0)
    qtbot.keyClick(ed.bones, Qt.Key.Key_Return)
    assert ed.isVisible() and went == [bone]
    ed.close()


# ----- review fixes -------------------------------------------------------------- #

def test_a_new_level_doesnt_take_over_a_deleted_ones_rows(doc, show):
    bone = cause(doc)
    doc.add_level("OLD", "#112233")
    old = named(doc.levels, "OLD")
    doc.set_level(bone, old)
    doc.delete_level(old, named(doc.levels, "Root Cause"))
    doc.add_level("BRAND NEW", "#445566")
    assert named(doc.levels, "BRAND NEW") == old  # the id is reused
    assert [r[2] for r in show("level")] == [
        "Potential Contributor → OLD",
        "Level “OLD” deleted; anything using it moved to “Root Cause”"]
    item = show.dialog.tree.topLevelItem(0)
    assert item.icon(3).pixmap(12, 12).toImage().pixelColor(6, 6).name() == "#112233"


def test_becoming_a_category_and_back(doc, show):
    bone = cause(doc)
    doc.set_level(bone, named(doc.levels, "Root Cause"))
    doc.update_bone(bone, status_id=named(doc.statuses, "Blocked"))
    doc.move_bone(bone, None, 0)
    doc.move_bone(bone, doc.tree.roots()[1], 0)
    assert [r[2] for r in show("level")][1:] == [
        "Root Cause → none (became a category)",
        "none → Potential Contributor (became a cause)"]
    assert [r[2] for r in show("status")][1:] == [
        "Blocked → none (became a category)", "none → Not Started (became a cause)"]


def test_undoing_a_deletion_before_undos_were_recorded(doc, show):
    t = doc.add_task("T", [cause(doc)])
    doc.delete_task(t)
    doc.undo_stack.undo()
    doc.repo.conn.execute("UPDATE history SET via = NULL")
    assert [r[2] for r in show("task")] == [f"#{t} T: created"]


def test_closing_with_text_still_being_typed(win, qtbot):
    doc = win.doc
    bone = cause(doc)
    win.select_bone(bone)
    win.show_activity()
    dialog = win.activity
    win.details.description.setPlainText("half a thought")
    win._set_doc(None)
    assert not dialog._timer.isActive()
    qtbot.wait(10)  # qtbot fails the test if the timer runs into the closed project
    assert not any(isinstance(w, ActivityDialog) for w in win.children())


def test_enter_presses_a_button_that_has_the_focus(doc, qtbot, monkeypatch):
    bone = cause(doc)
    ed = TaskEditor(doc, doc.add_task("T", [bone]))
    qtbot.addWidget(ed)
    ed.show()
    ed.bones.setCurrentRow(0)
    qtbot.keyClick(ed.remove_bone_btn, Qt.Key.Key_Return)
    assert ed.isVisible() and ed.bones.count() == 0
    ed.close()


def test_tooltips_show_titles_as_typed(doc, show):
    bone = cause(doc, "<b>a</b>\nb")
    doc.add_log_entry(bone, "x < y <i>z</i>")
    show("evidence")
    item = show.dialog.tree.topLevelItem(0)
    assert item.text(2) == "1.1 <b>a</b> b"
    assert "&lt;b&gt;" in item.toolTip(2) and "&lt;i&gt;" in item.toolTip(3)


def test_opening_a_row_whose_cause_is_filtered_out(win, qtbot):
    doc = win.doc
    bone, other = cause(doc, "hidden one"), cause(doc, "match")
    win.select_bone(other)
    win.filter_panel.text.setText("match")
    qtbot.wait(400)
    win.show_bone(bone)
    qtbot.wait(50)
    index = win.tree.currentIndex()
    assert win.tree.current_bone() == bone
    assert not win.tree.isRowHidden(index.row(), index.parent())
