"""The event diagram as an export scene, for the same PNG, SVG, PDF and clipboard code as
the fishbone. It's drawn by the code that draws it on screen, always in the light theme and
fitted to the project's width, so the window, the zoom and the selection don't matter."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QMarginsF, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsScene,
    QStyleOptionGraphicsItem,
    QWidget,
)

from causes import theme
from causes.export.diagram import (
    INK,
    MARGIN,
    TITLE_GAP,
    DiagramExportOptions,
    title_block_for,
)
from causes.layout.event_timeline import scale_limits
from causes.views.event_art import RULER, EventArt

if TYPE_CHECKING:
    from causes.document import ProjectDocument

DEFAULT_WIDTH = 1200  # px, when the timeline is set to fill the window
KEY_GAP = 14.0  # between the timeline and the key


class TimelineItem(QGraphicsItem):
    def __init__(self, doc: ProjectDocument, event_ids: list[int], width: float) -> None:
        super().__init__()
        self.art = EventArt(doc, event_ids, QApplication.font())
        gap = doc.project.event_gap_hours * 3600.0 or None
        fit, _highest = scale_limits(self.art.boxes, gap, self.art.now, width)
        self.art.place(gap, fit, width)
        self.line = self.art.line
        height = self.line.above + self.line.below + 24 + RULER
        self.area = QRect(0, 0, math.ceil(self.line.width), math.ceil(height))

    def boundingRect(self) -> QRectF:
        return QRectF(self.area)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        self.art.paint(painter, self.area, QPointF(0, self.line.above + 12), theme.LIGHT,
                       clip=False)


class KeyItem(QGraphicsItem):
    """The categories used, in rows as wide as the timeline."""

    def __init__(self, entries: list[tuple[str, str, bool]], width: float) -> None:
        super().__init__()
        self.font = QApplication.font()
        fm = QFontMetricsF(self.font)
        self.chips: list[tuple[str, str, bool, QRectF]] = []
        x = y = right = 0.0
        for color, name, hollow in entries:
            w = 16 + fm.horizontalAdvance(name) + 2
            if x and x + w > width:
                x, y = 0.0, y + fm.height() + 4
            self.chips.append((color, name, hollow, QRectF(x, y, w, fm.height())))
            right = max(right, x + w)
            x += w + 16
        self.rect = QRectF(0, 0, right, y + fm.height())

    def boundingRect(self) -> QRectF:
        return self.rect.adjusted(-2, -2, 2, 2)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        painter.setFont(self.font)
        for color, name, hollow, r in self.chips:
            painter.setPen(QPen(QColor(color), 2) if hollow else Qt.PenStyle.NoPen)
            painter.setBrush(QColor("white" if hollow else color))
            painter.drawEllipse(QPointF(r.left() + 5, r.center().y()), 4, 4)
            painter.setPen(INK)
            painter.drawText(r.adjusted(16, 0, 0, 0),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)


def build_event_scene(doc: ProjectDocument, event_ids: list[int],
                      opts: DiagramExportOptions) -> QGraphicsScene:
    """`event_ids` must not be empty. Of the options, the title block and legend apply."""
    scene = QGraphicsScene()
    timeline = TimelineItem(doc, event_ids, doc.project.event_max_width or DEFAULT_WIDTH)
    scene.addItem(timeline)
    scene.timeline = timeline  # type: ignore[attr-defined]
    content = timeline.sceneBoundingRect()
    if opts.legend:
        used = {doc.events[i].category_id for i in event_ids}
        entries = [(c.color, c.name, False)
                   for c in doc.ordered_event_categories() if c.id in used]
        if timeline.art.now is not None:
            entries.append((theme.LIGHT.muted, "Upcoming", True))
        key = KeyItem(entries, content.width())
        key.setPos(content.left() + 2, content.bottom() + KEY_GAP)
        scene.addItem(key)
        scene.key = key  # type: ignore[attr-defined]
        content = content.united(key.sceneBoundingRect())
    if opts.title_block:
        block = title_block_for(doc, opts, content.width())
        block.setPos(content.left(), content.top() - TITLE_GAP - block.height)
        scene.addItem(block)
        scene.title_block = block  # type: ignore[attr-defined]
        content = content.united(block.sceneBoundingRect())
    scene.setSceneRect(content.marginsAdded(QMarginsF(MARGIN, MARGIN, MARGIN, MARGIN)))
    return scene
