# Phase 4: Events Data and Table Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record what happened around the problem, and when, in a table that swaps with the diagram, and link those events from evidence entries.

**Architecture:** Events follow the same path as tasks: `Repository` (SQL) → `ProjectDocument` (undo, signals) → a table model and views. Event categories reuse the code behind levels, statuses and task states. One `EventsPanel` lives in the top pane and moves to its own window when popped out.

**Tech Stack:** Python 3.15, PySide6 6.12 Widgets, SQLite, pytest + pytest-qt, ruff.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §6

**Evidence so far:** Tasks 1–5 were tried in a throwaway branch. All 391 tests passed there (34 of them new) at 100% and 150% scaling, and the new ones also in two time zones. A copy of `user-testing/test00.fishy` upgraded cleanly, and 1,500 random edits, undos and redos left the table matching the file.

## Choices to check

The spec left these open. Say so if you'd prefer something else.

1. **Events are edited in a small dialog with Save and Cancel**, as one undo step. Tasks save each field as you leave it, but a new event would then exist with a made-up time until you corrected it. Leaving with unsaved changes asks first.
2. **The table isn't edited in place.** Double-click or Enter opens an event. Right-click also changes the category, and Delete deletes.
3. **A linked event shows as `Pump 3 tripped (2026-11-02 08:15)`**, without its category or color, to keep sentences readable.
4. **The Events controls sit beside the Diagram | Events switch**, so the switch takes one thin row and nothing else moves.
5. **Ctrl+4 switches** between diagram and events. The toolbar's *Diagram* button (Ctrl+1, top pane only) reads *Events* while events are showing, and *Fit* and *Zoom to selection* are greyed out.
6. **While popped out,** clicking *Events* brings that window forward. *Put back* returns events to the pane; closing the window leaves the diagram showing.
7. **Starting colors:** Incident red, Change purple, Action blue, Observation teal, Other grey.
8. **New sample projects include five events.**

## Global Constraints

- Schema goes from v4 to v5. Opening an older file upgrades it and leaves a `.bak-v<N>` copy beside it.
- Title, one exact date and time, and category are required. Description is optional Markdown, without images.
- Times are stored in UTC, in one format (`2026-11-02T08:15:00.000Z`), and entered and shown in local time to the minute.
- Starting categories, in order: Incident, Change, Action, Observation, Other (default).
- Event ids are never reused. Events link only through evidence text, `[[event:N]]`.
- Events export as CSV only, in the same style as tasks. They are also in the project JSON. No image export.
- The category's name always appears with its color.
- Every dropdown and date field is wrapped in `no_wheel`.
- `domain/`, `storage/` and `markdown_render.py` import no Qt.
- Line length 100; `uv run ruff check .` stays clean. Run tests with `uv run pytest -q`.

## Review Focus

1. The hour that happens twice when clocks go back: editing only an event's title must not shift its time (Task 4).
2. Dates before 1970, such as when a machine was installed, which Python's own conversion can fail on in Windows (Task 1).
3. Clicking an event link in an entry, then saving: the entry is redrawn while its own click is being handled, so nothing may crash (Task 3).
4. Switching or closing projects while events are popped out: no empty pane, and no old project's events (Task 5).
5. Adding an event that the current filter would hide: it shows and is selected (Task 4).

## Files

| File | Change |
|---|---|
| `fishy/storage/schema/005_events.sql` | New: `event_category` and `event` tables, starting categories |
| `fishy/event_time.py` | New: local ↔ UTC |
| `fishy/domain/model.py`, `storage/repository.py`, `document.py` | Event and category records, edits, undo |
| `fishy/export/data.py` | Events CSV; events in the JSON |
| `fishy/markdown_render.py`, `views/markdown_view.py`, `views/evidence.py`, `views/tasks.py` | `[[event:N]]`, **Link event…** |
| `fishy/models/event_table_model.py` | New: table model, sorting and filter |
| `fishy/views/events.py` | New: panel, editor, picker, pop-out window |
| `fishy/views/choices_dialog.py` | *Event categories* tab |
| `fishy/theme.py`, `views/bone_tree_view.py` | `swatch` moves to `theme`, and keeps its color on a selected row |
| `fishy/app.py` | The switch, pop-out, export menu, sample events |
| `tests/data/v4.fishy` | New: a file written by the phase 3 code |
| `tests/test_phase4.py` | New: all tests below |

---

### Task 1: Data, undo and exports

**Interfaces (produces):**
- `Event(id, title, happened_at, category_id, description, …stamps)`, `EventCategory(id, name, color, sort_order, is_default)`
- `Repository` and `ProjectDocument`: `add_event(title, happened_at, category_id=None, description="") -> int`, `update_event(id, **fields)`, `delete_event(id)`; `add_`, `update_`, `move_`, `set_default_` and `delete_event_category`, with the same arguments as for statuses
- `ProjectDocument`: `events` (dict, oldest first), `event_categories`, `ordered_event_categories()`, `event_category(event_id)`, `is_event_upcoming(id)`, `entries_referencing_event(id)`, signal `eventsChanged`, replaceable clock `now: () -> str`
- `event_time.to_local(iso) -> QDateTime`, `to_utc(QDateTime) -> str`, `event_time(iso) -> str`
- `write_events_csv(doc, path, event_ids=None)`

- [ ] **Step 1: Save `tests/data/v4.fishy`** with the phase 3 code, before any change
- [ ] **Step 2: Write the failing tests**
  - `test_old_files_upgrade_with_a_backup_and_categories` for v1–v4: five categories, *Other* the default, no events, `.bak-v<N>` exists
  - `test_event_edits_undo_and_keep_their_id`: ids survive undo and redo and aren't reused
  - `test_events_need_a_title_and_an_exact_time`: blank title, missing or invalid time, time without a zone and unknown category are all refused with a message
  - `test_times_are_stored_in_one_utc_format`: `10:00+01:00` is stored as `09:00:00.000Z`
  - `test_local_times_round_trip_even_before_1970`: 1905, 1962, 1970, 2026 and 2100
  - `test_upcoming_follows_the_clock`: upcoming only while its time is after `now()`
  - `test_deleting_a_category_moves_its_events_and_undoes`
  - `test_events_csv_and_json`: byte-order mark, CRLF, formula-like text made safe, *Upcoming* yes/no, categories and events in the JSON
- [ ] **Step 3: Run them.** Expected: FAIL (no `event_time`, no `add_event`)
- [ ] **Step 4: Implement.** CSV columns: ID, When, Category, Title, Description, Upcoming, Created, Created by, Updated, Updated by. In `test_phase3.py`, the upgrade test stops expecting exactly v4.
- [ ] **Step 5: Run the whole suite.** Expected: PASS
- [ ] **Step 6: Commit** `feat: events and event categories (schema v5)`

### Task 2: Event categories in Definitions

**Interfaces:** Consumes the category methods from Task 1. Produces `ChoicesDialog.event_categories_tab`.

- [ ] **Step 1: Write the failing test** `test_event_categories_are_edited_in_definitions`: the fourth tab has name, color, order and default but no *Meaning*; shows "Used by 1 event"; deleting one in use asks "Move them to:"
- [ ] **Step 2: Run it.** Expected: FAIL (no such tab)
- [ ] **Step 3: Implement** as a fourth kind of `_ChoiceTab`
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: event categories in Definitions`

### Task 3: Links in evidence

**Interfaces (produces):** `render(…, event_label=)`, `summary_line(…, event_label=)`, `event_ids(md)`, `MarkdownView.eventClicked`, `events.event_label_fn(doc)`, `pick_event(doc, parent)`, `open_event_editor(doc, event_id | None, parent) -> int | None`

- [ ] **Step 1: Write the failing tests**
  - `test_event_references_render_current_title_and_time`: escaped title, *deleted event #99*, left as typed inside code, follows a rename
  - `test_clicking_a_reference_opens_the_event`: opens after the click has finished; the view updates when the event changes
  - `test_link_event_inserts_a_reference`: with no events, it says where to add them
  - `test_deleting_a_referenced_event_asks`: "referenced in 1 log entry"; an unreferenced one is deleted without asking, and undo restores either
- [ ] **Step 2: Run them.** Expected: FAIL (no `event_ids`)
- [ ] **Step 3: Implement.** Opening is deferred with a zero-length timer owned by the window, not the clicked view.
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: link events from evidence`

### Task 4: Editor and table

**Interfaces (produces):** `EventEditor(doc, event_id=None, parent=None)`; `EventsPanel` with `set_document(doc | None)`, `select_event(id)`, `current_event()`, `check_upcoming()`, `bar` (its controls, placed by whoever shows the panel) and `popOutRequested`

- [ ] **Step 1: Write the failing tests**
  - `test_the_editor_saves_one_undo_step`, `test_editing_leaves_an_untouched_time_alone`, `test_leaving_the_editor_with_changes_asks`, `test_the_editor_lists_entries_and_opens_them`
  - `test_the_table_sorts_marks_and_filters`: oldest first, "(upcoming)" in the When column, search in title and description, "1 of 3 events · 1 upcoming"
  - `test_an_upcoming_event_becomes_ordinary_as_time_passes`: checked every 15 seconds
  - `test_selection_survives_other_edits`, `test_keys_and_menu_act_on_the_current_event`, `test_adding_from_the_panel_selects_the_event`
- [ ] **Step 2: Run them.** Expected: FAIL (no `EventsPanel`)
- [ ] **Step 3: Implement.** The editor saves only the fields changed in it.
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: events table and editor`

### Task 5: Main window

**Interfaces:** Consumes `EventsPanel`. Produces `MainWindow.show_top("diagram" | "events")`, `top_view()`, `events_window`.

- [ ] **Step 1: Write the failing tests**
  - `test_the_switch_swaps_the_top_pane`, `test_pop_out_and_back`, `test_changing_projects_while_popped_out`, `test_the_choice_of_view_is_remembered`, `test_the_sample_project_has_events`
- [ ] **Step 2: Run them.** Expected: FAIL (no `show_top`)
- [ ] **Step 3: Implement**, with **Export events (CSV)…** in the Export menu (suggested name `YYYY-MM-DD_name_events.csv`)
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: switch between diagram and events, pop out`

### Task 6: Documents and checks

- [ ] **Step 1: Update `README.md` and `requirements.md`** (v0.17: a new section for events, FR-10.x; Definitions; exports; schema v5; the glossary) and the copy in the fishy Project
- [ ] **Step 2: Run the suite at 100, 125, 150 and 200% scaling** and `ruff`. Expected: 391 or more pass
- [ ] **Step 3: Independent review** of the whole phase; fix findings test-first
- [ ] **Step 4: Check by hand on Windows,** with a *copy* of a project: add past and future events, link one from an entry, pop out and put back, both themes, open the CSV in Excel

## Known limits

- Once a project is upgraded to v5, older copies of fishy can't open it. The `.bak-v4` file still opens in them.
- An event shows in each computer's own time zone, like every other time in fishy.
- In the hour that repeats when clocks go back, you can't choose which of the two you mean. In spring, a time the clocks skip is saved as the one an hour later.
- Links typed into an event's own description work, but aren't counted when deleting the event they point to.
- Side by side with the bone table, the Events controls need a window about 920 px wide.
