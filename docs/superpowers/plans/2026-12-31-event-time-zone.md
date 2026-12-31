# Event time zone implementation plan

**Goal:** `docs/superpowers/specs/2026-12-31-event-time-zone-design.md`. Tests are in
`tests/test_event_zone.py`.

- [x] **Task 1: Data** (`008_event_zone.sql`, `domain/model.py`, `repository.py`; `document.py`:
  `set_event_time_zone(zone, keep_typed)`, `times_kept_in(zone)`)
- [x] **Task 2: Clocks** (`event_time.py`: every conversion takes a zone name; empty = this computer)
- [x] **Task 3: Typing and showing** (`views/events.py`, `views/event_art.py`, `views/bulk_add.py`,
  `views/activity.py`, `models/event_table_model.py`, `export/data.py`)
- [x] **Task 4: Now line** (`views/event_art.py`, `views/events.py`, `export/events.py`)
- [x] **Task 5: Documents** (`README.md`, `requirements.md` v0.24)
