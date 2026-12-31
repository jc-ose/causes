-- Schema v5 (2026-12 phase 4): events, the noteworthy things that happened around the problem.
--
-- An event has a stable id (AUTOINCREMENT, never reused, so [[event:N]] references don't
-- break), one exact time, and one user-defined category that gives it its color. Events are
-- linked only through the text of evidence entries.

CREATE TABLE event_category (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    color       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL,
    is_default  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    created_by  INTEGER REFERENCES user(id),
    updated_by  INTEGER REFERENCES user(id)
);

CREATE TABLE event (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    happened_at TEXT NOT NULL,             -- UTC, like every other time; may be in the future
    category_id INTEGER NOT NULL REFERENCES event_category(id),
    description TEXT NOT NULL DEFAULT '',  -- Markdown
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    created_by  INTEGER REFERENCES user(id),
    updated_by  INTEGER REFERENCES user(id)
);
CREATE INDEX event_happened ON event(happened_at);

INSERT INTO event_category (name, color, sort_order, is_default, created_at, updated_at)
SELECT name, color, sort_order, is_default,
       strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
FROM (SELECT 'Incident' AS name, '#e53935' AS color, 0 AS sort_order, 0 AS is_default
      UNION ALL SELECT 'Change',      '#8e24aa', 1, 0
      UNION ALL SELECT 'Action',      '#1e88e5', 2, 0
      UNION ALL SELECT 'Observation', '#00897b', 3, 0
      UNION ALL SELECT 'Other',       '#78909c', 4, 1);
