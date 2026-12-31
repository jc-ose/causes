-- Schema v8: the clock that event times are typed and shown in, and the "now" line.
-- event_time_zone is an IANA name such as UTC or Europe/London; empty = the computer's own.
ALTER TABLE project ADD COLUMN event_time_zone TEXT NOT NULL DEFAULT '';
ALTER TABLE project ADD COLUMN show_now INTEGER NOT NULL DEFAULT 1
    CHECK (show_now IN (0, 1));
