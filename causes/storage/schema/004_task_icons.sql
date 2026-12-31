-- Schema v4 (2026-12 phase 3): task state icons, and how each history row came about.

-- An icon's name (causes/task_icons.py), or NULL to draw the text symbol.
ALTER TABLE task_state ADD COLUMN icon TEXT;
UPDATE task_state SET icon = CASE symbol
    WHEN '☐' THEN 'square-rounded'
    WHEN '◐' THEN 'half-circle'
    WHEN '⊘' THEN 'alert-circle-fill'
    WHEN '☑' THEN 'check-square-fill'
END;

-- 'edit', 'undo' or 'redo'; NULL for rows written before this was recorded.
ALTER TABLE history ADD COLUMN via TEXT CHECK (via IN ('edit', 'undo', 'redo'));

-- Pins left on bones without children by versions before phase 1 (FR-3.7).
UPDATE bone SET level_pinned = 0
WHERE level_pinned = 1 AND NOT EXISTS (SELECT 1 FROM bone c WHERE c.parent_id = bone.id);
