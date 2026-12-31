"""Events: the noteworthy things that happened around the problem.

* `EventsPanel` — events mode: a timeline, a table and the current event's details, which
  share a selection. It fills the main window, or sits in an `EventsWindow` when popped out.
* `EventEditor` — add or edit one event. Nothing is saved until Save, so a new event
  never exists with a made-up time.
* `pick_event` / `open_event_editor` — used by evidence entries that mention events.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QSize, Qt, QTime, QTimer, QTimeZone, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from causes import theme
from causes.document import ProjectDocument
from causes.domain import Event
from causes.event_time import (
    DISPLAY,
    named_event_time,
    now_in,
    to_local,
    to_utc,
    zone_choices,
    zone_label,
)
from causes.markdown_render import EventLabel, summary_line
from causes.models.bone_tree_model import local_time
from causes.models.event_table_model import (
    EventCol,
    EventFilterProxy,
    EventIdRole,
    EventTableModel,
)
from causes.views.date_input import typed_dates
from causes.views.event_timeline import EventTimelineView
from causes.views.switch import Switch
from causes.views.wheel_guard import no_wheel

UPCOMING_CHECK_MS = 15_000
GAPS = {0: "Never", 1: "1 hour", 6: "6 hours", 24: "1 day", 72: "3 days", 168: "1 week",
        720: "1 month"}
WIDTHS = {0: "Fill window", 800: "800 px", 1000: "1000 px", 1200: "1200 px", 1600: "1600 px"}
CUSTOM = -1
OTHER_ZONE = "?"


def event_label_fn(doc: ProjectDocument) -> EventLabel:
    """Event id → what a rendered ``[[event:N]]`` shows (None once deleted)."""

    def label(event_id: int) -> str | None:
        event, zone = doc.events.get(event_id), doc.project.event_time_zone
        return f"{event.title} ({named_event_time(event.happened_at, zone)})" if event else None

    return label


def pick_event(doc: ProjectDocument, parent: QWidget | None) -> int | None:
    """Let the user choose an event, oldest first; None if cancelled."""
    from causes.views.tasks import _PickerDialog

    if not doc.events:
        QMessageBox.information(parent, "Link event",
                                "There are no events yet. Add them in Events (Ctrl+4 in the "
                                "main window).")
        return None
    zone = doc.project.event_time_zone
    items = [(f"{named_event_time(e.happened_at, zone)}  "
              f"{doc.event_category(e.id).name}: {e.title}", e.id,
              theme.swatch(doc.event_category(e.id).color))
             for e in doc.events.values()]
    dlg = _PickerDialog("Choose an event", items, parent)
    return dlg.chosen() if dlg.exec() == QDialog.DialogCode.Accepted else None


def pick_zone(parent: QWidget | None) -> str | None:
    """Let the user find a time zone by place or name; None if cancelled."""
    from causes.views.tasks import _PickerDialog

    dlg = _PickerDialog("Choose a time zone",
                        [(text, name, QIcon()) for name, text in zone_choices()], parent)
    dlg.search.setPlaceholderText("Type a city or a name, e.g. London or Eastern")
    return dlg.chosen() if dlg.exec() == QDialog.DialogCode.Accepted else None


# The project's event settings, for the boxes on the timeline and in Definitions.

def fill_gaps(box: QComboBox, hours: int) -> None:
    box.clear()
    for choice, label in GAPS.items():
        box.addItem(label, choice)
    if hours not in GAPS:
        box.addItem(f"{hours} hours", hours)
    box.setCurrentIndex(box.findData(hours))


def fill_widths(box: QComboBox, width: int) -> None:
    box.clear()
    for choice, label in WIDTHS.items():
        box.addItem(label, choice)
    if width not in WIDTHS:
        box.addItem(f"{width} px", width)
    box.addItem("Custom…", CUSTOM)
    box.setCurrentIndex(box.findData(width))


def fill_zones(box: QComboBox, zone: str) -> None:
    box.clear()
    box.addItem("This computer", "")
    box.addItem("UTC", "UTC")
    if zone not in ("", "UTC"):
        box.addItem(zone_label(zone), zone)
    box.addItem("Other…", OTHER_ZONE)
    box.setCurrentIndex(box.findData(zone))


def choose_gap(doc: ProjectDocument, box: QComboBox) -> None:
    hours = box.currentData()
    if hours != doc.project.event_gap_hours:
        doc.set_project_fields(event_gap_hours=hours)


def choose_width(doc: ProjectDocument, box: QComboBox, parent: QWidget) -> None:
    width, now = box.currentData(), doc.project.event_max_width
    if width == CUSTOM:
        width, ok = QInputDialog.getInt(parent, "Max width", "Width of the timeline, in pixels:",
                                        now or 1000, 400, 10_000, 50)
        if not ok:
            width = now
    if width == now:
        fill_widths(box, now)  # "Custom…" isn't a choice that stays
    else:
        doc.set_project_fields(event_max_width=width)


def choose_zone(doc: ProjectDocument, box: QComboBox, parent: QWidget) -> None:
    zone, now = box.currentData(), doc.project.event_time_zone
    if zone == OTHER_ZONE:
        zone = pick_zone(parent)
    keep = None
    if zone is not None and zone != now:
        keep = ask_keep_times(doc, zone, parent)
    if keep is None:
        fill_zones(box, now)  # show the one that's still set
    else:
        doc.set_event_time_zone(zone, keep)


def ask_keep_times(doc: ProjectDocument, zone: str, parent: QWidget | None) -> bool | None:
    """Whether the events keep the times shown when the zone changes. None if cancelled."""
    moved = doc.times_kept_in(zone)
    if not moved:
        return False  # the clocks agree, so there's nothing to choose
    event = doc.events[max(moved, key=lambda i: doc.events[i].happened_at)]
    before = to_local(event.happened_at, doc.project.event_time_zone).toString(DISPLAY)
    after = to_local(event.happened_at, zone).toString(DISPLAY)
    name = zone_label(zone) or "this computer's time zone"
    box = QMessageBox(QMessageBox.Icon.Question, "Change the time zone",
                      f"Which times should the events already entered have in {name}?",
                      parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    title = event.title if len(event.title) <= 60 else event.title[:59].rstrip() + "…"
    box.setInformativeText(
        f"For example, “{title}” shows {before}.\n\n"
        f"Keep the times: it still shows {before}, but now that means {name}. "
        f"Choose this if they were typed in {name}.\n\n"
        f"Convert the times: it will show {after}, the same moment as before.\n\n"
        "This applies to every event in the project, and can be undone.")
    keep = box.addButton("Keep the times", QMessageBox.ButtonRole.AcceptRole)
    convert = box.addButton("Convert the times", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return {keep: True, convert: False}.get(box.clickedButton())


def confirm_delete_event(doc: ProjectDocument, event_id: int, parent: QWidget | None) -> bool:
    """Delete an event, asking first when log entries reference it."""
    n = len(doc.entries_referencing_event(event_id))
    if n and QMessageBox.question(
            parent, "Delete event",
            f"“{doc.events[event_id].title}” is referenced in {n} log "
            f"entr{'y' if n == 1 else 'ies'}. Delete it anyway?\n\nYou can undo this."
            ) != QMessageBox.StandardButton.Yes:
        return False
    return doc.delete_event(event_id)


def fill_mentions(widget: QListWidget, doc: ProjectDocument, event_id: int) -> None:
    """List the log entries that mention an event; each item holds (bone id, entry id)."""
    from causes.views.evidence import bone_label_fn
    from causes.views.tasks import task_info_fn

    label, tasks = bone_label_fn(doc), task_info_fn(doc)
    for e in doc.entries_referencing_event(event_id):
        text = e.title or summary_line(e.body_md, label, task_label=tasks,
                                       event_label=event_label_fn(doc))
        item = QListWidgetItem(f"{label(e.bone_id)} — {text or '(entry)'}")
        item.setData(Qt.ItemDataRole.UserRole, (e.bone_id, e.id))
        widget.addItem(item)


# =========================================================================== #
# Details
# =========================================================================== #


class EventDetails(QWidget):
    """The current event, to read; **Edit…** opens the editor."""

    editRequested = Signal()
    openEntry = Signal(int, int)  # bone id, entry id
    boneClicked = Signal(int)

    TITLE_CHARS = 160

    def __init__(self, parent=None) -> None:
        from causes.views.evidence_bar import EvidenceBar  # it imports this module

        super().__init__(parent)
        self.doc: ProjectDocument | None = None
        self.event_id: int | None = None
        self.view: QWidget | None = None  # the description; one per document
        outer = QVBoxLayout(self)
        self.hint = QLabel("Select an event to see its details.")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        theme.mark(self.hint, muted=True)
        outer.addWidget(self.hint, 1)
        self.body = QWidget()
        outer.addWidget(self.body, 1)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() + 2)
        self.title.setFont(font)
        row.addWidget(self.title, 1)
        self.edit_btn = QPushButton("Edit…")
        self.edit_btn.clicked.connect(self.editRequested)
        row.addWidget(self.edit_btn, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        self.when = QLabel()
        self.when.setTextFormat(Qt.TextFormat.RichText)
        self.when.setWordWrap(True)
        layout.addWidget(self.when)
        self.text_box = QVBoxLayout()
        layout.addLayout(self.text_box, 1)
        self.refs_label = QLabel()
        layout.addWidget(self.refs_label)
        self.refs = QListWidget()
        self.refs.setMaximumHeight(110)
        self.refs.setToolTip("Double-click to go to the entry")
        self.refs.itemActivated.connect(
            lambda item: self.openEntry.emit(*item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.refs)
        self.stamps = QLabel()
        self.stamps.setWordWrap(True)
        theme.mark(self.stamps, muted=True, small=True)
        layout.addWidget(self.stamps)
        self.body.hide()
        # For a task closed from the description; last, so that showing it moves nothing.
        self.offer_bar = EvidenceBar()
        self.offer_bar.recorded.connect(self.openEntry)
        outer.addWidget(self.offer_bar)

    def show_event(self, doc: ProjectDocument | None, event_id: int | None) -> None:
        from causes.views.evidence import make_markdown_view

        if doc is not self.doc:
            if self.view is not None:
                self.view.deleteLater()
                self.view = None
            self.doc = doc
            self.offer_bar.set_document(doc)
        event = doc.events.get(event_id) if doc is not None else None
        self.hint.setVisible(event is None)
        self.body.setVisible(event is not None)
        same = event is not None and event.id == self.event_id
        self.event_id = event.id if event else None
        if event is None:
            return
        if self.view is None:
            self.view = make_markdown_view(doc, parent=self.body)
            self.view.boneClicked.connect(self.boneClicked)
            self.text_box.addWidget(self.view)
        category = doc.event_category(event.id)
        title = event.title
        if len(title) > self.TITLE_CHARS:
            title = title[:self.TITLE_CHARS - 1].rstrip() + "…"
        # A long word may break anywhere, or it would force the window wider.
        self.title.setText(re.sub(r"(\S{20})(?=\S)", "\\1\u200b", title))
        self.title.setToolTip(html.escape(event.title))
        when = named_event_time(event.happened_at, doc.project.event_time_zone)
        self.when.setText(
            f'{html.escape(when)} &nbsp;<span style="color: {category.color};">●'
            f'</span>&nbsp;{html.escape(category.name)}'
            + (" &nbsp;<i>upcoming</i>" if doc.is_event_upcoming(event.id) else ""))
        text = event.description or "*No description.*"
        if same and text == self.view.markdown():
            self.view.rerender()  # keeps its place
        else:
            self.view.set_markdown(text)
        chosen = self.refs.currentRow()
        self.refs.clear()
        fill_mentions(self.refs, doc, event.id)
        self.refs.setCurrentRow(min(chosen, self.refs.count() - 1))
        self.refs.setVisible(self.refs.count() > 0)
        self.refs_label.setText("Referenced in" if self.refs.count() else
                                "Not referenced in any evidence entry")
        self.stamps.setText(stamps_text(doc, event))


def stamps_text(doc: ProjectDocument, event: Event) -> str:
    users = doc.repo.users()
    by, last = (users[u].display_name if u in users else "?"
                for u in (event.created_by, event.updated_by))
    return (f"Created {local_time(event.created_at)} by {by} · "
            f"Updated {local_time(event.updated_at)} by {last}")


# =========================================================================== #
# Editor
# =========================================================================== #


class EventEditor(QDialog):
    """Add (`event_id` None) or edit one event, saved as a single undo step."""

    openEntry = Signal(int, int)  # bone id, entry id
    showRequested = Signal(int)  # show this event in events mode

    def __init__(self, doc: ProjectDocument, event_id: int | None = None, parent=None) -> None:
        from causes.views.evidence import make_markdown_view  # it imports this module

        super().__init__(parent)
        self.doc = doc
        self.event_id = event_id
        event = doc.events.get(event_id) if event_id is not None else None
        self.setWindowTitle(f"Event #{event_id}" if event else "New event")
        self.resize(600, 520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit(event.title if event else "")
        self.title.setPlaceholderText("What happened, e.g. “Pump 3 tripped”")
        form.addRow("Title", self.title)
        self.zone = doc.project.event_time_zone
        self.when = typed_dates(no_wheel(QDateTimeEdit()))
        # Shows a local clock, but without a zone: Qt would jump if a time that the clocks
        # skip in spring were passed through while typing.
        self.when.setTimeZone(QTimeZone(QTimeZone.Initialization.UTC))
        self.when.setDisplayFormat(DISPLAY)
        self.when.setCalendarPopup(True)
        self.when.setDateRange(QDate(1900, 1, 1), QDate(2999, 12, 31))
        shown = to_local(event.happened_at, self.zone) if event else now_in(self.zone)
        self.when.setDate(shown.date())
        self.when.setTime(QTime(shown.time().hour(), shown.time().minute()))
        self.when.setToolTip("It can be in the future. The time zone is set above the timeline.")
        when_row = QHBoxLayout()
        when_row.addWidget(self.when, 1)
        self.zone_name = theme.mark(QLabel(zone_label(self.zone) or "this computer's time"),
                                    muted=True)
        when_row.addWidget(self.zone_name)
        form.addRow("When", when_row)
        self.category = no_wheel(QComboBox())
        for c in doc.ordered_event_categories():
            self.category.addItem(theme.swatch(c.color), c.name, c.id)
        self.category.setCurrentIndex(self.category.findData(
            event.category_id if event else doc.repo.default_event_category_id()))
        form.addRow("Category", self.category)
        layout.addLayout(form)

        self.tabs = QTabWidget()
        self.description = QPlainTextEdit(event.description if event else "")
        self.description.setPlaceholderText("Details, in Markdown (optional)")
        self.description.setTabChangesFocus(True)
        self.tabs.addTab(self.description, "Description")
        self.preview = make_markdown_view(doc, parent=self)
        self.preview.links_active = False  # they'd open windows behind this one
        self.tabs.addTab(self.preview, "Preview")
        self.tabs.currentChanged.connect(self._show_preview)
        layout.addWidget(self.tabs, 1)

        self.refs = QListWidget()
        self.refs.setMaximumHeight(90)
        self.refs.itemActivated.connect(self._ref_chosen)
        self.refs.installEventFilter(self)
        if event:
            layout.addWidget(QLabel("Referenced in"))
            layout.addWidget(self.refs)
            self._fill_refs()
            stamps = QLabel(stamps_text(doc, event))
            theme.mark(stamps, muted=True, small=True)
            layout.addWidget(stamps)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.show_btn = buttons.addButton("Show in Events",
                                          QDialogButtonBox.ButtonRole.ActionRole)
        self.show_btn.setAutoDefault(False)
        self.show_btn.setVisible(False)  # `open_event_editor` decides
        self.show_btn.clicked.connect(self._show_chosen)
        self.title.textChanged.connect(self._title_changed)
        self._title_changed()
        layout.addWidget(buttons)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.accept)
        self._before = self._values()
        self.title.setFocus()

    def _title_changed(self) -> None:
        self.save_btn.setEnabled(bool(self.title.text().strip()))

    def _show_preview(self, index: int) -> None:
        if index == 1:
            self.preview.set_markdown(self.description.toPlainText()
                                      or "*Nothing written yet.*")

    def _fill_refs(self) -> None:
        fill_mentions(self.refs, self.doc, self.event_id)

    def _values(self) -> dict:
        return dict(title=self.title.text().strip(),
                    happened_at=to_utc(self.when.dateTime(), self.zone),
                    category_id=self.category.currentData(),
                    description=self.description.toPlainText())

    def _changes(self) -> dict:
        """Only what was edited here, so an untouched time is never rewritten."""
        return {k: v for k, v in self._values().items() if v != self._before[k]}

    # ----- finish --------------------------------------------------------- #

    def save(self) -> bool:
        if not self.title.text().strip():
            return False
        if self.event_id is None:
            self.event_id = self.doc.add_event(**self._values())
            return self.event_id is not None
        changes = self._changes()
        return not changes or self.doc.update_event(self.event_id, **changes)

    def accept(self) -> None:
        if self.save():
            super().accept()

    def reject(self) -> None:
        if self._may_leave("Discard your changes?"):
            super().reject()

    def _may_leave(self, question: str) -> bool:
        return not self._changes() or QMessageBox.question(
            self, self.windowTitle(), question) == QMessageBox.StandardButton.Yes

    def eventFilter(self, watched, event) -> bool:
        # The list acts on Enter but passes it on, and here that would press Save.
        if watched is self.refs and event.type() == QEvent.Type.KeyPress and \
                event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if (item := self.refs.currentItem()) is not None:
                self._ref_chosen(item)
            return True
        return super().eventFilter(watched, event)

    def _show_chosen(self) -> None:
        if self._may_leave("Discard your changes and show it in Events?"):
            super().reject()
            self.showRequested.emit(self.event_id)

    def _ref_chosen(self, item: QListWidgetItem) -> None:
        if self._may_leave("Discard your changes and go to that entry?"):
            target = item.data(Qt.ItemDataRole.UserRole)
            super().reject()
            self.openEntry.emit(*target)


def open_event_editor(doc: ProjectDocument, event_id: int | None,
                      parent: QWidget | None) -> int | None:
    """Add or edit an event. Returns its id if saved."""
    from causes.views.tasks import main_window_of

    if event_id is not None and event_id not in doc.events:
        return None
    window = parent.window() if parent else None
    editor = EventEditor(doc, event_id, window)
    main = main_window_of(parent)
    if main is None or (window is not None and window.isModal()):
        editor.refs.setEnabled(False)  # e.g. opened from an entry that's being written
    else:
        editor.openEntry.connect(main.open_entry_in_front)
        editor.showRequested.connect(main.show_event)
        editor.show_btn.setVisible(event_id is not None and not isinstance(parent, EventsPanel))
    try:
        return editor.event_id if editor.exec() == QDialog.DialogCode.Accepted else None
    finally:
        editor.deleteLater()


# =========================================================================== #
# Table
# =========================================================================== #


class EventsPanel(QWidget):
    """Events mode: a timeline, and a table with the current event's details."""

    popOutRequested = Signal()  # or back in, when it's in its own window
    openEntry = Signal(int, int)  # bone id, entry id
    boneClicked = Signal(int)  # a link to a cause, in the details
    bulkAddRequested = Signal()
    exportImageRequested = Signal()
    copyImageRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.doc: ProjectDocument | None = None
        self.model: EventTableModel | None = None
        self.proxy: EventFilterProxy | None = None
        self._keep: int | None = None
        self._width = 0  # the max width last shown
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.bar = QToolBar("Events")  # placed by whoever shows the panel
        self.bar.setMovable(False)
        bar = self.bar
        self.switch = Switch([
            ("timeline", "Timeline", "Only the timeline (Ctrl+1). Wheel to zoom, drag to move, "
                                     "←/→ for the previous or next event"),
            ("both", "Both", "The timeline, with the table and details (Ctrl+2)"),
            ("table", "Table", "Only the table and details (Ctrl+3)")])
        self.switch.chosen.connect(self.show_view)
        bar.addWidget(self.switch)
        bar.addSeparator()
        self.add_btn = QPushButton("+ Event")
        self.add_btn.clicked.connect(self.add_event)
        bar.addWidget(self.add_btn)
        self.bulk_btn = QPushButton("Bulk add…")
        self.bulk_btn.setToolTip("Paste or type a list of events (Ctrl+Shift+B)")
        self.bulk_btn.clicked.connect(self.bulkAddRequested)
        bar.addWidget(self.bulk_btn)
        bar.addSeparator()
        self.search = QLineEdit()
        self.search.setMinimumWidth(80)
        self.search.setPlaceholderText("Search title, description")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search)
        self.category_filter = no_wheel(QComboBox())
        self.category_filter.setMinimumWidth(110)
        self.category_filter.activated.connect(self._filter)
        bar.addWidget(self.category_filter)
        self.summary = QLabel()
        self.summary.setContentsMargins(8, 0, 8, 0)
        theme.mark(self.summary, muted=True)
        bar.addWidget(self.summary)
        bar.addSeparator()
        # Only in a window of its own: the main window's Export button does this there.
        self.image_menu = QMenu(self)
        self.image_menu.addAction("Export event diagram…\tCtrl+Shift+E",
                                  self.exportImageRequested.emit)
        self.image_menu.addAction("Copy event diagram image\tCtrl+Shift+C",
                                  self.copyImageRequested.emit)
        self.image_btn = QToolButton()
        self.image_btn.setText("Image")
        self.image_btn.setToolTip("Export or copy the event diagram")
        self.image_btn.setMenu(self.image_menu)
        self.image_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.image_act = bar.addWidget(self.image_btn)
        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.setToolTip("The events shown, in this order")
        self.export_btn.clicked.connect(self.export_csv)
        bar.addWidget(self.export_btn)
        flip = QToolButton()
        flip.setText("⇄")
        flip.setToolTip("Timeline above / beside the table")
        flip.clicked.connect(self.toggle_orientation)
        bar.addWidget(flip)
        self.pop_btn = QPushButton()
        self.pop_btn.clicked.connect(self.popOutRequested)
        self.set_popped(False)
        bar.addWidget(self.pop_btn)

        self.table = QTableView()
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setIconSize(QSize(16, 16))
        self.table.setTabKeyNavigation(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(lambda _i: self.edit_current())
        self.table.installEventFilter(self)
        # Laid out like causes mode: the picture over the table and details.
        self.details = EventDetails()
        self.details.editRequested.connect(self.edit_current)
        self.details.openEntry.connect(self.openEntry)
        self.details.boneClicked.connect(self.boneClicked)
        self.lower = QSplitter(Qt.Orientation.Horizontal)
        self.lower.addWidget(self.table)
        self.lower.addWidget(self.details)
        self.lower.setSizes([860, 420])
        self.lower.setStretchFactor(0, 3)
        self.lower.setStretchFactor(1, 2)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.timeline_pane = self._build_timeline()
        self.split.addWidget(self.timeline_pane)
        self.split.addWidget(self.lower)
        self.split.setSizes([480, 380])
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setChildrenCollapsible(False)
        self.switch.set("both")
        layout.addWidget(self.split, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.mark(self.empty, muted=True)
        # With no events to show there's no timeline to set the time zone on, and it's best set
        # before typing any.
        self.empty_box = QWidget()
        empty_layout = QVBoxLayout(self.empty_box)
        empty_layout.addStretch(1)
        empty_layout.addWidget(self.empty)
        self.empty_zone = QWidget()
        zone_row = QHBoxLayout(self.empty_zone)
        zone_row.addStretch(1)
        self.empty_zone_box = self._add_zone_box(zone_row, "Time zone of event times")
        zone_row.addStretch(1)
        empty_layout.addWidget(self.empty_zone)
        empty_layout.addStretch(1)
        layout.addWidget(self.empty_box, 1)

        # An upcoming event stops being one when its time passes, with nobody editing.
        self._upcoming: set[int] = set()
        self._clock = QTimer(self, interval=UPCOMING_CHECK_MS)
        self._clock.timeout.connect(self.check_upcoming)

    def _add_zone_box(self, row: QHBoxLayout, label: str) -> QComboBox:
        row.addWidget(QLabel(label))
        box = no_wheel(QComboBox())
        box.setToolTip("The time zone that event times are typed and shown in. Saved with the "
                       "project.")
        box.activated.connect(lambda _index: choose_zone(self.doc, box, self))
        row.addWidget(box)
        return box

    def _build_timeline(self) -> QWidget:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(6, 0, 4, 0)
        self.key = QLabel()  # the category key
        self.key.setTextFormat(Qt.TextFormat.RichText)
        self.key.setMinimumWidth(1)  # may be cut off rather than widen the window
        row.addWidget(self.key, 1)
        row.addWidget(QLabel("Shorten gaps over"))
        self.gap_box = no_wheel(QComboBox())
        self.gap_box.setToolTip("Stretches without events that are longer than this are "
                                "drawn as a break. Saved with the project.")
        self.gap_box.activated.connect(lambda _index: choose_gap(self.doc, self.gap_box))
        row.addWidget(self.gap_box)
        row.addSpacing(8)
        row.addWidget(QLabel("Max width"))
        self.width_box = no_wheel(QComboBox())
        self.width_box.setToolTip("How wide the timeline may be when everything is shown, and "
                                  "its width in exports. Saved with the project.")
        self.width_box.activated.connect(
            lambda _index: choose_width(self.doc, self.width_box, self))
        row.addWidget(self.width_box)
        row.addSpacing(8)
        self.zone_box = self._add_zone_box(row, "Time zone")
        row.addSpacing(8)
        self.now_check = QCheckBox("Now line")
        self.now_check.setToolTip("Mark the current time, when there are upcoming events. Also "
                                  "in exports. Saved with the project.")
        self.now_check.clicked.connect(
            lambda on: self.doc.set_project_fields(show_now=on))
        row.addWidget(self.now_check)
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.setToolTip("Show every event")
        row.addWidget(self.fit_btn)
        layout.addLayout(row)
        self.timeline = EventTimelineView()
        self.fit_btn.clicked.connect(self.timeline.fit)
        self.timeline.eventSelected.connect(self.select_event)
        self.timeline.eventActivated.connect(self._activated_on_timeline)
        self.timeline.deleteRequested.connect(self.delete_current)
        self.timeline.menuRequested.connect(lambda pos: self.context_menu().exec(pos))
        layout.addWidget(self.timeline, 1)
        return host

    def set_document(self, doc: ProjectDocument | None) -> None:
        self.table.setModel(None)
        self.timeline.auto_fit = True
        self.timeline.set_events(None, [])
        for old in (self.proxy, self.model):
            if old is not None:
                old.deleteLater()
        self.doc, self.model, self.proxy = doc, None, None
        self.setEnabled(doc is not None)
        self.bar.setEnabled(doc is not None)
        self.search.clear()
        self.category_filter.clear()
        self._clock.stop()
        if doc is None:
            self.summary.setText("")
            self._show_table(False, "")
            self.details.show_event(None, None)
            return
        self.model = EventTableModel(doc, self)
        self.proxy = EventFilterProxy(doc, self)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.sortByColumn(EventCol.WHEN, Qt.SortOrder.AscendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(EventCol.DESCRIPTION, header.ResizeMode.Stretch)
        for col, width in ((EventCol.WHEN, 200), (EventCol.CATEGORY, 130),
                           (EventCol.TITLE, 280), (EventCol.ID, 50)):
            header.resizeSection(col, width)
        self.model.modelAboutToBeReset.connect(self._remember_current)
        self.model.modelReset.connect(self._restore_current)
        self.table.selectionModel().currentRowChanged.connect(self._current_changed)
        doc.eventsChanged.connect(self.refresh)
        doc.projectChanged.connect(self._display_changed)
        for changed in (doc.logChanged, doc.tasksChanged, doc.changed):
            changed.connect(self._show_details)  # names in mentions and links
        self._display_changed()
        self._clock.start()
        self.refresh()

    # ----- timeline, table or both ----------------------------------------- #

    def view(self) -> str:
        return self.switch.key()

    def show_view(self, which: str) -> None:
        """"timeline", "both" or "table"."""
        self.switch.set(which)
        self.timeline_pane.setVisible(which != "table")
        self.lower.setVisible(which != "timeline")
        if self.doc is not None:
            self._draw_timeline()
            self._current_changed()
        self.focus_view()

    def focus_view(self) -> None:
        (self.table if self.view() == "table" else self.timeline).setFocus()

    def toggle_orientation(self) -> None:
        above = self.split.orientation() == Qt.Orientation.Vertical
        self.split.setOrientation(Qt.Orientation.Horizontal if above else Qt.Orientation.Vertical)
        self.lower.setOrientation(Qt.Orientation.Vertical if above else Qt.Orientation.Horizontal)

    def _draw_timeline(self) -> None:
        if self.view() != "table":
            ids = self.proxy.visible_event_ids()
            self.timeline.set_events(self.doc, ids)
            used = {self.doc.events[i].category_id for i in ids}
            parts = [f'<span style="color: {c.color};">●</span>&nbsp;'
                     f'{html.escape(c.name)}'
                     for c in self.doc.ordered_event_categories() if c.id in used]
            if any(i in self._upcoming for i in ids):
                parts.append("○&nbsp;<i>Upcoming</i>")
            self.key.setText("&nbsp;&nbsp;&nbsp;".join(parts))

    def _current_changed(self, *_args) -> None:
        self.timeline.set_current(self.current_event())
        self._show_details()

    def _show_details(self, *_args) -> None:
        # While hidden there's nothing to keep up to date; `showEvent` catches up.
        if self.view() != "timeline" and self.isVisible():
            self.details.show_event(self.doc, self.current_event())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._show_details()

    def _activated_on_timeline(self, event_id: int) -> None:
        self.select_event(event_id)
        self.edit_current()

    def _display_changed(self) -> None:
        fill_gaps(self.gap_box, self.doc.project.event_gap_hours)
        width = self.doc.project.event_max_width
        fill_widths(self.width_box, width)
        if width != self._width:  # zoomed in, a new width wouldn't show
            self._width = width
            self.timeline.auto_fit = True
        for box in (self.zone_box, self.empty_zone_box):
            fill_zones(box, self.doc.project.event_time_zone)
        self.now_check.setChecked(self.doc.project.show_now)
        self._draw_timeline()

    # ----- display -------------------------------------------------------- #

    def set_popped(self, out: bool) -> None:
        self.pop_btn.setText("Put back" if out else "Pop out")
        self.pop_btn.setToolTip("Show the events in the main window again" if out else
                                "Move the events to their own window, to see them beside "
                                "the causes")
        self.image_act.setVisible(out)

    def refresh(self) -> None:
        doc = self.doc
        keep = self.category_filter.currentData()
        self.category_filter.clear()
        self.category_filter.addItem("All categories", None)
        for c in doc.ordered_event_categories():
            self.category_filter.addItem(theme.swatch(c.color), c.name, c.id)
        self.category_filter.setCurrentIndex(max(0, self.category_filter.findData(keep)))
        self._upcoming = {e for e in doc.events if doc.is_event_upcoming(e)}
        self._filter()

    def _filter(self, *_args) -> None:
        if self.proxy is None:
            return
        self.proxy.set_filter(self.search.text(), self.category_filter.currentData())
        total, shown = len(self.doc.events), self.proxy.rowCount()
        text = f"{total} event{'s' if total != 1 else ''}"
        if shown != total:
            text = f"{shown} of {text}"
        if self._upcoming:
            text += f" · {len(self._upcoming)} upcoming"
        self.summary.setText(text)
        self._draw_timeline()
        self._show_details()
        self._show_table(shown > 0, "No events match." if total else
                         "No events yet. Record what happened around the problem, and when: "
                         "incidents, changes, tests.")

    def _show_table(self, on: bool, message: str) -> None:
        self.split.setVisible(on)
        self.empty_box.setVisible(not on)
        self.empty_zone.setVisible(self.doc is not None and not self.doc.events)
        self.empty.setText(message)

    def check_upcoming(self) -> None:
        if self.doc and self._upcoming != {e for e in self.doc.events
                                           if self.doc.is_event_upcoming(e)}:
            self.model.reload()
            self.refresh()
        elif self.doc and self._upcoming and self.timeline.isVisible():
            self._draw_timeline()  # "now" has moved

    # ----- selection ------------------------------------------------------ #

    def current_event(self) -> int | None:
        index = self.table.currentIndex()
        return index.data(EventIdRole) if index.isValid() else None

    def select_event(self, event_id: int) -> None:
        """Select an event, dropping the filter if it hides it."""
        if event_id not in self.proxy.visible_event_ids():
            self.search.clear()
            self.category_filter.setCurrentIndex(0)
            self._filter()
        index = self.proxy.mapFromSource(self.model.index(self.model.row_for(event_id), 0))
        self.table.setCurrentIndex(index)
        self.table.scrollTo(index)

    def show_added(self, event_ids: list[int]) -> None:
        """Select the first, dropping the filter if it hides any of them."""
        visible = set(self.proxy.visible_event_ids())
        for event_id in (next((e for e in event_ids if e not in visible), None), event_ids[0]):
            if event_id is not None:
                self.select_event(event_id)

    def _remember_current(self) -> None:
        self._keep = self.current_event()

    def _restore_current(self) -> None:
        if self._keep in self.proxy.visible_event_ids():
            self.select_event(self._keep)

    # ----- actions -------------------------------------------------------- #

    def eventFilter(self, watched, event) -> bool:
        if watched is self.table and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.edit_current()
                return True
            if event.key() == Qt.Key.Key_Delete:
                self.delete_current()
                return True
        return super().eventFilter(watched, event)

    def add_event(self) -> None:
        event_id = open_event_editor(self.doc, None, self)
        if event_id is not None:
            self.select_event(event_id)
            self.focus_view()

    def edit_current(self) -> None:
        if (event_id := self.current_event()) is not None:
            open_event_editor(self.doc, event_id, self)

    def delete_current(self) -> None:
        if (event_id := self.current_event()) is None:
            return
        row = self.table.currentIndex().row()
        if confirm_delete_event(self.doc, event_id, self) and (n := self.proxy.rowCount()):
            self.table.setCurrentIndex(self.proxy.index(min(row, n - 1), 0))

    def context_menu(self) -> QMenu:
        """The menu for the current event."""
        event_id = self.current_event()
        menu = QMenu(self)
        menu.addAction("Edit…", self.edit_current)
        categories = menu.addMenu("Category")
        for c in self.doc.ordered_event_categories():
            current = c.id == self.doc.events[event_id].category_id
            act = categories.addAction(theme.swatch(c.color),
                                       c.name + ("  (current)" if current else ""))
            act.triggered.connect(lambda _=False, cid=c.id: self.doc.update_event(
                event_id, "Change event category", category_id=cid))
        menu.addSeparator()
        menu.addAction("Delete event…", self.delete_current)
        return menu

    def _context_menu(self, pos) -> None:
        if self.table.indexAt(pos).isValid():
            self.context_menu().exec(self.table.viewport().mapToGlobal(pos))

    def export_csv(self) -> None:
        from causes.export import write_events_csv
        from causes.export.naming import dated_filename

        folder = Path(self.doc.path).parent if self.doc.path else Path()
        suggested = folder / dated_filename(self.doc.project.name, ".csv", "events")
        path, _ = QFileDialog.getSaveFileName(self, "Export events", str(suggested),
                                              "CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            write_events_csv(self.doc, path, self.proxy.visible_event_ids())
        except OSError as exc:
            QMessageBox.warning(self, "Export events",
                                f"Couldn't write {path}:\n{exc}\n\nIs it open in another "
                                "program (e.g. Excel)?")


class EventsWindow(QMainWindow):
    """Holds the main window's `EventsPanel`, and its toolbar, while it's popped out."""

    closed = Signal()

    def __init__(self, panel: EventsPanel, undo, redo, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Events")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)  # it could hide the bar
        self.resize(1120, 680)
        self.addToolBar(panel.bar)
        self.setCentralWidget(panel)
        panel.bar.show()
        panel.show()
        # The main window's shortcuts don't reach another window.
        for seq, fn in (("Ctrl+Z", undo), ("Ctrl+Y", redo), ("Ctrl+0", panel.timeline.fit),
                        ("Ctrl+F", panel.search.setFocus), ("Escape", self.close),
                        ("Ctrl+Shift+B", panel.bulkAddRequested.emit),
                        ("Ctrl+Shift+E", panel.exportImageRequested.emit),
                        ("Ctrl+Shift+C", panel.copyImageRequested.emit),
                        *((f"Ctrl+{n}", lambda v=v: panel.show_view(v))
                          for n, v in enumerate(("timeline", "both", "table"), 1))):
            QShortcut(QKeySequence(seq), self, activated=fn)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self.closed.emit()
