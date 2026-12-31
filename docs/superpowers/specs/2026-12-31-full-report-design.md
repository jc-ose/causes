# Full report export (2026-12-31)

Approved in chat on 2026-12-31. **Why:** to hand an investigation to reviewers and management who
don't have Causes. The report opens with a summary and leaves out app details: record ids, who
created or edited what, and whether a level is rolled up or pinned.

## What changes

**Export ▾ → Full report…** opens a window to choose HTML, PDF or both, and what goes in.

| Section | Contents |
|---|---|
| Front | Title, problem statement, date, author, contents (always there) |
| Summary | Counts, the causes at the most severe level so far, progress per category |
| Recent activity | What's new in a chosen period: a count, then a list, newest first (added on request) |
| Fishbone | The current diagram, fully expanded, with its legend; a page of its own in the PDF |
| Progress per bone | In number order: level, status, description, linked tasks, evidence log |
| Open tasks | State, title, notes, linked bones, assignee, due date; critical and overdue marked |
| Closed tasks | The same |
| Events | The timeline picture, then a table with full descriptions |

Options, remembered per computer: each section on or off; the period of the activity (this week, last 7
days, this month, last 30 days, full history); author and date; evidence in full,
titles only or none; images; ruled-out causes; causes with no evidence; PDF page size. The title starts as
the project name and isn't remembered.

Rules:

- The HTML is one file: pictures are embedded, nothing is fetched, no scripts.
- A cause is left out only when everything under it is left out too, so no branch loses its parent.
  Numbers never change, and the report says how many causes were left out.
- These options are about *Progress per bone*. The diagram and the task lists are always complete.
- The screen's filter, selection, zoom, collapsed bones and theme have no effect.
- Activity goes by when things were recorded. Events go by event date (the default, as in the Activity
  window, without upcoming ones) or creation date, chosen under *Other Options*. Creating a category isn't listed, as
  most come from a template.
- Links between causes, tasks and events work in the HTML when their target is in the report;
  otherwise, and in the PDF, they are plain text.

## Approaches

- *One set of content, two writers* (picked). `QTextDocument` lays out the PDF, as it already does
  evidence on screen; diagram pages are drawn as vectors between the text pages.
- *Print the HTML with Qt WebEngine*: better typography, but adds well over 100 MB to a future
  installer, and was already avoided for evidence.
- *A PDF library such as ReportLab*: a new dependency, and a second renderer for Markdown.

## Not included

Report templates, logos, a Word version, and when tasks were closed (tasks don't store it).
