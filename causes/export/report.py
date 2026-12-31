"""The full report (FR-8.8): what goes in it, as sections that the HTML and PDF writers share.

It's for readers who don't have Causes, so it leaves out record ids, who created or edited
what, and whether a level is rolled up or pinned.

Bodies are simple HTML that both browsers and `QTextDocument` understand. Links inside the
report are ``#bone-12``, ``#task-3`` and ``#event-4``, and only exist when their target does.
Two kinds of picture are left for the writers to load: ``attachment:<id>`` (evidence images)
and ``causes-task-icon:<name>/<color>``.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QGraphicsScene

from causes import activity
from causes.domain import LogEntry, StatusRole
from causes.event_time import event_time, named_event_time, zone_label
from causes.export.diagram import DiagramExportOptions, build_scene
from causes.export.events import build_event_scene
from causes.layout import MeasureFn
from causes.markdown_render import (
    ATTACHMENT_SCHEME,
    BONE_SCHEME,
    EVENT_SCHEME,
    TASK_SCHEME,
    TASK_TOGGLE_SCHEME,
    TaskInfo,
    render,
    summary_line,
)

if TYPE_CHECKING:
    from causes.document import ProjectDocument

EVIDENCE = (("full", "In full"), ("titles", "Titles only"), ("none", "None"))
# Key, title: in report order.
SECTIONS = (("summary", "Summary"), ("activity", "Recent activity"), ("fishbone", "Fishbone"),
            ("progress", "Progress per bone"), ("open_tasks", "Open tasks"),
            ("closed_tasks", "Closed tasks"), ("events", "Events"))
PERIODS = (("week", "This week"), ("7days", "Last 7 days"), ("month", "This month"),
           ("30days", "Last 30 days"), ("all", "Full history"))
EVENTS_BY = (("event", "Event Date"), ("created", "Creation Date"))

# What the activity section counts, in order: (one, many).
_NEWS = {"added": ("cause added", "causes added"), "deleted": ("bone deleted", "bones deleted"),
         "evidence": ("new evidence entry", "new evidence entries"),
         "updated": ("evidence entry updated", "evidence entries updated"),
         activity.LEVEL: ("level change",), activity.STATUS: ("status change",),
         activity.TASK: ("task change",), "event": ("event recorded", "events recorded")}
_NEWS_TYPES = {"added": "Cause", "deleted": "Cause", "evidence": "Evidence",
               "updated": "Evidence", activity.LEVEL: "Level", activity.STATUS: "Status",
               activity.TASK: "Task", "event": "Event"}

_REF = re.compile(rf'<a href="({BONE_SCHEME}|{TASK_SCHEME}|{TASK_TOGGLE_SCHEME}|{EVENT_SCHEME}|'
                  rf'{ATTACHMENT_SCHEME}):([^"]*)"[^>]*>(.*?)</a>', re.DOTALL)
_MD_HEADING = re.compile(r"<(/?)h[1-6]>")
_ANCHORS = {BONE_SCHEME: "bone", TASK_SCHEME: "task", EVENT_SCHEME: "event"}
IMAGE = re.compile(rf'<img src="{ATTACHMENT_SCHEME}:(\d+)" alt="([^"]*)"[^>]*>')


@dataclass
class ReportOptions:
    title: str = ""  # the project name when empty
    author: str = ""  # shown if set
    show_date: bool = True
    date_text: str = ""  # override for tests; defaults to today
    sections: frozenset[str] = frozenset(key for key, _ in SECTIONS)
    period: str = "week"  # a key of `PERIODS`, for the activity section
    events_by: str = "event"  # a key of `EVENTS_BY`, for the activity section
    evidence: str = "full"  # a key of `EVIDENCE`
    by_date: bool = False  # evidence order: by date, or as arranged by hand
    images: bool = True  # evidence images; the diagrams always show
    ruled_out: bool = True  # causes at an eliminated level, in the progress section
    without_evidence: bool = True  # causes with no entries, in the progress section


@dataclass
class Section:
    key: str
    title: str
    body: str = ""
    figure: QGraphicsScene | None = None  # goes before the body
    figure_alt: str = ""
    entries: list[tuple[str, str, int]] = field(default_factory=list)  # anchor, label, depth


@dataclass
class Report:
    doc: ProjectDocument
    title: str
    problem: str
    meta: list[str]  # date, author
    sections: list[Section]


def build_report(doc: ProjectDocument, measure: MeasureFn, opts: ReportOptions) -> Report:
    return _Builder(doc, measure, opts).build()


def date_text(day: date) -> str:
    return day.strftime("%d %b %Y").lstrip("0")


def period_start(period: str, today: date, first_weekday: int) -> date | None:
    """The first day of a period that ends today; None for the full history. Weeks start on
    `first_weekday`: 1 is Monday, 7 is Sunday."""
    if period == "week":
        return today - timedelta(days=(today.isoweekday() - first_weekday) % 7)
    if period == "month":
        return today.replace(day=1)
    days = {"7days": 7, "30days": 30}.get(period)
    return today - timedelta(days=days - 1) if days else None


def _dot(color: str, name: str) -> str:
    return (f'<span style="color: {html.escape(color)};">●</span> '
            f'{html.escape(name)}')


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _table(columns: list[tuple[str, str]], rows: list[tuple[str, list[str]]]) -> str:
    """`columns` are (heading, width); each row is (anchor, cells as HTML)."""
    head = "".join(f'<th align="left" width="{w}">{html.escape(c)}</th>' for c, w in columns)
    body = "".join(
        (f'<tr id="{anchor}">' if anchor else "<tr>")
        + "".join(f'<td valign="top">{cell}</td>' for cell in cells) + "</tr>\n"
        for anchor, cells in rows)
    return ('<table class="grid" width="100%" border="1" cellspacing="0" cellpadding="6">'
            f"<thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody></table>\n")


class _Builder:
    def __init__(self, doc: ProjectDocument, measure: MeasureFn, opts: ReportOptions) -> None:
        self.doc, self.measure, self.opts = doc, measure, opts
        self.evidence: dict[int, list[LogEntry]] = {}
        for e in doc.repo.all_log_entries():
            self.evidence.setdefault(e.bone_id, []).append(e)
        for entries in self.evidence.values():
            entries.sort(key=lambda e: (e.created_at, e.id) if opts.by_date else (e.position,))
        # As in every task list: by due date, those without one last.
        tasks = sorted(doc.tasks, key=lambda t: (doc.tasks[t].due_date is None,
                                                 doc.tasks[t].due_date or "", t))
        self.open_tasks = [t for t in tasks if not doc.is_task_done(t)]
        self.closed_tasks = [t for t in tasks if doc.is_task_done(t)]
        self.shown_bones = [b for b in doc.tree.walk() if self._keeps(b)]
        self.targets: set[str] = set()  # anchors that exist
        if self._has("progress"):
            self.targets |= {f"bone-{b}" for b in self.shown_bones}
        if self._has("open_tasks"):
            self.targets |= {f"task-{t}" for t in self.open_tasks}
        if self._has("closed_tasks"):
            self.targets |= {f"task-{t}" for t in self.closed_tasks}
        if self._has("events"):
            self.targets |= {f"event-{e}" for e in doc.events}

    def build(self) -> Report:
        p, opts = self.doc.project, self.opts
        meta = []
        if opts.show_date:
            meta.append(opts.date_text or date_text(self.doc.today()))
        if opts.author:
            meta.append(opts.author)
        sections = []
        for key, title in SECTIONS:
            if self._has(key):
                section = Section(key, title)
                getattr(self, f"_{key}")(section)
                sections.append(section)
        return Report(self.doc, opts.title or p.name, p.problem_statement, meta, sections)

    def _has(self, key: str) -> bool:
        return key in self.opts.sections

    # ----- text ------------------------------------------------------------ #

    def _bone_label(self, bone_id: int) -> str | None:
        b = self.doc.tree.bones.get(bone_id)
        return f"{self.doc.numbers[bone_id]} {b.title}" if b else None

    def _task_label(self, task_id: int) -> TaskInfo | None:
        task = self.doc.tasks.get(task_id)
        if task is None:
            return None
        st = self.doc.task_states[task.state_id]
        return TaskInfo(st.symbol, st.color, task.title, self.doc.is_task_done(task_id), st.icon)

    def _event_label(self, event_id: int) -> str | None:
        e = self.doc.events.get(event_id)
        return f"{e.title} ({self._when(e.happened_at)})" if e else None

    def _when(self, iso: str) -> str:
        return event_time(iso, self.doc.project.event_time_zone)

    def _markdown(self, md: str) -> str:
        out = render(md, self._bone_label, task_label=self._task_label,
                     event_label=self._event_label)
        out = _REF.sub(self._link, out)
        if not self.opts.images:
            out = IMAGE.sub(lambda m: f"<i>[image{': ' + m[2] if m[2] else ''}]</i>", out)
        # Below the report's own headings, whatever size they were given.
        out = _MD_HEADING.sub(lambda m: "</h6>" if m[1] else '<h6 class="mdh">', out)
        return f'<div class="md">{out}</div>\n'

    def _link(self, m: re.Match) -> str:
        """The app's own links as links within the report, or as plain text."""
        kind = _ANCHORS.get(m[1])
        return self._to(f"{kind}-{m[2]}", m[3]) if kind else m[3]

    def _to(self, anchor: str, inner: str) -> str:
        return f'<a href="#{anchor}">{inner}</a>' if anchor in self.targets else inner

    def _bone_link(self, bone_id: int) -> str:
        return self._to(f"bone-{bone_id}", html.escape(self._bone_label(bone_id) or ""))

    def _task_ref(self, task_id: int) -> str:
        return _REF.sub(self._link, render(f"[[task:{task_id}]]", task_label=self._task_label)
                        ).strip().removeprefix("<p>").removesuffix("</p>")

    def _flags(self, task_id: int) -> str:
        flags = []
        if self.doc.tasks[task_id].critical:
            flags.append("Critical")
        if self.doc.is_task_overdue(task_id):
            flags.append("Overdue")
        return f' <b class="flag">{", ".join(flags)}</b>' if flags else ""

    # ----- which bones ------------------------------------------------------ #

    def _keeps(self, bone_id: int) -> bool:
        """A bone stays when anything under it does, so no branch loses its parent."""
        kids = self.doc.tree.kids(bone_id)
        if any(self._keeps(k) for k in kids):
            return True
        if not self.opts.without_evidence and not self.evidence.get(bone_id):
            return False
        if self.doc.bone(bone_id).is_category:
            return not kids  # one whose causes are all left out goes too
        level = self.doc.effective_level(bone_id)
        return self.opts.ruled_out or not (level and level.eliminated)

    # ----- sections --------------------------------------------------------- #

    def _summary(self, s: Section) -> None:
        doc = self.doc
        causes = [b for b in doc.tree.walk() if not doc.bone(b).is_category]
        roles = [doc.statuses[doc.bone(b).status_id].role for b in causes]
        done, blocked = roles.count(StatusRole.DONE), roles.count(StatusRole.BLOCKED)
        overdue = sum(map(doc.is_task_overdue, self.open_tasks))
        critical = sum(doc.tasks[t].critical for t in self.open_tasks)
        entries = sum(map(len, self.evidence.values()))
        rows = [("Causes", f"{done} of {len(causes)} complete"
                 + (f", {blocked} blocked" if blocked else "")),
                ("Tasks", f"{len(self.open_tasks)} open, {len(self.closed_tasks)} closed"
                 + (f", {overdue} overdue" if overdue else "")
                 + (f", {critical} critical" if critical else "")),
                ("Evidence", _count(entries, "entry", "entries")),
                ("Events", str(len(doc.events)))]
        out = ['<table class="facts" cellspacing="0" cellpadding="4">',
               *(f'<tr><td class="muted">{k}</td><td>{v}</td></tr>' for k, v in rows),
               "</table>\n"]
        levels = doc.ordered_levels()
        if levels and not levels[0].eliminated:
            top = levels[0]
            # A rolled-up parent only repeats the level of a cause under it.
            found = [b for b in causes if doc.effective_level(b) is not None
                     and doc.effective_level(b).id == top.id and not doc.level_is_derived(b)]
            out.append(f"<h3>{_dot(top.color, top.name)}: "
                       f"{f'{len(found)} so far' if found else 'none identified so far'}</h3>\n")
            if found:
                out.append("<ul>" + "".join(f"<li>{self._bone_link(b)}</li>" for b in found)
                           + "</ul>\n")
        if doc.tree.roots():
            out.append("<h3>Progress by category</h3>\n")
            out.append(_table([("Category", "46%"), ("Level", "27%"), ("Progress", "27%")], [
                ("", [self._bone_link(c), self._level(c), html.escape(doc.summary(c).text)])
                for c in doc.tree.roots()]))
        s.body = "".join(out)

    def _level(self, bone_id: int) -> str:
        level = self.doc.effective_level(bone_id)
        return _dot(level.color, level.name) if level else "—"

    def _activity(self, s: Section) -> None:
        """What's new."""
        today = self.doc.today()
        start = period_start(self.opts.period, today, QLocale().firstDayOfWeek().value)
        first = start.isoformat() if start else ""
        news = sorted(self._news(first), key=lambda r: r[0])[::-1]
        rows = [row for _at, *row in news if row[0] >= first]
        name = dict(PERIODS)[self.opts.period]
        if start is None:
            s.title = "Activity"
            covers = name
        else:
            covers = f"{name}: {date_text(start)} to {date_text(today)}"
        by_event_date = self.opts.events_by == "event"
        if self.doc.events:
            covers += f". Events are listed by {'event' if by_event_date else 'creation'} date."
        out = [f'<p class="muted">{covers}</p>\n']
        if rows:
            kinds = [r[1] for r in rows]
            names = {**_NEWS, "event": ("event",)} if by_event_date else _NEWS
            counts = [_count(kinds.count(kind), *nouns) for kind, nouns in names.items()
                      if kind in kinds]
            out.append(f"<p>{', '.join(counts)}.</p>\n")
            out.append(_table([("When", "18%"), ("Type", "12%"), ("Bone", "28%"),
                               ("What", "42%")],
                              [("", [html.escape(when), _NEWS_TYPES[kind], where, what])
                               for when, kind, where, what in rows]))
        else:
            out.append("<p>Nothing new.</p>\n")
        s.body = "".join(out)

    def _news(self, first: str) -> list[tuple[str, str, str, str, str]]:
        """(time in UTC, time as shown, key of `_NEWS`, bone, what), the last two as HTML.
        Entries new since `first` (a local date) aren't also updated."""
        from causes.models.bone_tree_model import local_time

        doc = self.doc
        log = activity.ChangeLog()
        log.add(doc.repo.history_since(0, activity.REPORT_ENTITIES))
        words = activity.Wording({"level": doc.levels, "status": doc.statuses,
                                  "task_state": doc.task_states}, log.deleted_choices())
        entries = {e.id: e for found in self.evidence.values() for e in found}
        out = [(e.created_at, local_time(e.created_at), "evidence", self._bone_link(e.bone_id),
                self._entry_title(e)) for e in entries.values()]
        updated = {}  # the last time counts
        for c in log.changes():
            for kind in c.kinds:
                if kind == activity.EVIDENCE:
                    e = entries.get(c.entity_id)
                    if e and local_time(e.created_at) < first:
                        updated[e.id] = (c.at, local_time(c.at), "updated",
                                         self._bone_link(e.bone_id),
                                         f"Updated: {self._entry_title(e)}")
                else:
                    out.append((c.at, local_time(c.at), *self._change(c, kind, log, words)))
        zone = doc.project.event_time_zone
        for e in doc.events.values():
            when = named_event_time(e.happened_at, zone)
            what = (f"{html.escape(doc.event_category(e.id).name)}: "
                    + self._to(f"event-{e.id}", html.escape(e.title)))
            if self.opts.events_by != "event":
                out.append((e.created_at, local_time(e.created_at), "event", "",
                            f"{what} ({html.escape(when)})"))
            elif not doc.is_event_upcoming(e.id):  # what is still to come isn't recent
                out.append((e.happened_at, when, "event", "", what))
        return [*out, *updated.values()]

    def _change(self, c: activity.Change, kind: str, log: activity.ChangeLog,
                words: activity.Wording) -> tuple[str, str, str]:
        if c.entity == "bone":
            where = self._bone_link(c.entity_id) if c.entity_id in self.doc.tree.bones else \
                f"{html.escape(log.names.get(('bone', c.entity_id), 'Cause'))} (deleted)"
            if kind == activity.CAUSE:
                return ("added", where, "Added") if c.action == "create" else (
                    "deleted", where, "Deleted")
            if kind == activity.STATUS:
                return kind, where, html.escape(words.status(c))
            if "level_pinned" in c.changed and c.action == "update":  # pins mean nothing here
                level = words.choice("level", c.after.get("level_id"), c)[0]
                what = f"Set to {level}" if c.after.get("level_id") else "Set by hand"
                return kind, where, html.escape(what if c.after["level_pinned"] else
                                                "Now follows its sub-causes")
            return kind, where, html.escape(words.level(c))
        if c.entity == "task":
            task = self.doc.tasks.get(c.entity_id)
            bones = self.doc.sorted_bones(task.bone_ids) if task else []
            name = self._to(f"task-{c.entity_id}",
                            html.escape(log.names.get(("task", c.entity_id), "")))
            return (kind, "<br>".join(map(self._bone_link, bones)),
                    f"{name}: {html.escape(words.task(c))}")
        return kind, "", html.escape(words.deleted_choice(c))

    def _entry_title(self, e: LogEntry) -> str:
        return html.escape((e.title or "").strip() or summary_line(
            e.body_md, self._bone_label, task_label=self._task_label,
            event_label=self._event_label) or "Untitled")

    def _fishbone(self, s: Section) -> None:
        s.figure = build_scene(self.doc, self.measure, DiagramExportOptions(
            title_block=False, status=self.doc.project.show_status, expanded=True))
        s.figure_alt = f"Fishbone diagram: {self.doc.project.problem_statement or s.title}"

    def _progress(self, s: Section) -> None:
        doc, out = self.doc, []
        left_out = len(doc.tree.bones) - len(self.shown_bones)
        if left_out:
            why = [text for keep, text in ((self.opts.ruled_out, "ruled out"),
                                           (self.opts.without_evidence, "without evidence"))
                   if not keep]
            out.append(f'<p class="muted">Not shown here: {_count(left_out, "bone")} '
                       f'{" or ".join(why)}.</p>\n')
        if not self.shown_bones:
            out.append("<p>No causes to show.</p>\n" if left_out else "<p>No causes yet.</p>\n")
        for bid in self.shown_bones:
            depth = doc.tree.depth(bid)
            label = self._bone_label(bid) or ""
            s.entries.append((f"bone-{bid}", label, depth))
            tag = "h3" if depth == 1 else "h4"
            out.append(f'<{tag} class="bone" id="bone-{bid}">{html.escape(label)}</{tag}>\n')
            out.append(self._bone_body(bid))
        s.body = "".join(out)

    def _bone_body(self, bone_id: int) -> str:
        doc, b = self.doc, self.doc.bone(bone_id)
        if b.is_category:
            state = html.escape(doc.summary(bone_id).text)
        else:
            st = doc.statuses[b.status_id]
            state = _dot(st.color, st.name)
        out = [f'<p class="state">{self._level(bone_id)} &nbsp;&nbsp; {state}</p>\n']
        if b.description.strip():
            # Typed in a plain box, so a new line there is a new line here.
            out.append(self._markdown(re.sub(r"(?<=\S)\n(?=\S)", "  \n", b.description)))
        linked = doc.task_links.get(bone_id, set())
        if tasks := [t for t in (*self.open_tasks, *self.closed_tasks) if t in linked]:
            out.append('<h5 class="label">Tasks</h5>\n')
            out += [f'<p class="task">{self._task_line(t)}</p>\n' for t in tasks]
        entries = self.evidence.get(bone_id, [])
        if entries and self.opts.evidence != "none":
            out.append('<h5 class="label">Evidence</h5>\n')
            out += map(self._entry, entries)
        return "".join(out)

    def _task_line(self, task_id: int) -> str:
        task = self.doc.tasks[task_id]
        extra = [html.escape(task.assignee)] if task.assignee else []
        if task.due_date:
            extra.append(f"due {task.due_date}")
        details = f' <span class="muted">— {", ".join(extra)}</span>' if extra else ""
        return self._task_ref(task_id) + details + self._flags(task_id)

    def _entry(self, e: LogEntry) -> str:
        from causes.models.bone_tree_model import local_time

        when = f'<span class="muted">{local_time(e.created_at)}</span>'
        if self.opts.evidence == "titles":
            return f'<p class="task"><b>{self._entry_title(e)}</b> &nbsp; {when}</p>\n'
        title = f"<b>{html.escape(e.title.strip())}</b> &nbsp; " if (e.title or "").strip() else ""
        return (f'<div class="entry"><h6 class="entry-title">{title}{when}</h6>\n'
                f'{self._markdown(e.body_md)}</div>\n')

    def _open_tasks(self, s: Section) -> None:
        s.body = self._task_table(self.open_tasks) or "<p>No open tasks.</p>\n"

    def _closed_tasks(self, s: Section) -> None:
        s.body = self._task_table(self.closed_tasks) or "<p>No closed tasks.</p>\n"

    def _task_table(self, ids: list[int]) -> str:
        doc, rows = self.doc, []
        for tid in ids:
            task, st = doc.tasks[tid], doc.task_states[doc.tasks[tid].state_id]
            notes = html.escape(task.notes.strip()).replace("\n", "<br>")
            rows.append((f"task-{tid}", [
                _dot(st.color, st.name),
                f"<b>{html.escape(task.title)}</b>{self._flags(tid)}"
                + (f"<br>{notes}" if notes else ""),
                "<br>".join(map(self._bone_link, doc.sorted_bones(task.bone_ids))) or "—",
                html.escape(task.assignee or "—"), task.due_date or "—"]))
        return _table([("State", "14%"), ("Task", "38%"), ("Bones", "22%"), ("Assignee", "13%"),
                       ("Due", "13%")], rows) if rows else ""

    def _events(self, s: Section) -> None:
        doc = self.doc
        if not doc.events:
            s.body = "<p>No events recorded.</p>\n"
            return
        ids = sorted(doc.events, key=lambda e: (doc.events[e].happened_at, e))
        s.figure = build_event_scene(doc, ids, DiagramExportOptions(title_block=False))
        s.figure_alt = "Timeline of events; the table below lists them"
        zone = zone_label(doc.project.event_time_zone)
        rows = []
        for eid in ids:
            e, category = doc.events[eid], doc.event_category(eid)
            upcoming = " <i>(upcoming)</i>" if doc.is_event_upcoming(eid) else ""
            rows.append((f"event-{eid}", [
                self._when(e.happened_at), _dot(category.color, category.name),
                f"<b>{html.escape(e.title)}</b>{upcoming}"
                + (self._markdown(e.description) if e.description.strip() else "")]))
        s.body = _table([(f"When ({zone})" if zone else "When", "20%"), ("Category", "18%"),
                         ("Event", "62%")], rows)
