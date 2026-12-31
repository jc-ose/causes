-- Schema v7: how wide the event timeline may be when fitted, and its width in exports.
-- In pixels; 0 = as wide as the window.
ALTER TABLE project ADD COLUMN event_max_width INTEGER NOT NULL DEFAULT 0
    CHECK (event_max_width >= 0);
