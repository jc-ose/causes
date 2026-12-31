# Causes

Root-cause analysis with an auto-generated, always-in-sync fishbone (Ishikawa) diagram.
See [requirements.md](requirements.md) for the full specification.

Causes used to be called fishy. Your settings carry over, and `.fishy` projects still open: the
format is the same, so you can rename one to `.causes`, or use **Save copy**. The plans in `docs/`
keep the old name.

## Status

- **Milestone 1, layout spike: done.** A pure-Python layout engine plus a Qt renderer.
- **Milestone 2, data core: done.** SQLite project files with every change written
  immediately, schema migrations, undo/redo, the tree model, user stamps and history.
- **Milestone 3, editor + sync: done.** A keyboard-first tree-grid with dropdowns,
  drag-and-drop, a details panel, and diagram ↔ editor selection sync. Panes can be
  maximized, and the window layout is remembered between sessions.
- **Milestone 4, levels, statuses & legend: done.** A Levels & statuses editor, a diagram
  legend (included in exports), pin markers and category progress rings. Adds schema v2;
  older project files upgrade automatically, with a backup.
- **Milestone 5, evidence log: done.** Markdown entries with live preview, syntax-highlighted
  code, tables and task lists, pasted or dropped images stored in the project, bone
  cross-references, manual or date order, collapsible entries, and a project-wide timeline.
- **Milestone 6, export: done.** PNG, SVG and PDF with a live preview, an optional title
  block, legend and status toggles, PDF page size and orientation, "fully expanded", copy to
  clipboard, plus the bone outline as text and the whole project as JSON.
- **Milestone 7, polish: done.** Filter by text, level and status (the diagram fades the
  rest); light and dark themes; a Settings dialog (your name, theme, new-project defaults);
  recent projects; and a warning when a project is already open somewhere else.
- **Milestone 8, tasks: done.** Action items as real records: configurable task states with
  their own checkbox icons, links to any number of bones, `[[task:N]]` references in entries,
  *Convert to task* for existing checkboxes, a Tasks section per bone, a sortable and editable
  Tasks window, and CSV export. Adds schema v3 (older files upgrade with a backup).
- **Full report: done.** The whole investigation as a web page or PDF, for people who don't have
  Causes, with a choice of sections and detail. No change to the file format.
- **Event diagram: done.** Flags show long titles in full, a maximum width saved with the project,
  and export and copy of the event diagram; a time zone for events, and a now line that can be hidden.
  Files upgrade to schema v8.
- **Bulk add: done.** Paste or type a list of causes, tasks or events. No change to the file format.
- **December 2026 upgrade, phase 7: done.** Activity replaces the evidence timeline: evidence, changes
  and events in one list. Enter closes the task window.
- **December 2026 upgrade, phase 6: done.** Two modes, Causes and Events, each with its own views and
  controls, and a details panel for events. No change to the file format.
- **December 2026 upgrade, phase 5: done.** Events on a visual timeline, true to scale, with long
  empty stretches shortened. Adds schema v6 (upgrades with a backup, as before).
- **December 2026 upgrade, phase 4: done.** Events: what happened around the problem, and when,
  in a table that swaps with the diagram or pops out, linked from evidence with `[[event:N]]`.
  Adds schema v5 (upgrades with a backup, as before).
- **December 2026 upgrade, phase 3: done.** Task states are drawn with icons. Adds schema v4
  (older files upgrade with a backup, and older versions of Causes can't open them afterwards).
- **December 2026 upgrade, phase 2: done.** Changing a level or closing a task offers a
  pre-filled evidence entry.
- **December 2026 upgrade, phase 1: done.** Fixes to the Definitions dialog, leftover pins and
  selection under a filter; closed/total task counts with optional roll-up to parent causes;
  dated export names; and no accidental edits from the scroll wheel. The remaining phases are in
  `docs/2026-12_planning/2026-12-implementation-plan.md`.

All v1 milestones are complete. Next candidates (see requirements §1.2): packaging as an
installer, status roll-up rules.

## Setup

```powershell
uv sync                         # creates .venv with Python 3.15, PySide6 and dev tools
uv run main.py                  # the app; reopens your last project
uv run main.py path\to\x.causes  # open a specific project
uv run python -m causes.demo     # the milestone 1 layout demo (sample trees, export)
uv run pytest                   # tests
uv run ruff check .             # lint
```

Use **New sample…** to get a pre-filled investigation. There is no save button: every
edit is in the file as soon as you make it.

### Causes and Events

**Causes | Events** in the top toolbar (Ctrl+4) switches between the two modes. Each fills the window,
has its own row of controls, and offers three views:

| | Ctrl+1 | Ctrl+2 | Ctrl+3 |
|---|---|---|---|
| **Causes** | Diagram | Both | Table (the bones, with details) |
| **Events** | Timeline | Both | Table (the events, with details) |

**⇄** puts the picture beside the table instead of above it. Each mode keeps its own view, split
sizes, selection and zoom while Causes is open; views and split sizes are also kept after a restart. The rest of the top toolbar belongs to the whole project. In a narrow window,
buttons that don't fit are under **»** at the end of the row.

Undo works across both modes, so the status bar says what was undone.

### Editing

Keys in the tree (when not typing in a cell):

| Key | Action |
|---|---|
| Enter | New sibling below, ready to type its title |
| Tab | New child, ready to type its title |
| Space / F2 | Rename |
| ← / → | Outdent / indent |
| Ctrl+↑ / Ctrl+↓ | Move up / down (Alt+↑ / Alt+↓ also work) |
| Shift+Tab | Outdent |
| Delete | Delete (asks if it has sub-causes or evidence) |
| + / − | Expand / collapse |

Window-wide shortcuts: Ctrl+Z / Ctrl+Y undo/redo · Ctrl+F find · Ctrl+Shift+F filter ·
Ctrl+1 picture only · Ctrl+2 both · Ctrl+3 table only · Ctrl+4 switch between Causes and Events ·
Ctrl+Shift+B bulk add · Ctrl+0 fit · Ctrl+E zoom to selection · Ctrl+Shift+E export · Ctrl+Shift+C copy diagram image ·
Ctrl+, settings.

Other ways to edit:
- Double-click the Level or Status cell to get a named, color-coded dropdown. Choosing a
  level for a rolled-up parent pins it. The pin goes away when the parent loses its last
  sub-cause; the parent keeps the level it was showing.
- Drag rows to reorder or reparent them. Dropping on a row makes the dragged bone its
  last child.
- Right-click a row or a bone in the diagram for level, status, pin, add, collapse in
  diagram, and delete.
- Double-click a bone in the diagram to jump to its title in the details panel.
- The scroll wheel never changes a dropdown or date field; it scrolls the panel instead.
- Moves that turn a cause into a category (or the reverse) ask first.

### Bulk add

**Bulk add…** (Ctrl+Shift+B, also in Events and the Tasks window) adds a whole list at once. Type or
paste one item per line; the preview shows what you'll get, and one undo takes it all out again.

| Tab | Write | Notes |
|---|---|---|
| **Causes** | An indented list | Tab / Shift+Tab move the selected lines in and out. Bullets and list numbers are removed. |
| **Tasks** | `Call the vendor` or `[x] Call the vendor` | `[x]` is done. Link them all to one bone, or none. |
| **Events** | `2026-12-03 14:30: Pump tripped` | Also `12/3/2026 2:30 PM`, `Dec 3, 2026` or `3 Dec 2026`. No time means 00:00. |

A line that can't be read is marked with the reason. Click it to go to that line; **Add** waits until
it's fixed or removed.

### Evidence

Select a cause and use **Add entry** in the details panel. Entries are Markdown, with a live
preview beside the editor:

- **Text:** bold, italic, `code`, lists, `- [ ]` task lists, tables, and fenced code blocks with
  syntax highlighting (`` ```python ``, `` ```sql ``, …).
- **Images:** paste a screenshot (Ctrl+V), drag image files in, or use **Insert image…**. Images
  are stored inside the `.causes` file. Click one in an entry to see it full size or save it.
- **Links to bones:** **Link bone…** inserts `[[bone:N]]`, which always shows the bone's current
  number and title. Click it to jump there.
- **Links to tasks:** **Link task…** inserts `[[task:N]]`, shown as the task's live checkbox and
  title. Click the checkbox to toggle it, right-click for every state, click the title to edit
  the task.
- **Links to events:** **Link event…** inserts `[[event:N]]`, shown as the event's current title
  and time. Click it to open the event; **Show in Events** there goes to it.
- **Convert to task:** put the cursor on a `- [ ]` line (or select several) and press
  **Convert to task**. When you save, each becomes a task linked to this cause and the line
  becomes its reference; nothing else in the entry changes. `- [x]` lines become done tasks.
- Ctrl+Enter saves. Cancelling discards any images or pending tasks you added.

**Evidence prompts:** when you change a cause's level or close a task, a bar at the bottom of the
details panel offers a pre-filled entry with what changed and room for the details. **Add
evidence** opens it in the editor; nothing is saved if you cancel, and the offer stays. It goes
away once you save it, dismiss it (✕), select another bone or undo the change. For a closed task
the entry goes to the cause whose task list you used, or you pick when several are linked. A
task linked only to categories gets no offer, because categories don't hold evidence. In
Diagram-only view the bar is hidden along with the details panel.

Each entry is a card showing its author and time (and who last edited it). Cards can be
collapsed to a single line, reordered with ▲/▼ in **Manual order**, or shown **By date**.

### Activity

**Activity** (Ctrl+T) lists what happened in the investigation, by date. Tick what to show: evidence
entries, level changes, status changes, task changes and events. Only evidence is ticked at first, and
your choice is remembered. Events sit at the time they happened, everything else at the time it was
recorded. Double-click a row to open its entry, cause, task or event.

Changes you undid aren't listed, except in projects from before December 2026, where undos weren't
recorded as such. Roll-up levels are calculated, so their changes aren't listed either.

### Tasks

Each bone's details panel has a **Tasks** section: **+ Add** creates a task linked to the bone,
**Link existing…** attaches one from elsewhere. A task can link to any number of bones; a
category also lists the tasks of its causes, grouped by cause. Click a checkbox to toggle
done, right-click it for every state, Ctrl+Shift+Enter cycles states, double-click to edit
(title, state, assignee, due date, critical, notes, linked bones, and the entries that
reference it). In the task window, Enter closes it; what you typed is saved. Done tasks are hidden until you press **Show done**. Overdue dates are red;
⚑ marks critical tasks. The grid's **Tasks** column shows closed/total for each bone: `2/10` is
two closed and eight open, `—` is no tasks, and ⚑ means an open one is critical. Turn on
**Settings → Roll up tasks to parent causes** to have parent causes count and list their
sub-causes' tasks, as categories do.

**Tasks** (Ctrl+Shift+T) opens every task in one window: sort by any column, edit in place,
filter by text, assignee, critical, overdue or unlinked, and **Export CSV…** (the rows shown).
When you close a task, the offer to record evidence also shows in the window's bottom row.
**Export ▾ → Export tasks (CSV)…** exports all of them. Deleting a bone keeps its tasks, unlinked.
Task states (names, colors, checkbox icons, which ones count as done) are edited on the
**Task states** tab of **Definitions**.

### Events

Events are the noteworthy things that happened around the problem: incidents, changes, tests.
They have their own mode (Ctrl+4), with a timeline, a table, and the selected event's details beside
the table: its description, and the entries that mention it. Double-click one of those to go to it in
Causes. **Pop out** moves events to their own window, to see them beside the causes; **Put back** returns
them.

Each event has a title, one exact date and time (to the minute, in the project's time zone), a category and an
optional Markdown description. **+ Event** adds one; double-click or Enter edits it, Delete
deletes it, and right-click also changes its category. Every change can be undone. Events whose
time hasn't come yet are in italics and marked *(upcoming)*. Search and the category box narrow the
list, and column headings sort it. Opening an event lists the entries that mention it.

The timeline and the table share the selection, the search and the category filter. On the timeline:

- The wheel zooms time around the pointer (text stays the same size), dragging moves, and **Fit**
  (Ctrl+0) shows everything. Shift+wheel moves sideways.
- Click selects, double-click edits, right-click has the same menu as the table. With the keyboard:
  ←/→ for the previous or next event, Enter to edit, Delete to delete, + and − to zoom.
- Stretches without events that are longer than **Shorten gaps over** are drawn as a break labeled with
  its length; everything else is true to scale. The setting is saved with the project.
- **Max width** limits how spread out the timeline is, whatever the size of the window: a preset or a
  number of your own. It's saved with the project and is also the width of exported pictures
  (1200 px for *Fill window*). You can still zoom in past it.
- Long titles wrap, and their flags grow taller.
- **Time zone** is the clock that event times are typed and shown in: this computer's, UTC or any other. It's
  saved with the project. If there are events already, changing it asks whether to *keep the times* (14:00
  stays 14:00, for events that were typed in the new zone) or *convert* them (the same moment).
- Upcoming events have hollow markers, on a dashed line to the right of *now*. **Now line** hides the line.

Categories (names, colors, order and the default) are edited on the **Event categories** tab of
**Definitions**. Events belong to the investigation as a whole: they connect to causes only
through the entries that link to them.

### Levels, statuses and the legend

- **Definitions** (top toolbar) starts with the **Project** tab: the project's title (what the window,
  reports, exports and suggested file names use; the file itself keeps its name), the problem statement,
  and the diagram and event settings saved with the project. Those are also on the toolbars and the
  timeline, and both stay in step.
- Its other tabs edit names, colors, definitions, order and defaults. Level order is severity (top = most severe), which drives roll-up. Deleting a
  level or status that's in use asks where to move its causes. Each status has a fixed
  meaning (not started / active / blocked / review / done) used for progress summaries.
  "Use these levels for new projects" saves your level set as the starting point for new
  projects.
- **Legend**, **position** and **Status dots** toggles control what the diagram and its exports
  show. They're saved per project.
- On the diagram, a pin marks a parent whose level overrides roll-up, and each category box
  shows a progress ring of its completed causes.

### Theme

**Theme** (in **Settings…**) is System, Light or Dark, remembered between sessions. System
follows the Windows app mode and changes with it. The diagram canvas and legend stay white
in both modes, like paper, so they always match the exported image and the level colors keep
their meaning. All UI colors live in `causes/theme.py`; widgets opt in with properties
(`theme.mark(label, muted=True)`) rather than hardcoding colors.

### Export

**Export** (first toolbar, Ctrl+Shift+E) opens the diagram export dialog; the arrow beside it
has the rest. Suggested names start with today's date, e.g. `2026-12-22_Pump failure.png`.

- **Diagram:** PNG (1×–4×; the pixel size is shown), SVG or PDF (Letter, Legal, Tabloid, A4 or
  A3; auto, landscape or portrait; one page, scaled to fit and centered). The preview shows
  exactly what will be written, including the page for PDFs. Contents: title block (title,
  problem statement, date, author), legend, status dots and key, and *fully expanded* to
  include collapsed bones. Exports are drawn off-screen, so they never include the selection
  or the current zoom, and are always on white. Choices are remembered.
- **In Events,** Export… and the copy command give the event diagram: the whole timeline, with the
  events that match the search and category filter, on white, with a category key. When events are
  popped out, their window has an **Image** menu for this.
- **Copy diagram image** (Ctrl+Shift+C) copies a 2× image with the last-used title options,
  ready to paste into email, Word or PowerPoint.
- **Full report…** (in the menu beside **Export**) writes the whole investigation for reviewers and
  management: a summary, recent activity, the fishbone, progress per bone with the evidence log, open and closed
  tasks, and the events with their timeline.
  - *HTML* is one file with everything in it, and links between causes, tasks and events. *PDF* has
    numbered pages, with the diagrams on pages of their own. Choose either or both.
  - *Recent activity* lists what's new, newest first: causes added, evidence written or updated, level,
    status and task changes, and events. Choose this week, the last 7 days, this month, the last 30
    days or the full history. Under *Other Options*, choose whether events go by their event
    date, as in **Activity** (upcoming ones aren't listed), or by their creation date, so that one from
    last month that was entered today is new.
  - Leave out any section, and choose the evidence in full, titles only or none, with or without
    images, ruled-out causes and causes with no evidence. Those last choices affect *Progress per
    bone* only: the fishbone and the task lists are always complete, and the report says how many
    bones were left out.
  - Like the other exports it ignores the filter and collapsed bones. Choices are remembered.
- **Export outline / Copy outline:** the bones as a tab-indented bulleted list with each
  one's level and status, for pasting into reports.
- **Export tasks (CSV) / Export events (CSV):** one row each, for a spreadsheet. The **Export CSV…**
  buttons in the Tasks window and the Events view export only the rows shown.
- **Export project (JSON):** everything in the project, including evidence and images (as
  base64), plus computed numbers and rolled-up levels. For interchange and backup; v1 has no
  import.

### Filter

**Filter** (first toolbar, Ctrl+Shift+F) shows only bones with chosen levels, statuses, or
text in their title, number or description. Any ticked item in a list matches; text, levels
and statuses must all match. Levels are the ones shown on the diagram, so rolled-up levels
count; categories have no status, so a status filter shows them only as context.

Matches show normally and their parents stay visible in grey; everything else is hidden in
the grid and faded on the diagram. The filter follows your edits (set a bone to Blocked and it
appears), the bone you're working on stays visible until you move off it, and **✕** clears
it. Applying a filter clears the selection. Faded bones can't be clicked, and clicking empty
diagram space deselects. Find and links can still open a hidden bone; it fades again when you
move on. Exports ignore the filter, and it isn't saved with the project.

### Settings, recent projects, and files open twice

- **Settings…** (Ctrl+,): your name (stamped on your changes; defaults to your Windows
  account), theme, whether tasks roll up to parent causes, and for new projects the category template, diagram style, and whether
  to use your saved level set or the built-in one. These are settings for this computer,
  not the project.
- **Open ▾** lists the last 8 projects; missing ones are greyed out.
- While a project is open, Causes keeps a hidden `name.causes.lock` file beside it. Opening
  the same project in a second window, a second copy of Causes, or from another computer on
  a shared drive warns you first, and you can still open it anyway. A lock left by a crash is
  cleared automatically on the same computer.

### Logo

The logo shows while Causes starts, for a second or so. Click it to dismiss it; it also goes away if
there's a question to answer, such as a project that's already open. Its tail is the icon of the
windows and the taskbar button. Both are in `causes/resources/`.

## Code layout

```
causes/
  domain/              # dataclasses + pure rules: numbering, level roll-up, status summaries,
                       #   tasks.py (open/overdue, toggle/cycle, task counts and roll-up)
  bulk_add.py          # typed or pasted lists -> causes, tasks, events; no Qt
  activity.py          # history rows -> changes still in effect, and their wording; no Qt
  storage/
    schema/            # 001_init.sql (v1), 002_display_settings.sql (v2), 003_tasks.sql (v3),
                       #   004_task_icons.sql (v4), 005_events.sql (v5),
                       #   006_event_gap.sql (v6), 007_event_width.sql (v7),
                       #   008_event_zone.sql (v8)
    db.py              # connect, migrate (with backup), integrity checks
    repository.py      # the only code that touches SQL; transactions, stamps, history
  document.py          # ProjectDocument: the single mutation path; undo commands
  models/
    bone_tree_model.py # QAbstractItemModel over the document's caches
    task_table_model.py  # Tasks window table model + filter/sort proxy
    event_table_model.py # Events table model + filter/sort proxy
  layout/              # pure Python, no Qt: tree in -> positioned lines/labels out
    event_timeline.py  # events in -> time axis with breaks, label rows, date ticks
  views/
    diagram_view.py    # QGraphicsScene/View renderer: zoom, pan, select, export
    bone_tree_view.py  # tree-grid: keyboard map, level/status dropdown delegates
    details_panel.py   # selected bone: title, level + pin, status, description, stamps
    choices_dialog.py  # Definitions: project, levels, statuses, task states, event categories
    project_tab.py     # the Project tab of Definitions: title, problem, display settings
    legend.py          # diagram legend (levels + definitions, status key)
    evidence.py        # evidence log cards, entry editor, image viewer
    activity.py        # the Activity window
    bulk_add.py        # the Bulk add window
    evidence_bar.py    # the bar offering a pre-filled entry
    markdown_view.py   # QTextBrowser that renders entries and loads project images
    tasks.py           # task state menu, pickers, task editor, per-bone section, Tasks window
    switch.py          # joined buttons: Causes | Events, and each mode's views
    date_input.py      # typing dates the way date fields show them
    event_timeline.py  # the event timeline on screen: zoom, pan, clicks, keys
    event_art.py       # draws the event timeline, on screen and in exports
    events.py          # events panel, editor, picker, pop-out window
  markdown_render.py   # Markdown -> HTML (tables, task lists, Pygments, links); no Qt
  event_time.py        # event times: the project's time zone <-> UTC
  evidence_offer.py    # pre-filled entries for level changes and closed tasks; no Qt
  task_icons.py        # the icons a task state can use; no Qt
  resources/           # the logo and the icon files, with their sources and licenses in CREDITS.md
  task_markup.py       # "Convert to task": checkbox lines -> pending -> [[task:N]]; no Qt
  theme.py             # light/dark palettes + stylesheet; follows the OS setting
  filtering.py         # filter rules (text / level / status), no Qt
  project_lock.py      # "already open elsewhere" lock file (FR-7.7)
  export/
    diagram.py         # off-screen export scene, title block, PNG/SVG/PDF/clipboard rendering
    data.py            # outline text, project JSON, tasks and events CSV
    report.py          # full report: what goes in it, shared by both formats
    report_html.py     # full report as one HTML file
    report_pdf.py      # full report as a paged PDF
    naming.py          # suggested file names
  views/export_dialog.py  # export dialog with live preview
  views/report_dialog.py  # full report window
  views/filter_panel.py   # filter drop-down
  views/settings_dialog.py  # Settings (UI-8)
  views/splash.py         # the logo at start, and the application icon
  views/wheel_guard.py    # keeps the scroll wheel from changing fields
  app.py               # main window: panes, toolbars, selection sync, context menus
  demo.py              # milestone 1 layout demo
  samples.py           # sample investigations
tests/                 # 712 tests: layout geometry, storage + migrations, undo fuzzing,
                       #   Qt model checks, keyboard editing, drag-and-drop, details panel,
                       #   levels & statuses editor, legend, exports, markdown, evidence,
                       #   theme contrast and live switching, exports, filter, settings,
                       #   recent projects, locking, tasks, events, bulk add
```

### Data flow

```
UI action ─► ProjectDocument method ─► Repository (one SQL transaction, on disk)
                    │                          │ (rule violation → error signal, no change)
                    ▼                          ▼
            QUndoStack command        caches reloaded ─► BoneTreeModel notifications
                                                      └► changed signal ─► diagram relayout
```

Undo and redo re-run repository calls, so every undo step is written to the file too.
Deletes return snapshots that restore the same ids, timestamps, log entries and
attachments.

### How the layout works

Bones alternate orientation by depth: categories are slanted, their causes are horizontal,
the next level is slanted again, and so on. The engine applies a shear transform
(`u = x + y·cot θ`) that makes every slanted bone vertical. That turns the fishbone into an
orthogonal tree, where each subtree is a list of axis-aligned boxes. Siblings are packed
by sliding them together until their boxes are `sibling_gap` apart. Shearing is
reversible, so boxes that don't overlap in sheared space mean shapes that don't overlap
on screen. The top side is laid out once and mirrored for the bottom. Text is measured
with real `QFontMetricsF` in the app, so the space reserved for each label matches what
is drawn.
