"""Phase 1 (2026-12): fixes and quick wins.

Plan: docs/superpowers/plans/2026-12-22-phase-1-fixes.md
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QFileDialog, QMessageBox

from causes.app import MainWindow, create_sample_project
from causes.document import ProjectDocument
from causes.export.naming import dated_filename
from causes.models.bone_tree_model import Col
from causes.models.task_table_model import TaskCol, TaskTableModel
from causes.views.choices_dialog import ChoicesDialog
from causes.views.export_dialog import ExportDialog
from causes.views.settings_dialog import SettingsDialog, task_rollup_enabled
from causes.views.tasks import TaskEditor, TasksWindow


@pytest.fixture
def win(qtbot, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(create_sample_project(tmp_path / "s.causes"))
    return w


@pytest.fixture
def dialog(win, qtbot):
    dlg = ChoicesDialog(win.doc, win.settings, win)
    qtbot.addWidget(dlg)
    return dlg


def status_id(doc, name: str) -> int:
    return next(s.id for s in doc.statuses.values() if s.name == name)


def click(qtbot, win, scene_point) -> None:
    qtbot.mouseClick(win.view.viewport(), Qt.MouseButton.LeftButton,
                     pos=win.view.mapFromScene(scene_point))


# ----- keep the cursor while editing a level ----------------------- #


def test_definition_keeps_cursor_after_autosave(dialog, qtbot):
    tab = dialog.levels_tab
    dialog.show()
    cursor = tab.definition.textCursor()
    cursor.setPosition(5)
    tab.definition.setTextCursor(cursor)
    qtbot.keyClicks(tab.definition, "abc")
    tab.flush()  # what the 1.2 s timer calls
    assert tab.definition.textCursor().position() == 8
    assert "abc" in dialog.doc.levels[tab._shown_id].definition


def test_half_typed_name_survives_a_reload(dialog, qtbot):
    tab = dialog.levels_tab
    dialog.show()
    tab.name.selectAll()
    qtbot.keyClicks(tab.name, "Half typed")
    dialog.doc.update_level(tab._shown_id, color="#010203")
    assert tab.name.text() == "Half typed"
    qtbot.keyClick(tab.name, Qt.Key.Key_Return)  # commit before the project closes
    assert dialog.doc.levels[tab._shown_id].name == "Half typed"


# ----- clear the pin when the last child leaves -------------------- #


def pinned_parent_with_one_child(doc):
    parent = doc.add_bone(doc.tree.roots()[0], "Parent")
    child = doc.add_bone(parent, "Only child")
    doc.set_pinned(parent, True)
    return parent, child


@pytest.mark.parametrize("how", ["move", "delete"])
def test_last_child_leaving_clears_pin_in_one_undo_step(doc, how):
    parent, child = pinned_parent_with_one_child(doc)
    shown = doc.effective[parent]
    if how == "move":
        doc.move_bone(child, doc.tree.roots()[1], 0)
    else:
        doc.delete_bone(child)
    assert not doc.bone(parent).level_pinned
    assert doc.effective[parent] == shown
    assert "pinned" not in doc.model.data(doc.model.index_for(parent, Col.LEVEL))
    doc.undo_stack.undo()
    assert doc.bone(parent).level_pinned and doc.tree.kids(parent) == [child]
    doc.undo_stack.redo()
    assert not doc.bone(parent).level_pinned


def test_pin_stays_while_children_remain(doc):
    parent, child = pinned_parent_with_one_child(doc)
    doc.add_bone(parent, "Second")
    doc.delete_bone(child)
    assert doc.bone(parent).level_pinned


def test_leftover_pin_is_not_shown_and_undo_is_exact(doc):
    leaf = doc.add_bone(doc.tree.roots()[0], "Leaf")
    doc.set_pinned(leaf, True)  # as older files can contain
    assert not doc.pin_is_active(leaf)
    assert "pinned" not in doc.model.data(doc.model.index_for(leaf, Col.LEVEL))
    mover = doc.add_bone(doc.tree.roots()[1], "Mover")
    doc.move_bone(mover, leaf, 0)
    doc.undo_stack.undo()
    assert doc.bone(leaf).level_pinned
    doc.add_bone(leaf, "Temp")
    doc.undo_stack.undo()
    assert doc.bone(leaf).level_pinned


# ----- filtered bones can't be selected ---------------------------- #


def filter_blocked(win):
    win.filter_panel.status_boxes[status_id(win.doc, "Blocked")].setChecked(True)
    win.view.fit_all()
    return win.filter_result


def center(win, bone_id):
    return win.scene._labels[bone_id].sceneBoundingRect().center()


def test_applying_filter_clears_selection_and_saves_typing(win, qtbot):
    bone = next(b for b in win.doc.tree.walk() if not win.doc.bone(b).is_category)
    win.select_bone(bone)
    win.details.description.setPlainText("half typed")
    filter_blocked(win)
    assert win.tree.current_bone() is None and win.details.bone_id is None
    assert win.scene.selected_bone() is None
    assert win.doc.bone(bone).description == "half typed"


def test_faded_bones_ignore_clicks_but_context_does_not(win, qtbot):
    r = filter_blocked(win)
    out = next(b for b in win.scene._labels if r.state(b) == "out")
    click(qtbot, win, center(win, out))
    pos = win.view.mapFromScene(center(win, out))
    qtbot.mouseDClick(win.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert win.tree.current_bone() is None
    assert win.scene._bone_at(center(win, out)) is None  # also blocks right-click
    for bone in (next(iter(r.matches)), next(iter(r.context))):
        click(qtbot, win, center(win, bone))
        assert win.tree.current_bone() == bone


def test_background_click_refades_a_revealed_bone(win, qtbot):
    r = filter_blocked(win)
    out = next(b for b in win.scene._labels if r.state(b) == "out")
    win.select_bone(out)  # as Find or a link does
    qtbot.waitUntil(lambda: win.scene._labels[out].opacity() == 1.0)
    click(qtbot, win, win.scene.sceneRect().topLeft() + QPointF(3, 3))
    qtbot.waitUntil(lambda: win.scene._labels[out].opacity() < 0.2)
    assert win.tree.current_bone() is None


def test_bone_in_collapsed_branch_stays_selected(win, qtbot):
    r = filter_blocked(win)
    bone = next(b for b in r.matches if not win.doc.bone(b).is_category)
    win.doc.set_collapsed(win.doc.bone(bone).parent_id, True)
    assert bone not in win.scene._labels
    win.select_bone(bone)
    qtbot.wait(20)
    assert win.tree.current_bone() == bone


# ----- scroll-wheel guard ------------------------------------------ #


class WheelLog(QObject):
    """Counts the wheel events that reach a widget."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    def eventFilter(self, _watched, event) -> bool:
        self.count += event.type() == QEvent.Type.Wheel
        return False


def test_wheel_over_dropdown_scrolls_panel_only(win, qtbot):
    doc = win.doc
    leaf = next(b for b in doc.tree.walk()
                if not doc.bone(b).is_category and not doc.tree.kids(b))
    win.select_bone(leaf)
    win.details.setFixedHeight(150)
    qtbot.wait(20)
    before = (doc.bone(leaf).status_id, doc.bone(leaf).level_id)
    bar = win.details.scroll.verticalScrollBar()
    for combo in (win.details.level, win.details.status):
        bar.setValue(0)
        win.details.scroll.ensureWidgetVisible(combo)
        start = bar.value()
        pos = combo.mapTo(win, combo.rect().center())
        log = WheelLog()
        combo.installEventFilter(log)
        # QTest.wheelEvent takes physical pixels, so allow for Windows display scaling.
        QTest.wheelEvent(win.windowHandle(), QPointF(pos) * win.devicePixelRatioF(),
                         QPoint(0, -120))
        assert log.count == 1, "the simulated wheel missed the dropdown"
        assert bar.value() > start
    assert (doc.bone(leaf).status_id, doc.bone(leaf).level_id) == before


def test_every_dropdown_and_date_field_is_guarded(win, dialog, qtbot):
    task = win.doc.add_task("t")
    widgets = [win, dialog, TaskEditor(win.doc, task), TasksWindow(win.doc),
               SettingsDialog(win.settings), ExportDialog(win.doc, win.measure, win.settings)]
    for w in widgets[2:]:
        qtbot.addWidget(w)
    fields = [f for w in widgets for kind in (QComboBox, QAbstractSpinBox)
              for f in w.findChildren(kind)]
    assert fields and all(f.property("noWheel") for f in fields)


# ----- closed/total task counts ------------------------------------ #


def test_task_counts_show_closed_over_total(doc):
    cause = doc.add_bone(doc.tree.roots()[0], "c")
    index = doc.model.index_for(cause, Col.TASKS)
    assert doc.model.data(index) == "—"
    ids = [doc.add_task(f"t{i}", [cause], critical=i == 0) for i in range(10)]
    doc.toggle_task(ids[8])
    doc.toggle_task(ids[9])
    assert doc.task_counts(cause) == (2, 10, True)
    assert doc.model.data(index) == "2/10 ⚑"
    tip = doc.model.data(index, Qt.ItemDataRole.ToolTipRole)
    assert tip.startswith("2 of 10 closed") and "t0" in tip and "t9" not in tip
    doc.toggle_task(ids[0])
    assert doc.model.data(index) == "3/10"  # the flag is for open critical tasks only


# ----- optional task roll-up to parent causes ---------------------- #


def test_rollup_counts_shared_tasks_once(doc):
    parent = doc.add_bone(doc.tree.roots()[0], "P")
    child = doc.add_bone(parent, "C")
    grandchild = doc.add_bone(child, "G")
    shared = doc.add_task("shared", [parent, child])
    deep = doc.add_task("deep", [grandchild])
    tip = doc.model.index_for(parent, Col.TASKS)
    assert doc.task_counts(parent).total == 1
    assert "1 more on sub-causes" in doc.model.data(tip, Qt.ItemDataRole.ToolTipRole)
    before = doc.undo_stack.count()
    doc.set_task_rollup(True)
    assert doc.task_groups(parent) == [(parent, [shared]), (child, [deep])]
    assert doc.task_counts(parent).total == 2
    assert doc.undo_stack.count() == before


def test_rollup_setting_applies_and_persists(win, qtbot, tmp_path):
    assert not win.doc.task_rollup
    dlg = SettingsDialog(win.settings)
    qtbot.addWidget(dlg)
    dlg.task_rollup.setChecked(True)
    dlg.accept()
    assert task_rollup_enabled(win.settings)
    win._set_doc(create_sample_project(tmp_path / "again.causes"))
    assert win.doc.task_rollup


# ----- dated export names ------------------------------------------ #


def test_dated_filename():
    day = date(2026, 12, 22)
    assert dated_filename("Pump failure", ".png", today=day) == "2026-12-22_Pump failure.png"
    assert dated_filename("Line 3: seal", ".csv", "tasks", day) == \
        "2026-12-22_Line 3 seal_tasks.csv"


def test_every_export_suggests_a_dated_name(win, qtbot, monkeypatch):
    seen = []

    def fake(_parent, _title, suggested="", *_a, **_k):
        seen.append(Path(suggested).name)
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake))
    win.export_outline()
    win.export_json()
    win.export_tasks_csv()
    win.save_copy()
    tasks = TasksWindow(win.doc)
    qtbot.addWidget(tasks)
    tasks.export_csv()
    dlg = ExportDialog(win.doc, win.measure, win.settings, str(win.doc.path))
    qtbot.addWidget(dlg)
    seen.append(Path(dlg.suggested_path()).name)
    today = date.today().isoformat()
    assert len(seen) == 6 and all(n.startswith(f"{today}_") for n in seen)
    assert seen[2] == seen[4] and seen[2].endswith("_tasks.csv")


# ----- sort a task's bones by section number ----------------------- #


def test_task_bones_sort_by_section_number(doc, qtbot):
    cat = doc.tree.roots()[0]
    causes = [doc.add_bone(cat, f"c{i}") for i in range(1, 11)]
    task = doc.add_task("t", [causes[9], causes[1], cat])
    model = TaskTableModel(doc)
    cell = model.index(0, TaskCol.BONES)
    editor = TaskEditor(doc, task)
    qtbot.addWidget(editor)

    def listed():
        return [editor.bones.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(editor.bones.count())]

    assert model.data(cell) == "1, 1.2, 1.10"
    assert listed() == [cat, causes[1], causes[9]]
    doc.move_bone(causes[9], cat, 0)  # 1.10 becomes 1.1, and c2 becomes 1.3
    assert model.data(cell) == "1, 1.1, 1.3"
    assert listed() == [cat, causes[9], causes[1]]


# ----- review fixes ---------------------------------------------------------- #


def test_save_copy_never_targets_the_open_project(win, tmp_path, monkeypatch):
    suggested, warnings = [], []
    open_path = Path(win.doc.path)
    first = open_path.parent / dated_filename(win.doc.project.name, ".causes")
    first.write_bytes(b"already here")

    def choose_open_file(_parent, _title, path="", *_a, **_k):
        suggested.append(Path(path))
        return str(open_path), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(choose_open_file))
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2])))
    win.save_copy()
    assert suggested[0].name == f"{first.stem} (2).causes"  # not a file that exists
    assert len(warnings) == 1
    assert win.doc.add_bone(win.doc.tree.roots()[0], "still writable") is not None


def test_save_copy_includes_text_being_typed(win, tmp_path, monkeypatch):
    bone = next(b for b in win.doc.tree.walk() if not win.doc.bone(b).is_category)
    win.select_bone(bone)
    win.details.description.setPlainText("still typing")
    out = tmp_path / "copy.causes"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    win.save_copy()
    copy = ProjectDocument.open(out)
    assert copy.bone(bone).description == "still typing"
    copy.close()


def test_definition_undo_does_not_cross_levels(dialog):
    doc, tab = dialog.doc, dialog.levels_tab
    doc.add_level("AAA", "#111111")
    doc.add_level("BBB", "#222222")
    names = [lv.name for lv in doc.ordered_levels()]
    tab.list.setCurrentRow(names.index("AAA"))
    tab.definition.insertPlainText("secret A")
    tab.definition.undo()
    tab.definition.insertPlainText("x")
    tab.definition.textCursor().deletePreviousChar()
    tab.list.setCurrentRow(names.index("BBB"))
    tab.definition.undo()
    assert tab.definition.toPlainText() == ""


def test_short_pan_keeps_selection_while_filtered(win, qtbot):
    bone = next(iter(filter_blocked(win).matches))
    win.select_bone(bone)
    qtbot.wait(20)
    port = win.view.viewport()
    start = win.view.mapFromScene(win.scene.sceneRect().topLeft() + QPointF(3, 3))
    qtbot.mousePress(port, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(port, start + QPoint(60, 0))
    qtbot.mouseRelease(port, Qt.MouseButton.LeftButton, pos=start + QPoint(60, 0))
    assert win.tree.current_bone() == bone and win.scene.selected_bone() == bone


def test_switching_project_saves_a_half_typed_title(win, tmp_path):
    bone = next(b for b in win.doc.tree.walk() if not win.doc.bone(b).is_category)
    path = win.doc.path
    win.select_bone(bone)
    win.details.title.setText("Half-typed title")
    win._set_doc(None)
    again = ProjectDocument.open(path)
    assert again.bone(bone).title == "Half-typed title"
    again.close()
