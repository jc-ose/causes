"""Definitions: the project (UI-9), levels, statuses, task states and event categories
(FR-3.1 – 3.6, FR-3a.1 – 3a.3).

Every change applies immediately through the document (so it's undoable and
written through), and the diagram and legend update live behind the dialog.
"""

from __future__ import annotations

import json

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from causes import theme
from causes.document import ProjectDocument
from causes.domain import StatusRole
from causes.task_icons import ICONS, NEW_STATE_ICON
from causes.views.bone_tree_view import swatch
from causes.views.details_panel import DESCRIPTION_IDLE_MS, _FocusOutPlainTextEdit
from causes.views.project_tab import ProjectTab
from causes.views.wheel_guard import no_wheel

LEVEL_TEMPLATE_KEY = "templates/levels"

ROLE_LABELS = {
    StatusRole.NOT_STARTED: "Not started",
    StatusRole.ACTIVE: "Active (in progress)",
    StatusRole.BLOCKED: "Blocked",
    StatusRole.REVIEW: "In review",
    StatusRole.DONE: "Done (counts as complete)",
}


SYMBOL_SUGGESTIONS = "☐ ◐ ◔ ⊘ ⏸ ☑ ✔ ✖ ★ ?".split()
HINTS = {"level": "Top = most severe. Order drives level roll-up.",
         "status": "Order sets how statuses are listed.",
         "task_state": "Order sets the cycle order (Ctrl+Shift+Enter).",
         "event_category": "Order sets how categories are listed."}
LABELS = {"level": "level", "status": "status", "task_state": "task state",
          "event_category": "event category"}
USERS = {"level": "cause", "status": "cause", "task_state": "task", "event_category": "event"}


class _ChoiceTab(QWidget):
    """List + form editor for one kind of choice: a key of `LABELS`."""

    def __init__(self, doc: ProjectDocument, kind: str, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.kind = kind
        self.is_level = kind == "level"
        self.is_task_state = kind == "task_state"
        self.is_event_category = kind == "event_category"
        self.has_role = not (self.is_level or self.is_event_category)
        # document methods for this kind
        self._ops = {op: getattr(doc, f"{op}_{kind}")
                     for op in ("update", "move", "set_default", "delete")}

        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        hint = QLabel(HINTS[kind])
        theme.mark(hint, muted=True)
        hint.setWordWrap(True)
        left.addWidget(hint)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show_current)
        left.addWidget(self.list, 1)
        buttons = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.del_btn = QPushButton("Delete…")
        self.up_btn = QPushButton("▲")
        self.down_btn = QPushButton("▼")
        self.up_btn.setToolTip("Move up" + (" (more severe)" if self.is_level else ""))
        self.down_btn.setToolTip("Move down" + (" (less severe)" if self.is_level else ""))
        for b in (self.add_btn, self.del_btn, self.up_btn, self.down_btn):
            buttons.addWidget(b)
        left.addLayout(buttons)
        layout.addLayout(left, 1)

        form_host = QWidget()
        form = QFormLayout(form_host)
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._name_edited)
        form.addRow("Name", self.name)
        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        form.addRow("Color", self.color_btn)
        if self.is_task_state:
            self.icon = no_wheel(QComboBox())
            self.icon.setToolTip("Drawn as this state's checkbox, in its color")
            for name, label in ICONS.items():
                self.icon.addItem(label, name)
            self.icon.addItem("Text symbol", None)
            self.icon.activated.connect(self._icon_chosen)
            form.addRow("Icon", self.icon)
            self.symbol_edit = QLineEdit()
            self.symbol_edit.setMaxLength(2)
            self.symbol_edit.setFixedWidth(60)
            self.symbol_edit.setToolTip("The glyph drawn as this state's checkbox")
            self.symbol_edit.editingFinished.connect(self._symbol_edited)
            pick = QToolButton()
            pick.setText("…")
            pick.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            for glyph in SYMBOL_SUGGESTIONS:
                act = QAction(glyph, pick)
                act.triggered.connect(lambda _=False, g=glyph: self._set_symbol(g))
                pick.addAction(act)
            self.symbol_row = QWidget()
            symbol_row = QHBoxLayout(self.symbol_row)
            symbol_row.setContentsMargins(0, 0, 0, 0)
            symbol_row.addWidget(self.symbol_edit)
            symbol_row.addWidget(pick)
            symbol_row.addStretch(1)
            form.addRow("Symbol", self.symbol_row)
            self.form = form
        if self.is_level:
            self.definition = _FocusOutPlainTextEdit(self.flush)
            self.definition.setPlaceholderText("Shown in the legend and as a tooltip")
            self.definition.setMaximumHeight(90)
            self._def_dirty = False
            self._def_timer = QTimer(self, singleShot=True, interval=DESCRIPTION_IDLE_MS)
            self._def_timer.timeout.connect(self.flush)
            self.definition.textChanged.connect(self._definition_typed)
            form.addRow("Definition", self.definition)
            self.eliminated = QCheckBox("Means “eliminated” (drawn dimmed and struck through)")
            self.eliminated.toggled.connect(self._eliminated_toggled)
            form.addRow("", self.eliminated)
        if self.has_role:
            self.role = no_wheel(QComboBox())
            for role, label in ROLE_LABELS.items():
                self.role.addItem(label, role)
            self.role.setToolTip("What this means for progress summaries" if not
                                 self.is_task_state else
                                 "“Done” states count as complete; clicking a checkbox "
                                 "toggles between the default and the first done state")
            self.role.activated.connect(self._role_chosen)
            form.addRow("Meaning", self.role)
        self.default_box = QCheckBox(f"Default for new {USERS[kind]}s")
        self.default_box.toggled.connect(self._default_toggled)
        form.addRow("", self.default_box)
        self.usage = QLabel()
        theme.mark(self.usage, muted=True)
        form.addRow("", self.usage)
        layout.addWidget(form_host, 1)

        self.add_btn.clicked.connect(self._add)
        self.del_btn.clicked.connect(self._delete)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(+1))
        self._shown_id: int | None = None  # the choice whose fields are on screen
        doc.choicesChanged.connect(self.reload)
        self.reload()

    # ----- data helpers --------------------------------------------------- #

    def _choices(self):
        if self.is_task_state:
            return self.doc.ordered_task_states()
        if self.is_event_category:
            return self.doc.ordered_event_categories()
        return self.doc.ordered_levels() if self.is_level else self.doc.ordered_statuses()

    def _current(self):
        choices = self._choices()
        row = self.list.currentRow()
        return choices[row] if 0 <= row < len(choices) else None

    def _usage_count(self, choice_id: int) -> int:
        if self.is_task_state:
            return sum(1 for t in self.doc.tasks.values() if t.state_id == choice_id)
        if self.is_event_category:
            return sum(1 for e in self.doc.events.values() if e.category_id == choice_id)
        attr = "level_id" if self.is_level else "status_id"
        return sum(1 for b in self.doc.tree.bones.values() if getattr(b, attr) == choice_id)

    # ----- display -------------------------------------------------------- #

    def reload(self) -> None:
        current = self._current()
        keep_id = current.id if current else None
        self.list.blockSignals(True)
        self.list.clear()
        for ch in self._choices():
            text = ch.name + ("   (default)" if ch.is_default else "")
            icon = theme.state_icon(ch) if self.is_task_state else swatch(ch.color, 14)
            item = QListWidgetItem(icon, text)
            item.setData(Qt.ItemDataRole.UserRole, ch.id)
            self.list.addItem(item)
        ids = [c.id for c in self._choices()]
        self.list.setCurrentRow(ids.index(keep_id) if keep_id in ids else 0)
        self.list.blockSignals(False)
        self._show_current()

    def _show_current(self, *_args) -> None:
        self.flush()  # don't lose a definition being typed when switching rows
        ch = self._current()
        for w in (self.name, self.color_btn, self.default_box, self.del_btn):
            w.setEnabled(ch is not None)
        if ch is None:
            return
        row = self.list.currentRow()
        self.up_btn.setEnabled(row > 0)
        self.down_btn.setEnabled(row < self.list.count() - 1)
        switched = ch.id != self._shown_id
        self._shown_id = ch.id
        # Every save reloads this form. Leave text being typed alone: rewriting it would
        # drop the edit or send the cursor back to the start.
        if switched or not self.name.isModified():
            self.name.setText(ch.name)
        self.color_btn.setText(ch.color)
        self.color_btn.setIcon(swatch(ch.color, 14))
        self.default_box.blockSignals(True)
        self.default_box.setChecked(ch.is_default)
        self.default_box.setEnabled(not ch.is_default)  # pick another to change the default
        self.default_box.blockSignals(False)
        if self.is_level:
            self.definition.blockSignals(True)
            # When switching, always reset: it also clears the box's own undo history.
            if switched or self.definition.toPlainText() != ch.definition:
                self.definition.setPlainText(ch.definition)
            self.definition.blockSignals(False)
            self._def_dirty = False
            self.eliminated.blockSignals(True)
            self.eliminated.setChecked(ch.eliminated)
            self.eliminated.blockSignals(False)
        if self.has_role:
            self.role.setCurrentIndex(self.role.findData(ch.role))
        if self.is_task_state:
            if switched or not self.symbol_edit.isModified():
                self.symbol_edit.setText(ch.symbol)
            for i, name in enumerate(ICONS):
                self.icon.setItemIcon(i, theme.task_icon(name, ch.color))
            self.icon.setItemIcon(len(ICONS), theme.glyph_icon(ch.symbol, ch.color))
            shown = ch.icon if ch.icon in ICONS else None
            self.icon.setCurrentIndex(self.icon.findData(shown) if shown else len(ICONS))
            self.form.setRowVisible(self.symbol_row, shown is None)
        n = self._usage_count(ch.id)
        noun = USERS[self.kind]
        self.usage.setText(f"Used by {n} {noun}{'s' if n != 1 else ''}"
                           + (" (directly)" if self.is_level else ""))

    # ----- edits ---------------------------------------------------------- #

    def _update(self, **fields) -> None:
        ch = self._current()
        if ch is None:
            return
        if not self._ops["update"](ch.id, **fields):
            self._show_current()  # rejected (e.g. last done state): show the real value

    def _icon_chosen(self, _index: int) -> None:
        ch = self._current()
        icon = self.icon.currentData()
        if ch and icon != ch.icon:
            self._update(icon=icon)

    def _symbol_edited(self) -> None:
        self._set_symbol(self.symbol_edit.text())

    def _set_symbol(self, symbol: str) -> None:
        ch = self._current()
        self.symbol_edit.setModified(False)
        symbol = symbol.strip()
        if ch and symbol and symbol != ch.symbol:
            self._update(symbol=symbol)
        elif ch:
            self.symbol_edit.setText(ch.symbol)

    def _name_edited(self) -> None:
        ch = self._current()
        text = self.name.text().strip()
        self.name.setModified(False)
        if ch and text and text != ch.name:
            self._update(name=text)
        elif ch:
            self.name.setText(ch.name)  # blank or unchanged: show the stored name

    def _pick_color(self) -> None:
        ch = self._current()
        if ch is None:
            return
        color = QColorDialog.getColor(QColor(ch.color), self, f"Color for {ch.name}")
        if color.isValid() and color.name() != ch.color:
            self._update(color=color.name())

    def _definition_edited(self) -> None:
        # Save to the level whose definition is on screen, which may no longer be the
        # current row (this runs after the list selection has already moved).
        level = self.doc.levels.get(self._shown_id)
        text = self.definition.toPlainText()
        self._def_dirty = False
        if level and text != level.definition:
            self.doc.update_level(level.id, definition=text)

    def _definition_typed(self) -> None:
        self._def_dirty = True
        self._def_timer.start()

    def flush(self) -> None:
        """Save a typed-but-unsaved definition (pause, focus-out, or dialog close)."""
        if self.is_level and self._def_dirty:
            self._def_timer.stop()
            self._definition_edited()

    def _eliminated_toggled(self, on: bool) -> None:
        self._update(eliminated=on)

    def _role_chosen(self, _index: int) -> None:
        ch = self._current()
        role = self.role.currentData()
        if ch and role != ch.role:
            self._update(role=role)

    def _default_toggled(self, on: bool) -> None:
        ch = self._current()
        if ch and on:
            self._ops["set_default"](ch.id)

    def _add(self) -> None:
        label = LABELS[self.kind]
        name, ok = QInputDialog.getText(self, f"Add {label}", f"Name of the new {label}:")
        if not ok or not name.strip():
            return
        row = self.list.currentRow()
        index = row + 1 if row >= 0 else None
        if self.is_level:
            self.doc.add_level(name.strip(), "#607d8b", index=index)
        elif self.is_task_state:
            self.doc.add_task_state(name.strip(), "#607d8b", "◔", StatusRole.ACTIVE,
                                    index=index, icon=NEW_STATE_ICON)
        elif self.is_event_category:
            self.doc.add_event_category(name.strip(), "#607d8b", index=index)
        else:
            self.doc.add_status(name.strip(), "#607d8b", StatusRole.ACTIVE, index=index)
        self.list.setCurrentRow(index if index is not None else self.list.count() - 1)

    def _delete(self) -> None:
        ch = self._current()
        if ch is None:
            return
        others = [c for c in self._choices() if c.id != ch.id]
        if not others:
            QMessageBox.information(self, "Can't delete", "At least one must remain.")
            return
        n = self._usage_count(ch.id)
        target = others[0]
        if n:  # FR-3.4 / FR-3a.3: reassign bones (or tasks) that use it
            noun = USERS[self.kind]
            names = [c.name for c in others]
            choice, ok = QInputDialog.getItem(
                self, f"Reassign {noun}s",
                f"{n} {noun}{'s use' if n != 1 else ' uses'} “{ch.name}”. Move them to:",
                names, 0, False)
            if not ok:
                return
            target = others[names.index(choice)]
        elif QMessageBox.question(self, "Delete", f"Delete “{ch.name}”?") != \
                QMessageBox.StandardButton.Yes:
            return
        self._ops["delete"](ch.id, target.id)

    def _move(self, delta: int) -> None:
        ch = self._current()
        if ch is None:
            return
        row = self.list.currentRow() + delta
        self._ops["move"](ch.id, row)
        self.list.setCurrentRow(row)


class ChoicesDialog(QDialog):
    def __init__(self, doc: ProjectDocument, settings: QSettings | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.settings = settings
        self.setWindowTitle("Definitions")
        self.resize(720, 460)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.project_tab = ProjectTab(doc)
        self.tabs.addTab(self.project_tab, "Project")
        self.levels_tab = _ChoiceTab(doc, "level")
        self.status_tab = _ChoiceTab(doc, "status")
        self.tabs.addTab(self.levels_tab, "Levels")
        self.tabs.addTab(self.status_tab, "Statuses")
        self.task_states_tab = _ChoiceTab(doc, "task_state")
        self.tabs.addTab(self.task_states_tab, "Task states")
        self.event_categories_tab = _ChoiceTab(doc, "event_category")
        self.tabs.addTab(self.event_categories_tab, "Event categories")
        layout.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        self.template_btn = QPushButton("Use these levels for new projects")
        self.template_btn.setToolTip("Save this level set as the starting point for projects "
                                     "you create from now on")
        self.template_btn.clicked.connect(self.save_template)
        self.template_btn.setEnabled(settings is not None)
        bottom.addWidget(self.template_btn)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._tab_changed()
        bottom.addStretch(1)
        note = QLabel("Changes apply immediately and can be undone (Ctrl+Z).")
        theme.mark(note, muted=True)
        bottom.addWidget(note)
        # The main window's undo shortcuts don't reach a modal dialog; add our own.
        for seq, fn in ((QKeySequence.StandardKey.Undo, doc.undo_stack.undo),
                        (QKeySequence.StandardKey.Redo, doc.undo_stack.redo),
                        (QKeySequence("Ctrl+Y"), doc.undo_stack.redo)):
            QShortcut(seq, self, activated=fn)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        # Enter commits a text field; it must not also press Add, a color or Close.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _tab_changed(self, *_args) -> None:
        self.template_btn.setVisible(self.tabs.currentWidget() is not self.project_tab)

    def save_template(self) -> None:
        if self.settings is None:
            return
        self.levels_tab.flush()
        self.settings.setValue(LEVEL_TEMPLATE_KEY, json.dumps(self.doc.repo.level_template()))
        self.template_btn.setText("Saved ✓  — new projects will start with these levels")

    def done(self, result: int) -> None:
        self.project_tab.flush()
        self.levels_tab.flush()
        super().done(result)


def saved_level_template(settings: QSettings) -> list[dict] | None:
    raw = settings.value(LEVEL_TEMPLATE_KEY)
    if not raw:
        return None
    try:
        levels = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return levels if isinstance(levels, list) and levels else None
