"""December 2026 upgrade, phase 4: events data and table (docs/2026-12_planning)."""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QDateTime, QSettings, Qt, QTime, QUrl
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from fishy import event_time
from fishy.app import MainWindow, create_sample_project
from fishy.document import ProjectDocument
from fishy.export import write_events_csv
from fishy.export.data import EVENT_CSV_COLUMNS, project_dict
from fishy.markdown_render import event_ids, render, summary_line
from fishy.storage import db
from fishy.views import events as events_view
from fishy.views import evidence as evidence_view
from fishy.views.choices_dialog import ChoicesDialog
from fishy.views.events import EventEditor, event_label_fn
from fishy.views.evidence import (
    EntryEditor,
    TimelineDialog,
    bone_label_fn,
    make_markdown_view,
)
from fishy.views.tasks import TaskEditor, task_info_fn

DATA = Path(__file__).parent / "data"
CATEGORIES = ["Incident", "Change", "Action", "Observation", "Other"]
T1, T2, T3 = "2026-11-02T08:15:00.000Z", "2026-11-02T09:40:00.000Z", "2027-01-10T07:00:00.000Z"
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture(autouse=True)
def no_open_questions(monkeypatch):
    """A test that fails with unsaved text in an editor mustn't hang on a real question."""
    monkeypatch.setattr(QMessageBox, "question", lambda *_: YES)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def win(qtbot, tmp_path, settings):
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    doc = ProjectDocument.create(tmp_path / "s.fishy", "S", "P", display_name="T")
    doc.now = lambda: "2026-12-01T00:00:00.000Z"
    w._set_doc(doc)
    return w


@pytest.fixture
def answers(monkeypatch):
    """Answer each question box from a list; `asked` collects the texts."""
    asked, replies = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text, *_a: (
        asked.append(text), replies.pop(0))[1])
    return asked, replies


def category(doc, name) -> int:
    return next(c.id for c in doc.event_categories.values() if c.name == name)


# ----- data ----------------------------------------------------------------- #

@pytest.mark.parametrize("version", [1, 2, 3, 4])
def test_old_files_upgrade_with_a_backup_and_categories(tmp_path, version, qapp):
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    doc = ProjectDocument.open(path)
    assert db.schema_version(doc.repo.conn) == db.latest_version()
    assert [c.name for c in doc.ordered_event_categories()] == CATEGORIES
    assert [c.name for c in doc.ordered_event_categories() if c.is_default] == ["Other"]
    assert doc.events == {}
    assert Path(f"{path}.bak-v{version}").exists()
    doc.close()


def test_event_edits_undo_and_keep_their_id(doc):
    a = doc.add_event("Pump 3 tripped", T1, category(doc, "Incident"), "High temp")
    assert (doc.events[a].happened_at, doc.event_category(a).name) == (T1, "Incident")
    doc.update_event(a, title="Pump 3 stopped")
    doc.delete_event(a)
    b = doc.add_event("Next", T2)
    assert b > a and doc.event_category(b).name == "Other"
    for _ in range(2):
        doc.undo_stack.undo()
    assert doc.events[a].title == "Pump 3 stopped" and b not in doc.events
    doc.undo_stack.undo()
    assert doc.events[a].title == "Pump 3 tripped"
    for _ in range(3):
        doc.undo_stack.redo()
    assert list(doc.events) == [b]
    assert doc.repo.history(1)[0]["via"] == "redo"


def test_events_need_a_title_and_an_exact_time(doc):
    errors = []
    doc.error.connect(errors.append)
    assert doc.add_event("  ", T1) is None
    for bad in ("", "yesterday", "2026-11-02T08:15:00", None):
        assert doc.add_event("x", bad) is None
    assert doc.add_event("x", T1, category_id=999) is None
    assert len(errors) == 6 and doc.events == {}


def test_times_are_stored_in_one_utc_format(doc):
    a = doc.add_event("later", "2026-11-02T10:00:00+01:00")
    b = doc.add_event("earlier", "2026-11-02T08:59:00Z")
    assert doc.events[a].happened_at == "2026-11-02T09:00:00.000Z"
    assert list(doc.events) == [b, a]  # oldest first


@pytest.mark.parametrize("year", [1905, 1962, 1970, 2026, 2100])
def test_local_times_round_trip_even_before_1970(qapp, year):
    local = QDateTime(QDate(year, 7, 1), QTime(6, 30, 59))
    stored = event_time.to_utc(local)
    assert stored.endswith(":00.000Z")
    assert event_time.event_time(stored) == f"{year}-07-01 06:30"


def test_upcoming_follows_the_clock(doc):
    a = doc.add_event("Planned", T3)
    doc.now = lambda: T2
    assert doc.is_event_upcoming(a)
    doc.now = lambda: T3
    assert not doc.is_event_upcoming(a)


def test_deleting_a_category_moves_its_events_and_undoes(doc):
    change, action = category(doc, "Change"), category(doc, "Action")
    a = doc.add_event("x", T1, change)
    doc.set_default_event_category(change)
    doc.delete_event_category(change, action)
    assert doc.event_category(a).name == "Action" and doc.event_categories[action].is_default
    doc.undo_stack.undo()
    assert doc.event_category(a).id == change and doc.event_categories[change].is_default
    assert [c.name for c in doc.ordered_event_categories()] == CATEGORIES


# ----- exports -------------------------------------------------------------- #

def test_events_csv_and_json(doc, tmp_path):
    doc.now = lambda: T2
    a = doc.add_event("-40 °C soak", T1, category(doc, "Action"), "line 1\nline 2")
    b = doc.add_event("Planned", T3)
    write_events_csv(doc, tmp_path / "e.csv")
    raw = (tmp_path / "e.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw
    with open(tmp_path / "e.csv", encoding="utf-8-sig", newline="") as f:
        head, first, second = csv.reader(f)
    assert head == EVENT_CSV_COLUMNS
    assert first[:6] == [str(a), event_time.event_time(T1), "Action", "'-40 °C soak",
                         "line 1\nline 2", "no"]
    assert second[5] == "yes"
    write_events_csv(doc, tmp_path / "e.csv", [b])
    assert len((tmp_path / "e.csv").read_text("utf-8-sig").splitlines()) == 2
    out = project_dict(doc)
    assert [c["name"] for c in out["event_categories"]] == CATEGORIES
    assert [(e["id"], e["happened_at"], e["category"]) for e in out["events"]] == [
        (a, T1, "Action"), (b, T3, "Other")]


# ----- references ----------------------------------------------------------- #

def test_event_references_render_current_title_and_time(doc):
    a = doc.add_event("Pump <3> tripped", T1)
    label = event_label_fn(doc)
    md = f"See [[event:{a}]] and [[event:99]], not `[[event:{a}]]`"
    out = render(md, event_label=label)
    assert f'<a href="fishy-event:{a}">Pump &lt;3&gt; tripped ({event_time.event_time(T1)})' in out
    assert "<s>deleted event #99</s>" in out and f"<code>[[event:{a}]]</code>" in out
    doc.update_event(a, title="Renamed")
    assert summary_line(md, event_label=label).startswith("See Renamed (")
    assert event_ids(md) == [a, 99]


def test_clicking_a_reference_opens_the_event(doc_with_cause, qtbot, monkeypatch):
    doc, _ = doc_with_cause
    a = doc.add_event("Trip", T1)
    opened = []
    monkeypatch.setattr(evidence_view, "open_event_editor", lambda _d, e, _w: opened.append(e))
    view = make_markdown_view(doc)
    qtbot.addWidget(view)
    view.set_markdown(f"[[event:{a}]]")
    view.eventClicked.emit(a)
    qtbot.waitUntil(lambda: opened == [a])
    doc.update_event(a, title="Renamed trip")
    assert "Renamed trip" in view.toPlainText()


def test_link_event_inserts_a_reference(doc_with_cause, qtbot, monkeypatch):
    doc, bone = doc_with_cause
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    ed = EntryEditor(doc, bone)
    qtbot.addWidget(ed)
    ed._link_event()
    assert "no events yet" in told[0] and ed.body() == ""
    a = doc.add_event("Trip", T1)
    monkeypatch.setattr(evidence_view, "pick_event", lambda *_: a)
    ed._link_event()
    assert ed.body() == f"[[event:{a}]]"


def test_deleting_a_referenced_event_asks(win, answers):
    doc = win.doc
    asked, replies = answers
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    a = doc.add_event("Trip", T1)
    doc.add_log_entry(bone, f"[[event:{a}]]")
    panel = win.events_panel
    panel.select_event(a)
    replies += [NO, YES]
    panel.delete_current()
    assert a in doc.events and "referenced in 1 log entry" in asked[0]
    panel.delete_current()
    assert a not in doc.events
    b = doc.add_event("Unreferenced", T1)
    panel.select_event(b)
    panel.delete_current()
    assert b not in doc.events and len(asked) == 2


# ----- editor --------------------------------------------------------------- #

def test_the_editor_saves_one_undo_step(doc, qtbot):
    ed = EventEditor(doc)
    qtbot.addWidget(ed)
    assert ed.category.currentText() == "Other" and not ed.save_btn.isEnabled()
    ed.accept()
    assert doc.events == {}
    ed.title.setText("Trip")
    ed.when.setDate(event_time.to_local(T1).date())
    ed.when.setTime(event_time.to_local(T1).time())
    ed.category.setCurrentIndex(0)
    ed.description.setPlainText("why")
    ed.accept()
    event = doc.events[ed.event_id]
    assert (event.title, event.happened_at, event.description) == ("Trip", T1, "why")
    assert doc.undo_stack.count() == 1


def test_editing_leaves_an_untouched_time_alone(doc, qtbot):
    # 01:30 happens twice when the clocks go back; converting it again could pick the other.
    a = doc.add_event("Trip", "2026-11-01T06:30:00Z")
    ed = EventEditor(doc, a)
    qtbot.addWidget(ed)
    ed.title.setText("Tripped")
    assert ed._changes() == {"title": "Tripped"}
    ed.accept()
    assert doc.events[a].happened_at == "2026-11-01T06:30:00.000Z"
    unchanged = EventEditor(doc, a)
    qtbot.addWidget(unchanged)
    unchanged.accept()
    assert doc.undo_stack.count() == 2


def test_leaving_the_editor_with_changes_asks(doc, qtbot, answers):
    asked, replies = answers
    a = doc.add_event("Trip", T1)
    ed = EventEditor(doc, a)
    qtbot.addWidget(ed)
    ed.show()
    ed.title.setText("Half typed")
    replies += [NO, YES]
    ed.reject()
    assert ed.isVisible()
    ed.reject()
    assert not ed.isVisible() and doc.events[a].title == "Trip" and len(asked) == 2


def test_the_editor_lists_entries_and_opens_them(win, qtbot):
    doc = win.doc
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    a = doc.add_event("Trip", T1)
    entry = doc.add_log_entry(bone, f"[[event:{a}]]", "Finding")
    ed = EventEditor(doc, a, win)
    assert ed.refs.item(0).text() == "1.1 c — Finding"
    with qtbot.waitSignal(ed.openEntry) as got:
        ed.refs.itemActivated.emit(ed.refs.item(0))
    assert got.args == [bone, entry]


# ----- table ---------------------------------------------------------------- #

def test_the_table_sorts_marks_and_filters(win):
    doc, panel = win.doc, win.events_panel
    assert panel.stack.isHidden() and "No events yet" in panel.empty.text()
    planned = doc.add_event("Planned", T3, category(doc, "Change"))
    trip = doc.add_event("Trip", T1, category(doc, "Incident"), "High **temp**")
    restart = doc.add_event("Restart", T2, category(doc, "Action"))
    assert panel.proxy.visible_event_ids() == [trip, restart, planned]
    assert "(upcoming)" in panel.proxy.index(2, 0).data()
    assert "(upcoming)" not in panel.proxy.index(0, 0).data()
    assert panel.proxy.index(0, 3).data() == "High temp"
    assert panel.summary.text() == "3 events · 1 upcoming"
    panel.search.setText("temp")
    assert panel.proxy.visible_event_ids() == [trip]
    assert panel.summary.text() == "1 of 3 events · 1 upcoming"
    panel.search.setText("nothing like it")
    assert panel.empty.text() == "No events match."
    panel.select_event(planned)  # e.g. just added: it must not stay hidden
    assert panel.current_event() == planned and panel.search.text() == ""


def test_an_upcoming_event_becomes_ordinary_as_time_passes(win):
    doc, panel = win.doc, win.events_panel
    doc.add_event("Planned", T3)
    doc.now = lambda: "2027-02-01T00:00:00.000Z"
    panel.check_upcoming()
    assert panel.summary.text() == "1 event"
    assert "(upcoming)" not in panel.proxy.index(0, 0).data()


def test_selection_survives_other_edits(win):
    doc, panel = win.doc, win.events_panel
    a, b = doc.add_event("a", T1), doc.add_event("b", T2)
    panel.select_event(b)
    c = doc.add_event("c", T3)
    assert panel.current_event() == b
    doc.delete_event(a)
    doc.update_event(b, happened_at=T1)
    assert panel.current_event() == b and c in doc.events


def test_keys_and_menu_act_on_the_current_event(win, qtbot, monkeypatch):
    doc, panel = win.doc, win.events_panel
    win.show_top("events")
    a = doc.add_event("a", T1)
    panel.select_event(a)
    opened = []
    monkeypatch.setattr(events_view, "open_event_editor", lambda _d, e, _p: opened.append(e))
    qtbot.keyClick(panel.table, Qt.Key.Key_Return)
    panel.table.doubleClicked.emit(panel.table.currentIndex())
    assert opened == [a, a]
    menu = panel.context_menu()
    categories = menu.actions()[1].menu().actions()
    assert [x.text() for x in categories] == [*CATEGORIES[:4], "Other  (current)"]
    categories[0].trigger()
    assert doc.event_category(a).name == "Incident"
    qtbot.keyClick(panel.table, Qt.Key.Key_Delete)
    assert doc.events == {}


def test_adding_from_the_panel_selects_the_event(win, monkeypatch):
    def fill_in(editor):
        editor.title.setText("New one")
        editor.accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EventEditor, "exec", fill_in)
    win.events_panel.add_event()
    event = win.doc.events[win.events_panel.current_event()]
    assert event.title == "New one"


# ----- main window ---------------------------------------------------------- #

def test_the_switch_swaps_the_top_pane(win):
    win.show_top("events")
    assert win.events_panel.stack.isHidden() and win.events_panel.isVisible()
    assert win.events_panel.bar.isVisible() and not win.view.isVisible()
    assert win.tree.isVisible() and win.details.isVisible()
    assert win.pane_actions["diagram"].text() == "Events"
    assert not any(a.isEnabled() for a in win.view_actions)
    win.top_buttons["diagram"].click()
    assert win.view.isVisible() and not win.events_panel.bar.isVisible()
    assert all(a.isEnabled() for a in win.view_actions)
    win.show_panes("editor")
    win.show_top("events")
    assert win.top_pane.isVisible() and win.editor_split.isVisible()


def test_pop_out_and_back(win):
    doc, panel = win.doc, win.events_panel
    a = doc.add_event("a", T1)
    win.show_top("events")
    panel.pop_btn.click()
    popped = win.events_window
    assert popped.isVisible() and panel.window() is popped and panel.bar.window() is popped
    assert win.view.isVisible() and panel.pop_btn.text() == "Put back"
    win.top_buttons["events"].click()  # it's already open: no empty pane
    assert win.top_view() == "diagram" and win.top_buttons["diagram"].isChecked()
    panel.select_event(a)
    panel.pop_btn.click()
    assert win.events_window is None and win.top_view() == "events"
    assert panel.window() is win and panel.bar.isVisible() and panel.current_event() == a
    panel.pop_btn.click()
    win.events_window.close()
    assert win.events_window is None and win.top_view() == "diagram"
    assert not panel.bar.isVisible()


def test_changing_projects_while_popped_out(win, tmp_path):
    win.doc.add_event("a", T1)
    win.events_panel.pop_btn.click()
    win._set_doc(ProjectDocument.create(tmp_path / "2.fishy", "2"))
    assert win.events_window is None and win.events_panel.window() is win
    assert win.events_panel.model.rowCount() == 0
    win._set_doc(None)
    assert not win.events_panel.isEnabled() and not win.events_csv_act.isEnabled()


def test_the_choice_of_view_is_remembered(win, settings, qtbot):
    win.show_top("events")
    win.close()
    again = MainWindow(settings)
    qtbot.addWidget(again)
    assert again.top_view() == "events" and again.top_buttons["events"].isChecked()


def test_the_sample_project_has_events(tmp_path, qapp):
    doc = create_sample_project(tmp_path / "s.fishy")
    assert len(doc.events) == 5
    doc.close()


# ----- definitions ---------------------------------------------------------- #

def test_event_categories_are_edited_in_definitions(doc, qtbot, monkeypatch):
    dlg = ChoicesDialog(doc)
    qtbot.addWidget(dlg)
    tab = dlg.event_categories_tab
    assert dlg.tabs.tabText(3) == "Event categories" and not hasattr(tab, "role")
    a = doc.add_event("a", T1, category(doc, "Incident"))
    tab.reload()
    assert tab.usage.text() == "Used by 1 event"
    tab.name.setText("Failure")
    tab.name.editingFinished.emit()
    assert doc.event_category(a).name == "Failure"
    monkeypatch.setattr(QInputDialog, "getText", lambda *_: ("Test", True))
    tab._add()
    assert doc.ordered_event_categories()[1].name == "Test"
    tab.list.setCurrentRow(0)
    shown = []
    monkeypatch.setattr(QInputDialog, "getItem", lambda _p, title, text, *_: (
        shown.append((title, text)), ("Test", True))[1])
    tab._delete()
    assert shown == [("Reassign events", "1 event uses “Failure”. Move them to:")]
    assert doc.event_category(a).name == "Test"


# ----- review fixes --------------------------------------------------------- #

def test_enter_on_a_reference_then_no_neither_saves_nor_closes(win, qtbot, answers):
    doc = win.doc
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    a = doc.add_event("Trip", T1)
    entry = doc.add_log_entry(bone, f"[[event:{a}]]", "Finding")
    ed = EventEditor(doc, a, win)
    went = []
    ed.openEntry.connect(lambda *x: went.append(x))
    ed.show()
    ed.title.setText("Half typed")
    ed.refs.setFocus()
    ed.refs.setCurrentRow(0)
    answers[1].extend([NO, YES])
    qtbot.keyClick(ed.refs, Qt.Key.Key_Return)
    assert ed.isVisible() and doc.events[a].title == "Trip" and went == []
    qtbot.keyClick(ed.refs, Qt.Key.Key_Return)
    assert not ed.isVisible() and doc.events[a].title == "Trip" and went == [(bone, entry)]


@pytest.mark.parametrize("typed", ["2026-11-02 08:15", "202611020815", "2026-1102 0815"])
def test_typing_a_date_as_it_is_shown(doc, qtbot, typed):
    ed = EventEditor(doc)
    qtbot.addWidget(ed)
    ed.show()
    ed.when.setDateTime(QDateTime(QDate(2026, 12, 23), QTime(10, 0)))
    ed.when.setFocus(Qt.FocusReason.TabFocusReason)
    ed.when.setCurrentSection(ed.when.Section.YearSection)
    ed.when.setSelectedSection(ed.when.Section.YearSection)
    qtbot.keyClicks(ed.when, typed)
    assert ed.when.text() == "2026-11-02 08:15"


def test_short_months_and_days_still_use_the_separator(doc, qtbot):
    ed = EventEditor(doc)
    qtbot.addWidget(ed)
    ed.show()
    ed.when.setDateTime(QDateTime(QDate(2026, 12, 23), QTime(10, 0)))
    ed.when.setFocus(Qt.FocusReason.TabFocusReason)
    ed.when.setSelectedSection(ed.when.Section.YearSection)
    qtbot.keyClicks(ed.when, "2026-3-5 8:15")
    ed.when.interpretText()
    assert ed.when.text() == "2026-03-05 08:15"


def test_a_time_the_clocks_skip_moves_forward():
    code = (
        "from PySide6.QtWidgets import QApplication; app = QApplication([])\n"
        "from PySide6.QtCore import QDate, QTime\n"
        "from fishy import event_time as t\n"
        "s = t.wall_to_utc(QDate(2026, 3, 8), QTime(2, 30)); print(s, t.event_time(s))\n"
        "s = t.wall_to_utc(QDate(2026, 3, 8), QTime(1, 30)); print(s)")
    assert run_in_zone("America/New_York", code) == [
        "2026-03-08T07:30:00.000Z 2026-03-08 03:30", "2026-03-08T06:30:00.000Z"]


def test_old_zones_with_odd_offsets_keep_their_minute():
    code = ("from PySide6.QtCore import QDate, QTime\n"
            "from fishy import event_time as t\n"
            "print(t.event_time(t.wall_to_utc(QDate(1905, 1, 20), QTime(21, 24))))")
    assert run_in_zone("Europe/Paris", code) == ["1905-01-20 21:24"]


def run_in_zone(zone: str, code: str) -> list[str]:
    if sys.platform == "win32":
        pytest.skip("Windows takes the time zone from the system, not TZ")
    env = {**os.environ, "TZ": zone, "QT_QPA_PLATFORM": "offscreen"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                         check=True, cwd=Path(__file__).parents[1])
    return out.stdout.split("\n")[:-1]


def test_switching_views_keeps_the_diagram_where_it_was(win, qtbot):
    win.doc.add_bone(win.doc.tree.roots()[0], "c")
    qtbot.wait(50)
    win.view.auto_fit = False
    win.view.scale(3, 3)
    before = win.view.transform()
    win.show_top("events")
    win.show_top("diagram")
    win._toggle_events_window()
    win.show_top("events")
    win.events_window.close()
    qtbot.wait(50)
    assert win.view.transform() == before and not win.view.auto_fit


def test_summaries_show_titles_exactly(doc_with_cause):
    doc, bone = doc_with_cause
    title = "PT_101_high *hot* [[bone:1]] `x`"
    a = doc.add_event(title, T1)
    t = doc.add_task(title, [bone])
    doc.rename_bone(bone, title)
    md = f"# See *this*: [[event:{a}]] / [[task:{t}]] / [[bone:{bone}]]"
    out = summary_line(md, bone_label_fn(doc), 400, task_label=task_info_fn(doc),
                       event_label=event_label_fn(doc))
    assert out == (f"See this: {title} ({event_time.event_time(T1)}) / {title} / 1.1 {title}")
    assert summary_line("x [[event:99]]", event_label=event_label_fn(doc)) == \
        "x deleted event #99"


def test_links_in_the_event_preview_do_nothing(doc_with_cause, qtbot):
    doc, bone = doc_with_cause
    t = doc.add_task("T", [bone])
    ed = EventEditor(doc)
    qtbot.addWidget(ed)
    clicked = []
    ed.preview.taskClicked.connect(clicked.append)
    ed.preview.taskToggled.connect(clicked.append)
    for scheme in ("fishy-task", "fishy-task-toggle"):
        ed.preview.anchorClicked.emit(QUrl(f"{scheme}:{t}"))
    assert clicked == [] and not doc.is_task_done(t)


def test_delete_moves_on_to_the_next_event(win):
    doc, panel = win.doc, win.events_panel
    a, b, c = (doc.add_event(n, f"2026-0{i}-01T00:00:00Z") for i, n in enumerate("abc", 1))
    panel.select_event(b)
    panel.delete_current()
    assert panel.current_event() == c
    panel.delete_current()
    assert panel.current_event() == a
    panel.delete_current()
    assert panel.current_event() is None


def test_the_timeline_keeps_its_row_when_events_change(doc_with_cause, qtbot):
    doc, bone = doc_with_cause
    doc.add_log_entry(bone, "one")
    doc.add_log_entry(bone, "two")
    dlg = TimelineDialog(doc)
    qtbot.addWidget(dlg)
    dlg.tree.setCurrentItem(dlg.tree.topLevelItem(1))
    doc.add_event("x", T1)
    assert dlg.tree.currentItem().text(2) == "two"


def test_going_to_an_entry_brings_the_main_window_forward(win, monkeypatch):
    raised = []
    monkeypatch.setattr(win, "activateWindow", lambda: raised.append(1))
    monkeypatch.setattr(EventEditor, "exec", lambda ed: ed.openEntry.emit(1, 1))
    monkeypatch.setattr(win, "open_entry", lambda *a: raised.append(a))
    win._toggle_events_window()
    events_view.open_event_editor(win.doc, None, win.events_panel)
    assert raised == [(1, 1), 1]


def test_typing_a_due_date_as_it_is_shown(doc, qtbot):
    t = doc.add_task("T", due_date="2026-12-23")
    ed = TaskEditor(doc, t)
    qtbot.addWidget(ed)
    ed.show()
    ed.due.setFocus(Qt.FocusReason.TabFocusReason)
    ed.due.setSelectedSection(ed.due.Section.YearSection)
    qtbot.keyClicks(ed.due, "2027-11-02")
    assert doc.tasks[t].due_date == "2027-11-02"
