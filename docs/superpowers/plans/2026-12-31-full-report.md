# Full report implementation plan

**Goal:** the report in `docs/superpowers/specs/2026-12-31-full-report-design.md`.

**Architecture:** `export/report.py` turns the document and `ReportOptions` into a `Report`: sections of
simple HTML, each with an optional diagram scene. `export/report_html.py` and `export/report_pdf.py`
write it. No new dependencies and no schema change.

**Review focus:** markup in titles, notes and evidence; an empty project; long unbroken lines and wide
images in the PDF; an evidence image that can't be read; a sub-cause whose parent is ruled out;
a file that can't be written.

Each task: failing tests, implementation, whole suite and `ruff`. Tests are in `tests/test_report.py`.

- [x] **Task 1: Contents** (new `export/report.py`: `ReportOptions`, `build_report(doc, measure, opts)`)
- [x] **Task 2: HTML** (new `export/report_html.py`: `write_report_html(report, path)`)
- [x] **Task 3: PDF** (new `export/report_pdf.py`: `write_report_pdf(report, path, page)`)
- [x] **Task 4: Window and menu** (new `views/report_dialog.py`; `app.py`)
- [x] **Task 5: Documents** (`README.md`, `requirements.md` v0.25)
- [x] **Task 6: Recent activity** (`activity.py`: `Wording`, shared with the Activity window;
  `export/report.py`: `period_start`, the section; `views/report_dialog.py`: the period)
