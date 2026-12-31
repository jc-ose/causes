"""Markdown → HTML for evidence log entries (FR-5.2), tuned for Qt's QTextBrowser.

Pure Python (no Qt), so it is easy to test. Supports CommonMark plus GitHub-style
tables, task lists and strikethrough, and fenced code blocks with Pygments
syntax highlighting. Raw HTML in the source is disabled, so pasted text can't
inject markup.

The app-specific link forms:

* ``![caption](attachment:42)`` — an image stored in the project (FR-5.3).
  Rendered as a clickable preview; the viewer loads the bytes by id.
* ``[[bone:12]]`` — a cross-reference to a bone by its stable id (FR-1.3).
  Rendered with the bone's *current* number and title, so it stays correct
  when bones are renumbered.
* ``[[task:14]]`` — a task by its stable id: its state icon or symbol (a
  ``causes-task-toggle:`` link, in the state's color) and its current title (a
  ``causes-task:`` link, struck through when done). ``[[task:new]]`` /
  ``[[task:new:x]]`` mark a checkbox line waiting to become a task when its entry
  is saved.
* ``[[event:3]]`` — an event by its stable id: its current title and time, as a
  ``causes-event:`` link. Tasks and events are parsed by inline rules, so they stay
  literal inside code.

QTextBrowser understands only a subset of HTML/CSS, so the output uses inline
styles and table attributes rather than stylesheets for anything that matters.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight as pygments_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.lexers.special import TextLexer
from pygments.util import ClassNotFound

from causes.task_icons import is_icon

ATTACHMENT_SCHEME = "attachment"
BONE_SCHEME = "causes-bone"
BONE_REF = re.compile(r"\[\[bone:(\d+)\]\]")
TASK_SCHEME = "causes-task"
TASK_TOGGLE_SCHEME = "causes-task-toggle"
TASK_ICON_SCHEME = "causes-task-icon"
TASK_ICON_PX = 18
TASK_REF = re.compile(r"\[\[task:(\d+)\]\]")
_TASK_TOKEN = re.compile(r"\[\[task:(?:(\d+)|new(:x)?)\]\]")
EVENT_SCHEME = "causes-event"
EVENT_REF = re.compile(r"\[\[event:(\d+)\]\]")
ATTACHMENT_REF = re.compile(r"!\[([^\]]*)\]\(attachment:(\d+)\)")


@dataclass(frozen=True)
class MarkdownColors:
    """Colors for rendered entries. Text itself inherits the widget's palette."""

    code_bg: str
    inline_code_bg: str
    table_border: str
    header_bg: str
    link: str
    quote: str
    pygments_style: str


LIGHT_COLORS = MarkdownColors(code_bg="#f6f8fa", inline_code_bg="#eef1f4",
                              table_border="#d0d7de", header_bg="#f6f8fa",
                              link="#0969da", quote="#57606a", pygments_style="default")
DARK_COLORS = MarkdownColors(code_bg="#1b1e22", inline_code_bg="#363b42",
                             table_border="#4a5058", header_bg="#30353b",
                             link="#6cb6ff", quote="#a3adb6", pygments_style="github-dark")


def colors_for(dark: bool) -> MarkdownColors:
    return DARK_COLORS if dark else LIGHT_COLORS


def stylesheet(dark: bool = False) -> str:
    """Defaults applied to every rendered entry (QTextDocument supports this subset)."""
    c = colors_for(dark)
    return f"""
code {{ font-family: Consolas, 'Cascadia Mono', monospace; background-color: {c.inline_code_bg}; }}
pre {{ font-family: Consolas, 'Cascadia Mono', monospace; margin: 0; }}
blockquote {{ color: {c.quote}; margin-left: 10px; }}
th {{ background-color: {c.header_bg}; }}
a {{ color: {c.link}; }}
h1 {{ font-size: 15pt; }} h2 {{ font-size: 13pt; }} h3 {{ font-size: 11.5pt; }}
"""


STYLESHEET = stylesheet(False)

BoneLabel = Callable[[int], str | None]  # bone id -> "1.2 Title" (None if deleted)


@dataclass(frozen=True)
class TaskInfo:
    """What a rendered task reference needs to know about the task."""

    symbol: str
    color: str
    title: str
    done: bool
    icon: str | None = None  # drawn instead of the symbol when it's one of ours


# What `[[task:new]]` and `[[task:new:x]]` show when no project says otherwise.
PENDING_STATES = (TaskInfo("☐", "#888888", "", False), TaskInfo("☑", "#888888", "", True))
TaskLabel = Callable[[int], TaskInfo | None]  # task id -> info (None if deleted)
EventLabel = Callable[[int], str | None]  # event id -> "Title (time)" (None if deleted)

_formatters: dict[str, HtmlFormatter] = {}


def _formatter(style: str) -> HtmlFormatter:
    if style not in _formatters:
        _formatters[style] = HtmlFormatter(noclasses=True, nowrap=True, style=style)
    return _formatters[style]


def highlight_code(code: str, lang: str, dark: bool = False) -> str:
    """A fenced code block as a shaded table (QTextBrowser ignores <pre> backgrounds)."""
    c = colors_for(dark)
    try:
        lexer = get_lexer_by_name(lang.strip()) if lang.strip() else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    body = pygments_highlight(code, lexer, _formatter(c.pygments_style)).rstrip("\n")
    return (f'<table width="100%" cellpadding="8" cellspacing="0" bgcolor="{c.code_bg}">'
            f'<tr><td><pre>{body}</pre></td></tr></table>\n')


def _render_image(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    src = token.attrGet("src") or ""
    alt = html.escape(self.renderInlineAsText(token.children or [], options, env))
    src_attr = html.escape(src, quote=True)
    if src.startswith(f"{ATTACHMENT_SCHEME}:"):
        title = f' title="{alt}"' if alt else ""
        return f'<a href="{src_attr}"><img src="{src_attr}" alt="{alt}"{title}></a>'
    # QTextBrowser can't fetch web images; show a link instead.
    return f'<a href="{src_attr}">🖼 {alt or src_attr}</a>'


def _render_fence(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    lang = (token.info or "").strip().split(" ")[0]
    return highlight_code(token.content, lang, env.get("dark", False))


def _render_code_block(self, tokens, idx, options, env) -> str:  # indented code
    return highlight_code(tokens[idx].content, "", env.get("dark", False))


def _task_ref_rule(state, silent: bool) -> bool:
    if not state.src.startswith("[[task:", state.pos):
        return False
    m = _TASK_TOKEN.match(state.src, state.pos)
    if m is None:
        return False
    if not silent:
        token = state.push("task_ref", "", 0)
        token.meta = {"id": int(m.group(1)) if m.group(1) else None,
                      "checked": bool(m.group(2))}
    state.pos = m.end()
    return True


def _state_mark(info: TaskInfo) -> str:
    if not is_icon(info.icon):
        return html.escape(info.symbol)
    src = f"{TASK_ICON_SCHEME}:{info.icon}/{info.color.lstrip('#')}"
    return (f'<img src="{html.escape(src)}" width="{TASK_ICON_PX}" height="{TASK_ICON_PX}" '
            f'alt="{html.escape(info.symbol)}" '
            f'style="vertical-align: middle;">')


def _render_task_ref(self, tokens, idx, options, env) -> str:
    meta = tokens[idx].meta
    if meta["id"] is None:  # pending conversion, shown in the editor preview
        todo, done = env.get("pending_states", PENDING_STATES)
        mark = _state_mark(done if meta["checked"] else todo)
        return f'<span style="color: #888888;">(new)</span> {mark}'
    task_id = meta["id"]
    label = env.get("task_label")
    info = label(task_id) if label else None
    if info is None:
        return f"<s>deleted task #{task_id}</s>"
    symbol = (f'<a href="{TASK_TOGGLE_SCHEME}:{task_id}" style="color: {html.escape(info.color)}; '
              f'text-decoration: none; font-size: x-large; font-weight: bold;">'
              f'{_state_mark(info)}</a>')
    title = f'<a href="{TASK_SCHEME}:{task_id}">{html.escape(info.title)}</a>'
    return f"{symbol} {'<s>' + title + '</s>' if info.done else title}"


def _event_ref_rule(state, silent: bool) -> bool:
    m = EVENT_REF.match(state.src, state.pos)
    if m is None:
        return False
    if not silent:
        state.push("event_ref", "", 0).meta = {"id": int(m.group(1))}
    state.pos = m.end()
    return True


def _render_event_ref(self, tokens, idx, options, env) -> str:
    event_id = tokens[idx].meta["id"]
    label = env.get("event_label")
    text = label(event_id) if label else None
    if text is None:
        return f"<s>deleted event #{event_id}</s>"
    return f'<a href="{EVENT_SCHEME}:{event_id}">{html.escape(text)}</a>'


def _make_parser() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False})
    md.enable(["table", "strikethrough"])
    md.use(tasklists_plugin)
    md.add_render_rule("image", _render_image)
    md.add_render_rule("fence", _render_fence)
    md.add_render_rule("code_block", _render_code_block)
    md.inline.ruler.before("link", "task_ref", _task_ref_rule)
    md.add_render_rule("task_ref", _render_task_ref)
    md.inline.ruler.before("link", "event_ref", _event_ref_rule)
    md.add_render_rule("event_ref", _render_event_ref)
    return md


_parser = _make_parser()

_CHECKBOX = re.compile(r"<input[^>]*type=\"checkbox\"[^>]*>\s?")


def _escape_link_text(text: str) -> str:
    return re.sub(r"([\[\]\\*_`|])", r"\\\1", text)


def expand_bone_refs(md: str, bone_label: BoneLabel | None) -> str:
    def repl(m: re.Match) -> str:
        bone_id = int(m.group(1))
        label = bone_label(bone_id) if bone_label else None
        if label is None:
            return f"~~deleted bone #{bone_id}~~"
        return f"[{_escape_link_text(label)}]({BONE_SCHEME}:{bone_id})"

    return BONE_REF.sub(repl, md)


def render(md: str, bone_label: BoneLabel | None = None, dark: bool = False,
           task_label: TaskLabel | None = None,
           pending_states: tuple[TaskInfo, TaskInfo] = PENDING_STATES,
           event_label: EventLabel | None = None) -> str:
    """Render entry markdown to QTextBrowser-friendly HTML."""
    env = {"dark": dark, "task_label": task_label, "pending_states": pending_states,
           "event_label": event_label}
    out = _parser.render(expand_bone_refs(md or "", bone_label), env)
    out = _CHECKBOX.sub(lambda m: "☑ " if "checked" in m.group(0) else "☐ ", out)
    # The checkbox replaces the bullet in task lists.
    out = out.replace('<ul class="contains-task-list">',
                      '<ul class="contains-task-list" style="list-style-type: none;">')
    out = out.replace("<table>", f'<table border="1" cellspacing="0" cellpadding="5" '
                                 f'style="border-color: {colors_for(dark).table_border};">')
    return out


def _task_title(task_label: TaskLabel | None, m: re.Match) -> str:
    if m.group(1) is None:
        return ""
    info = task_label(int(m.group(1))) if task_label else None
    return info.title if info else f"task #{m.group(1)}"


# "\\\\*" and the like, and the names of linked things, held aside as private-use characters
# while markers are stripped.
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_HELD = re.compile("[\ue021-\ue07e]")
_PUNCTUATION = re.compile(r"[!-/:-@\[-`{-~]")


def _hold(text: str) -> str:
    return _PUNCTUATION.sub(lambda m: chr(0xE000 + ord(m.group())), text)


def _event_text(event_label: EventLabel | None, event_id: int) -> str:
    if event_label is None:
        return f"event #{event_id}"
    return event_label(event_id) or f"deleted event #{event_id}"


def summary_line(md: str, bone_label: BoneLabel | None = None, limit: int = 140,
                 task_label: TaskLabel | None = None,
                 event_label: EventLabel | None = None) -> str:
    """First meaningful line as plain text (collapsed entries, Activity, FR-5.1b)."""
    text = ATTACHMENT_REF.sub(lambda m: f"[image: {m.group(1) or 'image'}]", md or "")
    text = _TASK_TOKEN.sub(lambda m: _hold(_task_title(task_label, m)), text)
    text = EVENT_REF.sub(lambda m: _hold(_event_text(event_label, int(m.group(1)))), text)
    text = BONE_REF.sub(lambda m: _hold((bone_label(int(m.group(1))) if bone_label else None)
                                        or f"bone #{m.group(1)}"), text)
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("```") or set(line) <= set("-|: "):
            continue
        line = _ESCAPED.sub(lambda m: _hold(m.group(1)), line)
        line = re.sub(r"^(#+|[-*+]|\d+\.|>)\s+", "", line)
        line = re.sub(r"^\[[ xX]\]\s+", "", line)
        line = re.sub(r"[*_`~]", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = _HELD.sub(lambda m: chr(ord(m.group()) - 0xE000), line)
        return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
    return ""


def task_ids(md: str) -> list[int]:
    """Ids of the tasks referenced by an entry, distinct, in order of appearance."""
    return list(dict.fromkeys(int(m.group(1)) for m in TASK_REF.finditer(md or "")))


def event_ids(md: str) -> list[int]:
    """Ids of the events referenced by an entry, distinct, in order of appearance."""
    return list(dict.fromkeys(int(m.group(1)) for m in EVENT_REF.finditer(md or "")))


def attachment_ids(md: str) -> list[int]:
    """Ids of project images referenced by an entry, in order."""
    return [int(m.group(2)) for m in ATTACHMENT_REF.finditer(md or "")]
