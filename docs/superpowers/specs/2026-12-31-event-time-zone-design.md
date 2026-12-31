# Event time zone and the now line (2026-12-31)

Approved in chat on 2026-12-31. **Why:** events typed in UTC on a computer set to Eastern were stored
hours late, so past events showed as upcoming.

## What changes

- **Time zone** beside *Max width* (and on the empty Events page): *This computer* (default), *UTC* or
  any other from a searchable list. Saved with the project and undoable (schema v8,
  `project.event_time_zone`, an IANA name, empty = this computer). Event times are typed and shown in it
  everywhere: timeline, table, event window, bulk add, evidence links, Activity and exports. Created and
  updated stamps stay in local time. The zone's name is shown wherever it isn't obvious.
- **Changing it** asks what to do with events already entered, if the clocks differ for any of them.
  *Keep the times*: 14:00 stays 14:00, read in the new zone. *Convert the times*: the same moment, shown
  on the new clock. For all events, in one undo step.
- **Now line** checkbox (`project.show_now`), also followed by exports. Only the line goes: upcoming events
  stay marked.

## Approaches

- *A zone for the project* (picked): it corrects the stored times and what counts as upcoming.
- *Only hiding the now line*: the events would still be marked upcoming, and stored wrong.
- *A zone for each event*: not needed; all events in a project are recorded in one zone.

## Known limits

- *Keep the times* moves every event, including any that were bulk added with a `Z` or an offset, which
  were already right.
- A time in the hour the local clocks skipped in spring was stored an hour later when it was typed.
  *Keep the times* can't tell, so such an event needs correcting by hand.
- A zone that a computer doesn't know is read as UTC, and says so.
