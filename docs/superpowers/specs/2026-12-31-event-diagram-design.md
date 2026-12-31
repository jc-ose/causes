# Event diagram: readable, sized and exportable (2026-12-31)

Approved in chat on 2026-12-31. **Why:** an event diagram that can be put in front of other people,
and a less crowded top toolbar.

## What changes

1. **Top toolbar.** The theme selector goes; Settings already has it. The Problem box is at most
   280 px wide, with the whole text as its tooltip.
2. **Flags.** The title wraps in full, and the time and category follow below it. Flags keep their
   maximum width and grow taller. They never overlap: a row is as tall as its tallest flag.
3. **Max width.** A choice beside *Shorten gaps over*: Fill window (default), 800, 1000, 1200 or
   1600 px, or a number of your own (400 to 10,000). Saved with the project and undoable (schema v7,
   `project.event_max_width`, 0 = fill). A narrower diagram is centered. Zooming in still works.
4. **Copy and export** follow the mode. In Events they give the event diagram: PNG, SVG, PDF or
   the clipboard; always light; the whole timeline whatever the zoom; only the events that match the
   filter; with a category key and the optional title block. The popped-out window has its own
   buttons. The width is Max width, or 1200 px for *Fill window*.

## Approaches

- *Width as a project setting used by exports* (picked): exports look the same on any computer.
  A screen-only setting with a separate export width was the alternative: one more thing to set.
- *One set of drawing code for screen and export* (picked), so they can't drift apart. A screenshot
  of the view was rejected: it would include the zoom, selection and dark theme, and wouldn't be vector.

## Not included

Manual flag widths or positions, and a limit on the length of titles.

## Known limits

- With many breaks a diagram can't get narrower than its breaks, so it can exceed Max width.
- Files opened in this version are upgraded to schema v7; a `.bak-v6` copy is left beside them.
