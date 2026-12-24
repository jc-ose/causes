# Phase 3: Task Icons Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Draw task states with your SVG icons, in each state's color, everywhere a task's checkbox appears.

**Architecture:** `fishy/task_icons.py` lists the icons without Qt; `theme.py` draws them. A state stores an icon *name*, and its text symbol stays as the fallback. Schema v4 adds the name, clears leftover pins and starts marking undo and redo in the history.

**Tech Stack:** Python 3.15, PySide6 6.12 (Widgets, Svg), SQLite, pytest + pytest-qt, ruff.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §5

**Evidence so far:** Tasks 1–4 were tried in a throwaway branch with your 13 files, and the tests below passed there. The upgrade was run on real v1, v2 and v3 files and on a copy of `user-testing/test00.fishy`.

## Global Constraints

- Schema goes from v3 to v4. Opening an older file upgrades it and leaves a `.bak-v<N>` copy beside it.
- Icon names are the file names in `fishy/resources/`, and they are stored in projects: never rename or remove one.
- The SVG files are used as they are. Color and size come from the app.
- Matches approved 2026-12-23: To do `square-rounded`, In progress `half-circle`, Blocked `alert-circle-fill`, Done `check-square-fill`.
- A state that still uses ☐ ◐ ⊘ ☑ gets the matching icon. Any other symbol stays until you pick an icon.
- Color never carries meaning alone: the state's name stays in the text or the tooltip.
- `task_icons.py`, `markdown_render.py`, `domain/` and `storage/` import no Qt.
- Line length 100; `uv run ruff check .` stays clean. Run tests with `uv run pytest -q`.

## Review Focus

1. An icon name this version doesn't know, from a newer fishy: the text symbol shows, and nothing crashes (Task 2).
2. Windows display scaling of 125–200%: icons are drawn at that size, not stretched (Task 2).
3. Undoing an edit that fails partway: later edits aren't mislabeled as undo (Task 1).
4. Deleting a state and undoing it: its icon comes back (Task 1).
5. A right-click state menu: it is still clear which state is current when every row has an icon (Task 3).

## Files

| File | Change |
|---|---|
| `fishy/resources/*.svg` | Already added by you; unchanged |
| `fishy/resources/CREDITS.md` | New: sources and license notices |
| `fishy/task_icons.py` | New: names, labels, reading the files |
| `fishy/storage/schema/004_task_icons.sql` | New: schema v4 |
| `fishy/domain/model.py`, `storage/repository.py`, `document.py`, `export/data.py` | The icon field; marking undo and redo |
| `fishy/theme.py` | `task_icon`, `task_icon_image`, `state_icon` |
| `fishy/markdown_render.py`, `views/markdown_view.py`, `evidence.py` | Icons in rendered evidence |
| `fishy/views/tasks.py`, `choices_dialog.py`, `models/task_table_model.py` | Icons in lists, menus and pickers; choosing one |
| `tests/data/v1.fishy`, `v2.fishy`, `v3.fishy` | New: files written by the older code |
| `tests/test_phase3.py` | New: all tests below |

`tests/test_phase3.py` has a `win` fixture like the one in `tests/test_phase1.py`, plus:

```python
DATA = Path(__file__).parent / "data"
DEFAULTS = ["square-rounded", "half-circle", "alert-circle-fill", "check-square-fill"]


def open_old(tmp_path, version) -> ProjectDocument:
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    return ProjectDocument.open(path)


def colors_in(image) -> set[str]:
    return {image.pixelColor(x, y).name() for x in range(image.width())
            for y in range(image.height()) if image.pixelColor(x, y).alpha() == 255}
```

---

### Task 1: Schema v4

**Files:** Create `fishy/storage/schema/004_task_icons.sql`, `tests/data/v1.fishy`, `v2.fishy`, `v3.fishy`. Modify `fishy/domain/model.py`, `fishy/storage/repository.py`, `fishy/document.py`, `fishy/export/data.py`. Test `tests/test_phase3.py`; update `tests/test_repository.py`, `tests/test_tasks_storage.py`.

**Interfaces (produces)**
- `TaskState.icon: str | None = None`, accepted by `update_task_state(id, icon=...)` and `add_task_state(..., icon=None)` on both the repository and the document.
- `Repository.recording_as(via: str)`, a context manager. History rows written inside carry `via` = `"undo"` or `"redo"`; others carry `"edit"`. Rows from before v4 have `NULL`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("version", [1, 2, 3])
def test_old_files_upgrade_with_a_backup(tmp_path, version, qapp):
    doc = open_old(tmp_path, version)
    assert db.schema_version(doc.repo.conn) == db.latest_version() == 4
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
```

- [ ] **Step 2: Run** `uv run pytest tests/test_phase3.py -q`. Expected: fail (`3 == 4`, no `icon`).
- [ ] **Step 3: Make the old files before changing any code,** using the phase 2 version: v1 and v2 hold one cause titled *Old cause*. v3 holds a childless pinned cause *Leftover pin*, a *Pinned parent* with a child, a custom state *Waiting* with ⏸, and an undone task closure.
- [ ] **Step 4: Write the migration.** Add `task_state.icon`, filled from the four default symbols and otherwise `NULL`. Add `history.via`, limited to `edit`, `undo` and `redo`. Clear `level_pinned` on bones with no children.
- [ ] **Step 5: Implement the interfaces.** The document's undo and redo wrappers use `recording_as`, which resets even when an edit fails.
- [ ] **Step 6: Point the two existing upgrade tests at the old files.** They build an "old" file with current code, which can't write history to an old schema.
- [ ] **Step 7: Run** the full suite. Expected: pass.
- [ ] **Step 8: Commit** `feat: schema v4 with task state icons and undo marks in history`

### Task 2: Drawing the icons

**Files:** Create `fishy/task_icons.py`, `fishy/resources/CREDITS.md`. Modify `fishy/theme.py`. Test `tests/test_phase3.py`.

**Interfaces (produces)**
- `task_icons.ICONS: dict[str, str]` (name to label, in menu order), `NEW_STATE_ICON = "arrow-right-circle"`, `is_icon(name) -> bool`, `svg(name) -> bytes`.
- `theme.task_icon(name, color) -> QIcon`, `theme.task_icon_image(name, color, px) -> QImage`, `theme.state_icon(state: TaskState | None, px: int = 20) -> QIcon`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** the file. Expected: fail on the missing module.
- [ ] **Step 3: Implement.** Draw the SVG, then replace its color with `CompositionMode_SourceIn`. Give each `QIcon` ready-made sizes for 16–32 px at 100–200% scaling: 16, 18, 20, 24, 25, 28, 30, 32, 36, 40, 48 and 64. Draw `arrow-right-circle` 1/24 smaller on each side, because its circle is larger than the others.
- [ ] **Step 4: Write `CREDITS.md`:** each file, its set and link, and the license text.
  - Emblemicons: MIT, "Copyright (c) 2020 Manish Bharvey" (the nine others)
  - Phosphor: MIT, "Copyright (c) 2023 Phosphor Icons" (`half-circle`)
  - Eva Icons: MIT, "Copyright (c) 2018 Akveo." (`arrow-circle-right`)
  - Boxicons: CC BY 4.0, credited to Boxicons (`square-rounded`)
  - Remix Icon: Remix Icon License v1.0, "Copyright (c) 2017–2026 Remix Design" (`stop-circle`)
- [ ] **Step 5: Run** the full suite. Expected: pass.
- [ ] **Step 6: Commit** `feat: task icon set drawn in state colors`

### Task 3: Icons in lists, menus and evidence

**Files:** Modify `fishy/views/tasks.py`, `markdown_view.py`, `evidence.py`, `fishy/models/task_table_model.py`, `fishy/markdown_render.py`. Test `tests/test_phase3.py`; update `tests/test_tasks_ui.py`.

**Interfaces**
- Consumes: Tasks 1 and 2.
- Changes: `TaskInfo` gains `icon: str | None = None`. `render(..., pending_states: tuple[TaskInfo, TaskInfo])` and `tasks.pending_states(doc)` replace `pending_symbols`.
- Produces: `TASK_ICON_SCHEME = "fishy-task-icon"`, for images addressed as `fishy-task-icon:<name>/<rrggbb>`, which `MarkdownView.loadResource` draws.

- [ ] **Step 1: Write the failing tests**

```python
def test_rendered_evidence_uses_icons_or_symbols():
    icon = TaskInfo("☑", "#43a047", "t", True, "check-square-fill")
    assert 'src="fishy-task-icon:check-square-fill/43a047"' in render(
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
                if view.anchorAt(QPoint(x, y)).startswith("fishy-task-toggle"))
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
```

- [ ] **Step 2: Run** the file. Expected: these fail.
- [ ] **Step 3: Implement.** Use `theme.state_icon` in the details list, Tasks window, task editor, state menus and task picker. In a state menu, mark the current state with `  (current)` as well as the check, because a checked row with an icon gets only a faint frame. Evidence icons are 18 px, drawn at the screen's own scale.
- [ ] **Step 4: Update** the existing expectations that look for symbols in menu text and rendered text.
- [ ] **Step 5: Run** the full suite. Expected: pass.
- [ ] **Step 6: Commit** `feat: show task icons in lists, menus and evidence`

### Task 4: Choosing an icon

**Files:** Modify `fishy/views/choices_dialog.py`. Test `tests/test_phase3.py`.

**Interfaces:** Consumes Tasks 1 and 2. Produces `_ChoiceTab.icon`, a dropdown on the *Task states* tab only.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run** the file. Expected: these fail.
- [ ] **Step 3: Implement.** The dropdown lists the 13 icons with labels, in the state's color, then **Text symbol**. The symbol box shows only for *Text symbol*. The list on the left shows each state's icon instead of a color square. Wrap the dropdown in `no_wheel`.
- [ ] **Step 4: Run** the full suite and `uv run ruff check .`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: choose a task state's icon`

### Task 5: Documentation and hands-on check

**Files:** Modify `README.md`, `requirements.md`.

- [ ] **Step 1: README.** Describe choosing icons, schema v4, the new modules and the test count; link to `CREDITS.md`.
- [ ] **Step 2: requirements.md.** Update FR-9.2, FR-6.3 (undo marks) and §10.1 (schema v4); raise the version to v0.16. Bring the fishy Project's `claude/requirements.md` in line.
- [ ] **Step 3: Run** the full suite at 100%, 125%, 150% and 200% (`QT_SCALE_FACTOR`), and ruff. Expected: all pass.
- [ ] **Step 4: Check by hand on Windows,** with a *copy* of a project: every place a task checkbox appears, in light and dark themes; choosing an icon; the `.bak-v3` file beside the project.
- [ ] **Step 5: Commit** `docs: phase 3 behavior`

## Known limits

- Once a project is upgraded to v4, older copies of fishy can't open it. The `.bak-v3` file still opens in them.
- Text copied out of an entry has the state's text symbol where an icon was, because other programs can't load the icon.
