"""*Bulk add…*: paste or type a list of causes, tasks or events and add them all at once.

The right side shows what would be added, as it would be added, while you type. Nothing is
saved until Add, and one undo takes the whole list out again.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QDate, QDateTime, QLocale, Qt, QTime, QTimer, QTimeZone
from PySide6.QtGui import QFontMetricsF, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from causes import theme
from causes.bulk_add import ORDERS, Line, read_causes, read_events, read_tasks
from causes.document import ProjectDocument
from causes.domain.tasks import default_state_id, done_state_id
from causes.event_time import to_local, wall_to_utc, zone_label
from causes.views.wheel_guard import no_wheel

LineRole = Qt.ItemDataRole.UserRole
PREVIEW_DELAY_MS = 120  # long lists take a moment to draw


def system_order() -> str:
    """How Windows writes a date like 03/04/2026."""
    fmt = QLocale.system().dateFormat(QLocale.FormatType.ShortFormat).lower()
    return "mdy" if fmt.find("m") < fmt.find("d") else "dmy"


def stored_time(line: Line, zone: str = "") -> str:
    w = line.when
    day, time = QDate(w.year, w.month, w.day), QTime(w.hour, w.minute)
    if line.utc:
        return QDateTime(day, time, QTimeZone(QTimeZone.Initialization.UTC)).toString(
            "yyyy-MM-ddTHH:mm:ss") + ".000Z"
    return wall_to_utc(day, time, zone)


class _ListEdit(QPlainTextEdit):
    """Tab and Shift+Tab move whole lines in and out, and a new line keeps the indent."""

    def keyPressEvent(self, event) -> None:
        cursor = self.textCursor()
        key = event.key()
        if key == Qt.Key.Key_Backtab:
            self._shift_lines(cursor, out=True)
        elif key == Qt.Key.Key_Tab and "\u2029" in cursor.selectedText():
            self._shift_lines(cursor, out=False)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                event.modifiers() in (Qt.KeyboardModifier.NoModifier,
                                      Qt.KeyboardModifier.KeypadModifier):
            before = self.document().findBlock(cursor.selectionStart())
            text = before.text()[:cursor.selectionStart() - before.position()]
            cursor.insertText("\n" + text[:len(text) - len(text.lstrip())])
            self.ensureCursorVisible()
        else:
            super().keyPressEvent(event)

    def _shift_lines(self, cursor: QTextCursor, out: bool) -> None:
        doc = self.document()
        block, end = doc.findBlock(cursor.selectionStart()), cursor.selectionEnd()
        last = doc.findBlock(end)
        if last != block and end == last.position():  # nothing on that line is selected
            last = last.previous()
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        for number in range(block.blockNumber(), last.blockNumber() + 1):
            line = doc.findBlockByNumber(number)
            edit.setPosition(line.position())
            if out:
                text = line.text()
                spaces = len(text[:4]) - len(text[:4].lstrip(" "))
                edit.setPosition(line.position() + (1 if text.startswith("\t") else spaces),
                                 QTextCursor.MoveMode.KeepAnchor)
                edit.removeSelectedText()
            elif line.text().strip():
                edit.insertText("\t")
        edit.endEditBlock()


class _Page(QWidget):
    """One kind of thing: its options, the text, and the preview."""

    noun = ("", "")
    hint = ""
    headers = ("Preview",)
    editor: type[QPlainTextEdit] = QPlainTextEdit

    def __init__(self, doc: ProjectDocument, changed: Callable[[], None]) -> None:
        super().__init__()
        self.doc = doc
        self._changed = changed
        self.lines: list[Line] = []
        layout = QVBoxLayout(self)
        self.options = QHBoxLayout()
        layout.addLayout(self.options)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.text = self.editor()
        self.text.setTabChangesFocus(self.editor is QPlainTextEdit)
        self.text.setPlaceholderText(self.hint)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setTabStopDistance(4 * QFontMetricsF(self.text.font()).horizontalAdvance(" "))
        split.addWidget(self.text)
        self.preview = QTreeWidget()
        self.preview.setHeaderLabels(self.headers)
        self.preview.setUniformRowHeights(True)
        self.preview.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.preview.itemClicked.connect(self._go_to_line)
        header = self.preview.header()
        header.setStretchLastSection(len(self.headers) > 1)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        split.addWidget(self.preview)
        split.setSizes([420, 460])
        layout.addWidget(split, 1)
        self._timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._timer.timeout.connect(self.refresh)
        self.text.textChanged.connect(self._typed)

    def _typed(self) -> None:
        self.lines = self.read(self.text.toPlainText())
        self._changed()
        self._timer.start()

    def _option(self, label: str, box: QWidget) -> None:
        name = QLabel(label)
        name.setBuddy(box)
        self.options.addWidget(name)
        self.options.addWidget(box)

    def reread(self, *_args) -> None:
        self._typed()
        self.refresh()

    def refresh(self) -> None:
        self._timer.stop()
        self.preview.clear()
        self.fill(self.lines)
        self.preview.expandAll()

    def item(self, line: Line, cells: list[str]) -> QTreeWidgetItem:
        item = QTreeWidgetItem(cells)
        item.setData(0, LineRole, line.number)
        for col, cell in enumerate(cells):
            item.setToolTip(col, cell if len(cell) > 40 else "")
        return item

    def error_item(self, line: Line) -> QTreeWidgetItem:
        return self.item(line, [f"⚠ Line {line.number + 1}", f"{line.error}: {line.title}"])

    def _go_to_line(self, item: QTreeWidgetItem) -> None:
        block = self.text.document().findBlockByNumber(item.data(0, LineRole))
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                            QTextCursor.MoveMode.KeepAnchor)
        self.text.setTextCursor(cursor)
        self.text.setFocus()

    # What each kind does.

    def read(self, text: str) -> list[Line]:
        raise NotImplementedError

    def fill(self, lines: list[Line]) -> None:
        raise NotImplementedError

    def add(self) -> list[int] | None:
        raise NotImplementedError


class _BoneBox(QComboBox):
    """Every bone, indented like the tree, after one choice that isn't a bone."""

    def __init__(self, doc: ProjectDocument, none: str, bone_id: int | None) -> None:
        super().__init__()
        self.addItem(none, None)
        for bid in doc.tree.walk():
            indent = "    " * (doc.tree.depth(bid) - 1)
            self.addItem(f"{indent}{doc.numbers[bid]} {doc.bone(bid).title}", bid)
        self.setCurrentIndex(max(0, self.findData(bone_id)) if bone_id is not None else 0)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(36)


class CausesPage(_Page):
    noun = ("cause", "causes")
    editor = _ListEdit
    hint = "One per line. Indent with Tab or spaces to add sub-causes:\n\n" \
           "Training gaps\n    No refresher course\n    New starters skip induction\n" \
           "Shift handover"

    def __init__(self, doc, changed, bone_id: int | None) -> None:
        super().__init__(doc, changed)
        self.parent_box = no_wheel(_BoneBox(doc, "Top level (new categories)", bone_id))
        self.parent_box.activated.connect(self.reread)
        self._option("Add under", self.parent_box)
        self.options.addStretch(1)

    def read(self, text):
        return read_causes(text)

    def fill(self, lines) -> None:
        parent = self.parent_box.currentData()
        base = "" if parent is None else f"{self.doc.numbers[parent]}."
        counts = [len(self.doc.tree.kids(parent))]
        numbers: list[str] = [base]
        items: list[QTreeWidgetItem] = []
        tops = []
        for line in lines:
            del counts[line.depth + 1:], numbers[line.depth + 1:], items[line.depth:]
            counts[-1] += 1
            number = f"{numbers[-1]}{counts[-1]}"
            item = self.item(line, [f"{number}  {line.title}"])
            items[-1].addChild(item) if items else tops.append(item)
            items.append(item)
            counts.append(0)
            numbers.append(f"{number}.")
        self.preview.addTopLevelItems(tops)

    def count_text(self) -> str:
        n = len(self.lines)
        if self.parent_box.currentData() is None:
            cats = sum(x.depth == 0 for x in self.lines)
            text = f"{cats} categor{'y' if cats == 1 else 'ies'}"
            n -= cats
            return text + (f" and {n} cause{'s' if n != 1 else ''}" if n else "")
        return f"{n} {self.noun[n != 1]}"

    def add(self):
        return self.doc.add_bones(self.parent_box.currentData(),
                                  [(x.depth, x.title) for x in self.lines])


class TasksPage(_Page):
    noun = ("task", "tasks")
    hint = "One per line. [x] marks a task as done:\n\nCall the vendor\n[x] Photograph the seal"

    def __init__(self, doc, changed, bone_id: int | None) -> None:
        super().__init__(doc, changed)
        self.bone_box = no_wheel(_BoneBox(doc, "Not linked", bone_id))
        self._option("Link to", self.bone_box)
        self.options.addStretch(1)

    def read(self, text):
        return read_tasks(text)

    def fill(self, lines) -> None:
        states = self.doc.task_states
        icons = {done: theme.state_icon(states.get(pick(states)))
                 for done, pick in ((False, default_state_id), (True, done_state_id))}
        rows = [self.item(line, [line.title]) for line in lines]
        for row, line in zip(rows, lines, strict=True):
            row.setIcon(0, icons[line.done])
        self.preview.addTopLevelItems(rows)

    def add(self):
        bone = self.bone_box.currentData()
        return self.doc.add_tasks([(x.title, x.done) for x in self.lines],
                                  [] if bone is None else [bone])


class EventsPage(_Page):
    noun = ("event", "events")
    hint = "One per line, as date: title, with a time if you have one:\n\n" \
           "2026-12-03 14:30: Pump 3 tripped\n2026-12-03 2:45 PM: Line stopped\n" \
           "Dec 4, 2026: Seal replaced"
    headers = ("When", "Event")

    def __init__(self, doc, changed) -> None:
        super().__init__(doc, changed)
        self.category = no_wheel(QComboBox())
        for c in doc.ordered_event_categories():
            self.category.addItem(theme.swatch(c.color), c.name, c.id)
        self.category.setCurrentIndex(
            self.category.findData(doc.repo.default_event_category_id()))
        self._option("Category", self.category)
        self.options.addSpacing(12)
        self.order = no_wheel(QComboBox())
        for key, label in ORDERS.items():
            self.order.addItem(label, key)
        self.order.setCurrentIndex(self.order.findData(system_order()))
        self.order.setToolTip("How to read dates like 03/04/2026. It starts as Windows has it.")
        self.order.activated.connect(self.reread)
        self._option("Read 03/04/2026 as", self.order)
        self.options.addSpacing(12)
        zone = zone_label(doc.project.event_time_zone) or "this computer's time zone"
        self.zone = theme.mark(QLabel(f"Times are in {zone}"), muted=True)
        self.options.addWidget(self.zone)
        self.options.addStretch(1)

    def read(self, text):
        return read_events(text, self.order.currentData())

    def fill(self, lines) -> None:
        rows = []
        for line in lines:
            if line.error:
                rows.append(self.error_item(line))
                continue
            zone = self.doc.project.event_time_zone
            shown = to_local(stored_time(line, zone), zone).toString("d MMM yyyy  HH:mm")
            row = self.item(line, [shown, line.title])
            if not line.timed:
                row.setToolTip(0, "No time given, so it's set to 00:00")
            rows.append(row)
        self.preview.addTopLevelItems(rows)

    def add(self):
        zone = self.doc.project.event_time_zone
        return self.doc.add_events([(x.title, stored_time(x, zone)) for x in self.lines],
                                   self.category.currentData())


class BulkAddDialog(QDialog):
    KINDS = ("causes", "tasks", "events")

    def __init__(self, doc: ProjectDocument, kind: str = "causes", bone_id: int | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.added: dict[str, list[int]] = {}
        self.setWindowTitle("Bulk add")
        self.resize(920, 560)
        layout = QVBoxLayout(self)
        self.causes = CausesPage(doc, self._update, bone_id)
        self.tasks = TasksPage(doc, self._update, bone_id)
        self.events = EventsPage(doc, self._update)
        self.pages = dict(zip(self.KINDS, (self.causes, self.tasks, self.events), strict=True))
        self.tabs = QTabWidget()
        for name, page in self.pages.items():
            self.tabs.addTab(page, name.capitalize())
        self.tabs.setCurrentWidget(self.pages[kind])
        layout.addWidget(self.tabs, 1)

        row = QHBoxLayout()
        self.summary = QLabel()
        theme.mark(self.summary, muted=True)
        row.addWidget(self.summary, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_btn = buttons.addButton("Add", QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setToolTip("Ctrl+Enter")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        layout.addLayout(row)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self, activated=self.accept)
        self.causes.parent_box.activated.connect(self._update)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._update()
        self.pages[kind].text.setFocus()

    @property
    def page(self) -> _Page:
        return self.tabs.currentWidget()

    def _tab_changed(self, _index: int) -> None:
        self._update()
        self.page.text.setFocus()

    def _update(self, *_args) -> None:
        page = self.page
        bad = sum(x.error is not None for x in page.lines)
        good = len(page.lines) - bad
        what = page.count_text() if isinstance(page, CausesPage) else \
            f"{good} {page.noun[good != 1]}"
        self.add_btn.setText(f"Add {what}" if good and not bad else "Add")
        self.add_btn.setEnabled(bool(good) and not bad)
        if bad:
            text = f"{bad} line{'s' if bad != 1 else ''} to fix or remove. " \
                   "Click one in the preview to go to it."
        elif page is self.events and (bare := sum(not x.timed for x in page.lines)):
            text = f"{bare} without a time, set to 00:00."
        else:
            text = "Undo takes the whole list out again." if good else ""
        self.summary.setText(text)

    def accept(self) -> None:
        if not self.add_btn.isEnabled():
            return
        page = self.page
        kind = self.KINDS[self.tabs.currentIndex()]
        ids = page.add()
        if ids is None:  # the main window's status bar says why
            self.summary.setText("⚠ Nothing was added.")
            return
        self.added.setdefault(kind, []).extend(ids)
        # Text waiting on another tab isn't thrown away.
        waiting = next((p for p in self.pages.values()
                        if p is not page and p.text.toPlainText().strip()), None)
        if waiting is None:
            super().accept()
            return
        page.text.clear()
        page.refresh()
        self.tabs.setCurrentWidget(waiting)
        self.summary.setText(f"Added {len(ids)} {page.noun[len(ids) != 1]}. This tab is next.")

    def reject(self) -> None:
        typed = any(p.text.toPlainText().strip() for p in self.pages.values())
        if not typed or QMessageBox.question(self, "Bulk add", "Discard what you typed?") == \
                QMessageBox.StandardButton.Yes:
            super().reject()
