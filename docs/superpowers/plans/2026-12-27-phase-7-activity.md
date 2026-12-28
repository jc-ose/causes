# Phase 7: Activity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the evidence timeline into *Activity*: one list, by date, of evidence, level, status and task changes, and events, with checkboxes to choose which. Also, Enter closes the task window.

**Architecture:** `fishy/activity.py` turns rows of the project's `history` table into changes, dropping those that were undone, with no Qt. `ActivityDialog` in `fishy/views/activity.py` merges them with entries and events and shows them. It replaces `TimelineDialog`.

**Tech Stack:** Python 3.15, PySide6 6.12 Widgets, SQLite, pytest + pytest-qt, ruff. No file format change.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §9

**Evidence so far:** All tasks were tried in a throwaway branch. All 516 tests passed there at 100%, 150% and 200% scaling. A copy of `user-testing/test00.fishy` shows its level and status changes back to 2026-11-18. With 5,000 changes the list refreshes in about 0.2 seconds.

## Choices to check

The spec left these open. Say so if you'd prefer something else.

1. **Task changes** cover creating, deleting, renaming, state, assignee, due date and critical. Edits to notes and links to causes aren't listed.
2. **Undone changes disappear,** and a redone change comes back at the time it was first made.
3. **Deleting a level, status or task state** that causes or tasks used shows as one row, not one for each of them.
4. **With one box ticked,** the *Type* column is hidden, so evidence alone looks much as it does today.
5. **Your ticks and *Newest first* are remembered** on this computer, for every project.
6. **Rows about something deleted** stay, marked *(deleted)*, and open nothing.

## Global Constraints

- Only *Evidence* is ticked at first.
- Events sit at the time they happened; everything else at the time it was recorded.
- Level, status and task state names are the current ones, or the last one before it was deleted.
- `fishy/activity.py` imports no Qt.
- No schema change; projects stay at v6.
- Line length 100; `uv run ruff check .` stays clean. Run tests with `uv run pytest -q`.

## Review Focus

1. Long mixes of edits, undo and redo: the changes shown, followed in order, must lead to how things are now (Task 1).
2. Projects from before schema v4, whose rows don't say which are undos (Task 1).
3. Opening rows while in the other mode, or after the thing was deleted (Task 2).
4. A project with a long history: the list must stay quick, and do nothing while closed (Task 2).
5. Enter in the task window's notes and lists: a new line, or open the row, not close (Task 3).

## Files

| File | Change |
|---|---|
| `fishy/activity.py` | New: history rows → changes still in effect |
| `fishy/views/activity.py` | New: the window |
| `fishy/views/evidence.py` | `TimelineDialog` removed |
| `fishy/storage/repository.py` | `history_since(last_id, entities)` |
| `fishy/app.py` | *Activity* button (Ctrl+T); opening each kind of row |
| `fishy/views/tasks.py` | Enter closes the task window |
| `tests/test_activity.py` | New: all tests below |
| `tests/test_evidence.py`, `test_tasks_ui.py`, `test_phase4.py` | Use the new window |

---

### Task 1: Changes from the history

**Interfaces (produces):**
- `Repository.history_since(last_id, entities) -> list[dict]`, oldest first
- `Change(id, at, user_id, entity, entity_id, action, before, after)` with `kinds` and `changed`
- `ChangeLog.add(rows)`, `.changes() -> list[Change]`, `.names[(entity, id)]`, `.last_id`

- [ ] **Step 1: Write the failing test** `test_the_changes_shown_add_up`: 300 random edits, undos and redos, four times over
- [ ] **Step 2: Run it.** Expected: FAIL (no module)
- [ ] **Step 3: Implement.** Rows about the same thing and the same fields form a stack. An undo removes the last change, a redo puts it back. Rows without `via` count as edits.
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: read activity from the history`

### Task 2: The Activity window

**Interfaces:** Consumes Task 1. Produces `ActivityDialog(doc, settings=None, parent=None)` with signals `openEntry`, `openBone`, `openTask`, `openEvent`; `MainWindow.show_activity()`, `show_bone(bone_id)`.

- [ ] **Step 1: Write the failing tests**
  - `test_only_evidence_at_first`, `test_level_and_status_changes`, `test_pins`, `test_task_changes`, `test_events_sit_at_the_time_they_happened`, `test_names_of_deleted_things`
  - `test_undone_changes_disappear_and_redone_ones_return`, `test_history_from_older_versions` (v1–v5)
  - `test_double_click_opens_each_kind`, `test_a_deleted_cause_has_nothing_to_open`, `test_choices_are_remembered`, `test_it_stays_live_and_keeps_the_row`
- [ ] **Step 2: Run them.** Expected: FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: Activity window`

### Task 3: Enter closes the task window

Requested 2026-12-27. *Add…* took Enter because Qt gives it to the first button. *Close* now has it, and the title starts selected, so typing a name and pressing Enter is enough. What you typed is saved, as before.

- [ ] **Step 1: Write the failing tests** `test_enter_after_the_title_saves_and_closes`, `test_enter_elsewhere_in_the_task_editor`
- [ ] **Step 2: Run them.** Expected: FAIL (*Add…* opens)
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: Enter closes the task window`

### Task 4: Documents and checks

- [ ] **Step 1: Update `README.md` and `requirements.md`** (v0.20: FR-5.6, FR-9.1, §10.1, Q25) and the copy in the fishy Project
- [ ] **Step 2: Run the suite at 100, 125, 150 and 200% scaling** and `ruff`. Expected: 516 or more pass
- [ ] **Step 3: Independent review** of the whole phase; fix findings test-first
- [ ] **Step 4: Check by hand on Windows:** each checkbox, double-click each kind of row, undo with Activity open, Enter in a new task

## Known limits

- Changes undone before phase 3 show as ordinary changes, because fishy didn't record undos then.
- Roll-up level changes don't appear, because they are calculated, not recorded.
- The level or status a cause starts with isn't a change, so it isn't listed.
- A cause that becomes a category loses its level and status, and that is listed as a change of both.
