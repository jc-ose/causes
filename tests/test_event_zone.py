"""The time zone of event times, and the "now" line
(docs/superpowers/specs/2026-12-31-event-time-zone-design.md)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QSettings, QTime
from PySide6.QtWidgets import QDialog, QMessageBox

from causes import event_time
from causes.app import MainWindow
from causes.document import ProjectDocument
from causes.export import build_event_scene, default_options
from causes.export.data import project_dict, write_events_csv
from causes.models.event_table_model import EventCol
from causes.storage import db
from causes.views import events as events_view
from causes.views.bulk_add import BulkAddDialog
from causes.views.events import EventEditor, ask_keep_times, event_label_fn
from tests.test_phase4 import run_in_zone

DATA = Path(__file__).parent / "data"
NEW_YORK, TOKYO = "America/New_York", "Asia/Tokyo"
# 14:00 and 08:00 on a New York clock, in winter and in summer; now is 15:00 UTC in winter.
WINTER, SUMMER = "2026-12-31T19:00:00.000Z", "2026-07-01T12:00:00.000Z"
NOW = "2026-12-31T15:00:00.000Z"


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(w)
    w.resize(1500, 900)
    w.show()
    doc = ProjectDocument.create(tmp_path / "s.causes", "S", "P", display_name="T")
    doc.now = lambda: NOW
    w._set_doc(doc)
    w.show_mode("events")
    yield w
    w.close()


@pytest.fixture
def ny(win):
    """Typed in UTC while the clock was New York's."""
    win.doc.set_event_time_zone(NEW_YORK)
    win.doc.add_event("Pump tripped", WINTER)
    win.doc.add_event("Seal changed", SUMMER)
    return win


def choose(box, data) -> None:
    box.setCurrentIndex(box.findData(data))
    box.activated.emit(box.currentIndex())


def when(panel) -> list[str]:
    return [panel.proxy.index(r, EventCol.WHEN).data() for r in range(panel.proxy.rowCount())]


def test_keeping_the_times_corrects_events_typed_in_utc(ny, monkeypatch):
    doc, panel = ny.doc, ny.events_panel
    assert when(panel) == ["2026-07-01 08:00", "2026-12-31 14:00  (upcoming)"]
    assert panel.timeline.line.now_x is not None
    monkeypatch.setattr(events_view, "ask_keep_times", lambda *_: True)
    choose(panel.zone_box, "UTC")
    assert when(panel) == ["2026-07-01 08:00", "2026-12-31 14:00"]  # 14:00 UTC is past
    assert panel.timeline.line.now_x is None
    stored = [e.happened_at for e in doc.repo.events()]
    assert stored == ["2026-07-01T08:00:00.000Z", "2026-12-31T14:00:00.000Z"]
    doc.undo_stack.undo()  # one step
    assert doc.project.event_time_zone == NEW_YORK
    assert [e.happened_at for e in doc.repo.events()] == [SUMMER, WINTER]
    doc.undo_stack.redo()
    assert [e.happened_at for e in doc.repo.events()] == stored
    assert panel.zone_box.currentData() == "UTC"


def test_converting_keeps_the_moments(ny, monkeypatch):
    monkeypatch.setattr(events_view, "ask_keep_times", lambda *_: False)
    choose(ny.events_panel.zone_box, "UTC")
    assert when(ny.events_panel) == ["2026-07-01 12:00", "2026-12-31 19:00  (upcoming)"]
    assert [e.happened_at for e in ny.doc.repo.events()] == [SUMMER, WINTER]


def test_cancelling_changes_nothing(ny, monkeypatch):
    panel = ny.events_panel
    monkeypatch.setattr(events_view, "ask_keep_times", lambda *_: None)
    choose(panel.zone_box, "UTC")
    assert panel.zone_box.currentData() == ny.doc.project.event_time_zone == NEW_YORK
    monkeypatch.setattr(events_view, "pick_zone", lambda *_: None)
    choose(panel.zone_box, events_view.OTHER_ZONE)
    assert panel.zone_box.currentData() == NEW_YORK


def test_the_question_shows_both_outcomes(ny, monkeypatch):
    seen = []

    def answer(label):
        def run(box):
            seen.append(box.informativeText())
            box._pick = next(b for b in box.buttons() if b.text().replace("&", "") == label)
        monkeypatch.setattr(QMessageBox, "exec", run)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: box._pick)
        return ask_keep_times(ny.doc, "UTC", ny)

    assert answer("Keep the times") is True
    assert answer("Convert the times") is False
    assert answer("Cancel") is None
    assert "Pump tripped" in seen[0] and "14:00" in seen[0] and "19:00" in seen[0]


def test_no_question_without_a_difference(win, monkeypatch):
    monkeypatch.setattr(QMessageBox, "exec", lambda _b: pytest.fail("asked"))
    choose(win.events_panel.empty_zone_box, "UTC")  # reachable before the first event
    assert win.events_panel.empty_zone_box.isVisible()
    win.doc.add_event("a", WINTER)
    win.events_panel.search.setText("nothing")
    assert win.events_panel.empty_box.isVisible()
    assert not win.events_panel.empty_zone_box.isVisible()
    win.events_panel.search.clear()
    monkeypatch.setattr(events_view, "pick_zone", lambda *_: "Atlantic/Reykjavik")  # UTC too
    choose(win.events_panel.zone_box, events_view.OTHER_ZONE)
    assert win.events_panel.zone_box.currentText() == "Atlantic/Reykjavik"


def test_typing_and_editing_use_the_zone(win):
    win.doc.set_event_time_zone(TOKYO)
    e = win.doc.add_event("a", WINTER)
    ed = EventEditor(win.doc, e, win)
    assert ed.when.text() == "2027-01-01 04:00" and "Tokyo" in ed.zone_name.text()
    assert ed._changes() == {}
    ed.when.setDate(QDate(2026, 6, 1))
    ed.when.setTime(QTime(9, 0))
    assert ed.save() and win.doc.events[e].happened_at == "2026-06-01T00:00:00.000Z"
    new = EventEditor(win.doc, None, win)
    clock = event_time.now_in(TOKYO)
    assert abs(new.when.dateTime().date().daysTo(clock.date())) <= 1
    assert abs(new.when.time().secsTo(clock.time())) < 120 or clock.time().hour() == 0


def test_bulk_add_uses_the_zone(win):
    win.doc.set_event_time_zone(TOKYO)
    dlg = BulkAddDialog(win.doc, "events", None, win)
    assert "Tokyo" in dlg.events.zone.text()
    from causes.bulk_add import read_events

    dlg.events.lines = read_events("2026-06-01 09:00: a\n2026-06-01T09:00Z: b", "mdy")
    ids = dlg.events.add()
    assert [win.doc.events[i].happened_at for i in ids] == [
        "2026-06-01T00:00:00.000Z", "2026-06-01T09:00:00.000Z"]


def test_shown_with_its_name(ny, tmp_path):
    doc, panel = ny.doc, ny.events_panel
    e = next(i for i, x in doc.events.items() if x.happened_at == WINTER)
    assert event_label_fn(doc)(e) == "Pump tripped (2026-12-31 14:00 America/New York)"
    head = panel.model.headerData(EventCol.WHEN, events_view.Qt.Orientation.Horizontal)
    assert head == "When (America/New York)"
    assert "14:00" in panel.timeline._shown[e].detail
    panel.select_event(e)
    assert "14:00 America/New York" in panel.details.when.text()
    write_events_csv(doc, tmp_path / "e.csv")
    text = (tmp_path / "e.csv").read_text(encoding="utf-8-sig")
    assert text.startswith("ID,When (America/New York),") and "2026-12-31 14:00" in text
    assert project_dict(doc)["project"]["event_time_zone"] == NEW_YORK


def test_the_strip_of_dates_is_in_the_zone(win):
    win.doc.set_event_time_zone(TOKYO)
    win.doc.add_event("a", "2026-06-01T00:00:00Z")  # 09:00 in Tokyo
    from causes.layout.event_timeline import ticks

    view = win.events_panel.timeline
    marks = ticks(view.line, 0, view.line.width, lambda s: event_time.to_wall(s, TOKYO),
                  lambda w: event_time.from_wall(w, TOKYO))
    assert marks[0].text == "09:00" and marks[0].context == "2026-06-01"
    wall = event_time.to_wall(event_time.seconds(WINTER), TOKYO)
    assert event_time.from_wall(wall, TOKYO) == event_time.seconds(WINTER)


def test_the_now_line_can_be_hidden(ny):
    doc, panel = ny.doc, ny.events_panel
    opts, ids = default_options(doc), list(doc.events)
    assert build_event_scene(doc, ids, opts).timeline.line.now_x is not None
    panel.now_check.click()
    assert doc.repo.project().show_now is False and panel.timeline.line.now_x is None
    scene = build_event_scene(doc, ids, opts)
    assert scene.timeline.line.now_x is None
    assert any(name == "Upcoming" for _c, name, _h, _r in scene.key.chips)  # still marked
    doc.undo_stack.undo()
    assert panel.now_check.isChecked() and panel.timeline.line.now_x is not None


def test_zones_can_be_found_by_place_or_name(win, monkeypatch):
    found = []

    def run(dlg):
        for text in ("new york", "eastern standard"):
            dlg.search.setText(text)
            found.append([dlg.list.item(i).text() for i in range(dlg.list.count())
                          if not dlg.list.item(i).isHidden()])
        dlg.search.setText("tokyo")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", run)
    assert events_view.pick_zone(win) == TOKYO
    assert any("America/New York" in t for t in found[0])
    assert any("America/New York" in t for t in found[1])


def test_an_unknown_zone_is_read_as_utc_and_says_so():
    assert event_time.event_time(WINTER, "Mars/Base") == "2026-12-31 19:00"
    assert "unknown" in event_time.zone_label("Mars/Base")


def test_the_reported_case_on_an_eastern_computer():
    assert run_in_zone(NEW_YORK, (
        "import tempfile; from PySide6.QtWidgets import QApplication; a = QApplication([])\n"
        "from PySide6.QtCore import QDate, QTime\n"
        "from causes.document import ProjectDocument; from causes import event_time as t\n"
        "d = ProjectDocument.create(tempfile.mkdtemp() + '/a.causes', 'n', 'p')\n"
        f"d.now = lambda: {NOW!r}\n"
        "e = d.add_event('x', t.wall_to_utc(QDate(2026, 12, 31), QTime(14, 0)))\n"
        "print(d.is_event_upcoming(e)); d.set_event_time_zone('UTC', True)\n"
        "print(d.is_event_upcoming(e), t.event_time(d.events[e].happened_at, 'UTC'))"
    )) == ["True", "False 2026-12-31 14:00"]


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
def test_old_files_keep_the_computers_time(tmp_path, version, qapp):
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    doc = ProjectDocument.open(path)
    assert db.schema_version(doc.repo.conn) == db.latest_version()
    assert doc.project.event_time_zone == "" and doc.project.show_now
    doc.close()
