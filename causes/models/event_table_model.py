"""Table model and filter/sort proxy for the Events view."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
)
from PySide6.QtGui import QFont

from causes import theme
from causes.document import ProjectDocument
from causes.event_time import event_time, zone_label
from causes.markdown_render import summary_line

Index = QModelIndex | QPersistentModelIndex


class EventCol(IntEnum):
    WHEN = 0
    CATEGORY = 1
    TITLE = 2
    DESCRIPTION = 3
    ID = 4


HEADERS = {EventCol.WHEN: "When", EventCol.CATEGORY: "Category", EventCol.TITLE: "Title",
           EventCol.DESCRIPTION: "Description", EventCol.ID: "#"}

EventIdRole = Qt.ItemDataRole.UserRole + 1
SortRole = Qt.ItemDataRole.UserRole + 2


class EventTableModel(QAbstractTableModel):
    def __init__(self, doc: ProjectDocument, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self._ids: list[int] = sorted(doc.events)
        doc.eventsChanged.connect(self.reload)

    def reload(self) -> None:
        """A full reset only when events were added or removed, to keep the selection."""
        ids = sorted(self.doc.events)
        if ids != self._ids:
            self.beginResetModel()
            self._ids = ids
            self.endResetModel()
        elif ids:
            self.dataChanged.emit(self.index(0, 0), self.index(len(ids) - 1, len(EventCol) - 1))

    def event_id(self, row: int) -> int:
        return self._ids[row]

    def row_for(self, event_id: int) -> int:
        return self._ids.index(event_id)

    def rowCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._ids)

    def columnCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(EventCol)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            zone = zone_label(self.doc.project.event_time_zone)
            if zone and section == EventCol.WHEN:
                return f"When ({zone})"
            return HEADERS[EventCol(section)]
        return None

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        event = self.doc.events.get(self._ids[index.row()])
        if event is None:
            return None
        col = EventCol(index.column())
        category = self.doc.event_category(event.id)
        upcoming = self.doc.is_event_upcoming(event.id)
        if role == EventIdRole:
            return event.id
        if role == Qt.ItemDataRole.DisplayRole:
            if col is EventCol.WHEN:
                zone = self.doc.project.event_time_zone
                return event_time(event.happened_at, zone) + ("  (upcoming)" if upcoming else "")
            if col is EventCol.CATEGORY:
                return category.name
            if col is EventCol.TITLE:
                return event.title
            if col is EventCol.DESCRIPTION:
                return summary_line(event.description)
            return f"#{event.id}"
        if role == SortRole:
            if col is EventCol.CATEGORY:
                return category.sort_order
            if col is EventCol.TITLE:
                return event.title.casefold()
            if col is EventCol.DESCRIPTION:
                return summary_line(event.description).casefold()
            return event.id if col is EventCol.ID else event.happened_at
        if role == Qt.ItemDataRole.DecorationRole and col is EventCol.CATEGORY:
            return theme.swatch(category.color)
        if role == Qt.ItemDataRole.FontRole and upcoming:
            font = QFont()
            font.setItalic(True)
            return font
        if role == Qt.ItemDataRole.ToolTipRole and col is EventCol.DESCRIPTION:
            return event.description or None
        return None


class EventFilterProxy(QSortFilterProxyModel):
    def __init__(self, doc: ProjectDocument, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self._text = ""
        self._category: int | None = None
        self.setSortRole(SortRole)
        self.setDynamicSortFilter(True)

    def set_filter(self, text: str, category_id: int | None) -> None:
        self.beginFilterChange()
        self._text, self._category = text.strip().casefold(), category_id
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, row: int, parent: Index) -> bool:
        event = self.doc.events.get(self.sourceModel().event_id(row))
        if event is None or self._category not in (None, event.category_id):
            return False
        return self._text in f"{event.title}\n{event.description}".casefold()

    def lessThan(self, left: Index, right: Index) -> bool:
        def key(index: Index) -> tuple:  # ties: earliest first, then in the order added
            event = self.doc.events[index.data(EventIdRole)]
            return index.data(SortRole), event.happened_at, event.id

        return key(left) < key(right)

    def visible_event_ids(self) -> list[int]:
        return [self.index(r, 0).data(EventIdRole) for r in range(self.rowCount())]
