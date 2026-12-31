# Event diagram implementation plan

**Goal:** the four changes in `docs/superpowers/specs/2026-12-31-event-diagram-design.md`.

**Architecture:** the layout stays pure Python and learns label heights. Drawing moves out of the
view into `causes/views/event_art.py`, which the view and the export both use. The export builds a
`QGraphicsScene`, so the existing PNG/SVG/PDF code and dialog work unchanged.

**Review focus:** a title that is one long word; an event diagram with no events shown; `<b>` in a
problem statement; dark theme while exporting; zoomed in while Max width changes.

Each task: failing tests, implementation, whole suite and `ruff`. Tests are in
`tests/test_event_diagram.py`.

- [x] **Task 1: Top toolbar** (`app.py`, `test_theme.py`)
- [x] **Task 2: Flags** (`layout/event_timeline.py`: `EventBox.height`, `PlacedEvent.height`;
  new `views/event_art.py`; `views/event_timeline.py`)
- [x] **Task 3: Max width** (`007_event_width.sql`, `domain/model.py`, `repository.py`,
  `document.py`, `export/data.py`, `views/event_timeline.py`, `views/events.py`)
- [x] **Task 4: Copy and export** (new `export/events.py`: `build_event_scene(doc, ids, opts)`;
  `views/export_dialog.py`: `event_ids`; `app.py`, `views/events.py`)
- [x] **Task 5: Documents** (`README.md`, `requirements.md` v0.23)
