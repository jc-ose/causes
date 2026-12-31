"""The full report (FR-8.8): contents, options, HTML, PDF, window and menu."""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRectF, QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog, QMessageBox

from causes.app import MainWindow, create_sample_project
from causes.document import ProjectDocument
from causes.export.report import SECTIONS, ReportOptions, build_report, period_start
from causes.export.report_html import report_html, write_report_html
from causes.export.report_pdf import write_report_pdf
from causes.views.diagram_view import qt_measure
from causes.views.report_dialog import ReportDialog


@pytest.fixture
def sample(qapp, tmp_path):
    d = create_sample_project(tmp_path / "s.causes")
    d.today = lambda: date(2026, 12, 31)
    yield d
    d.close()


@pytest.fixture
def measure(qapp):
    return qt_measure()


def bone(doc, start: str) -> int:
    return next(b for b, v in doc.tree.bones.items() if v.title.startswith(start))


def bodies(doc, measure, **opts) -> dict[str, str]:
    return {s.key: s.body for s in build_report(doc, measure, ReportOptions(**opts)).sections}


def page_html(doc, measure, **opts) -> str:
    return report_html(build_report(doc, measure, ReportOptions(**opts)))


def pdf_pages(path) -> list[str]:
    pdf = QPdfDocument()
    assert pdf.load(str(path)) == QPdfDocument.Error.None_
    pages = [re.sub(r"\s+", " ", pdf.getAllText(i).text()) for i in range(pdf.pageCount())]
    pdf.close()
    return pages


def png(width: int, height: int) -> bytes:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#3366cc"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def make_pdf(doc, measure, path, page="Letter", **opts) -> list[str]:
    write_report_pdf(build_report(doc, measure, ReportOptions(**opts)), path, page)
    return pdf_pages(path)


# ----- contents ------------------------------------------------------------- #


def test_every_section_in_order(sample, measure):
    report = build_report(sample, measure, ReportOptions(author="Pat", date_text="1 Dec 2026"))
    assert [s.title for s in report.sections] == [title for _, title in SECTIONS]
    assert report.title == "Line 3 seal failures" and report.meta == ["1 Dec 2026", "Pat"]
    assert [s.key for s in report.sections if s.figure] == ["fishbone", "events"]


def test_summary_counts_and_most_severe_causes(sample, measure):
    a = sample.add_task("Late", [], due_date="2026-12-01", critical=True)
    sample.add_task("Later", [], due_date="2027-01-01")
    done = sample.add_task("Finished", [])
    sample.toggle_task(done)
    assert sample.is_task_overdue(a)
    text = bodies(sample, measure)["summary"]
    assert "5 of 20 complete, 2 blocked" in text
    assert "2 open, 1 closed, 1 overdue, 1 critical" in text
    assert "Root Cause: 2 so far" in text
    assert "Training record shows module skipped" in text
    assert "Operator unfamiliar" not in text  # only repeats the level of a cause under it


def test_progress_has_description_tasks_and_all_evidence(sample, measure):
    cause = bone(sample, "Worn die")
    sample.set_description(cause, "Line one\nLine two")
    sample.add_task("Measure the die", [cause], assignee="Sam", due_date="2026-12-01")
    sample.add_log_entry(cause, "First *finding*", "One")
    sample.add_log_entry(cause, "Second finding", "Two")
    text = bodies(sample, measure)["progress"]
    part = text[text.index(f'id="bone-{cause}"'):]
    part = part[: part.index('class="bone"')]
    assert re.search(r"Line one<br ?/?>\s*Line two", part)
    assert "Measure the die" in part and "Sam, due 2026-12-01" in part and "Overdue" in part
    assert part.index("One") < part.index("First <em>finding</em>") < part.index("Second finding")


def test_evidence_order_follows_the_choice(doc_with_cause, measure):
    doc, c = doc_with_cause
    doc.add_log_entry(c, "older")
    doc.add_log_entry(c, "newer")
    doc.move_log_entry(doc.log_entries(c)[1].id, 0)
    manual, dated = (bodies(doc, measure, by_date=on)["progress"] for on in (False, True))
    assert manual.index("newer") < manual.index("older")
    assert dated.index("older") < dated.index("newer")


def test_tasks_split_into_open_and_closed(sample, measure):
    cause = bone(sample, "Worn die")
    sample.add_task("Still to do", [cause], notes="a < b\nnext")
    sample.toggle_task(sample.add_task("All done", []))
    got = bodies(sample, measure)
    assert "Still to do" in got["open_tasks"] and "All done" not in got["open_tasks"]
    assert "All done" in got["closed_tasks"] and "Still to do" not in got["closed_tasks"]
    assert "a &lt; b<br>next" in got["open_tasks"] and "2.2 Worn die" in got["open_tasks"]


def test_events_are_listed_oldest_first_and_name_the_zone(sample, measure):
    sample.set_event_time_zone("UTC")
    text = bodies(sample, measure)["events"]
    assert "When (UTC)" in text and "2026-10-05 03:20" in text
    assert "<strong>17 units</strong>" in text
    assert text.index("Night HVAC") < text.index("First leaking") < text.index("Press reads")


def test_no_ids_users_or_pins_for_readers(sample, measure):
    words = re.sub(r"<[^>]+>", " ", "".join(bodies(sample, measure).values()))
    assert "(auto)" not in words and "pinned" not in words
    assert sample.repo.users()[sample.repo.user_id].display_name not in words


# ----- recent activity -------------------------------------------------------- #


@pytest.fixture
def active(doc_with_cause):
    """Thursday 31 December 2026. Everything so far was in January, but for what a test adds."""
    doc, c = doc_with_cause
    doc.today = lambda: date(2026, 12, 31)
    _age(doc, "2026-01-10")
    return doc, c


def _age(doc, day: str) -> None:
    """Move everything the test has recorded so far to `day`."""
    for table, columns in (("history", ["at"]), ("log_entry", ["created_at", "updated_at"]),
                           ("event", ["created_at", "updated_at"])):
        for column in columns:
            doc.repo.conn.execute(f"UPDATE {table} SET {column} = ? WHERE {column} > '2026-12-30'",
                                  (f"{day}T17:00:00.000Z",))


def activity_rows(doc, measure, period="all", **opts) -> list[str]:
    body = bodies(doc, measure, period=period, **opts)["activity"]
    rows = re.findall(r"<tr>(.*?)</tr>", body.partition("<tbody>")[2], re.DOTALL)
    return [" | ".join(re.sub(r"<[^>]+>", "", cell) for cell in
                       re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)[1:]) for row in rows]


def test_activity_lists_what_changed_newest_first(active, measure):
    doc, c = active
    level = next(lv.id for lv in doc.ordered_levels() if lv.name == "Root Cause")
    status = next(st.id for st in doc.ordered_statuses() if st.name == "Complete")
    doc.set_level(c, level)
    doc.set_status(c, status)
    task = doc.add_task("Call vendor", [c])
    doc.toggle_task(task)
    rows = activity_rows(doc, measure)
    assert rows == [
        "Task | 1.1 c | Call vendor: To do → Done", "Task | 1.1 c | Call vendor: created",
        "Status | 1.1 c | Not Started → Complete",
        "Level | 1.1 c | Potential Contributor → Root Cause", "Cause | 1.1 c | Added"]
    text = bodies(doc, measure, period="all")["activity"]
    assert "1 cause added, 1 level change, 1 status change, 2 task changes" in text
    assert "(#" not in text and f"#{task} " not in text  # no record ids


def test_activity_has_evidence_and_events_when_recorded(active, measure):
    doc, c = active
    entry = doc.add_log_entry(c, "Old words", "Old entry")
    _age(doc, "2026-01-11")
    doc.update_log_entry(entry, body_md="New words")
    doc.add_log_entry(c, "First **line**\nmore")
    doc.move_log_entry(entry, 1)  # not news
    doc.add_event("Pump tripped", "2026-03-01T12:00:00Z")  # long ago, but only recorded now
    event, *rows = sorted(  # made in the same instant
        activity_rows(doc, measure, "week", events_by="created"))
    assert event.startswith("Event |  | Other: Pump tripped (2026-03-01")
    assert rows == ["Evidence | 1.1 c | First line", "Evidence | 1.1 c | Updated: Old entry"]
    assert activity_rows(doc, measure).count("Evidence | 1.1 c | Old entry") == 1


def test_events_by_event_date_or_creation_date(active, measure):
    doc, _ = active
    doc.set_event_time_zone("UTC")
    doc.add_event("Late entry", "2026-10-14T12:00:00Z")  # old, but entered now
    planned = doc.add_event("Vendor visit", "2026-12-29T14:00:00Z")
    doc.repo.conn.execute("UPDATE event SET created_at = '2026-11-02T12:00:00.000Z' "
                          "WHERE id = ?", (planned,))  # entered long before it happened
    doc.add_event("Next audit", "2999-01-01T12:00:00Z")  # hasn't happened
    doc._reload_all()

    def events(period, by):
        return [r for r in activity_rows(doc, measure, period, events_by=by) if "Event |" in r]

    assert events("week", "event") == ["Event |  | Other: Vendor visit"]
    assert [r.split(" (")[0] for r in events("all", "event")] == [
        "Event |  | Other: Vendor visit", "Event |  | Other: Late entry"]
    assert sorted(events("week", "created")) == [
        "Event |  | Other: Late entry (2026-10-14 12:00 UTC)",
        "Event |  | Other: Next audit (2999-01-01 12:00 UTC)"]
    text = bodies(doc, measure, period="week", events_by="event")["activity"]
    assert "2026-12-29 14:00 UTC" in text and "1 event" in text
    assert "Events are listed by event date." in text
    text = bodies(doc, measure, period="week", events_by="created")["activity"]
    assert "2 events recorded" in text and "Events are listed by creation date." in text


def test_an_event_near_midnight_uses_the_projects_clock(active, measure):
    doc, _ = active
    doc.set_event_time_zone("Pacific/Auckland")  # 13 hours ahead: already 1 December there
    doc.add_event("Trip", "2026-11-30T12:00:00Z")
    assert activity_rows(doc, measure, "month", events_by="event") == ["Event |  | Other: Trip"]


def test_undone_and_deleted_things_in_activity(active, measure):
    doc, c = active
    doc.add_bone(doc.tree.roots()[0], "Mistake")
    doc.undo_stack.undo()
    assert not any("Mistake" in r for r in activity_rows(doc, measure))
    gone = doc.add_bone(doc.tree.roots()[0], "Dropped")
    doc.delete_bone(gone)
    assert activity_rows(doc, measure)[:2] == ["Cause | Dropped (deleted) | Deleted",
                                               "Cause | Dropped (deleted) | Added"]


def test_activity_says_nothing_of_pins(active, measure):
    doc, c = active
    doc.add_bone(c, "sub")
    doc.set_level(c, next(lv.id for lv in doc.ordered_levels() if lv.name == "Root Cause"))
    doc.set_pinned(c, False)
    assert activity_rows(doc, measure)[:2] == ["Level | 1.1 c | Now follows its sub-causes",
                                               "Level | 1.1 c | Set to Root Cause"]


@pytest.mark.parametrize("period, start", [
    ("week", date(2026, 12, 28)), ("7days", date(2026, 12, 25)), ("month", date(2026, 12, 1)),
    ("30days", date(2026, 12, 2)), ("all", None)])
def test_when_each_period_starts(period, start):
    assert period_start(period, date(2026, 12, 31), first_weekday=1) == start


def test_the_week_starts_when_the_computer_says():
    assert period_start("week", date(2026, 12, 31), first_weekday=7) == date(2026, 12, 27)
    assert period_start("week", date(2026, 12, 27), first_weekday=7) == date(2026, 12, 27)
    assert period_start("week", date(2026, 12, 27), first_weekday=1) == date(2026, 12, 21)


def test_only_the_period_is_listed(active, measure):
    doc, c = active
    for day, title in (("2026-11-30", "November"), ("2026-12-01", "Early"),
                       ("2026-12-26", "Recent"), ("2026-12-30", "Latest")):
        entry = doc.add_log_entry(c, "x", title)
        doc.repo.conn.execute("UPDATE log_entry SET created_at = ?, updated_at = ? WHERE id = ?",
                              (f"{day}T17:00:00.000Z", f"{day}T17:00:00.000Z", entry))

    def titles(period):
        return [r.split(" | ")[2] for r in activity_rows(doc, measure, period) if "Evid" in r]

    assert titles("week") == ["Latest"]
    assert titles("7days") == titles("30days")[:2] == ["Latest", "Recent"]
    assert titles("month") == ["Latest", "Recent", "Early"]
    assert titles("all") == ["Latest", "Recent", "Early", "November"]


def test_a_quiet_period_says_so(active, measure):
    doc, _ = active
    report = build_report(doc, measure, ReportOptions(period="week"))
    section = next(s for s in report.sections if s.key == "activity")
    assert section.title == "Recent activity" and "Nothing new" in section.body
    assert re.search(r"This week: 2\d Dec 2026 to 31 Dec 2026", section.body)
    report = build_report(doc, measure, ReportOptions(period="all"))
    assert next(s for s in report.sections if s.key == "activity").title == "Activity"


# ----- options ---------------------------------------------------------------- #


def test_sections_can_be_left_out(sample, measure):
    got = bodies(sample, measure, sections=frozenset({"summary", "events"}))
    assert list(got) == ["summary", "events"]
    assert 'href="#bone' not in got["summary"]  # nothing to link to


@pytest.mark.parametrize("choice, title, body", [("full", True, True), ("titles", True, False),
                                                 ("none", False, False)])
def test_how_much_evidence(sample, measure, choice, title, body):
    text = bodies(sample, measure, evidence=choice)["progress"]
    assert ("Calibration check" in text) is title
    assert ("Drift is consistent" in text) is body


def test_images_can_be_left_out(sample, measure):
    assert "<img src=\"attachment:" in bodies(sample, measure)["progress"]
    text = bodies(sample, measure, images=False)["progress"]
    assert "attachment:" not in text and "[image: Seal failures by shift]" in text


def test_ruled_out_causes_can_be_left_out(sample, measure):
    text = bodies(sample, measure, ruled_out=False)["progress"]
    assert "Worn die" not in text and "3 bones ruled out" in text
    assert "2.1 Seal press temperature drift" in text


def test_a_ruled_out_parent_stays_for_what_is_under_it(sample, measure):
    parent = bone(sample, "Seal press")
    out = next(lv.id for lv in sample.ordered_levels() if lv.eliminated)
    sample.set_level(parent, out)  # pins it
    assert sample.effective_level(parent).eliminated
    text = bodies(sample, measure, ruled_out=False)["progress"]
    assert "2.1 Seal press" in text and "2.1.1 Thermocouple" in text


def test_only_causes_with_evidence(sample, measure):
    report = build_report(sample, measure, ReportOptions(without_evidence=False))
    progress = next(s for s in report.sections if s.key == "progress")
    assert [label.split()[0] for _, label, _ in progress.entries] == [
        "1", "1.1", "1.1.1", "2", "2.1", "2.1.1", "6", "6.2"]


def test_the_diagram_is_always_complete(sample, measure):
    parent = bone(sample, "Seal press")
    sample.set_collapsed(parent, True)
    report = build_report(sample, measure, ReportOptions(ruled_out=False))
    scene = next(s.figure for s in report.sections if s.key == "fishbone")
    shown = {i.label.bone_id for i in scene.items() if hasattr(i, "label")}
    assert {bone(sample, "Thermocouple"), bone(sample, "Worn die")} <= shown


def test_an_empty_project(qapp, tmp_path, measure):
    d = ProjectDocument.create(tmp_path / "e.causes", "Empty", "", template="Blank")
    got = bodies(d, measure)
    assert "No causes yet" in got["progress"] and "No events recorded" in got["events"]
    assert "none identified so far" in got["summary"]
    assert "<h1" in page_html(d, measure)
    assert "No open tasks." in " ".join(make_pdf(d, measure, tmp_path / "e.pdf"))
    d.close()


# ----- HTML ------------------------------------------------------------------- #


class _Page(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.links: list[str] = []
        self.sources: list[str] = []
        self.tags: set[str] = set()
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.add(tag)
        self.ids += [a["id"]] if "id" in a else []
        self.links += [a["href"]] if "href" in a else []
        self.sources += [a["src"]] if "src" in a else []


def test_html_is_one_file_with_working_links(sample, measure, tmp_path):
    c, other = bone(sample, "Worn die"), bone(sample, "Fatigue")
    t, e = sample.add_task("A task", [c]), next(iter(sample.events))
    sample.add_log_entry(c, f"[[bone:{other}]] [[task:{t}]] [[event:{e}]] [web](https://a.test)")
    path = tmp_path / "r.html"
    write_report_html(build_report(sample, measure, ReportOptions()), path)
    page = _Page(path.read_text(encoding="utf-8"))
    assert len(page.ids) == len(set(page.ids))
    inside = {x[1:] for x in page.links if x.startswith("#")}
    assert {f"bone-{other}", f"task-{t}", f"event-{e}", "summary"} <= inside <= set(page.ids)
    assert [x for x in page.links if not x.startswith("#")] == ["https://a.test"]
    assert page.sources and all(s.startswith("data:image/") for s in page.sources)
    assert "script" not in page.tags


def test_links_to_left_out_things_are_plain_text(sample, measure):
    c, other = bone(sample, "Thermocouple"), bone(sample, "Fatigue")
    sample.add_log_entry(c, f"See [[bone:{other}]]")
    text = bodies(sample, measure, ruled_out=False)["progress"]
    assert "See 1.3 Fatigue (12 h shift)" in text


def test_markup_in_the_project_shows_as_text(doc_with_cause, measure):
    doc, c = doc_with_cause
    bad = "<script>alert(1)</script><img src=x onerror=y>"
    doc.set_project_fields(name=bad, problem_statement=bad)
    doc.rename_bone(c, bad)
    doc.set_description(c, bad)
    doc.add_log_entry(c, bad, bad)
    doc.add_task(bad, [c], notes=bad, assignee=bad)
    doc.add_event(bad, "2026-12-01T10:00:00Z", description=bad)
    page = _Page(page_html(doc, measure, author=bad))
    assert "script" not in page.tags
    assert all(s.startswith("data:image/") for s in page.sources)


def test_a_missing_image_says_so(doc_with_cause, measure, tmp_path):
    doc, c = doc_with_cause
    doc.add_log_entry(c, "![the pump](attachment:999)")
    assert "[image not found: the pump]" in page_html(doc, measure)
    assert "[image not found: the pump]" in " ".join(make_pdf(doc, measure, tmp_path / "r.pdf"))


# ----- PDF -------------------------------------------------------------------- #


def test_pdf_pages_contents_and_shape(sample, measure, tmp_path):
    path = tmp_path / "r.pdf"
    pages = make_pdf(sample, measure, path, "A4")
    n = len(pages)
    assert all(f"Page {i} of {n}" in p for i, p in enumerate(pages, 1))
    assert "Pouch seal failures" in pages[0] and "Summary" in pages[0]
    for title in ("Fishbone", "Progress per bone", "Open tasks", "Closed tasks", "Events"):
        at = int(re.search(rf"{title} (\d+)", pages[0])[1])
        assert title in pages[at - 1], title
    pdf = QPdfDocument()
    pdf.load(str(path))
    sizes = [pdf.pagePointSize(i) for i in range(n)]
    pdf.close()
    fishbone = sizes[int(re.search(r"Fishbone (\d+)", pages[0])[1]) - 1]
    assert sizes[0].width() < sizes[0].height() and fishbone.width() > fishbone.height()
    assert round(sizes[0].width()) == 595


def test_pdf_keeps_long_lines_and_large_images_on_the_page(doc_with_cause, measure, tmp_path):
    doc, c = doc_with_cause
    doc.add_log_entry(c, f"```\n{'a' * 400}END\n```\n\nhttps://a.test/{'z' * 400}STOP")
    entry = doc.log_entries(c)[0]
    att = doc.repo.add_attachment(entry.id, png(3000, 5000), "image/png", "big.png")
    doc.repo.update_log_entry(entry.id, body_md=f"{entry.body_md}\n\n![](attachment:{att})")
    path = tmp_path / "r.pdf"
    pages = make_pdf(doc, measure, path, sections=frozenset({"progress"}))
    assert "END" in " ".join(pages) and "STOP" in " ".join(pages)
    pdf = QPdfDocument()
    pdf.load(str(path))
    seen = False
    for i in range(len(pages)):
        image = pdf.render(i, QSize(850, 1100)).convertToFormat(QImage.Format.Format_ARGB32)
        dark = [(x, y) for x in range(0, 850, 5) for y in range(0, 1100, 5)
                if image.pixelColor(x, y).alpha() and image.pixelColor(x, y).lightness() < 200]
        seen |= any(image.pixelColor(x, y).blue() > 180 > image.pixelColor(x, y).red() + 60
                    for x, y in dark)
        assert all(QRectF(55, 55, 740, 990).contains(x, y) for x, y in dark)
    pdf.close()
    assert seen


def test_pdf_headings_stay_with_what_follows(doc_with_cause, measure, tmp_path):
    doc, c = doc_with_cause
    for i in range(120):
        doc.add_log_entry(c, "\n\n".join(["Text."] * (i % 7 + 1)), f"Heading{i}")
    for size in ("Letter", "Legal", "A4", "A3"):  # so that some page would end at a heading
        pages = make_pdf(doc, measure, tmp_path / "r.pdf", size, sections=frozenset({"progress"}))
        # The text comes back with stray spaces, so leave them all out.
        for page in (p for p in (p.replace(" ", "") for p in pages) if "Heading" in p):
            assert page.rfind("Text.") > page.rfind("Heading"), page[-80:]


@pytest.mark.parametrize("before", ["", "\n\n# Query"])
def test_pdf_code_boxes_stay_with_their_code(doc_with_cause, measure, tmp_path, before):
    doc, c = doc_with_cause
    entry = doc.add_log_entry(c, "")
    path, moved = tmp_path / "r.pdf", 0
    for lines in range(36, 60):  # so that some page would end inside the box's top edge
        doc.update_log_entry(entry, body_md="Text.  \n" * lines + f"end{before}\n\n```\nCODE\n```")
        pages = make_pdf(doc, measure, path, sections=frozenset({"progress"}))
        _front, first, *others = (page.replace(" ", "") for page in pages)
        assert len(others) <= 1
        if others and "CODE" in others[0] and "end" in first:
            moved += 1
            pdf = QPdfDocument()
            pdf.load(str(path))
            image = pdf.render(1, QSize(850, 1100)).convertToFormat(QImage.Format.Format_ARGB32)
            pdf.close()
            right_edge = {image.pixelColor(700, y).name() for y in range(300, 1030)
                          if image.pixelColor(700, y).alpha()}
            assert right_edge <= {"#ffffff"}, (lines, right_edge)
    assert moved


def test_pdf_dates_can_be_searched(sample, measure, tmp_path):
    sample.add_task("Later", [], due_date="2027-01-15")
    text = " ".join(make_pdf(sample, measure, tmp_path / "r.pdf"))
    assert "2027-01-15" in text and "2026-10-14" in text


def test_a_pdf_that_cannot_be_written(sample, measure, tmp_path):
    with pytest.raises(OSError):
        write_report_pdf(build_report(sample, measure, ReportOptions()), tmp_path / "no" / "r.pdf")


# ----- window and menu ---------------------------------------------------------- #


def test_window_writes_both_and_remembers(sample, measure, tmp_settings, tmp_path, qtbot):
    dlg = ReportDialog(sample, measure, tmp_settings, str(sample.path))
    qtbot.addWidget(dlg)
    assert dlg.chosen_formats() == ["pdf"] and dlg.options().sections == {k for k, _ in SECTIONS}
    dlg.formats["html"].setChecked(True)
    dlg.sections["closed_tasks"].setChecked(False)
    dlg.evidence.setCurrentIndex(dlg.evidence.findData("titles"))
    assert dlg.options().period == "week"
    dlg.period.setCurrentIndex(dlg.period.findData("month"))
    assert dlg.options().events_by == "event"
    dlg.events_by.setCurrentIndex(dlg.events_by.findText("Creation Date"))
    dlg.ruled_out.setChecked(False)
    dlg.title_edit.setText("For review")
    assert dlg.export(str(tmp_path / "Report v1.2.html"))
    assert dlg.written == [str(tmp_path / f"Report v1.2.{f}") for f in ("html", "pdf")]
    assert "<h1 class=\"title\">For review</h1>" in (tmp_path / "Report v1.2.html").read_text(
        encoding="utf-8")
    again = ReportDialog(sample, measure, tmp_settings, str(sample.path))
    qtbot.addWidget(again)
    opts = again.options()
    assert again.chosen_formats() == ["html", "pdf"] and "closed_tasks" not in opts.sections
    assert opts.evidence == "titles" and not opts.ruled_out and opts.images
    assert opts.period == "month" and opts.events_by == "created"
    assert opts.title == sample.project.name


def test_the_period_goes_with_its_section(sample, measure, qtbot):
    dlg = ReportDialog(sample, measure)
    qtbot.addWidget(dlg)
    assert [dlg.period.itemText(i) for i in range(dlg.period.count())] == [
        "This week", "Last 7 days", "This month", "Last 30 days", "Full history"]
    assert [dlg.events_by.itemText(i) for i in range(dlg.events_by.count())] == [
        "Event Date", "Creation Date"]
    assert dlg.period.isEnabled() and dlg.other.isEnabled()
    dlg.sections["activity"].setChecked(False)
    assert not dlg.period.isEnabled() and not dlg.other.isEnabled()


def test_window_needs_a_format_and_a_section(sample, measure, qtbot):
    dlg = ReportDialog(sample, measure)
    qtbot.addWidget(dlg)
    dlg.formats["pdf"].setChecked(False)
    assert not dlg.export_btn.isEnabled() and "HTML" in dlg.hint.text()
    dlg.formats["html"].setChecked(True)
    assert dlg.export_btn.isEnabled()
    for box in dlg.sections.values():
        box.setChecked(False)
    assert not dlg.export_btn.isEnabled() and not dlg.detail.isEnabled()


def test_asks_before_replacing_the_second_file(sample, measure, tmp_path, qtbot, monkeypatch):
    dlg = ReportDialog(sample, measure)
    qtbot.addWidget(dlg)
    dlg.formats["html"].setChecked(True)
    (tmp_path / "r.pdf").write_text("keep me")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a, **k: (str(tmp_path / "r.html"), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    assert not dlg.export()
    assert (tmp_path / "r.pdf").read_text() == "keep me" and not (tmp_path / "r.html").exists()


def test_a_failed_export_is_reported(sample, measure, tmp_path, qtbot, monkeypatch):
    dlg = ReportDialog(sample, measure)
    qtbot.addWidget(dlg)
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: told.append(a[2]))
    assert not dlg.export(str(tmp_path / "missing" / "r.pdf"))
    assert told and not dlg.written


def test_menu_item(tmp_settings, tmp_path, qtbot, monkeypatch):
    create_sample_project(tmp_path / "s.causes").close()
    win = MainWindow(tmp_settings)
    qtbot.addWidget(win)
    assert not win.report_act.isEnabled()
    win.open_project(str(tmp_path / "s.causes"))
    assert win.report_act.isEnabled() and win.report_act in win.export_button.menu().actions()
    monkeypatch.setattr(ReportDialog, "exec", lambda self: self.export(str(tmp_path / "r.pdf")))
    win.report_act.trigger()
    assert (tmp_path / "r.pdf").exists() and "r.pdf" in win.statusBar().currentMessage()
    win.close()
