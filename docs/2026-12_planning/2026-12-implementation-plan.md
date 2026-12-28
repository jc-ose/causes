# fishy: December 2026 implementation plan

Status: **approved** 2026-12-22. All seven phases are done. Phase 7 build steps: `docs/superpowers/plans/2026-12-27-phase-7-activity.md`. Source: `2026-12-upgrade-plan.md`.

This plan covers all 3 bugs, 8 enhancements and the Events feature, in seven phases. Each phase leaves the app usable and can ship alone. Bug causes come from reading the code; each fix starts with a failing test that confirms the cause.

## 1. Decisions

### Decided by you (2026-12-22)

| Question | Decision |
|---|---|
| Where Events lives | Its own mode, beside Causes, plus a pop-out window (changed 2026-12-27; it was a switch on the top pane) |
| Event time | One exact date and time. No durations, date-only or approximate times |
| Evidence prompts | A non-blocking bar, not a pop-up |
| Timeline and Events | Separate views. Timeline becomes the investigation's activity log, with a choice of what shows |
| Task count format | `2/10` means two closed of ten, matching category status (`5/8 complete`) |
| Task roll-up to parent causes | A setting in the app's Settings, not in the project |
| Event categories | User-defined in the Definitions dialog; the category sets the event's color |
| Events in the Timeline | Placed at the time they happened, as entered by the user |
| Event exports | CSV only, like tasks. No image export for now |
| Task icons | You supply the SVGs before phase 3 |

### Proposed calls to check

These fill gaps in the notes. They are proposals, not things you asked for.

- **Export names** use `YYYY-MM-DD_name`, date first. The notes say "appended", but the format given puts it in front.
- **Task roll-up is off by default**, so parent causes count as they do today until you turn it on. It's a per-computer setting, so two people can see different counts for the same file.
- **Starting event categories:** Incident, Change, Action, Observation, and Other (the default). All can be renamed, recolored, added to or removed.
- **Project JSON includes events.** CSV is the only events export, but the JSON is the full-project backup, so leaving them out would make it incomplete.
- **Pins are cleared** when a parent loses its last child. The bone keeps the level it was showing, and undo restores the pin.
- **Scroll-wheel guard** applies to every dropdown and date field in the app, not only the details panel.
- **While a filter is on**, a bone you just added stays visible until you move off it. Otherwise it would vanish as you typed its title.

## 2. Phases at a glance

| Phase | Delivers | Plan items | Depends on | File format |
|---|---|---|---|---|
| 1. Fixes and quick wins | Three bug fixes, four small enhancements, and the task roll-up setting | Bugs 1–3, Enh. 1, 4, 7, 8 | – | No change |
| 2. Evidence prompts | Offer bar and pre-filled entries | Enh. 2, 3 | – | No change |
| 3. Task icons | SVG icon set for task states | Enh. 5 | Your SVGs | v4 |
| 4. Events: data and table | Event records, categories, table view, links, CSV | Feature 1, 1.1 (table) | – | v5 |
| 5. Events: visual timeline | Time axis, gap breaks, future events | Feature 1.1 (visual), 1.2, 1.3 | Phase 4 | v6 |
| 6. Causes and Events modes | Two modes, each with its own views and controls | Added 2026-12-27 | Phases 4 and 5 | No change |
| 7. Activity | Choose which activity shows | Enh. 6 | Phases 3 and 4 | No change |

Older files upgrade when opened, with a backup beside them, as they do now. Once upgraded, a file can't be opened by an older copy of fishy.

## 3. Phase 1: Fixes and quick wins

**Bug 1: cursor jumps in the level description.**
Cause: typing autosaves after 1.2 seconds. The save triggers a reload of the whole form, which replaces the text and puts the cursor at the start (`choices_dialog.py`, `reload` → `_show_current`).
Fix: don't rewrite a field whose text already matches, or one being typed in. The same protection covers the name field.
Done when: typing with pauses longer than 1.2 s keeps the cursor and selection in place, and switching levels still saves the text to the right level.

**Bug 2: "pinned" label remains.**
Cause: it is the *level* that is pinned (status can't be). The pin flag survives the move, the table shows it regardless of children, and the Pin checkbox is hidden for childless bones, so it can't be cleared.
Fix: clear the pin in the same step that moves or deletes the last child. Show the label only when the bone has children and roll-up is on, which also corrects existing files. Phase 3's upgrade removes leftover flags.
Done when: moving or deleting the last child removes the label everywhere, and one undo restores both child and pin.

**Bug 3: filtered bones stay highlighted.**
Cause: the app deliberately treats the current bone as a match, and clicking empty diagram space clears the diagram's selection but not the table's (`app.py`, `_reapply_filter` and `_select_from_diagram`).
Fix:
- Applying or changing a filter clears the selection, after saving any text being edited.
- Faded bones ignore click, double-click and right-click. Grey parent bones stay selectable, because the table shows them.
- While a filter is on, clicking empty diagram space clears the selection in both panes.
- Exceptions: a newly added bone, an edited bone that stops matching, and a bone reached through Find or a link stay visible until you move off them.

**Enh. 1: task counts.** The Tasks column shows closed/total: `2/10` is two closed and eight open. ⚑ still marks an open critical task, `10/10` means all closed, and `—` means no tasks. The tooltip spells it out ("2 of 10 closed") and lists the open ones. The details panel heading uses the same format.

**Task roll-up setting.** *Settings → Roll up tasks to parent causes*, off by default. When on, a parent cause counts and lists its sub-causes' tasks, grouped by sub-cause and each counted once, exactly as categories do now. When off, the tooltip still mentions sub-cause tasks, so a parent doesn't look neglected when its children have work.
Size: small. Categories already do this through one shared rule, so the work is extending that rule to parents, adding the setting, refreshing the views when it changes, and tests. No file format change.

**Enh. 4: scroll wheel.** Closed dropdowns and date fields ignore the wheel, and the panel scrolls instead. An open dropdown list still scrolls.

**Enh. 7: dated export names.** Every suggested name becomes, for example, `2026-12-22_pump-failure.png`, using the local date. This covers the diagram, outline, JSON and both task CSV exports; one of those currently suggests just `tasks.csv`. *Save a copy*, which suggests nothing today, gets the same treatment.

**Enh. 8: sorted bone lists.** A task's bones sort by section number (1.2 before 1.10) in the Tasks window, task editor, tooltips and CSV, and re-sort when bones move.

## 4. Phase 2: Evidence prompts

A slim bar in the details panel offers an entry after a change:

    Level changed: Potential Contributor → Root Cause     [Add evidence]  [✕]

- It never takes focus. It goes away when you use it, dismiss it, select another bone or undo the change. A newer change replaces it.
- **Add evidence** opens the normal entry editor, pre-filled. Cancel creates nothing. The entry is its own undo step.

**Level changes.** Offered when you choose a different level from the table, details panel or right-click menu. Not offered for roll-up changes, pin/unpin on its own, or undo/redo.

**Task closure.** Offered when a task goes from open to done, wherever that happens. The Tasks window shows the bar too.

| Task closed from | Entry goes to |
|---|---|
| A cause's task list | That cause, or the linked sub-cause if the task is rolled up from one |
| A category's task list | The linked cause; you pick if there are several |
| Tasks window, task editor or an evidence link | The linked cause; you pick if there are several |
| Anywhere, with no linked cause | No offer, because categories can't hold evidence |

**Templates**

    Title: Level changed: Potential Contributor → Root Cause
    **Level:** Potential Contributor → Root Cause
    ## Details

    Title: Task closed: Inspect pump seal
    [[task:14]]
    | Closed | Assignee | Due | Critical | Bones |
    (the task's notes, quoted)
    ## Details

The link stays live; the copied details are a snapshot from closure. Copied notes are inserted as inert text, so any task markup in them doesn't create new tasks.

## 5. Phase 3: Task icons

- fishy ships a fixed icon set. Each task state picks an icon in *Levels & statuses → Task states*, drawn in that state's color.
- Icons replace symbols in the task lists, Tasks window, task editor, menus, pickers and rendered evidence, including the clickable checkbox.
- Existing states still using ☐ ◐ ⊘ ☑ switch to the matching icon. Custom symbols stay until you pick an icon.
- The project file stores the icon's name, with the text symbol kept as a fallback.

**What to collect:** to do, in progress, blocked and done at minimum; review, waiting and cancelled are useful extras.
- Square, ideally a 24 × 24 view box, and readable at 16 px
- One color, with no gradients, embedded images or text
- One consistent family, with a license that allows redistribution

**File format v4:** adds the icon name, clears leftover pins (bug 2), and starts marking whether each history record came from an edit, undo or redo. Phase 7 needs that last item, and it only works from the day it is added.

## 6. Phase 4: Events, data and table

**Record:** permanent id, title (required), date and time (required), category (required), description (Markdown, no images), and the usual created/updated stamps. Times are stored in UTC and shown in local time, like the rest of the app.

**View:** a **Diagram | Events** switch above the top pane. Events fills that pane, with the bone table and details below unchanged. **Pop out** moves Events to its own window and returns the pane to the diagram.

    [ Diagram | Events ]                 [Table | Timeline]  [+ Event]  [Pop out]
    When               Category      Title                     Description         #
    2026-11-02 08:15   ■ Incident    Pump 3 tripped            High-temp alarm…    4
    2026-11-02 09:40   ■ Action      Line restarted on bypass  Operator decision…  5
    2027-01-10 07:00   ■ Change      Planned seal replacement  upcoming            9

- Sorts by date by default. Add, edit and delete are undoable. Events after the current time are marked *upcoming*, and stop being so once the time passes.
- The Table | Timeline switch arrives with phase 5.

**Categories:** a new *Event categories* tab in the Definitions dialog (opened from *Levels & statuses…*), beside Levels, Statuses and Task states. Each has a name, color, order and a default for new events. Each event has one category. Deleting one that's in use asks where to move its events. The name always appears with the color, so color never carries the meaning alone.

**Evidence links:** **Link event…** in the entry editor inserts `[[event:N]]`, shown with the event's current title and time. Clicking it opens the event, and each event lists the entries that mention it. Deleting a referenced event asks first; its links then read *deleted event #N*. Events link only through evidence, not directly to bones or tasks.

**Exports:** events CSV, with category, in the same style as tasks. The project JSON gains events and their categories.

**File format v5:** adds the event and event category tables, with the starting categories.

## 7. Phase 5: Events, visual timeline

                                        now
    ●────●─●──────//──────●─────●────────┊- - - ○ - - -
    trip  restart  12 days  test  repeat        seal replacement

- **Axis:** true to scale between breaks, with date ticks that adapt to zoom. Labels alternate above and below the line and stagger so they don't overlap.
- **Gap breaks:** a stretch with no events longer than the threshold shrinks to a break marker labeled with its length. The threshold is saved per project: off, 1 hour, 6 hours, 1 day, 3 days, 1 week or 1 month. Default: 1 week.
- **Color:** each marker uses its category's color, with a small category key.
- **Future events:** hollow markers outlined in the category color, on a dashed line to the right of a *now* marker.
- **Interaction:** zoom, pan and fit as on the diagram. Click selects, double-click edits, and the table and timeline share a selection.
- **Build approach:** positions come from a layout module separate from the drawing code, as with the fishbone, so spacing and breaks can be tested directly.

**File format v6:** adds the gap threshold.

Done when: no labels overlap with 50 events, including several at the same minute, and spans from one hour to two years are readable.

## 8. Phase 6: Causes and Events modes

Added 2026-12-27, after using phase 5: swapping only the top pane was hard to find, and left the bone table under the events.

- **Causes | Events** in the top toolbar, left of *Definitions*. Each mode fills the window and has its own controls and three views: Diagram, Both or Table for Causes; Timeline, Both or Table for Events.
- Events gains a read-only details panel beside its table.
- The pop-out window stays, to see events and causes side by side. Tasks and Activity stay as separate windows.
- No file format change.

## 9. Phase 7: Activity

The evidence Timeline is renamed **Activity** (decided 2026-12-23), so that *Timeline* means only the event one. It gains checkboxes: **Evidence, Level changes, Status changes, Task changes, Events**. Only Evidence is ticked at first, so it looks as it does today; your choice is remembered.

- Rows read like `Level: Potential Contributor → Root Cause` or `Task #14: In progress → Done`, with who and when. Event rows sit at the time the event happened; every other row sits at the time it was recorded. Double-click opens the bone, task, event or entry.
- **Past changes appear too.** fishy has been recording them all along.

Limits:
- Changes undone before phase 3 show as ordinary changes. Later ones can be left out.
- Roll-up level changes don't appear, because they are calculated rather than recorded.
- History stores levels by id, so a renamed level shows its current name. Deleted ones are recovered from their deletion record.

## 10. Every phase

- Tests first, with the existing suite passing. Bug 3 changes behavior that current tests may expect, so those tests are updated deliberately.
- Upgrade tests from every earlier file version, plus a trial on a *copy* of `user-testing/test00.fishy`.
- Light and dark themes, keyboard access and undo/redo checked for anything new.
- `requirements.md` and `README.md` updated in the same phase.

## 11. Not included

Direct links between events and bones or tasks, event durations, event import, image export of the event timeline, adding your own icons inside the app, status roll-up, packaging, and the full investigation report.

## 12. Next step

On approval, phase 1 gets a step-by-step build plan in `docs/superpowers/plans/`. Each later phase gets its own when it starts, so it can absorb what the earlier ones teach us.
