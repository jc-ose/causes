# Phase 5: Visual Event Timeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** See what happened, when, and how far apart, on a time axis that shares its selection and filter with the events table.

**Architecture:** `fishy/layout/event_timeline.py` works out every position in pure Python, as the fishbone layout does, so spacing and breaks can be tested directly. `EventTimelineView` draws the result and handles the mouse and keyboard. It sits beside the table inside `EventsPanel`, so pop-out, search and the category filter already apply to it.

**Tech Stack:** Python 3.15, PySide6 6.12 Widgets, SQLite, pytest + pytest-qt, ruff.

**Spec:** `docs/2026-12_planning/2026-12-implementation-plan.md` §7

**Evidence so far:** All tasks were tried in a throwaway branch. All 460 tests passed there (55 of them new) at 100%, 150% and 200% scaling, and the new ones also in two other time zones. Label placement was checked for overlaps on 56 events at a time, over spans from ten minutes to two years, at three zoom levels. Placing 1,000 events takes about 20 ms.

## Choices to check

The spec left these open. Say so if you'd prefer something else.

1. **Zooming stretches time, not the picture.** Text stays the same size, and closer in, the dates along the bottom go from years to months, days, hours and minutes. You can't zoom out past the point where everything fits.
2. **Labels show the title, the time and the category name.** Long titles are cut with "…"; hovering shows the full title and the start of the description.
3. **Dates sit in a strip along the bottom** that stays visible when a crowded timeline scrolls up and down.
4. **"Now" appears only when there are upcoming events.** Otherwise an old investigation would end in a break and an empty stretch.
5. **"Now" counts as a point in time.** A long wait before the next event shows as two breaks, one on each side of it.
6. **The timeline follows light and dark themes.** The diagram stays white because it matches its exports; the timeline isn't exported.
7. **Search and the category filter apply to the timeline too.** *Export CSV…* shows only with the table; the Export menu still has it.
8. **The chosen side of both switches turns blue,** because in the dark theme it was hard to tell which one was on.

**One name to think about:** there will be two things called *Timeline*, this one and the evidence list (Ctrl+T). In phase 6 the evidence list gains level, status and task changes, so I suggest renaming it *Activity* then. Nothing changes in this phase.

## Global Constraints

- Schema goes from v5 to v6: `project.event_gap_hours`, default 168. Opening an older file upgrades it and leaves a `.bak-v<N>` copy beside it.
- Gap choices: Never, 1 hour, 6 hours, 1 day, 3 days, 1 week (default), 1 month (30 days). Only longer gaps break. Changing it is undoable.
- True to scale between breaks. Labels never overlap each other or the line.
- Upcoming events have hollow markers in their category's color, on a dashed line to the right of *now*.
- Color never carries meaning alone: every label names its category.
- `fishy/layout/` imports no Qt. Times are stored in UTC and shown in local time.
- No image export of the timeline.
- Every dropdown is wrapped in `no_wheel`. Colors come from `theme.py`.
- Line length 100; `uv run ruff check .` stays clean. Run tests with `uv run pytest -q`.

## Review Focus

1. Several events in the same minute, and one event alone: no overlap, no division by zero (Task 1).
2. *Never* with events centuries apart, zoomed right in: scrolling still works (Task 1).
3. Clock changes and dates before 1970: ticks stay on round local times (Tasks 1 and 2).
4. Zooming with the wheel: the moment under the pointer stays there (Task 2).
5. Dragging to move, starting on a label: it doesn't select the event (Task 2).

## Files

| File | Change |
|---|---|
| `fishy/layout/event_timeline.py` | New: scale, breaks, label rows, ticks |
| `fishy/views/event_timeline.py` | New: drawing, zoom, pan, clicks, keys |
| `fishy/views/events.py` | Table / Timeline switch, category key, gap setting, Fit |
| `fishy/event_time.py` | Seconds and local clock times for the axis |
| `fishy/storage/schema/006_event_gap.sql` | New: schema v6 |
| `fishy/domain/model.py`, `storage/repository.py`, `document.py`, `export/data.py` | The gap setting |
| `fishy/app.py` | Fit works on the timeline; the view is remembered |
| `fishy/theme.py` | Switch buttons |
| `tests/data/v5.fishy` | New: a file written by the phase 4 code |
| `tests/test_phase5.py` | New: all tests below |

---

### Task 1: Layout

**Interfaces (produces):**
- `EventBox(id, at, width)`; `PlacedEvent(id, x, top, width, row, above)`; `Segment(start, end, x0, x1)`; `Tick(x, text, context)`
- `EventTimeline(events, segments, now_x, width, above, below, scale)` with `breaks()`, `x_at(t)`, `time_at(x)`
- `scale_limits(events, gap, now, width) -> (fit, max)`
- `layout_events(events, gap, scale, now=None) -> EventTimeline`
- `ticks(line, left, right, to_wall, to_seconds) -> list[Tick]`, `gap_text(seconds) -> str`

- [ ] **Step 1: Write the failing tests**
  - `test_true_to_scale_between_breaks`, `test_only_longer_gaps_break`, `test_a_gap_of_exactly_the_limit_is_kept`
  - `test_labels_never_overlap`: 50 events plus 6 in one minute, spans of 10 minutes to 2 years, at three zoom levels
  - `test_labels_alternate_and_reuse_rows`: evenly spread events stay in the nearest rows
  - `test_fit_shows_everything_when_it_can`, `test_unusual_sets_of_events` (one event; three at once; a minute apart; centuries apart)
  - `test_position_and_time_convert_both_ways`, `test_now_has_its_own_place`
  - `test_ticks_adapt_to_the_zoom`, `test_ticks_name_the_date_where_it_changes`, `test_a_lone_event_between_breaks_gets_its_date`, `test_gap_text`
- [ ] **Step 2: Run them.** Expected: FAIL (no module)
- [ ] **Step 3: Implement.** A label hangs from its marker like a flag, with its text to the right. Placing works from right to left: among the free rows, take the one that covers the fewest connecting lines, then the nearest. Breaks are 96 px wide.
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: event timeline layout`

### Task 2: Gap setting and the view

**Interfaces:** Consumes Task 1. Produces `Project.event_gap_hours`; `EventTimelineView` with `set_events(doc, ids)`, `set_current(id)`, `fit()`, `zoom(factor, at_x=None)`, and signals `eventSelected`, `eventActivated`, `deleteRequested`, `menuRequested`.

- [ ] **Step 1: Save `tests/data/v5.fishy`** with the phase 4 code, before any change
- [ ] **Step 2: Write the failing tests**
  - `test_old_files_upgrade_with_the_default_gap` (v1–v5), `test_the_gap_is_saved_and_undoable`, `test_local_times_and_seconds_agree`
  - `test_clicks_select_and_open`, `test_the_keyboard_works_on_the_timeline`: ←/→ move between events, Enter edits, Delete deletes, + and − zoom
  - `test_the_wheel_zooms_around_the_pointer_and_fit_resets`, `test_dragging_moves_without_selecting`, `test_selecting_brings_the_event_into_view`
  - `test_markers_use_the_category_color_and_upcoming_ones_are_hollow`, `test_now_moves_on_while_the_timeline_is_open`, `test_many_events_stay_quick`
- [ ] **Step 3: Run them.** Expected: FAIL
- [ ] **Step 4: Implement**
- [ ] **Step 5: Run the whole suite.** Expected: PASS
- [ ] **Step 6: Commit** `feat: visual event timeline (schema v6)`

### Task 3: In the Events view

- [ ] **Step 1: Write the failing tests**
  - `test_table_and_timeline_share_the_selection_and_filter`, `test_the_view_is_remembered_and_empty_states_show`, `test_popping_out_and_changing_theme_keep_the_timeline`
- [ ] **Step 2: Run them.** Expected: FAIL (no `show_view`)
- [ ] **Step 3: Implement.** In `test_phase4.py`, two checks look at the table and timeline together instead of the table alone.
- [ ] **Step 4: Run the whole suite.** Expected: PASS
- [ ] **Step 5: Commit** `feat: table and timeline switch for events`

### Task 4: Documents and checks

- [ ] **Step 1: Update `README.md` and `requirements.md`** (v0.18: FR-10.8 to FR-10.11, schema v6) and the copy in the fishy Project
- [ ] **Step 2: Run the suite at 100, 125, 150 and 200% scaling** and `ruff`. Expected: 460 or more pass
- [ ] **Step 3: Independent review** of the whole phase; fix findings test-first
- [ ] **Step 4: Check by hand on Windows,** with a *copy* of a project: zoom, drag, both themes, a crowded day, an upcoming event, the gap setting, pop-out

## Known limits

- Once a project is upgraded to v6, older copies of fishy can't open it. The `.bak-v5` file still opens in them.
- With a great many breaks, *Fit* can't show everything at once, so the timeline scrolls sideways.
- On a crowded timeline, a label can cover part of another event's connecting line. The colored edge and the time on the label still show which is which.
- Side by side with the bone table, the Events controls need a window about 1,010 px wide (920 px before).
