"""Phase 3 (2026-12): task state icons and schema v4.

Plan: docs/superpowers/plans/2026-12-23-phase-3-task-icons.md
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSettings, QSize, Qt
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QDialog, QInputDialog

from causes import task_icons, theme
from causes.app import MainWindow, create_sample_project
from causes.document import ProjectDocument
from causes.domain import TaskState
from causes.export.data import project_dict
from causes.markdown_render import TaskInfo, render
from causes.models.task_table_model import TaskCol, TaskTableModel
from causes.storage import db
from causes.views.choices_dialog import ChoicesDialog
from causes.views.evidence import make_markdown_view
from causes.views.tasks import pick_task, state_menu


@pytest.fixture
def win(qtbot, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(create_sample_project(tmp_path / "s.causes"))
    return w


DATA = Path(__file__).parent / "data"
DEFAULTS = ["square-rounded", "half-circle", "alert-circle-fill", "check-square-fill"]


def open_old(tmp_path, version) -> ProjectDocument:
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    return ProjectDocument.open(path)


def colors_in(image) -> set[str]:
    return {image.pixelColor(x, y).name() for x in range(image.width())
            for y in range(image.height()) if image.pixelColor(x, y).alpha() == 255}


@pytest.mark.parametrize("version", [1, 2, 3])
def test_old_files_upgrade_with_a_backup(tmp_path, version, qapp):
    doc = open_old(tmp_path, version)
    assert db.schema_version(doc.repo.conn) == db.latest_version()
    assert [s.icon for s in doc.ordered_task_states()][:4] == DEFAULTS
    assert (tmp_path / f"v{version}.fishy.bak-v{version}").exists()
    doc.close()


def test_v3_upgrade_keeps_custom_symbols_and_clears_leftover_pins(tmp_path, qapp):
    doc = open_old(tmp_path, 3)
    waiting = doc.ordered_task_states()[-1]
    assert (waiting.name, waiting.symbol, waiting.icon) == ("Waiting", "⏸", None)
    pinned = {b.title: b.level_pinned for b in doc.tree.bones.values()}
    assert not pinned["Leftover pin"] and pinned["Pinned parent"]
    assert {row["via"] for row in doc.repo.history(1000)} == {None}
    doc.close()


def test_history_tells_undo_and_redo_apart(doc):
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    doc.update_bone(bone, title="d")
    doc.undo_stack.undo()
    doc.undo_stack.redo()
    doc.update_bone(bone, title="e")
    assert [r["via"] for r in doc.repo.history(4)] == ["edit", "redo", "undo", "edit"]
    with pytest.raises(ZeroDivisionError), doc.repo.recording_as("undo"):
        1 / 0  # noqa: B018
    doc.update_bone(bone, title="f")
    assert doc.repo.history(1)[0]["via"] == "edit"


def test_icon_changes_undo_and_survive_deleting_the_state(doc):
    state = doc.ordered_task_states()[1]
    doc.update_task_state(state.id, icon="stop-circle")
    doc.delete_task_state(state.id, doc.ordered_task_states()[0].id)
    doc.undo_stack.undo()
    assert doc.task_states[state.id].icon == "stop-circle"
    doc.undo_stack.undo()
    assert doc.task_states[state.id].icon == "half-circle"
    exported = project_dict(doc)
    assert [s["icon"] for s in exported["task_states"]] == DEFAULTS


def test_every_icon_has_a_file_a_label_and_a_credit():
    folder = Path(task_icons.__file__).parent / "resources"
    assert {p.stem for p in folder.glob("*.svg")} == set(task_icons.ICONS)
    assert len(set(task_icons.ICONS.values())) == len(task_icons.ICONS) == 13
    credits = (folder / "CREDITS.md").read_text(encoding="utf-8")
    assert all(f"`{name}`" in credits for name in task_icons.ICONS)


@pytest.mark.parametrize("name", list(task_icons.ICONS))
def test_icons_draw_in_the_state_color_only(qapp, name):
    image = theme.task_icon_image(name, "#1e88e5", 32)
    assert colors_in(image) == {"#1e88e5"}
    assert image.pixelColor(0, 0).alpha() == 0


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_icons_match_the_display_scale(qapp, scale):
    pixmap = theme.task_icon("half-circle", "#1e88e5").pixmap(QSize(16, 16), scale)
    assert pixmap.width() == round(16 * scale)
    image = pixmap.toImage()
    image.setDevicePixelRatio(1)
    assert image.convertToFormat(QImage.Format.Format_ARGB32) == theme.task_icon_image(
        "half-circle", "#1e88e5", round(16 * scale)).convertToFormat(
            QImage.Format.Format_ARGB32)


def test_unknown_icons_fall_back_to_the_symbol(qapp):
    state = TaskState(1, "S", "#1e88e5", "★", icon="from-the-future")
    expected = theme.glyph_icon("★", "#1e88e5", 20).pixmap(20, 20).toImage()
    assert theme.state_icon(state).pixmap(20, 20).toImage() == expected
    assert not theme.state_icon(None).isNull()


def test_rendered_evidence_uses_icons_or_symbols():
    icon = TaskInfo("☑", "#43a047", "t", True, "check-square-fill")
    assert 'src="causes-task-icon:check-square-fill/43a047"' in render(
        "[[task:1]]", task_label=lambda _: icon)
    for other in (None, "from-the-future"):
        out = render("[[task:1]]", task_label=lambda _, o=other: replace(icon, icon=o))
        assert "<img" not in out and "☑" in out
    out = render("[[task:new:x]]", pending_states=(icon, icon))
    assert "(new)" in out and "check-square-fill" in out


def test_clicking_the_icon_in_evidence_toggles_the_task(win, qtbot):
    doc = win.doc
    bone = next(b for b in doc.tree.walk() if not doc.bone(b).is_category)
    task = doc.add_task("Pull records", [bone])
    view = make_markdown_view(doc)
    qtbot.addWidget(view)
    view.resize(400, 200)
    view.show()
    view.set_markdown(f"[[task:{task}]]")
    todo = view.grab().toImage()
    spot = next(QPoint(x, y) for y in range(4, 40, 2) for x in range(4, 40, 2)
                if view.anchorAt(QPoint(x, y)).startswith("causes-task-toggle"))
    assert doc.task_states[doc.tasks[task].state_id].color in colors_in(todo)
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert doc.is_task_done(task)
    assert "#43a047" in colors_in(view.grab().toImage())


def test_state_menu_shows_names_icons_and_the_current_state(doc, qtbot):
    task = doc.add_task("t")
    menu = state_menu(doc, task, None)
    qtbot.addWidget(menu)
    actions = menu.actions()
    assert [a.text() for a in actions] == ["To do  (current)", "In progress", "Blocked", "Done"]
    assert all(not a.icon().isNull() for a in actions) and actions[0].isChecked()


def test_lists_and_pickers_use_the_state_icon(doc, monkeypatch):
    task = doc.add_task("t")
    want = theme.state_icon(doc.ordered_task_states()[0]).pixmap(20, 20).toImage()
    model = TaskTableModel(doc)
    cell = model.data(model.index(0, TaskCol.STATE), Qt.ItemDataRole.DecorationRole)
    assert cell.pixmap(20, 20).toImage() == want
    seen = []

    def exec_(dialog):
        item = dialog.list.item(0)
        seen.append((item.text(), item.icon().pixmap(20, 20).toImage() == want))
        return 0

    monkeypatch.setattr(QDialog, "exec", exec_)
    pick_task(doc, None)
    assert seen == [(f"#{task}  t", True)]


@pytest.fixture
def tab(win, qtbot):
    dialog = ChoicesDialog(win.doc, win.settings, win)
    qtbot.addWidget(dialog)
    dialog.tabs.setCurrentWidget(dialog.task_states_tab)
    dialog.show()
    return dialog.task_states_tab


def choose(tab, name):
    index = next(i for i in range(tab.icon.count()) if tab.icon.itemData(i) == name)
    tab.icon.setCurrentIndex(index)
    tab.icon.activated.emit(index)


def test_choosing_an_icon_and_going_back_to_a_symbol(tab):
    state = tab.doc.ordered_task_states()[0]
    assert tab.icon.currentData() == "square-rounded" and tab.icon.count() == 14
    assert not tab.symbol_edit.isVisible()
    choose(tab, "check-circle")
    assert tab.doc.task_states[state.id].icon == "check-circle"
    choose(tab, None)
    assert tab.doc.task_states[state.id].icon is None
    assert tab.icon.currentText() == "Text symbol" and tab.symbol_edit.isVisible()
    assert tab.symbol_edit.text() == "☐"
    tab.doc.undo_stack.undo()
    assert tab.icon.currentData() == "check-circle" and not tab.symbol_edit.isVisible()


def test_new_states_start_with_an_icon(tab, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Waiting", True)))
    tab._add()
    added = next(s for s in tab.doc.ordered_task_states() if s.name == "Waiting")
    assert added.icon == task_icons.NEW_STATE_ICON
    want = theme.state_icon(added).pixmap(16, 16).toImage()
    row = tab.doc.ordered_task_states().index(added)
    assert tab.list.item(row).icon().pixmap(16, 16).toImage() == want


def test_an_unknown_icon_is_kept_until_you_choose(tab):
    state = tab.doc.ordered_task_states()[0]
    tab.doc.update_task_state(state.id, icon="from-the-future")
    assert tab.icon.currentText() == "Text symbol"
    tab.name.selectAll()
    tab.name.setText("Open")
    tab._name_edited()
    assert tab.doc.task_states[state.id].icon == "from-the-future"


# ----- review fixes -------------------------------------------------------- #

@pytest.mark.parametrize("state", [
    TaskState(1, "S", "#1e88e5", "◐", icon="half-circle"), TaskState(1, "S", "#1e88e5", "■")])
def test_icons_are_white_on_a_selected_row(qapp, state):
    icon = theme.state_icon(state)
    assert colors_in(icon.pixmap(20, 20, QIcon.Mode.Selected).toImage()) == {"#ffffff"}
    assert "#1e88e5" in colors_in(icon.pixmap(20, 20).toImage())


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_every_icon_size_has_its_own_drawing_at_every_scale(scale):
    # Qt rounds sizes, so either neighbor of an exact half will do.
    for size in (16, 18, 20, 24):
        assert {int(size * scale), int(size * scale + 0.5)} & set(theme.ICON_PIXELS)
    assert {23, 27, 35, 42} <= set(theme.ICON_PIXELS)


def test_copied_evidence_has_the_symbol_not_the_icon(doc, qtbot):
    task = doc.add_task("Pull records", [])
    view = make_markdown_view(doc)
    qtbot.addWidget(view)
    view.set_markdown(f"before [[task:{task}]] after")
    view.selectAll()
    mime = view.createMimeDataFromSelection()
    assert mime.text().strip() == "before ☐ Pull records after"
    assert "causes-task-icon" not in mime.html() and "☐" in mime.html()
    assert "causes-task-icon" in view.toHtml()  # the view itself is untouched


def test_an_edit_saved_during_an_undo_is_still_an_edit(doc):
    bone = doc.add_bone(doc.tree.roots()[0], "c")
    with doc.repo.recording_as("undo"):
        doc.update_bone(bone, title="typed")
        assert doc.repo.history(1)[0]["via"] == "edit"
        doc.repo.update_bone(bone, title="undone")
        assert doc.repo.history(1)[0]["via"] == "undo"


def test_undo_button_keeps_text_still_being_typed(win):
    doc = win.doc
    bone = next(b for b in doc.tree.walk() if not doc.bone(b).is_category)
    win.select_bone(bone)
    doc.update_bone(bone, title="Renamed")
    win.details.description.setPlainText("half a thought")
    win.undo_act.trigger()
    win.redo_act.trigger()
    assert doc.bone(bone).description == "half a thought"
    assert doc.bone(bone).title == "Renamed"
