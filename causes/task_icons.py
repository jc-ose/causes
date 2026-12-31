"""The icons a task state can use (spec §5). Names are stored in project files. No Qt.

Each name is a file in `causes/resources/`; see CREDITS.md there for where they come from.
`theme.task_icon` draws them. Never rename or remove one: projects refer to it. A project
from a newer Causes may name one that isn't here, and then the state's text symbol shows.
"""

from __future__ import annotations

from importlib.resources import files

ICONS: dict[str, str] = {  # name -> label, in the order they're offered
    "square-rounded": "Empty box",
    "check-square-fill": "Checked box",
    "check-indeterminate": "Box with a dash",
    "archive-fill": "Solid box with a dash",
    "half-circle": "Half circle",
    "arrow-right-circle": "Arrow",
    "arrow-circle-right": "Arrow, solid",
    "auto-renewal-circle": "Repeat",
    "alert-circle": "Exclamation mark",
    "alert-circle-fill": "Exclamation mark, solid",
    "stop-circle": "Stop",
    "check-circle": "Check mark",
    "check-circle-fill": "Check mark, solid",
}
NEW_STATE_ICON = "arrow-right-circle"
OVERSIZED = {"arrow-right-circle"}  # drawn larger than the rest, so shown a little smaller


def is_icon(name: str | None) -> bool:
    return name in ICONS


def svg(name: str) -> bytes:
    return (files("causes") / "resources" / f"{name}.svg").read_bytes()
