"""Suggested file names for exports (FR-8)."""

from __future__ import annotations

import re
from datetime import date


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().rstrip(".")
    return cleaned or "fishbone"


def dated_filename(name: str, suffix: str, label: str = "", today: date | None = None) -> str:
    """`2026-12-22_Pump failure.png`, or `…_tasks.csv` with a label.

    Today's date goes first even if the name starts with a date of its own: that one
    is usually when the incident happened.
    """
    stem = safe_filename(name) + (f"_{label}" if label else "")
    return f"{(today or date.today()).isoformat()}_{stem}{suffix}"
