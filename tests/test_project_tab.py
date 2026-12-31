"""The Project tab of Definitions: the title, the problem and the project's display settings."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QInputDialog

from causes.app import MainWindow, create_sample_project
from causes.document import ProjectDocument
from causes.views import events
from causes.views.choices_dialog import ChoicesDialog
from causes.views.report_dialog import ReportDialog


@pytest.fixture
def win(qtbot, tmp_path, tmp_settings):
    w = MainWindow(tmp_settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(create_sample_project(tmp_path / "s.causes"))
    yield w
    w.close()


@pytest.fixture
def dialog(win, qtbot):
    dlg = ChoicesDialog(win.doc, win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    return dlg


def choose(box, data) -> None:
    """As a click does."""
    index = box.findData(data)
    box.setCurrentIndex(index)
    box.activated.emit(index)


def test_it_is_the_first_tab(dialog):
    assert dialog.tabs.tabText(0) == "Project" and dialog.tabs.currentIndex() == 0
    assert dialog.project_tab.title.text() == "Line 3 seal failures"
    assert dialog.project_tab.problem.toPlainText().startswith("Pouch seal failures")
    assert dialog.template_btn.isHidden()  # about levels
    dialog.tabs.setCurrentWidget(dialog.levels_tab)
    assert not dialog.template_btn.isHidden()


def test_renaming_the_project(win, dialog, qtbot, tmp_path):
    path = win.doc.path
    tab = dialog.project_tab
    tab.title.setText("  Line 3: seal leaks  ")
    tab.title.editingFinished.emit()
    assert win.doc.project.name == "Line 3: seal leaks" == tab.title.text()
    assert "Line 3: seal leaks" in win.windowTitle() and win.doc.path == path
    report = ReportDialog(win.doc, win.measure)
    qtbot.addWidget(report)
    assert report.title_edit.text() == "Line 3: seal leaks"
    assert win.doc.undo_stack.undoText() == "Rename project"
    win.doc.undo_stack.undo()
    assert tab.title.text() == "Line 3 seal failures" and "seal failures" in win.windowTitle()


def test_the_name_is_kept_in_the_file(doc, tmp_path):
    doc.set_project_fields(name="New")
    again = ProjectDocument.open(doc.path)
    assert again.project.name == "New"
    again.close()


def test_a_blank_title_is_not_accepted(win, dialog):
    tab, steps = dialog.project_tab, win.doc.undo_stack.count()
    tab.title.setText("   ")
    tab.title.editingFinished.emit()
    assert tab.title.text() == win.doc.project.name == "Line 3 seal failures"
    assert win.doc.undo_stack.count() == steps


def test_editing_the_problem(win, dialog):
    tab = dialog.project_tab
    tab.problem.setPlainText("Seals leak\non Line 3 ")
    tab.flush()
    assert win.doc.project.problem_statement == "Seals leak on Line 3"  # it's one line elsewhere
    assert win.problem_edit.text() == tab.problem.toPlainText() == "Seals leak on Line 3"
    tab.problem.setPlainText("")
    tab.flush()
    assert win.doc.project.problem_statement == ""


def test_closing_saves_what_was_typed(win, dialog):
    dialog.project_tab.title.setText("Typed")
    dialog.project_tab.problem.setPlainText("Also typed")
    dialog.reject()
    assert (win.doc.project.name, win.doc.project.problem_statement) == ("Typed", "Also typed")


def test_text_being_typed_survives_other_changes(win, dialog):
    tab = dialog.project_tab
    tab.title.setText("Half ty")
    tab.title.setModified(True)
    tab.problem.setPlainText("Half a prob")
    win.doc.set_project_fields(show_legend=not win.doc.project.show_legend)
    assert tab.title.text() == "Half ty" and tab.problem.toPlainText() == "Half a prob"
    dialog.close()  # saves it, while the project is open
    assert win.doc.project.name == "Half ty"


def test_diagram_settings_match_the_toolbar(win, dialog):
    tab, doc = dialog.project_tab, win.doc
    choose(tab.style_box, "Compact")
    tab.rollup.click()
    tab.status_dots.click()
    choose(tab.legend_pos, "right")
    tab.legend.click()
    p = doc.project
    assert (p.style_preset, p.level_rollup, p.show_status, p.legend_position, p.show_legend) == (
        "Compact", False, False, "right", False)
    assert win.style_box.currentText() == "Compact" and win.legend_pos.currentData() == "right"
    assert not (win.rollup_act.isChecked() or win.status_act.isChecked()
                or win.legend_act.isChecked() or tab.legend_pos.isEnabled())
    win.legend_act.trigger()
    assert tab.legend.isChecked() and tab.legend_pos.isEnabled()


def test_event_settings_match_the_timeline(win, dialog, monkeypatch):
    tab, doc, panel = dialog.project_tab, win.doc, win.events_panel
    choose(tab.gap_box, 24)
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a: (1234, True)))
    choose(tab.width_box, events.CUSTOM)
    tab.now_line.click()
    p = doc.project
    assert (p.event_gap_hours, p.event_max_width, p.show_now) == (24, 1234, False)
    assert tab.width_box.currentData() == panel.width_box.currentData() == 1234
    assert panel.gap_box.currentData() == 24 and not panel.now_check.isChecked()
    panel.now_check.click()
    assert tab.now_line.isChecked()


def test_the_time_zone_asks_about_events_entered_already(win, dialog, monkeypatch):
    tab, doc = dialog.project_tab, win.doc
    before = {e.id: e.happened_at for e in doc.events.values()}
    monkeypatch.setattr(events, "ask_keep_times", lambda *a: None)  # cancelled
    choose(tab.zone_box, "UTC")
    assert doc.project.event_time_zone == "" == tab.zone_box.currentData()
    monkeypatch.setattr(events, "ask_keep_times", lambda *a: False)  # converted
    choose(tab.zone_box, "UTC")
    assert doc.project.event_time_zone == "UTC" == win.events_panel.zone_box.currentData()
    assert {e.id: e.happened_at for e in doc.events.values()} == before
