# Phase 1: Fixes and Quick Wins Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three reported bugs and add closed/total task counts, optional task roll-up, a scroll-wheel guard, dated export names and sorted bone lists.

**Architecture:** Rules stay in `domain/` and `storage/`, exposed through `ProjectDocument`; views only display them. Two new small modules hold logic several views share: `export/naming.py` and `views/wheel_guard.py`. No schema change.

**Tech Stack:** Python 3.15, PySide6 6.12 (Qt Widgets), SQLite, pytest + pytest-qt, ruff.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §3

**Evidence so far:** All three bugs and the wheel problem were reproduced against the current code (baseline: 266 tests passing). Tasks 1–4 and 8 were tried in a throwaway copy: their tests below passed, and so did the existing suite. Tasks 5–7 have not been tried; their tests were run only to confirm they fail today.

## Global Constraints

- No project file format change; the schema stays at v3.
- Every document edit goes through `ProjectDocument` and is undoable as one step.
- Only `storage/repository.py` touches SQL; `domain/` and `filtering.py` import no Qt.
- Task counts read closed/total: `2/10` is two closed, eight open. `—` means no tasks.
- Export names are `YYYY-MM-DD_name`, local date first.
- Task roll-up is an app setting, off by default. Categories always roll up.
- Colors come from `fishy/theme.py`. Line length 100; `uv run ruff check .` stays clean.
- Run the suite with `uv run pytest -q`. On a machine without a display, set `QT_QPA_PLATFORM=offscreen`.

## Review Focus

1. Undo after moving a child *into* a bone that carries a leftover pin: everything returns exactly as it was, leftover pin included (Task 2).
2. Applying a filter while a description is half typed: the text is saved, not lost (Task 3).
3. With a filter on, selecting a bone hidden inside a collapsed branch: it stays selected (Task 3).
4. A task linked to both a parent and its sub-cause: counted once (Task 6).
5. Scrolling the details panel with the pointer over a dropdown: the panel scrolls instead of stopping dead (Task 4).

## Files

| File | Change |
|---|---|
| `fishy/views/wheel_guard.py` | New: `no_wheel()` |
| `fishy/export/naming.py` | New: `safe_filename()` (moved), `dated_filename()` |
| `fishy/views/choices_dialog.py` | Bug 1 |
| `fishy/storage/repository.py`, `fishy/document.py` | Pin clearing; counts, roll-up, sorted bones |
| `fishy/views/diagram_view.py`, `fishy/app.py` | Filter selection; settings and naming wiring |
| `fishy/domain/tasks.py` | Roll-up rule, `TaskCounts` |
| `fishy/models/*.py`, `fishy/views/tasks.py`, `details_panel.py`, `bone_tree_view.py`, `evidence.py`, `export_dialog.py`, `settings_dialog.py`, `fishy/export/data.py` | Display and wiring |
| `tests/test_phase1.py` | New: all tests below unless noted |

`tests/test_phase1.py` starts with the `win` and `dialog` fixtures copied from `tests/test_choices_legend.py`, plus two helpers:
`status_id(doc, name) -> int`, and `click(qtbot, win, scene_point)`, which sends `qtbot.mouseClick` to `win.view.viewport()` at `win.view.mapFromScene(scene_point)`.

---

### Task 1: Keep the cursor while editing a level (Bug 1)

**Files:** Modify `fishy/views/choices_dialog.py` (`_show_current`, `_name_edited`, `ChoicesDialog.__init__`). Test `tests/test_phase1.py`.

**Interfaces:** Consumes and produces nothing for other tasks.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** `uv run pytest tests/test_phase1.py -q`. Expected: both fail (`0 == 8`, and `'Root Cause' == 'Half typed'`).
- [ ] **Step 3: Change `_show_current`.** Set the definition only when `toPlainText()` differs from the stored text. Set the name only when the shown level changed or `not self.name.isModified()`. In `_name_edited`, a blank name restores the stored one.
- [ ] **Step 4: Stop Enter from pressing a button.** In `ChoicesDialog`, call `setAutoDefault(False)` on every `QPushButton`. Today, Enter in the name field also opens the *Add level* prompt. Do this before running the second test: otherwise that prompt opens and the test run hangs.
- [ ] **Step 5: Run** `uv run pytest tests/test_phase1.py tests/test_choices_legend.py -q`. Expected: pass, including the existing `test_definition_saves_to_the_right_level_when_switching_rows`.
- [ ] **Step 6: Commit** `fix: keep cursor while editing level definitions`

### Task 2: Clear the pin when the last child leaves (Bug 2)

**Files:** Modify `fishy/storage/repository.py`, `fishy/document.py`, `fishy/models/bone_tree_model.py`, `fishy/views/details_panel.py`, `fishy/export/data.py`. Test `tests/test_phase1.py`.

**Interfaces**
- Produces: `ProjectDocument.pin_is_active(bone_id: int) -> bool`: pinned, not a category, has children, and roll-up is on.
- Produces: `Repository.move_bone(..., unpin_parent: bool = True)` and `Repository.delete_bone(bone_id, unpin_parent: bool = True)`. Their returned `before` / snapshot dicts gain `"unpinned_parent": int | None`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** the file. Expected: these fail; `test_pin_stays_while_children_remain` passes already.
- [ ] **Step 3: Repository.** After a move or delete, if the *old parent* has no children left and is pinned, set `level_pinned` false through `_update_logged`, inside the same transaction, and record its id as `unpinned_parent`. `restore_placement` calls `move_bone(..., unpin_parent=False)` and re-pins that id; `restore_subtree` re-pins it too.
- [ ] **Step 4: Document.** `_remove(bone_id, unpin_parent=True)`. `add_bone`'s undo passes `False`, so undoing an add never touches a leftover pin.
- [ ] **Step 5: Display.** Add `pin_is_active` and use it for the grid text, `PinnedRole`, level tooltip, details hint, outline export and `layout_nodes`, replacing each place's own check.
- [ ] **Step 6: Run** the full suite. Expected: pass, including `test_random_edits_undo_to_start_and_redo_to_end`.
- [ ] **Step 7: Commit** `fix: clear level pin when a parent loses its last child`

### Task 3: Filtered bones can't be selected (Bug 3)

**Files:** Modify `fishy/views/diagram_view.py` (`DiagramScene`), `fishy/app.py`. Test `tests/test_phase1.py`.

**Interfaces**
- Produces: `DiagramScene.selectionCleared = Signal()`, emitted only from `_on_selection_changed` when the user's click leaves nothing selected.
- Produces: `MainWindow.clear_selection() -> None`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** the file. Expected: the first three fail; the collapsed-branch test passes already and guards Step 4.
- [ ] **Step 3: Scene.** In `_apply_filter`, with `_muted` on, clear `ItemIsSelectable` and the hand cursor on items whose state is `"out"`, and restore both otherwise. `_bone_at` skips `"out"` bones.
- [ ] **Step 4: Window.** `clear_selection()` saves pending text with `details._flush()` *first*, then clears the tree's current index and selection. In the other order, the save redraws the diagram, which selects the old bone again. `_filter_changed` calls `clear_selection()` before `_reapply_filter()` when the new filter is active. `selectionCleared` calls it only while `filter_result` is not None. Do **not** hook this to `boneSelected(None)`: that also fires for bones hidden in a collapsed branch.
- [ ] **Step 5: Re-select a revealed bone.** At the end of `_reapply_filter`, if the tree has a current bone and the scene's selected bone differs, call `scene.select_bone(current)`. A faded item can't be selected at the moment Find jumps to it, so without this it appears with no outline and an empty-space click won't clear it.
- [ ] **Step 6: Run** the full suite. Expected: pass, including the existing `test_current_bone_stays_visible_while_worked_on`.
- [ ] **Step 7: Commit** `fix: clear selection on filter and ignore clicks on faded bones`

### Task 4: Scroll-wheel guard (Enh. 4)

**Files:** Create `fishy/views/wheel_guard.py`. Modify every view below. Test `tests/test_phase1.py`.

**Interfaces:** Produces `no_wheel(widget: W) -> W`. It installs one shared event filter that, for `QEvent.Type.Wheel`, calls `event.ignore()` and returns `True`, so the parent scrolls instead. It sets the property `noWheel=True`.

- [ ] **Step 1: Write the failing tests.** Use `QTest.wheelEvent` on the window: `QApplication.sendEvent` doesn't pass ignored wheel events to the parent, so it can't show scrolling.

```python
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
        QTest.wheelEvent(win.windowHandle(), QPointF(pos), QPoint(0, -120))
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
```

- [ ] **Step 2: Run** the file. Expected: both fail.
- [ ] **Step 3: Implement `no_wheel`** and wrap each `QComboBox` / `QDateEdit` where it is created: `app.py` (3), `details_panel.py` (2), `tasks.py` (4, plus the 2 table editors), `evidence.py` (1), `export_dialog.py` (3), `settings_dialog.py` (3), `choices_dialog.py` (1) and `ChoiceDelegate` in `bone_tree_view.py` (1). `demo.py` is left alone.
- [ ] **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** `feat: ignore the scroll wheel over dropdowns and date fields`

### Task 5: Closed/total task counts (Enh. 1)

**Files:** Modify `fishy/domain/tasks.py`, `fishy/domain/__init__.py`, `fishy/document.py`, `fishy/models/bone_tree_model.py`, `fishy/views/tasks.py`, `fishy/views/bone_tree_view.py`. Test `tests/test_phase1.py`; update `tests/test_tasks_document.py`, `tests/test_tasks_ui.py`.

**Interfaces**
- Produces: `TaskCounts(NamedTuple)` with `closed: int`, `total: int`, `critical: bool` (an *open* critical task exists), and property `text` → `"2/10"`, or `"—"` when total is 0.
- Produces: `ProjectDocument.task_counts(bone_id: int) -> TaskCounts`, replacing `open_task_info`, which is removed.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run** it. Expected: fail (`'' == '—'`).
- [ ] **Step 3: Implement.** The details heading reads `Tasks (2/10)`, or `Tasks` when there are none. Widen the grid's Tasks column from 52 to 76.
- [ ] **Step 4: Update existing expectations** to the approved format:
  - `test_tasks_document.py`: `(1, True)` → `(0, 1, True)`, `(0, False)` → `(0, 0, False)`, via `task_counts`.
  - `test_tasks_ui.py`: `"Tasks (3 open)"`, `""` and `"2 ⚑"` become closed/total for the tasks each test creates.
- [ ] **Step 5: Run** the full suite. Expected: pass.
- [ ] **Step 6: Commit** `feat: show closed/total task counts`

### Task 6: Optional task roll-up to parent causes

**Files:** Modify `fishy/domain/tasks.py`, `fishy/document.py`, `fishy/views/settings_dialog.py`, `fishy/app.py`, `fishy/models/bone_tree_model.py`, `fishy/views/tasks.py`. Test `tests/test_phase1.py`.

**Interfaces**
- Consumes: `task_counts` (Task 5).
- Produces: `task_groups(tree, links, bone_id, rollup: bool = False)` and `rolled_task_ids(..., rollup: bool = False)`. With `rollup`, a cause groups its children's tasks the way a category does.
- Produces: `ProjectDocument.task_rollup: bool = False`, `set_task_rollup(on: bool) -> None` (not undoable; refreshes the grid and emits `tasksChanged`), and `sub_cause_task_count(bone_id: int) -> int` (distinct tasks below a cause that aren't linked to it directly).
- Produces: `TASK_ROLLUP_KEY = "tasks/rollup_parents"` and `task_rollup_enabled(settings: QSettings) -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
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
    win._set_doc(create_sample_project(tmp_path / "again.fishy"))
    assert win.doc.task_rollup
```

- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement.** Settings gets a **Tasks** group with the checkbox **Roll up tasks to parent causes** and the hint "Parent causes also count and list their sub-causes' tasks. Categories always do." `_set_doc` and `edit_settings` both apply the setting; changing it updates the open project at once.
- [ ] **Step 4: Adjust the empty message** for a rolled-up parent: "No tasks on this cause or its sub-causes yet."
- [ ] **Step 5: Run** the full suite. Expected: pass, including `test_category_groups_dedupe_and_order`, which covers the default.
- [ ] **Step 6: Commit** `feat: optional task roll-up to parent causes`

### Task 7: Dated export names (Enh. 7)

**Files:** Create `fishy/export/naming.py`. Modify `fishy/app.py` (`_data_path`, `save_copy`, `export_tasks_csv`), `fishy/views/export_dialog.py`, `fishy/views/tasks.py` (`export_csv`). Test `tests/test_phase1.py`.

**Interfaces:** Produces `safe_filename(name: str) -> str` (moved; still importable from `export_dialog`) and `dated_filename(name: str, suffix: str, label: str = "", today: date | None = None) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** them. Expected: fail on the missing import.
- [ ] **Step 3: Implement.** *Save a copy* and the Tasks window suggest the project's own folder; the others keep the remembered export folder. A project name that already starts with a date still gets today's date in front, because that date may be the incident's.
- [ ] **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** `feat: put the date first in suggested export names`

### Task 8: Sort a task's bones by section number (Enh. 8)

**Files:** Modify `fishy/document.py`, `fishy/models/task_table_model.py`, `fishy/views/tasks.py` (`TaskEditor.refresh`), `fishy/export/data.py` (CSV rows). Test `tests/test_phase1.py`.

**Interfaces:** Produces `ProjectDocument.sorted_bones(bone_ids: Iterable[int]) -> list[int]`: existing bones only, ordered with `number_sort_key`. Stored link order and the JSON export are unchanged.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run** it. Expected: fail (`"1.10, 1.2, 1"`).
- [ ] **Step 3: Implement** `sorted_bones` and use it in the Bones cell, its tooltip, the task editor list and the CSV Bones column.
- [ ] **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** `feat: sort a task's bones by section number`

### Task 9: Documentation and hands-on check

**Files:** Modify `README.md`, `requirements.md`.

- [ ] **Step 1: README.** Update Tasks (counts, roll-up), Filter (selection rules), Export (dated names), Settings, the code layout and the test count.
- [ ] **Step 2: requirements.md.** Update FR-3.7 (pin clearing), FR-8 (names), FR-9.5 and FR-9.10 (counts, roll-up), UI-7 (selection) and decision Q21. Copy the result to the fishy Project's `claude/requirements.md`, so both stay the same.
- [ ] **Step 3: Run** `uv run pytest -q` and `uv run ruff check .`. Expected: all pass, no lint errors.
- [ ] **Step 4: Check by hand on Windows**, using a *copy* of `user-testing/test00.fishy`: type in a level definition with long pauses; filter, click faded bones and empty space; scroll the details panel over the dropdowns; check the Tasks column in light and dark themes.
- [ ] **Step 5: Commit** `docs: phase 1 behavior`
