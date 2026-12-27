"""Events: the noteworthy things that happened around the problem.

* `EventsPanel` — the events, as a table or a timeline that share a selection. It
  fills the main window's top pane in place of the diagram, or sits in an `EventsWindow`
  when popped out.
* `EventEditor` — add or edit one event. Nothing is saved until Save, so a new event
  never exists with a made-up time.
* `pick_event` / `open_event_editor` — used by evidence entries that mention events.
"""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QDate, QDateTime, QEvent, QSize, Qt, QTime, QTimer, QTimeZone, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fishy import theme
from fishy.document import ProjectDocument
from fishy.event_time import DISPLAY, event_time, to_local, to_utc
from fishy.markdown_render import EventLabel, summary_line
from fishy.models.bone_tree_model import local_time
from fishy.models.event_table_model import (
    EventCol,
    EventFilterProxy,
    EventIdRole,
    EventTableModel,
)
from fishy.views.date_input import typed_dates
from fishy.views.event_timeline import EventTimelineView
from fishy.views.wheel_guard import no_wheel

UPCOMING_CHECK_MS = 15_000
GAPS = {0: "Never", 1: "1 hour", 6: "6 hours", 24: "1 day", 72: "3 days", 168: "1 week",
        720: "1 month"}


def event_label_fn(doc: ProjectDocument) -> EventLabel:
    """Event id → what a rendered ``[[event:N]]`` shows (None once deleted)."""

    def label(event_id: int) -> str | None:
        event = doc.events.get(event_id)
        return f"{event.title} ({event_time(event.happened_at)})" if event else None

    return label


def pick_event(doc: ProjectDocument, parent: QWidget | None) -> int | None:
    """Let the user choose an event, oldest first; None if cancelled."""
    from fishy.views.tasks import _PickerDialog

    if not doc.events:
        QMessageBox.information(parent, "Link event",
                                "There are no events yet. Add them in the Events view, above "
                                "the bone table.")
        return None
    items = [(f"{event_time(e.happened_at)}  {doc.event_category(e.id).name}: {e.title}", e.id,
              theme.swatch(doc.event_category(e.id).color))
             for e in doc.events.values()]
    dlg = _PickerDialog("Choose an event", items, parent)
    return dlg.chosen() if dlg.exec() == QDialog.DialogCode.Accepted else None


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


# =========================================================================== #
# Editor
# =========================================================================== #


class EventEditor(QDialog):
    """Add (`event_id` None) or edit one event, saved as a single undo step."""

    openEntry = Signal(int, int)  # bone id, entry id

    def __init__(self, doc: ProjectDocument, event_id: int | None = None, parent=None) -> None:
        from fishy.views.evidence import make_markdown_view  # it imports this module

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
        self.when = typed_dates(no_wheel(QDateTimeEdit()))
        # Shows a local clock, but without a zone: Qt would jump if a time that the clocks
        # skip in spring were passed through while typing.
        self.when.setTimeZone(QTimeZone(QTimeZone.Initialization.UTC))
        self.when.setDisplayFormat(DISPLAY)
        self.when.setCalendarPopup(True)
        self.when.setDateRange(QDate(1900, 1, 1), QDate(2999, 12, 31))
        shown = to_local(event.happened_at) if event else QDateTime.currentDateTime()
        self.when.setDate(shown.date())
        self.when.setTime(QTime(shown.time().hour(), shown.time().minute()))
        self.when.setToolTip("Local date and time. It can be in the future.")
        form.addRow("When", self.when)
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
            users = doc.repo.users()
            by, last = (users[u].display_name if u in users else "?"
                        for u in (event.created_by, event.updated_by))
            stamps = QLabel(f"Created {local_time(event.created_at)} by {by} · "
                            f"Updated {local_time(event.updated_at)} by {last}")
            theme.mark(stamps, muted=True, small=True)
            layout.addWidget(stamps)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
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
        from fishy.views.evidence import bone_label_fn
        from fishy.views.tasks import task_info_fn

        label, tasks = bone_label_fn(self.doc), task_info_fn(self.doc)
        for e in self.doc.entries_referencing_event(self.event_id):
            text = e.title or summary_line(e.body_md, label, task_label=tasks,
                                           event_label=event_label_fn(self.doc))
            item = QListWidgetItem(f"{label(e.bone_id)} — {text or '(entry)'}")
            item.setData(Qt.ItemDataRole.UserRole, (e.bone_id, e.id))
            self.refs.addItem(item)

    def _values(self) -> dict:
        return dict(title=self.title.text().strip(), happened_at=to_utc(self.when.dateTime()),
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

    def _ref_chosen(self, item: QListWidgetItem) -> None:
        if self._may_leave("Discard your changes and go to that entry?"):
            target = item.data(Qt.ItemDataRole.UserRole)
            super().reject()
            self.openEntry.emit(*target)


def open_event_editor(doc: ProjectDocument, event_id: int | None,
                      parent: QWidget | None) -> int | None:
    """Add or edit an event. Returns its id if saved."""
    from fishy.views.tasks import main_window_of

    if event_id is not None and event_id not in doc.events:
        return None
    window = parent.window() if parent else None
    editor = EventEditor(doc, event_id, window)
    main = main_window_of(parent)
    if main is None or (window is not None and window.isModal()):
        editor.refs.setEnabled(False)  # e.g. opened from an entry that's being written
    else:
        def go_to(bone_id: int, entry_id: int) -> None:
            main.open_entry(bone_id, entry_id)
            main.raise_()  # it may be behind the popped-out events
            main.activateWindow()

        editor.openEntry.connect(go_to)
    try:
        return editor.event_id if editor.exec() == QDialog.DialogCode.Accepted else None
    finally:
        editor.deleteLater()


# =========================================================================== #
# Table
# =========================================================================== #


class EventsPanel(QWidget):
    """Every event in the project, as a table or a timeline: filterable, editable."""

    popOutRequested = Signal()  # or back in, when it's in its own window
    viewChanged = Signal()  # table or timeline

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.doc: ProjectDocument | None = None
        self.model: EventTableModel | None = None
        self.proxy: EventFilterProxy | None = None
        self._keep: int | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 4)
        self.bar = QWidget()  # placed by whoever shows the panel
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
        self.view_group = QButtonGroup(self)
        self.view_buttons = {}
        for key, label in (("table", "Table"), ("timeline", "Timeline")):
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            theme.mark(button, switch=True)
            button.clicked.connect(lambda _=False, k=key: self.show_view(k))
            self.view_group.addButton(button)
            self.view_buttons[key] = button
            bar.addWidget(button)
        self.view_buttons["timeline"].setToolTip(
            "The events along a time axis. Wheel to zoom, drag to move, "
            "←/→ for the previous or next event")
        self.search = QLineEdit()
        self.search.setMinimumWidth(80)
        self.search.setPlaceholderText("Search title, description")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search, 1)
        self.category_filter = no_wheel(QComboBox())
        self.category_filter.setMinimumWidth(110)
        self.category_filter.activated.connect(self._filter)
        bar.addWidget(self.category_filter)
        self.summary = QLabel()
        theme.mark(self.summary, muted=True)
        bar.addWidget(self.summary)
        self.add_btn = QPushButton("+ Event")
        self.add_btn.clicked.connect(self.add_event)
        bar.addWidget(self.add_btn)
        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.setToolTip("The events shown, in this order")
        self.export_btn.clicked.connect(self.export_csv)
        bar.addWidget(self.export_btn)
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
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self._build_timeline())
        self.view_buttons["table"].setChecked(True)
        layout.addWidget(self.stack, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.mark(self.empty, muted=True)
        layout.addWidget(self.empty, 1)

        # An upcoming event stops being one when its time passes, with nobody editing.
        self._upcoming: set[int] = set()
        self._clock = QTimer(self, interval=UPCOMING_CHECK_MS)
        self._clock.timeout.connect(self.check_upcoming)

    def _build_timeline(self) -> QWidget:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        self.key = QLabel()  # the category key
        self.key.setTextFormat(Qt.TextFormat.RichText)
        self.key.setMinimumWidth(1)  # may be cut off rather than widen the window
        row.addWidget(self.key, 1)
        row.addWidget(QLabel("Shorten gaps over"))
        self.gap_box = no_wheel(QComboBox())
        self.gap_box.setToolTip("Stretches without events that are longer than this are "
                                "drawn as a break. Saved with the project.")
        self.gap_box.activated.connect(self._gap_chosen)
        row.addWidget(self.gap_box)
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
        doc.projectChanged.connect(self._gap_changed)
        self._gap_changed()
        self._clock.start()
        self.refresh()

    # ----- table or timeline ---------------------------------------------- #

    def view(self) -> str:
        return "timeline" if self.stack.currentIndex() == 1 else "table"

    def show_view(self, which: str) -> None:
        self.stack.setCurrentIndex(1 if which == "timeline" else 0)
        self.view_buttons[which].setChecked(True)
        self.export_btn.setVisible(which == "table")  # it's for the rows of the table
        if which == "timeline" and self.doc is not None:
            self._draw_timeline()
            self.timeline.set_current(self.current_event())
        self.focus_view()
        self.viewChanged.emit()

    def focus_view(self) -> None:
        (self.timeline if self.view() == "timeline" else self.table).setFocus()

    def _draw_timeline(self) -> None:
        if self.view() == "timeline":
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

    def _activated_on_timeline(self, event_id: int) -> None:
        self.select_event(event_id)
        self.edit_current()

    def _gap_chosen(self, _index: int) -> None:
        hours = self.gap_box.currentData()
        if hours != self.doc.project.event_gap_hours:
            self.doc.set_project_fields(event_gap_hours=hours)

    def _gap_changed(self) -> None:
        hours = self.doc.project.event_gap_hours
        self.gap_box.clear()
        for choice, label in GAPS.items():
            self.gap_box.addItem(label, choice)
        if hours not in GAPS:
            self.gap_box.addItem(f"{hours} hours", hours)
        self.gap_box.setCurrentIndex(self.gap_box.findData(hours))
        if self.view() == "timeline":
            self.timeline.relayout()

    # ----- display -------------------------------------------------------- #

    def set_popped(self, out: bool) -> None:
        self.pop_btn.setText("Put back" if out else "Pop out")
        self.pop_btn.setToolTip("Show the events in the main window again" if out else
                                "Move the events to their own window, beside the diagram")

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
        self._show_table(shown > 0, "No events match." if total else
                         "No events yet. Record what happened around the problem, and when: "
                         "incidents, changes, tests.")

    def _show_table(self, on: bool, message: str) -> None:
        self.stack.setVisible(on)
        self.empty.setVisible(not on)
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
        from fishy.export import write_events_csv
        from fishy.export.naming import dated_filename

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


class EventsWindow(QDialog):
    """Holds the main window's `EventsPanel` while it's popped out."""

    def __init__(self, panel: EventsPanel, undo, redo, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Events")
        self.resize(1000, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(panel.bar)
        layout.addWidget(panel, 1)
        panel.bar.show()
        panel.show()
        # The main window's shortcuts don't reach another window.
        for seq, fn in ((QKeySequence("Ctrl+Z"), undo), (QKeySequence("Ctrl+Y"), redo),
                        (QKeySequence("Ctrl+0"), panel.timeline.fit)):
            QShortcut(seq, self, activated=fn)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
