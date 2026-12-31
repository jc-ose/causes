"""The Project tab of Definitions: what's stored for the project as a whole.

The diagram and event settings are also on the toolbars and the timeline; both show the same
values. Every change applies immediately and can be undone.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from causes import theme
from causes.document import ProjectDocument
from causes.layout import PRESETS
from causes.models.bone_tree_model import local_time
from causes.views.details_panel import _FocusOutPlainTextEdit
from causes.views.events import (
    choose_gap,
    choose_width,
    choose_zone,
    fill_gaps,
    fill_widths,
    fill_zones,
)
from causes.views.legend import LEGEND_POSITIONS
from causes.views.wheel_guard import no_wheel


class ProjectTab(QWidget):
    def __init__(self, doc: ProjectDocument, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setToolTip("Shown in the window's title, reports, exports and suggested file "
                              "names. The project file keeps its own name.")
        self.title.editingFinished.connect(self._save_title)
        form.addRow("Title", self.title)
        self.problem = _FocusOutPlainTextEdit(self._save_problem)
        self.problem.setPlaceholderText("The effect being investigated (shown in the head)")
        self.problem.setTabChangesFocus(True)
        self.problem.setMaximumHeight(76)
        self.problem.textChanged.connect(self._problem_typed)
        self._problem_dirty = False
        form.addRow("Problem", self.problem)
        layout.addLayout(form)

        diagram = QGroupBox("Diagram")
        diagram_form = QFormLayout(diagram)
        self.style_box = no_wheel(QComboBox())
        for name in PRESETS:
            self.style_box.addItem(name, name)
        self.style_box.activated.connect(
            lambda _i: self._set(style_preset=self.style_box.currentData()))
        diagram_form.addRow("Style", self.style_box)
        self.rollup = self._check("Level roll-up", "level_rollup",
                                  "Parents take the most severe level of their causes")
        self.status_dots = self._check("Status dots", "show_status",
                                       "Show each bone's status on the diagram")
        self.legend = self._check("Legend", "show_legend",
                                  "Show the legend on the diagram and in exports")
        for box in (self.rollup, self.status_dots, self.legend):
            diagram_form.addRow("", box)
        self.legend_pos = no_wheel(QComboBox())
        for key, label in LEGEND_POSITIONS:
            self.legend_pos.addItem(label, key)
        self.legend_pos.activated.connect(
            lambda _i: self._set(legend_position=self.legend_pos.currentData()))
        diagram_form.addRow("Legend position", self.legend_pos)

        events = QGroupBox("Events")
        events_form = QFormLayout(events)
        self.zone_box = no_wheel(QComboBox())
        self.zone_box.setToolTip("The time zone that event times are typed and shown in")
        self.zone_box.activated.connect(lambda _i: choose_zone(self.doc, self.zone_box, self))
        events_form.addRow("Time zone", self.zone_box)
        self.gap_box = no_wheel(QComboBox())
        self.gap_box.setToolTip("Stretches of the timeline without events that are longer than "
                                "this are drawn as a break")
        self.gap_box.activated.connect(lambda _i: choose_gap(self.doc, self.gap_box))
        events_form.addRow("Shorten gaps over", self.gap_box)
        self.width_box = no_wheel(QComboBox())
        self.width_box.setToolTip("How wide the timeline may be when everything is shown, and "
                                  "its width in exports")
        self.width_box.activated.connect(lambda _i: choose_width(self.doc, self.width_box, self))
        events_form.addRow("Max width", self.width_box)
        self.now_line = self._check("Now line", "show_now",
                                    "Mark the current time, when there are upcoming events")
        events_form.addRow("", self.now_line)

        groups = QHBoxLayout()
        groups.addWidget(diagram, 1)
        groups.addWidget(events, 1)
        layout.addLayout(groups)
        self.created = QLabel(f"Created {local_time(doc.project.created_at)}")
        theme.mark(self.created, muted=True)
        layout.addWidget(self.created)
        layout.addStretch(1)
        doc.projectChanged.connect(self.reload)
        self.reload()

    def _check(self, label: str, field: str, tip: str) -> QCheckBox:
        box = QCheckBox(label)
        box.setToolTip(tip)
        box.setProperty("field", field)
        box.clicked.connect(lambda on: self._set(**{field: on}))
        return box

    def reload(self) -> None:
        """Show the project's values, but leave text being typed alone."""
        p = self.doc.project
        if not self.title.isModified():
            self.title.setText(p.name)
        if not self._problem_dirty and self.problem.toPlainText() != p.problem_statement:
            self.problem.setPlainText(p.problem_statement)
            self._problem_dirty = False
        self.style_box.setCurrentIndex(self.style_box.findData(p.style_preset))
        for box in (self.rollup, self.status_dots, self.legend, self.now_line):
            box.setChecked(getattr(p, box.property("field")))
        self.legend_pos.setCurrentIndex(self.legend_pos.findData(p.legend_position))
        self.legend_pos.setEnabled(p.show_legend)
        fill_zones(self.zone_box, p.event_time_zone)
        fill_gaps(self.gap_box, p.event_gap_hours)
        fill_widths(self.width_box, p.event_max_width)

    def _set(self, **fields) -> None:
        if any(getattr(self.doc.project, k) != v for k, v in fields.items()):
            self.doc.set_project_fields(**fields)

    def _save_title(self) -> None:
        name = self.title.text().strip()
        self.title.setModified(False)
        if name:
            self._set(name=name)
        self.title.setText(self.doc.project.name)  # blank isn't accepted

    def _problem_typed(self) -> None:
        self._problem_dirty = True

    def _save_problem(self) -> None:
        if self._problem_dirty:
            self._problem_dirty = False
            # One line, as in the toolbar: the diagram wraps it to fit.
            self._set(problem_statement=" ".join(self.problem.toPlainText().split()))
            self.reload()

    def flush(self) -> None:
        """Save what's typed but not saved yet, when the window closes."""
        self._save_title()
        self._save_problem()
