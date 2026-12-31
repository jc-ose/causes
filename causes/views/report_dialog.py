"""Full report window (FR-8.8): formats, sections and how much detail.

Choices are remembered on this computer, except the title, which starts as the project name.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from causes import theme
from causes.document import ProjectDocument
from causes.export.diagram import PAGE_SIZES, default_options
from causes.export.naming import dated_filename
from causes.export.report import (
    EVENTS_BY,
    EVIDENCE,
    PERIODS,
    SECTIONS,
    ReportOptions,
    build_report,
)
from causes.export.report_html import write_report_html
from causes.export.report_pdf import write_report_pdf
from causes.layout import MeasureFn
from causes.views.evidence import ORDER_KEY
from causes.views.wheel_guard import no_wheel

FORMATS = (("html", "HTML (web page)"), ("pdf", "PDF"))
FILTERS = {"html": "Web page (*.html)", "pdf": "PDF document (*.pdf)"}


class ReportDialog(QDialog):
    def __init__(self, doc: ProjectDocument, measure: MeasureFn,
                 settings: QSettings | None = None, project_path: str | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Full report")
        self.doc, self.measure, self.settings = doc, measure, settings
        self.project_path = project_path
        self.written: list[str] = []
        base = default_options(doc)
        self.author = base.author

        fmt_box = QGroupBox("Format")
        fmt_row = QHBoxLayout(fmt_box)
        self.formats = {key: self._check(label, f"format_{key}", key == "pdf")
                        for key, label in FORMATS}
        for box in self.formats.values():
            fmt_row.addWidget(box)
        fmt_row.addSpacing(16)
        self.page_label = QLabel("Page size")
        self.page = no_wheel(QComboBox())
        self.page.addItems(list(PAGE_SIZES))
        self.page.setCurrentText(str(self._get("page", "Letter")))
        fmt_row.addWidget(self.page_label)
        fmt_row.addWidget(self.page)
        fmt_row.addStretch(1)

        front = QGroupBox("Front page")
        form = QFormLayout(front)
        self.title_edit = QLineEdit(base.title)
        self.title_edit.setPlaceholderText("Project name")
        form.addRow("Title", self.title_edit)
        self.show_date = self._check("Date", "show_date", True)
        self.show_author = self._check(
            f"Author ({self.author})" if self.author else "Author", "show_author", True)
        row = QHBoxLayout()
        row.addWidget(self.show_date)
        row.addWidget(self.show_author)
        row.addStretch(1)
        form.addRow("", row)

        content = QGroupBox("Sections")
        column = QVBoxLayout(content)
        self.sections = {key: self._check(title, f"section_{key}", True)
                         for key, title in SECTIONS}
        self.period = no_wheel(QComboBox())
        self.period.setToolTip("How far back the activity goes")
        for key, label in PERIODS:
            self.period.addItem(label, key)
        self.period.setCurrentIndex(max(0, self.period.findData(
            str(self._get("period", "week")))))
        for key, box in self.sections.items():
            row = QHBoxLayout()
            row.addWidget(box)
            if key == "activity":
                row.addWidget(self.period)
            row.addStretch(1)
            column.addLayout(row)

        self.detail = QGroupBox("Progress per bone")
        detail_form = QFormLayout(self.detail)
        self.evidence = no_wheel(QComboBox())
        for key, label in EVIDENCE:
            self.evidence.addItem(label, key)
        self.evidence.setCurrentIndex(max(0, self.evidence.findData(
            str(self._get("evidence", "full")))))
        detail_form.addRow("Evidence", self.evidence)
        self.images = self._check("Images", "images", True)
        self.ruled_out = self._check("Ruled-out causes", "ruled_out", True)
        names = [lv.name for lv in doc.ordered_levels() if lv.eliminated]
        self.ruled_out.setToolTip(
            f"Causes at the level {' or '.join(names)}. The fishbone always shows them." if names
            else "This project has no level for causes that were ruled out.")
        self.without_evidence = self._check("Causes with no evidence", "without_evidence", True)
        for box in (self.images, self.ruled_out, self.without_evidence):
            detail_form.addRow("", box)

        self.other = QGroupBox("Other Options")
        other_form = QFormLayout(self.other)
        self.events_by = no_wheel(QComboBox())
        for key, label in EVENTS_BY:
            self.events_by.addItem(label, key)
        self.events_by.setCurrentIndex(max(0, self.events_by.findData(
            str(self._get("events_by", "event")))))
        self.events_by.setToolTip("Event Date: when it happened, as in the Activity window.\n"
                                  "Creation Date: when it was entered in Causes.")
        other_form.addRow("Report events in recent activity by:", self.events_by)

        self.hint = theme.mark(QLabel(), muted=True)
        buttons = QDialogButtonBox()
        self.export_btn = QPushButton("Export…")
        self.export_btn.setDefault(True)
        buttons.addButton(self.export_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        self.export_btn.clicked.connect(lambda: self.export())

        body = QHBoxLayout()
        body.addWidget(content)
        body.addWidget(self.detail, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(fmt_box)
        layout.addWidget(front)
        layout.addLayout(body)
        layout.addWidget(self.other)
        layout.addWidget(self.hint)
        layout.addWidget(buttons)
        for box in (*self.formats.values(), *self.sections.values()):
            box.toggled.connect(self._update)
        self.evidence.currentIndexChanged.connect(self._update)
        self._update()

    # ----- settings --------------------------------------------------------- #

    def _get(self, key: str, default):
        return self.settings.value(f"report/{key}", default) if self.settings else default

    def _check(self, label: str, key: str, default: bool) -> QCheckBox:
        box = QCheckBox(label)
        box.setChecked(str(self._get(key, default)).lower() == "true")
        box.setProperty("key", key)
        return box

    def _save_settings(self) -> None:
        if not self.settings:
            return
        for box in self.findChildren(QCheckBox):
            self.settings.setValue(f"report/{box.property('key')}", box.isChecked())
        self.settings.setValue("report/period", self.period.currentData())
        self.settings.setValue("report/events_by", self.events_by.currentData())
        self.settings.setValue("report/evidence", self.evidence.currentData())
        self.settings.setValue("report/page", self.page.currentText())

    # ----- state ------------------------------------------------------------ #

    def chosen_formats(self) -> list[str]:
        return [key for key, box in self.formats.items() if box.isChecked()]

    def options(self) -> ReportOptions:
        order = self.settings.value(ORDER_KEY, "manual") if self.settings else "manual"
        return ReportOptions(
            title=self.title_edit.text().strip(),
            author=self.author if self.show_author.isChecked() else "",
            show_date=self.show_date.isChecked(),
            sections=frozenset(k for k, box in self.sections.items() if box.isChecked()),
            period=self.period.currentData(), events_by=self.events_by.currentData(),
            evidence=self.evidence.currentData(), by_date=order != "manual",
            images=self.images.isChecked(), ruled_out=self.ruled_out.isChecked(),
            without_evidence=self.without_evidence.isChecked())

    def _update(self, *_args) -> None:
        self.detail.setEnabled(self.sections["progress"].isChecked())
        for w in (self.period, self.other):
            w.setEnabled(self.sections["activity"].isChecked())
        self.images.setEnabled(self.evidence.currentData() == "full")
        for w in (self.page_label, self.page):
            w.setEnabled(self.formats["pdf"].isChecked())
        missing = ("Choose HTML, PDF or both." if not self.chosen_formats() else
                   "Choose at least one section." if not self.options().sections else "")
        self.hint.setText(missing)
        self.export_btn.setEnabled(not missing)

    # ----- export ------------------------------------------------------------ #

    def suggested_path(self) -> str:
        folder = (self.settings.value("export/folder", "") if self.settings else "") or (
            str(Path(self.project_path).parent) if self.project_path else "")
        name = dated_filename(self.doc.project.name, f".{self.chosen_formats()[0]}", "report")
        return str(Path(folder) / name) if folder else name

    def _paths(self, path: str | None) -> dict[str, str] | None:
        """Where each format goes. With both, they get the same name."""
        formats = self.chosen_formats()
        asked = not path
        if asked:
            path, _ = QFileDialog.getSaveFileName(
                self, "Export report" if len(formats) == 1 else
                "Export report (the PDF is saved beside the web page)",
                self.suggested_path(), FILTERS[formats[0]])
            if not path:
                return None
        stem = path
        if Path(path).suffix.lower() in (".html", ".htm", ".pdf"):
            stem = path[: -len(Path(path).suffix)]
        paths = {f: f"{stem}.{f}" for f in formats}
        # The file dialog only asked about the exact name it was given.
        clash = [p for p in paths.values() if p != path and Path(p).exists()]
        if asked and clash:
            names = " and ".join(Path(p).name for p in clash)
            if QMessageBox.question(self, "Export report", f"{names} already exists. Replace it?"
                                    ) != QMessageBox.StandardButton.Yes:
                return None
        return paths

    def export(self, path: str | None = None) -> bool:
        """Write the report to `path` (its ending is set per format), or ask where."""
        paths = self._paths(path)
        if paths is None:
            return False
        self.written = []
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error = None
        try:
            report = build_report(self.doc, self.measure, self.options())
            for fmt, target in paths.items():
                if fmt == "html":
                    write_report_html(report, target)
                else:
                    write_report_pdf(report, target, self.page.currentText())
                self.written.append(target)
        except OSError as e:
            error = e
        finally:
            QGuiApplication.restoreOverrideCursor()
        if error is not None:
            done = f"\n\n{Path(self.written[0]).name} was written." if self.written else ""
            QMessageBox.warning(self, "Export failed", f"{error}{done}")
            return False
        self._save_settings()
        if self.settings:
            self.settings.setValue("export/folder", str(Path(self.written[0]).parent))
        self.accept()
        return True
