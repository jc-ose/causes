"""December 2026 upgrade, phase 5: the visual event timeline (docs/2026-12_planning)."""

from __future__ import annotations

import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextDocument, QWheelEvent
from PySide6.QtWidgets import QMessageBox

from fishy import event_time, theme
from fishy.app import MainWindow
from fishy.document import ProjectDocument
from fishy.export.data import project_dict
from fishy.layout.event_timeline import (
    BREAK_WIDTH,
    LABEL_HEIGHT,
    EventBox,
    Tick,
    gap_text,
    layout_events,
    scale_limits,
    ticks,
)
from fishy.storage import db
from fishy.views import events as events_view
from fishy.views.event_timeline import ruler_texts
from tests.test_phase4 import run_in_zone

DATA = Path(__file__).parent / "data"
MIN, HOUR, DAY, WEEK = 60, 3600, 86400, 7 * 86400
EPOCH = datetime(1970, 1, 1)
T1, T2, T3 = "2026-11-02T08:15:00Z", "2026-11-02T09:40:00Z", "2027-01-10T07:00:00Z"
NOW = "2026-12-01T00:00:00.000Z"


@pytest.fixture(autouse=True)
def no_open_questions(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def win(qtbot, tmp_path, settings):
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.resize(1300, 850)
    w.show()
    doc = ProjectDocument.create(tmp_path / "s.fishy", "S", "P", display_name="T")
    doc.now = lambda: NOW
    w._set_doc(doc)
    w.show_top("events")
    w.events_panel.show_view("timeline")
    return w


def boxes(*times, width=100.0) -> list[EventBox]:
    return [EventBox(i, float(t), width) for i, t in enumerate(times, 1)]


def utc_ticks(line, left=None, right=None):
    return ticks(line, 0 if left is None else left, line.width if right is None else right,
                 lambda s: EPOCH + timedelta(seconds=s),
                 lambda t: (t - EPOCH).total_seconds())


def assert_clear(line) -> None:
    """No two labels overlap, and none touches the line."""
    for above in (True, False):
        side = [p for p in line.events if p.above is above]
        for i, a in enumerate(side):
            assert (a.top + LABEL_HEIGHT < 0) if above else a.top > 0
            for b in side[i + 1:]:
                apart = a.x + a.width <= b.x or b.x + b.width <= a.x
                assert apart or a.row != b.row, (a, b)


# ----- layout --------------------------------------------------------------- #

def test_true_to_scale_between_breaks():
    line = layout_events(boxes(0, HOUR, 4 * HOUR, 30 * DAY), WEEK, 0.01)
    x = [p.x for p in line.events]
    assert x[2] - x[1] == pytest.approx(3 * (x[1] - x[0]))
    assert x[3] - x[2] == BREAK_WIDTH
    (before, after), = line.breaks()
    assert gap_text(after.start - before.end) == "30 days"


@pytest.mark.parametrize("gap, breaks", [(None, 0), (30 * DAY, 0), (WEEK, 1), (HOUR, 2)])
def test_only_longer_gaps_break(gap, breaks):
    line = layout_events(boxes(0, 2 * HOUR, 2 * HOUR + WEEK + 1), gap, 0.001)
    assert len(line.breaks()) == breaks


def test_a_gap_of_exactly_the_limit_is_kept():
    assert layout_events(boxes(0, WEEK), WEEK, 0.001).breaks() == []


@pytest.mark.parametrize("seed", range(6))
def test_labels_never_overlap(seed):
    rng = random.Random(seed)
    span = [HOUR, DAY, 30 * DAY, 730 * DAY, 730 * DAY, 10 * MIN][seed]
    events = [EventBox(i, rng.randrange(span) // MIN * MIN, rng.uniform(60, 190))
              for i in range(50)]
    events += [EventBox(100 + i, events[0].at, 150) for i in range(6)]  # the same minute
    fit, highest = scale_limits(events, WEEK, None, 1200)
    for scale in (fit, (fit * highest) ** 0.5, highest):
        line = layout_events(events, WEEK, scale)
        assert len(line.events) == 56
        assert_clear(line)


def test_labels_alternate_and_reuse_rows():
    line = layout_events(boxes(*(i * 100 for i in range(40)), width=150), None, 1.0)
    assert [p.above for p in line.events[:4]] == [True, False, True, False]
    assert {p.row for p in line.events} == {0}  # 200 px apart on each side
    crowded = layout_events(boxes(*(i * 50 for i in range(200)), width=150), None, 1.0)
    assert max(p.row for p in crowded.events) <= 2  # no endless staircase
    assert_clear(crowded)


def test_fit_shows_everything_when_it_can():
    events = boxes(0, DAY, 3 * DAY, 60 * DAY, 61 * DAY)
    fit, highest = scale_limits(events, WEEK, None, 900)
    assert layout_events(events, WEEK, fit).width <= 900 < layout_events(
        events, WEEK, highest).width


@pytest.mark.parametrize("times", [(5 * DAY,), (5 * DAY,) * 3, (0, 400 * DAY), (0, 60),
                                   (-90 * 365 * DAY, 0, 900 * 365 * DAY)])
def test_unusual_sets_of_events(times):
    for gap in (None, WEEK):
        fit, highest = scale_limits(boxes(*times), gap, None, 800)
        assert 0 < fit <= highest
        for scale in (fit, highest):
            line = layout_events(boxes(*times), gap, scale)
            assert_clear(line)
            assert line.width < 2**31 and utc_ticks(line, 0, 800)


def test_position_and_time_convert_both_ways():
    line = layout_events(boxes(0, DAY, 40 * DAY, 41 * DAY), WEEK, 0.002)
    for t in (0, 5000, DAY, 20 * DAY, 40 * DAY, 41 * DAY - 7):
        assert line.time_at(line.x_at(t)) == pytest.approx(t)


def test_now_has_its_own_place():
    line = layout_events(boxes(0, 60 * DAY), WEEK, 0.001, now=20 * DAY)
    assert line.events[0].x < line.now_x < line.events[1].x
    assert [gap_text(b.start - a.end) for a, b in line.breaks()] == ["20 days", "40 days"]


@pytest.mark.parametrize("scale, texts", [
    (2.0, ["00:00", "00:01", "00:02"]), (100 / HOUR, ["00:00", "01:00", "02:00"]),
    (100 / DAY, ["Jan 1", "Jan 2", "Jan 3"]), (100 / (30 * DAY), ["Jan", "Feb", "Mar"]),
    (100 / (365 * DAY), ["1970", "1971", "1972"])])
def test_ticks_adapt_to_the_zoom(scale, texts):
    line = layout_events(boxes(0, 4 * 365 * DAY), None, scale)
    found = utc_ticks(line, 0, 400)
    assert [t.text for t in found[:3]] == texts
    assert all(b.x - a.x > 50 for a, b in zip(found, found[1:], strict=False))


def test_ticks_name_the_date_where_it_changes():
    line = layout_events(boxes(20 * HOUR, 30 * HOUR), None, 100 / HOUR)
    named = {t.text: t.context for t in utc_ticks(line) if t.context}
    assert named == {"20:00": "1970-01-01", "00:00": "1970-01-02"}


def test_a_lone_event_between_breaks_gets_its_date():
    line = layout_events(boxes(30 * MIN, 100 * DAY + 90 * MIN), WEEK, 0.001)
    assert [(t.text, t.context) for t in utc_ticks(line)] == [
        ("00:30", "1970-01-01"), ("01:30", "1970-04-11")]


@pytest.mark.parametrize("seconds, text", [
    (30, "under a minute"), (60, "1 minute"), (90 * MIN, "90 minutes"), (3 * HOUR, "3 hours"),
    (30 * HOUR, "30 hours"), (12 * DAY, "12 days"), (70 * DAY, "2 months"),
    (365.25 * DAY, "1 year"), (913 * DAY, "2.5 years")])
def test_gap_text(seconds, text):
    assert gap_text(seconds) == text


# ----- data ----------------------------------------------------------------- #

@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
def test_old_files_upgrade_with_the_default_gap(tmp_path, version, qapp):
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    doc = ProjectDocument.open(path)
    assert db.schema_version(doc.repo.conn) == db.latest_version()
    assert doc.project.event_gap_hours == 168
    assert Path(f"{path}.bak-v{version}").exists()
    assert len(doc.events) == (2 if version == 5 else 0)
    doc.close()


def test_the_gap_is_saved_and_undoable(win):
    doc, panel = win.doc, win.events_panel
    doc.add_event("a", T1)
    doc.add_event("b", T2)
    assert panel.gap_box.currentText() == "1 week" and not panel.timeline.line.breaks()
    panel.gap_box.setCurrentIndex(panel.gap_box.findText("1 hour"))
    panel.gap_box.activated.emit(panel.gap_box.currentIndex())
    assert doc.repo.project().event_gap_hours == 1 and len(panel.timeline.line.breaks()) == 1
    assert project_dict(doc)["project"]["event_gap_hours"] == 1
    doc.undo_stack.undo()
    assert panel.gap_box.currentText() == "1 week" and not panel.timeline.line.breaks()
    doc.set_project_fields(event_gap_hours=0)
    assert panel.gap_box.currentText() == "Never"


# ----- view ----------------------------------------------------------------- #

def three(doc) -> tuple[int, int, int]:
    return (doc.add_event("Trip", T1, 1), doc.add_event("Restart", T2, 3),
            doc.add_event("Planned", T3, 2))


def test_clicks_select_and_open(win, qtbot, monkeypatch):
    panel, view = win.events_panel, win.events_panel.timeline
    a, b, c = three(win.doc)
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view.label_rect(b).center().toPoint())
    assert panel.current_event() == view.current == b
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view.marker_pos(c).toPoint())
    assert panel.current_event() == c
    opened = []
    monkeypatch.setattr(events_view, "open_event_editor", lambda _d, e, _p: opened.append(e))
    spot = view.label_rect(a).center().toPoint()
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    qtbot.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert opened == [a] and panel.current_event() == a


def test_table_and_timeline_share_the_selection_and_filter(win):
    panel, view = win.events_panel, win.events_panel.timeline
    a, b, c = three(win.doc)
    panel.show_view("table")
    panel.select_event(b)
    panel.search.setText("r")  # Trip, Restart
    panel.show_view("timeline")
    assert view.current == b and [p.id for p in view.line.events] == [a, b]
    assert "Change" not in panel.key.text() and "Upcoming" not in panel.key.text()
    panel.search.clear()
    assert [p.id for p in view.line.events] == [a, b, c]
    assert "Change" in panel.key.text() and "Upcoming" in panel.key.text()
    win.doc.delete_event(b)
    assert [p.id for p in view.line.events] == [a, c]


def test_the_keyboard_works_on_the_timeline(win, qtbot, monkeypatch):
    panel, view = win.events_panel, win.events_panel.timeline
    a, b, c = three(win.doc)
    for key, expected in ((Qt.Key.Key_Right, a), (Qt.Key.Key_Right, b), (Qt.Key.Key_Right, c),
                          (Qt.Key.Key_Right, c), (Qt.Key.Key_Left, b)):
        qtbot.keyClick(view, key)
        assert panel.current_event() == expected
    opened = []
    monkeypatch.setattr(events_view, "open_event_editor", lambda _d, e, _p: opened.append(e))
    qtbot.keyClick(view, Qt.Key.Key_Return)
    assert opened == [b]
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    assert b not in win.doc.events and panel.current_event() == c


def wheel(view, pos: QPointF, delta: int) -> None:
    view.wheelEvent(QWheelEvent(
        pos, view.viewport().mapToGlobal(pos), QPoint(), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def test_the_wheel_zooms_around_the_pointer_and_fit_resets(win, qtbot):
    view = win.events_panel.timeline
    _a, b, _c = three(win.doc)
    fitted = view.line.scale
    before = view.marker_pos(b)
    for _ in range(4):
        wheel(view, before, 120)
    assert view.line.scale > fitted and not view.auto_fit
    assert abs(view.marker_pos(b).x() - before.x()) < 5
    win.doc.add_event("Another", T2)
    assert view.line.scale > fitted  # adding an event keeps the zoom
    for _ in range(30):
        wheel(view, before, -120)
    assert view.line.scale == pytest.approx(scale_limits(
        view._boxes, WEEK, view._now, view.viewport().width())[0])
    view.zoom(3)
    win.view_actions[0].trigger()
    assert view.auto_fit


def test_dragging_moves_without_selecting(win, qtbot):
    panel, view = win.events_panel, win.events_panel.timeline
    a, _b, _c = three(win.doc)
    panel.select_event(a)
    view.zoom(50, view.marker_pos(a).x())
    bar = view.horizontalScrollBar()
    bar.setValue(100)
    start = view.label_rect(a).center().toPoint()
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(view.viewport(), start - QPoint(60, 0))
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=start - QPoint(60, 0))
    assert bar.value() == 160 and panel.current_event() == a


def test_selecting_brings_the_event_into_view(win):
    panel, view = win.events_panel, win.events_panel.timeline
    a, _b, c = three(win.doc)
    view.zoom(500, view.marker_pos(a).x())
    area = view.viewport().rect()
    for event_id in (c, a):
        panel.select_event(event_id)
        assert area.contains(view.label_rect(event_id).toAlignedRect())


def colors_near(view, pos: QPointF, radius=8) -> set[str]:
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    x0, y0 = round(pos.x() * ratio), round(pos.y() * ratio)
    r = round(radius * ratio)
    return {image.pixelColor(x, y).name() for x in range(x0 - r, x0 + r)
            for y in range(y0 - r, y0 + r)}


def test_markers_use_the_category_color_and_upcoming_ones_are_hollow(win):
    doc, view = win.doc, win.events_panel.timeline
    a, _b, c = three(doc)
    assert view.line.now_x is not None
    assert doc.event_category(a).color in colors_near(view, view.marker_pos(a), 2)
    assert doc.event_category(c).color not in colors_near(view, view.marker_pos(c), 2)
    assert doc.event_category(c).color in colors_near(view, view.marker_pos(c))
    doc.delete_event(c)
    assert view.line.now_x is None  # "now" only matters with something still to come


def test_now_moves_on_while_the_timeline_is_open(win):
    doc, view = win.doc, win.events_panel.timeline
    three(doc)
    before = view._now
    doc.now = lambda: "2026-12-02T00:00:00.000Z"
    win.events_panel.check_upcoming()
    assert view._now == before + DAY


def test_local_times_and_seconds_agree(qapp):
    for iso in (T1, "1962-07-01T10:30:00Z", "2100-01-01T00:00:00Z"):
        s = event_time.seconds(iso)
        assert event_time.from_wall(event_time.to_wall(s)) == s
        assert f"{event_time.to_wall(s):%Y-%m-%d %H:%M}" == event_time.event_time(iso)


def test_the_view_is_remembered_and_empty_states_show(win, settings, qtbot):
    panel = win.events_panel
    assert panel.stack.isHidden() and "No events yet" in panel.empty.text()
    assert win.view_actions[0].isEnabled() and not win.view_actions[1].isEnabled()
    panel.show_view("table")
    assert not win.view_actions[0].isEnabled()
    panel.show_view("timeline")
    win.close()
    again = MainWindow(settings)
    qtbot.addWidget(again)
    assert again.events_panel.view() == "timeline"


def test_popping_out_and_changing_theme_keep_the_timeline(win, qtbot):
    panel = win.events_panel
    a, _b, _c = three(win.doc)
    panel.select_event(a)
    win._toggle_events_window()
    qtbot.wait(20)
    assert panel.view() == "timeline" and panel.timeline.isVisible()
    mode = theme.manager().mode
    theme.manager().set_mode("dark")
    assert theme.DARK.base in colors_near(panel.timeline, QPointF(10, 10), 3)
    theme.manager().set_mode(mode)
    win.events_window.close()
    win.show_top("events")
    assert panel.timeline.current == a


def test_many_events_stay_quick(win):
    import time

    for i in range(1000):
        win.doc.repo.add_event(f"Event number {i}", f"2026-{i % 12 + 1:02}-{i % 28 + 1:02}"
                               f"T{i % 24:02}:00:00Z")
    win.doc._after_events()
    start = time.perf_counter()
    win.events_panel.timeline.zoom(1.25)
    win.events_panel.timeline.viewport().grab()
    assert time.perf_counter() - start < 1.0


# ----- review fixes --------------------------------------------------------- #

def hourly(doc, n=60) -> list[int]:
    return [doc.add_event(f"Event number {i}", f"2026-10-{5 + i // 24:02}T{i % 24:02}:00:00Z")
            for i in range(n)]


def test_double_click_opens_the_event_first_pressed(win, qtbot, monkeypatch):
    view = win.events_panel.timeline
    hourly(win.doc)
    qtbot.wait(20)  # laid out
    opened = []
    monkeypatch.setattr(events_view, "open_event_editor", lambda _d, e, _p: opened.append(e))
    port, left = view.viewport(), Qt.MouseButton.LeftButton
    plot = QRectF(port.rect()).adjusted(0, 0, 0, -34)
    down = view.verticalScrollBar()
    checked = 0
    for value in range(0, down.maximum() + 1, 23):
        for e in view.line.events:
            down.setValue(value)
            shown = view.label_rect(e.id).intersected(plot)
            spot = shown.center().toPoint()
            if not 2 < shown.height() < 20 or shown.width() < 4 or view.event_at(spot) != e.id:
                continue  # only labels cut off at the top or bottom
            opened.clear()
            qtbot.mousePress(port, left, pos=spot)
            qtbot.mouseRelease(port, left, pos=spot)
            qtbot.mouseDClick(port, left, pos=spot)  # the second click, as Qt reports it
            assert opened == [e.id]
            checked += 1
    assert checked > 3


def test_small_wheel_steps_add_up_to_one_notch(win):
    view = win.events_panel.timeline
    three(win.doc)
    view.zoom(2)
    before = view.line.scale
    for _ in range(12):
        wheel(view, QPointF(300, 50), 10)
    assert view.line.scale == pytest.approx(before * 1.25)


def test_ticks_follow_the_clock_through_changes():
    code = (
        "from fishy import event_time as t\n"
        "from fishy.layout.event_timeline import EventBox, layout_events, ticks\n"
        "for day, h0 in (('2026-03-08', 6), ('2026-11-01', 4)):\n"
        "    a = t.seconds(f'{day}T{h0:02}:00:00Z')\n"
        "    b = [EventBox(1, a, 100), EventBox(2, a + 4 * 3600, 100)]\n"
        "    line = layout_events(b, None, 100 / 3600)\n"
        "    print(*(k.text for k in ticks(line, 0, line.width, t.to_wall, t.from_wall)))\n"
        "a = t.seconds('2026-11-01T06:05:00Z')\n"
        "line = layout_events([EventBox(1, a, 100), EventBox(2, a + 300, 100)], None, 2)\n"
        "print(*(k.text for k in ticks(line, 0, 300, t.to_wall, t.from_wall)))")
    assert run_in_zone("America/New_York", code) == [
        "01:00 03:00 04:00 05:00 06:00", "00:00 01:00 01:00 02:00 03:00", "01:05 01:06 01:07"]


def middle(view) -> float:
    return view.line.time_at(view.horizontalScrollBar().value() + view.viewport().width() / 2)


def test_a_zoomed_view_keeps_its_place(win):
    doc, view = win.doc, win.events_panel.timeline
    hourly(doc)
    view.zoom(60)
    before = middle(view)
    early = doc.add_event("Much earlier", "2026-10-03T00:00:00Z")
    assert middle(view) == pytest.approx(before, abs=60)
    doc.add_event("Next month", "2026-11-05T00:00:00Z")
    doc.set_project_fields(event_gap_hours=0)
    assert middle(view) == pytest.approx(before, abs=60)
    doc.undo_stack.undo()
    assert middle(view) == pytest.approx(before, abs=60)
    win.events_panel.select_event(early)
    doc.update_event(early, happened_at="2026-11-06T00:00:00Z")
    assert view.viewport().rect().contains(view.label_rect(early).toAlignedRect())


def test_unusual_gaps_stay_with_their_project(win, tmp_path):
    box = win.events_panel.gap_box
    win.doc.set_project_fields(event_gap_hours=48)
    assert box.currentText() == "48 hours"
    win._set_doc(ProjectDocument.create(tmp_path / "2.fishy", "2"))
    assert box.findText("48 hours") < 0 and box.currentText() == "1 week"


def test_tooltips_show_titles_as_typed(win):
    view = win.events_panel.timeline
    a = win.doc.add_event("Up <b>coming</b> & x", T1)
    text = QTextDocument()
    text.setHtml(view._shown[a].tip)
    assert text.toPlainText().splitlines()[0] == "Up <b>coming</b> & x"


def test_ctrl_0_fits_in_the_popped_out_window(win, qtbot):
    view = win.events_panel.timeline
    three(win.doc)
    win._toggle_events_window()
    view.zoom(5)
    assert not view.auto_fit
    next(s for s in win.events_window.findChildren(QShortcut)
         if s.key() == QKeySequence("Ctrl+0")).activated.emit()
    assert view.auto_fit


def test_the_date_next_to_now_moves_with_its_tick():
    marks = [Tick(100, "Nov 30", "2026"), Tick(200, "Dec 1"), Tick(300, "Dec 2")]
    assert ruler_texts(marks, 110) == [Tick(100, "", ""), Tick(200, "Dec 1", "2026"),
                                       Tick(300, "Dec 2", "")]
    alone = [Tick(100, "09:05", "2026-12-23")]  # the tick of "now" itself keeps its date
    assert ruler_texts(alone, 100) == [Tick(100, "", "2026-12-23")]
    assert ruler_texts(marks, None) == marks


def test_clicking_overlapping_markers_goes_through_them(win, qtbot):
    panel, view = win.events_panel, win.events_panel.timeline
    ids = {win.doc.add_event(n, T1) for n in "abc"}
    qtbot.wait(20)
    spot = view.marker_pos(min(ids)).toPoint()
    seen = set()
    for _ in range(3):
        qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot)
        seen.add(panel.current_event())
        qtbot.wait(5)
    assert seen == ids
