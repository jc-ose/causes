"""Causes and Events modes (docs/superpowers/plans/2026-12-27-modes.md)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox, QToolButton

from causes.app import MainWindow
from causes.document import ProjectDocument
from causes.views.events import EventEditor, open_event_editor
from causes.views.tasks import open_task_editor

T1, T2 = "2026-11-02T08:15:00Z", "2026-11-03T09:40:00Z"


@pytest.fixture(autouse=True)
def no_open_questions(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def win(qtbot, tmp_path, settings):
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(ProjectDocument.create(tmp_path / "s.causes", "S", "P", display_name="T"))
    return w


@pytest.fixture
def linked(win):
    """A cause, and an event that one of its entries mentions."""
    doc = win.doc
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    event = doc.add_event("Trip", T1, 1, "Ran **hot**")
    return bone, event, doc.add_log_entry(bone, f"[[event:{event}]]", "Finding")


def trigger(win, shortcut: str) -> None:
    next(a for a in win.actions() if a.shortcut().toString() == shortcut).trigger()


def shown(*widgets) -> list[bool]:
    return [w.isVisible() for w in widgets]


# ----- modes and views ------------------------------------------------------ #

def test_each_mode_shows_only_its_own(win):
    win.doc.add_event("a", T1)
    panel = win.events_panel
    causes = (win.causes_bar, win.view, win.tree, win.details)
    events = (panel.bar, panel.timeline, panel.table, panel.details)
    assert win.mode() == "causes" and shown(*causes, *events) == [True] * 4 + [False] * 4
    win.mode_switch.buttons["events"].click()
    assert win.mode() == "events" and shown(*causes, *events) == [False] * 4 + [True] * 4
    assert all(shown(win.problem_edit, win.mode_switch))
    trigger(win, "Ctrl+4")
    assert win.mode() == win.mode_switch.key() == "causes" and win.tree.isVisible()


def test_the_same_three_views_in_both_modes(win):
    win.doc.add_event("a", T1)
    panel = win.events_panel
    for mode, picture, lower, key in (
            ("causes", win.view, (win.tree, win.details), win.pane_switch.key),
            ("events", panel.timeline, (panel.table, panel.details), panel.view)):
        win.show_mode(mode)
        for shortcut, name, up, down in (
                ("Ctrl+1", ("diagram", "timeline"), True, False), ("Ctrl+2", ("both",), True, True),
                ("Ctrl+3", ("table",), False, True)):
            trigger(win, shortcut)
            assert key() in name
            assert shown(picture, *lower) == [up, down, down]


def test_each_mode_keeps_its_view(win):
    win.doc.add_event("a", T1)
    win.show_panes("diagram")
    win.show_mode("events")
    win.events_panel.show_view("table")
    win.show_mode("causes")
    assert win.view.isVisible() and not win.tree.isVisible()
    win.show_mode("events")
    assert win.events_panel.view() == "table"


def test_the_layout_is_remembered(win, settings, qtbot):
    win.show_panes("table")
    win.show_mode("events")
    win.events_panel.show_view("timeline")
    win.events_panel.toggle_orientation()
    win.close()
    again = MainWindow(settings)
    qtbot.addWidget(again)
    assert (again.mode(), again.pane_switch.key(), again.events_panel.view()) == (
        "events", "table", "timeline")
    assert again.events_panel.split.orientation() == Qt.Orientation.Horizontal
    assert again.main_split.orientation() == Qt.Orientation.Vertical


@pytest.mark.parametrize("old, new", [("editor", "table"), ("diagram", "diagram"),
                                      ("both", "both"), (None, "both"), ("junk", "both")])
def test_settings_from_before_the_modes(settings, qtbot, old, new):
    settings.setValue("window/panes", old)
    settings.setValue("window/top", "events")
    w = MainWindow(settings)
    qtbot.addWidget(w)
    assert w.pane_switch.key() == new and w.mode() == "causes"


def test_find_fit_and_filter_go_to_the_current_mode(win, qtbot):
    win.doc.add_event("a", T1)
    win.doc.add_event("b", T2)
    win.activateWindow()
    find = next(a for a in win.actions() if a.shortcut().toString() == "Ctrl+F")
    find.trigger()
    assert win.focusWidget() is win.find_box
    win.show_mode("events")
    for shortcut in ("Ctrl+F", "Ctrl+Shift+F"):
        win.events_panel.table.setFocus()
        trigger(win, shortcut)
        assert win.focusWidget() is win.events_panel.search
    win.events_panel.timeline.zoom(3)
    trigger(win, "Ctrl+0")
    assert win.events_panel.timeline.auto_fit


def test_switching_saves_text_being_typed(win, linked):
    bone, *_ = linked
    win.select_bone(bone)
    win.details.description.setPlainText("half a thought")
    win.show_mode("events")
    assert win.doc.bone(bone).description == "half a thought"


# ----- moving between modes ------------------------------------------------- #

def test_going_to_an_entry_switches_to_causes(win, linked):
    bone, event, entry = linked
    win.show_panes("diagram")
    win.show_mode("events")
    win.events_panel.select_event(event)
    refs = win.events_panel.details.refs
    refs.itemActivated.emit(refs.item(0))
    assert win.mode() == "causes" and win.pane_switch.key() == "both"
    assert win.details.bone_id == bone and win.details.isVisible()


def test_going_to_an_entry_keeps_the_table_view(win, linked):
    bone, _event, entry = linked
    win.show_panes("table")
    win.show_mode("events")
    win.open_entry(bone, entry)
    assert win.mode() == "causes" and win.pane_switch.key() == "table"


def test_show_in_events_from_an_entry(win, linked, monkeypatch):
    _bone, event, _entry = linked
    seen = []

    def run(editor):
        seen.append(editor.show_btn.isVisibleTo(editor))
        editor.show_btn.click()

    monkeypatch.setattr(EventEditor, "exec", run)
    win.doc.add_event("Other", T2)
    open_event_editor(win.doc, event, win.events_panel)  # it's already there
    assert seen == [False]
    win.show_mode("causes")
    open_event_editor(win.doc, event, win)  # as from a link in an entry
    assert seen == [False, True]
    assert win.mode() == "events" and win.events_panel.current_event() == event


def test_undo_says_what_it_undid(win, linked):
    _bone, event, _entry = linked
    win.doc.update_event(event, title="Renamed")
    win.undo_act.trigger()
    assert win.statusBar().currentMessage() == "Undid: Edit event"
    win.redo_act.trigger()
    assert win.statusBar().currentMessage() == "Redid: Edit event"


# ----- details -------------------------------------------------------------- #

def test_details_follow_the_selection_and_edits(win, linked, monkeypatch):
    bone, event, entry = linked
    doc, details = win.doc, win.events_panel.details
    win.show_mode("events")
    assert details.hint.isVisible() and not details.body.isVisible()
    win.events_panel.select_event(event)
    assert details.title.text() == "Trip" and "Incident" in details.when.text()
    assert details.view.toPlainText().strip() == "Ran hot"
    assert [details.refs.item(i).text() for i in range(details.refs.count())] == [
        "1.1 c — Finding"]
    doc.update_event(event, title="<b>Trip</b>", description="")
    assert details.title.text() == "<b>Trip</b>" and "No description" in details.view.toPlainText()
    doc.update_log_entry(entry, body_md="nothing")
    assert details.refs.isHidden() and "Not referenced" in details.refs_label.text()
    doc.undo_stack.undo()
    assert details.refs.count() == 1
    opened = []
    monkeypatch.setattr(win.events_panel, "edit_current", lambda: opened.append(1))
    details.edit_btn.click()
    doc.add_event("Other", T2)
    doc.delete_event(event)
    assert details.hint.isVisible() and details.event_id is None


def test_details_let_go_of_a_closed_project(win, linked, tmp_path):
    _bone, event, _entry = linked
    win.show_mode("events")
    win.events_panel.select_event(event)
    win._set_doc(ProjectDocument.create(tmp_path / "2.causes", "2"))
    details = win.events_panel.details
    assert details.event_id is None
    a = win.doc.add_event("Second", T1)
    win.events_panel.select_event(a)
    assert details.title.text() == "Second"
    win._set_doc(None)
    assert details.doc is None


# ----- pop-out --------------------------------------------------------------- #

def test_pop_out_and_back(win, linked):
    bone, event, entry = linked
    panel = win.events_panel
    win.show_mode("events")
    panel.select_event(event)
    panel.pop_btn.click()
    popped = win.events_window
    assert popped.isVisible() and panel.window() is popped and all(shown(
        panel.bar, panel.timeline, panel.table, panel.details))
    assert win.mode() == "causes" and win.view.isVisible()
    assert panel.pop_btn.text() == "Put back" and panel.current_event() == event
    win.mode_switch.buttons["events"].click()  # it's already open: no empty page
    assert win.mode() == win.mode_switch.key() == "causes"
    win.show_event(event)
    assert win.mode() == "causes" and win.events_window is popped
    panel.details.openEntry.emit(bone, entry)
    assert win.details.bone_id == bone
    panel.pop_btn.click()
    assert win.events_window is None and win.mode() == win.mode_switch.key() == "events"
    assert panel.window() is win and panel.isVisible() and panel.current_event() == event
    panel.pop_btn.click()
    win.events_window.close()
    assert win.events_window is None and win.mode() == "causes" and not panel.isVisible()
    win.show_mode("events")
    assert panel.isVisible()


# ----- review fixes ---------------------------------------------------------- #

@pytest.mark.parametrize("width", [600, 800, 1000])
def test_controls_that_dont_fit_are_under_the_extension_button(win, qtbot, width):
    """Qt shows only actions, not dropdowns, unless the bar belongs to a main window."""
    win.doc.add_event("a", T1)
    win.resize(width, 700)
    panel = win.events_panel
    for mode, bar, last in (("causes", win.causes_bar, win.legend_pos),
                            ("events", panel.bar, panel.pop_btn)):
        win.show_mode(mode)
        qtbot.wait(20)
        assert win.toolBarBreak(win.causes_bar) and bar.parent() is win and bar.isVisible()
        if last.isVisible():
            continue
        more = bar.findChild(QToolButton, "qt_toolbar_ext_button")
        assert more.isVisible()
        qtbot.mouseClick(more, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(last.isVisible)
        qtbot.mouseClick(more, Qt.MouseButton.LeftButton)
    win._toggle_events_window()
    assert panel.bar.parent() is win.events_window and panel.bar.isVisible()
    win.events_window.close()
    assert panel.bar.parent() is win and not panel.bar.isVisible()


def test_links_to_causes_switch_mode(win, linked):
    bone, event, _entry = linked
    doc = win.doc
    doc.update_event(event, description=f"See [[bone:{bone}]]")
    task = doc.add_task("T", [bone])
    win.show_mode("events")
    win.events_panel.select_event(event)
    win.events_panel.details.view.boneClicked.emit(bone)
    assert win.mode() == "causes" and win.tree.current_bone() == bone
    win.clear_selection()
    win.show_mode("events")
    editor = open_task_editor(doc, task, win)
    editor.boneClicked.emit(bone)
    assert win.mode() == "causes" and win.tree.current_bone() == bone


def test_long_titles_dont_widen_the_window(win, linked):
    _bone, event, _entry = linked
    win.show_mode("events")
    win.events_panel.select_event(event)
    details = win.events_panel.details
    before = details.minimumSizeHint().width()
    win.doc.update_event(event, title="x" * 200)
    assert details.minimumSizeHint().width() <= max(before, 330)
    win.doc.update_event(event, title="word " * 100)
    assert details.title.text().endswith("…") and len(details.title.text()) <= 160
    assert details.title.toolTip().count("word") == 100


def test_a_phase_5_view_setting_doesnt_hide_the_timeline(settings, qtbot):
    settings.setValue("window/events_view", "table")  # phase 5 always saved this
    w = MainWindow(settings)
    qtbot.addWidget(w)
    assert w.events_panel.view() == "both"


def test_details_follow_a_renamed_cause_and_keep_their_place(win, linked, qtbot):
    bone, event, _entry = linked
    doc = win.doc
    doc.update_event(event, description="\n\n".join(f"Line {i}" for i in range(200)))
    win._toggle_events_window()
    win.events_panel.select_event(event)
    qtbot.wait(20)
    details = win.events_panel.details
    details.view.verticalScrollBar().setValue(300)
    doc.update_bone(bone, title="Renamed")
    assert "Renamed" in details.refs.item(0).text()
    doc.add_task("T", [bone])
    assert details.view.verticalScrollBar().value() == 300


def test_closing_a_task_in_event_details_offers_evidence(win, linked):
    bone, event, _entry = linked
    doc = win.doc
    task = doc.add_task("T", [bone])
    win.show_mode("events")
    win.events_panel.select_event(event)
    bar = win.events_panel.details.offer_bar
    assert not bar.isVisible()
    doc.toggle_task(task)
    assert doc.evidence_offer is not None and bar.isVisible()


def test_a_cause_selected_from_events_is_brought_into_view(win, qtbot):
    doc = win.doc
    roots = doc.tree.roots()
    first, last = doc.add_bone(roots[0], "first"), doc.add_bone(roots[-1], "last")
    win.show_panes("diagram")
    win.select_bone(first)
    qtbot.wait(20)
    win.view.auto_fit = False
    win.view.scale(8, 8)
    win.view.ensureVisible(win.scene.select_bone(first), 40, 40)
    win.show_mode("events")
    win.select_bone(last)
    win.show_mode("causes")
    area = win.view.mapToScene(win.view.viewport().rect()).boundingRect()
    assert area.intersects(win.scene.select_bone(last).sceneBoundingRect())


def test_focus_goes_to_what_is_showing(win):
    win.doc.add_event("a", T1)
    win.activateWindow()
    win.tree.setFocus()
    for which, target in (("diagram", win.view), ("both", win.tree), ("table", win.tree)):
        win.show_panes(which)
        assert win.focusWidget() is target


def test_pane_switches_keep_a_zoomed_diagram(win, qtbot):
    win.doc.add_bone(win.doc.tree.roots()[0], "c")
    qtbot.wait(20)
    win.view.auto_fit = False
    win.view.scale(3, 3)
    before = win.view.transform()
    win.show_panes("table")
    win.show_panes("both")
    qtbot.wait(20)
    assert win.view.transform() == before
