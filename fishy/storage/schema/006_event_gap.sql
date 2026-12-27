-- Schema v6 (2026-12 phase 5): the event timeline shortens stretches longer than this that
-- have no events. In hours; 0 = never.
ALTER TABLE project ADD COLUMN event_gap_hours INTEGER NOT NULL DEFAULT 168
    CHECK (event_gap_hours >= 0);
