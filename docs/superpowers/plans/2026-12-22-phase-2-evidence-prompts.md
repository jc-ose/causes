# Phase 2: Evidence Prompts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a level change or a task closure, offer a pre-filled evidence entry in a bar that never interrupts.

**Architecture:** `ProjectDocument` holds at most one current *offer* and decides when it appears and goes away. Bars in the details panel and the Tasks window only show it, so using or dismissing it in one clears both. Template text comes from a new Qt-free module.

**Tech Stack:** Python 3.15, PySide6 6.12 (Qt Widgets), SQLite, pytest + pytest-qt, ruff.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §4

**Evidence so far:** Tasks 1–4 were tried in a throwaway branch: the tests below passed, and so did the existing 289. Copied notes were also checked with 4,000 random mixes of Markdown, task and bone markup; none became a task, link or formatting.

## Global Constraints

- No project file format change; the schema stays at v3.
- The bar never takes focus. A newer change replaces the current offer.
- An offer goes away when its entry is saved, it is dismissed, another bone is selected, or its change is undone.
- No offer for roll-up changes, pin/unpin on its own, or undo/redo.
- Categories never receive evidence. A task with no linked cause gets no offer.
- Cancelling the editor creates nothing. A saved entry is its own undo step.
- `fishy/evidence_offer.py` imports no Qt. Colors come from `fishy/theme.py`.
- Line length 100; `uv run ruff check .` stays clean. Run tests with `uv run pytest -q`.

## Review Focus

1. Task notes containing `- [ ]`, `[[task:new]]` or `[[bone:3]]`: shown exactly as typed, creating nothing (Task 1).
2. A task closed, then reopened or deleted by hand rather than by undo: the offer goes away (Task 2).
3. A task linked to several causes, closed from one cause's panel: evidence goes to that cause, with no question (Task 2).
4. Escape pressed by accident in the pre-filled editor: the offer is still there to try again (Task 3).
5. Names with `|`, `*` or `_`: they don't break the table or turn into formatting (Task 1).

## Files

| File | Change |
|---|---|
| `fishy/evidence_offer.py` | New: `EvidenceOffer`, templates, escaping |
| `fishy/views/evidence_bar.py` | New: `EvidenceBar`, `record_offer()` |
| `fishy/document.py` | Holds the offer; when it appears and clears |
| `fishy/views/evidence.py` | `EntryEditor` accepts a draft |
| `fishy/views/details_panel.py`, `tasks.py`, `app.py`, `theme.py` | Show and wire the bar |
| `tests/test_phase2.py` | New: all tests below |

`tests/test_phase2.py` uses the `doc` fixture from `conftest.py` and a `win` fixture like the one in `tests/test_phase1.py`, plus:

```python
def cause(doc, title="c", parent=None):
    return doc.add_bone(doc.tree.roots()[0] if parent is None else parent, title)


def level(doc, name):
    return next(lv.id for lv in doc.levels.values() if lv.name == name)


def answer_editor(monkeypatch, *results):
    """Answer EntryEditor.exec in turn; returns the editors' (title, body)."""
    seen, answers = [], list(results)

    def exec_(self):
        seen.append((self.entry_title(), self.body()))
        return answers.pop(0)

    monkeypatch.setattr(EntryEditor, "exec", exec_)
    return seen
```

---

### Task 1: Entry templates

**Files:** Create `fishy/evidence_offer.py`. Test `tests/test_phase2.py`.

**Interfaces (produces)**
- `EvidenceOffer`, a frozen dataclass: `message: str`, `title: str`, `body: str`, `bone_ids: tuple[int, ...]` (causes that may receive it), `undo_index: int`, `task_id: int | None = None`.
- `level_offer(old: str, new: str, bone_id: int, undo_index: int) -> EvidenceOffer`
- `task_offer(task: Task, closed: str, causes: Sequence[int], linked: Iterable[int], undo_index: int) -> EvidenceOffer`
- `escape_inline(text: str) -> str` and `quote_plain(text: str) -> str`

- [ ] **Step 1: Write the failing tests**

```python
def test_level_template():
    offer = level_offer("Potential_Contributor", "Root Cause", 7, 3)
    assert offer.message == offer.title == \
        "Level changed: Potential_Contributor → Root Cause"
    assert offer.body == "**Level:** Potential\\_Contributor → Root Cause\n\n## Details\n\n"
    assert (offer.bone_ids, offer.undo_index, offer.task_id) == ((7,), 3, None)


def test_task_template():
    task = Task(id=14, title="Inspect pump seal", state_id=4, notes="Seal *worn*",
                assignee="A | B", due_date="2026-12-20", critical=True)
    offer = task_offer(task, "2026-12-22 09:15", [5], [2, 5], 9)
    assert offer.title == "Task closed: Inspect pump seal"
    assert offer.body == (
        "[[task:14]]\n\n"
        "| Closed | Assignee | Due | Critical | Bones |\n"
        "|---|---|---|---|---|\n"
        "| 2026-12-22 09:15 | A \\| B | 2026-12-20 | Yes | [[bone:2]], [[bone:5]] |\n\n"
        "> Seal \\*worn\\*\n\n"
        "## Details\n\n")
    assert offer.bone_ids == (5,) and offer.task_id == 14
    html = render(offer.body, {2: "1 People", 5: "1.1 Seal"}.get)
    assert "<td>A | B</td>" in html and "1.1 Seal" in html


def test_empty_task_fields_show_a_dash_and_no_quote():
    offer = task_offer(Task(id=1, title="t", state_id=4), "now", [5], [5], 0)
    assert "| now | — | — | No | [[bone:5]] |" in offer.body and ">" not in offer.body


NOTES = ("- [ ] call vendor\n- [[task:new]] order part\nsee [[task:5]] and [[bone:3]]\n"
         "\n# not a heading\n1. first\n```\n<b>x</b> & a|b\n---")


def test_copied_notes_are_inert(qapp):
    quoted = quote_plain(NOTES)
    assert pending_tasks(quoted) == [] and task_ids(quoted) == []
    page = QTextDocument()
    page.setHtml(render(quoted, {3: "WRONG"}.get))
    shown = [line.strip() for line in page.toPlainText().splitlines() if line.strip()]
    assert shown == [line for line in NOTES.splitlines() if line]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_phase2.py -q`. Expected: fails on the missing module.
- [ ] **Step 3: Implement.** Backslash-escape ``\ ` * _ [ ] < > | ~ &`` everywhere, and `# + - =` or a list number's `.`/`)` at the start of a line. `quote_plain` prefixes every line with `> `, ends lines with `\` to keep line breaks, and turns indentation into non-breaking spaces. `escape_inline` also collapses line breaks to spaces.
- [ ] **Step 4: Run** the file. Expected: pass.
- [ ] **Step 5: Commit** `feat: evidence templates for level changes and closed tasks`

### Task 2: When an offer appears and goes away

**Files:** Modify `fishy/document.py`. Test `tests/test_phase2.py`.

**Interfaces**
- Consumes: Task 1.
- Produces: `ProjectDocument.evidence_offer: EvidenceOffer | None`, signal `evidenceOfferChanged()`, and `dismiss_evidence_offer() -> None`.
- Changes: `set_task_state`, `toggle_task` and `cycle_task` gain `from_bone: int | None = None`, the bone whose task list was used.

- [ ] **Step 1: Write the failing tests**

```python
def test_level_change_offers_and_undo_withdraws(doc):
    bone = cause(doc)
    doc.set_level(bone, level(doc, "Root Cause"))
    assert doc.evidence_offer.message == "Level changed: Potential Contributor → Root Cause"
    assert doc.evidence_offer.bone_ids == (bone,)
    doc.add_task("unrelated")
    assert doc.evidence_offer is not None
    doc.undo_stack.undo()
    assert doc.evidence_offer is not None
    doc.undo_stack.undo()
    assert doc.evidence_offer is None
    doc.undo_stack.redo()
    assert doc.evidence_offer is None


def test_only_the_changed_bone_is_offered(doc):
    parent = cause(doc, "P")
    child = cause(doc, "C", parent)
    doc.set_level(child, level(doc, "Root Cause"))
    assert doc.evidence_offer.bone_ids == (child,)  # not the parent it rolls up to
    doc.dismiss_evidence_offer()
    doc.set_pinned(parent, True)
    doc.set_pinned(parent, False)
    doc.set_level(parent, level(doc, "Root Cause"))  # pins the level already shown
    doc.set_level(child, level(doc, "Root Cause"))
    assert doc.evidence_offer is None
    doc.set_level(parent, level(doc, "Ruled Out"))
    assert doc.evidence_offer.title == "Level changed: Root Cause → Ruled Out"


def test_task_closure_offers_and_reopening_withdraws(doc):
    bone = cause(doc)
    task = doc.add_task("Inspect", [bone])
    doc.toggle_task(task)
    assert doc.evidence_offer.title == "Task closed: Inspect"
    doc.toggle_task(task)
    assert doc.evidence_offer is None
    doc.toggle_task(task)
    doc.delete_task(task)
    assert doc.evidence_offer is None
    doc.toggle_task(doc.add_task("Inspect again", [bone]))
    doc.delete_bone(bone)
    assert doc.evidence_offer is None


def test_who_receives_task_evidence(doc):
    cat, other = doc.tree.roots()[:2]
    a, b = cause(doc, "a"), cause(doc, "b")
    sub = cause(doc, "sub", a)
    elsewhere = cause(doc, "e", other)

    def offered(bones, from_bone=None):
        doc.dismiss_evidence_offer()
        doc.toggle_task(doc.add_task("t", bones), from_bone)
        return doc.evidence_offer and doc.evidence_offer.bone_ids

    assert offered([cat]) is None and offered([]) is None
    assert offered([b, a, cat]) == (a, b)  # causes only, in section order
    assert offered([a, b], from_bone=b) == (b,)
    assert offered([a, elsewhere], from_bone=cat) == (a,)
    assert offered([sub, b], from_bone=a) == (sub,)  # rolled up to a parent cause
    assert offered([cat, elsewhere], from_bone=cat) == (elsewhere,)
```

- [ ] **Step 2: Run** the file. Expected: these fail.
- [ ] **Step 3: Implement.**
  - `set_level` compares the *shown* level before and after, and offers only when it differs. `set_task_state` offers only on open → done. Both run outside the undo command, so undo and redo never offer.
  - Receivers of task evidence, in order: `from_bone` if it is a linked cause; else linked causes below `from_bone`; else every linked cause. No causes, no offer.
  - On `undo_stack.indexChanged`, clear the offer if the index fell below `undo_index`, no receiving bone is left, or its task is gone or no longer done.
- [ ] **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** `feat: offer evidence after level changes and task closures`

### Task 3: The bar in the details panel

**Files:** Create `fishy/views/evidence_bar.py`. Modify `fishy/views/evidence.py`, `details_panel.py`, `fishy/app.py`, `fishy/theme.py`. Test `tests/test_phase2.py`.

**Interfaces**
- Consumes: Task 2.
- Produces: `EntryEditor(..., draft: tuple[str, str] = ("", ""))`, a title and body used only for a new entry, with the cursor at the end.
- Produces: `record_offer(doc, parent) -> tuple[int, int] | None`, the bone and entry ids once saved.
- Produces: `EvidenceBar(QFrame)` with `label`, `add_btn`, `close_btn`, `set_document(doc)` and signal `recorded(int, int)`. The details panel exposes it as `offer_bar`.

- [ ] **Step 1: Write the failing tests**

```python
def first_cause(win):
    return next(b for b in win.doc.tree.walk()
                if not win.doc.bone(b).is_category and not win.doc.tree.kids(b))


def change_level(win, bone):
    target = next(lv for lv in win.doc.levels if lv != win.doc.effective[bone])
    win.doc.set_level(bone, target)


def test_bar_appears_without_taking_focus(win, qtbot):
    bone = first_cause(win)
    win.select_bone(bone)
    win.activateWindow()
    win.tree.setFocus()
    before = win.focusWidget()
    bar = win.details.offer_bar
    assert not bar.isVisible()
    change_level(win, bone)
    assert bar.isVisible() and bar.label.text() == win.doc.evidence_offer.message
    assert win.focusWidget() is before
    bar.close_btn.click()
    assert not bar.isVisible() and win.doc.evidence_offer is None
    change_level(win, bone)
    win.select_bone(win.doc.tree.roots()[1])
    assert not bar.isVisible() and win.doc.evidence_offer is None


def test_cancel_keeps_the_offer_and_save_uses_it(win, monkeypatch):
    bone = first_cause(win)
    win.select_bone(bone)
    change_level(win, bone)
    offer, entries = win.doc.evidence_offer, len(win.doc.log_entries(bone))
    seen = answer_editor(monkeypatch, QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted)
    win.details.offer_bar.add_btn.click()
    assert len(win.doc.log_entries(bone)) == entries and win.doc.evidence_offer is offer
    win.details.offer_bar.add_btn.click()
    assert seen == [(offer.title, offer.body)] * 2
    entry = win.doc.log_entries(bone)[-1]
    assert entry.title == offer.title and win.doc.evidence_offer is None
    assert win.details.evidence.card_for(entry.id) is not None
    level_now = win.doc.effective[bone]
    win.doc.undo_stack.undo()  # the entry only, not the level change
    assert len(win.doc.log_entries(bone)) == entries and win.doc.effective[bone] == level_now


def test_several_causes_ask_which(win, monkeypatch):
    a, b = [x for x in win.doc.tree.walk() if not win.doc.bone(x).is_category][:2]
    win.doc.toggle_task(win.doc.add_task("t", [a, b]))
    asked = []

    def pick(_parent, _title, _label, names, *_a, **_k):
        asked.append(names)
        return names[1], len(asked) > 1  # cancelled the first time

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(pick))
    answer_editor(monkeypatch, QDialog.DialogCode.Accepted)
    win.details.offer_bar.add_btn.click()
    assert win.doc.evidence_offer is not None
    win.details.offer_bar.add_btn.click()
    assert len(asked[0]) == 2 and win.doc.log_entries(b)[-1].title == "Task closed: t"
    assert win.tree.current_bone() == b
```

- [ ] **Step 2: Run** the file. Expected: these fail.
- [ ] **Step 3: Implement.**
  - The bar sits above the panel's scroll area, so it stays in view. Its buttons accept focus from Tab only. The label is plain text and wraps.
  - `show_bone` dismisses the offer when the bone changes. `recorded` connects to `MainWindow.open_entry`, which shows the new entry.
  - Saving clears the offer; cancelling the editor or the cause picker keeps it. As in `EvidenceLog.add_entry`, the editor reopens if a rule rejects the save.
  - Style `QFrame#evidenceBar` in `theme.py` with the card background and an accent border.
- [ ] **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** `feat: evidence bar in the details panel`

### Task 4: Task lists and the Tasks window

**Files:** Modify `fishy/views/tasks.py`. Test `tests/test_phase2.py`.

**Interfaces**
- Consumes: Tasks 2 and 3.
- Changes: `state_menu(doc, task_id, parent, from_bone: int | None = None)`.
- Produces: `TasksWindow.offer_bar`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("how", ["click", "cycle", "menu"])
def test_task_list_offers_its_own_bone(win, how):
    a, b = [x for x in win.doc.tree.walk() if not win.doc.bone(x).is_category][:2]
    task = win.doc.add_task("t", [a, b])
    win.select_bone(b)
    section = win.details.tasks
    section.list.setCurrentItem(section.item_for(task))
    if how == "click":
        section._clicked(section.item_for(task), section.COL_SYMBOL)
    elif how == "cycle":
        while not win.doc.is_task_done(task):
            section.cycle_current()
    else:
        done = next(s for s in win.doc.ordered_task_states() if s.role == "done")
        menu = section.state_menu_for(task)
        next(x for x in menu.actions() if x.text().endswith(done.name)).trigger()
    assert win.doc.evidence_offer.bone_ids == (b,)


def test_tasks_window_shows_the_same_offer(win, qtbot, monkeypatch):
    bone = first_cause(win)
    task = win.doc.add_task("t", [bone])
    win.tasks_act.trigger()
    window = win.tasks_window
    index = window.proxy.mapFromSource(window.model.index(window.model.row_for(task),
                                                          TaskCol.STATE))
    qtbot.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton,
                     pos=window.table.visualRect(index).center())
    assert win.doc.is_task_done(task)
    assert window.offer_bar.isVisible() and win.details.offer_bar.isVisible()
    answer_editor(monkeypatch, QDialog.DialogCode.Accepted)
    window.offer_bar.add_btn.click()
    assert win.doc.log_entries(bone)[-1].title == "Task closed: t"
    assert not window.offer_bar.isVisible() and not win.details.offer_bar.isVisible()
```

- [ ] **Step 2: Run** the file. Expected: these fail.
- [ ] **Step 3: Implement.** `BoneTasksSection` passes its `bone_id` as `from_bone` for clicks, cycling and the state menu, which moves into `state_menu_for(task_id) -> QMenu`. `TasksWindow` puts an `EvidenceBar` above its table. The Tasks window, task editor and evidence links pass no `from_bone`.
- [ ] **Step 4: Run** the full suite, then `uv run ruff check .`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: evidence offers from task lists and the Tasks window`

### Task 5: Documentation and hands-on check

**Files:** Modify `README.md`, `requirements.md`.

- [ ] **Step 1: README.** Describe the bar under Evidence and Tasks; add the two new modules and the test count.
- [ ] **Step 2: requirements.md.** Add FR-5.8 (level changes) and FR-9.11 (task closures); raise the version to v0.15. Copy the result to the fishy Project's `claude/requirements.md`.
- [ ] **Step 3: Run** the full suite at 100% and 150% scaling (`QT_SCALE_FACTOR=1.5`), and ruff. Expected: all pass.
- [ ] **Step 4: Check by hand on Windows:** change a level from the grid, details panel and right-click menu; close tasks from a cause, a category and the Tasks window; look at the bar in light and dark themes and in a narrow panel.
- [ ] **Step 5: Commit** `docs: phase 2 behavior`

## Changes made while building

- The bar sits at the *bottom* of the details panel and in the bottom row of the Tasks window. Above the lists it pushed rows down, so a quick second click could close another task.
- An offer remembers its edit rather than `undo_index`, because undo positions stop growing at the 500-step limit. `EvidenceOffer` has `level_id` instead.
- An offer also goes away when its change is reversed by hand (unpinned, reopened, unlinked), or its bone becomes a category.
- Long messages are shortened, with the full text in a tooltip.

## Known limit

In Diagram-only view the details panel is hidden, so the bar isn't visible after a right-click level change. It is there when you switch back to *Both*, as long as you haven't selected another bone.
