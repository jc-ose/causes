"""A readable, sized and exportable event diagram, and a lighter top toolbar
(docs/superpowers/specs/2026-12-31-event-diagram-design.md)."""

from __future__ import annotations

import random
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QComboBox, QInputDialog, QToolBar

from causes import theme
from causes.app import MainWindow
from causes.document import ProjectDocument
from causes.export import build_event_scene, default_options, export_file, render_image
from causes.export.data import project_dict
from causes.export.events import DEFAULT_WIDTH
from causes.layout.event_timeline import EventBox, Tick, layout_events
from causes.storage import db
from causes.views import export_dialog
from causes.views.event_art import FLAG_MAX, ruler_texts
from causes.views.export_dialog import ExportDialog

DATA = Path(__file__).parent / "data"
LONG = ("Night shift reported a grinding noise from the gearbox on line three, then the "
        "guard door interlock tripped twice before anyone could reach the panel")
T = "2026-11-{:02}T08:15:00Z"


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(w)
    w.resize(1500, 900)
    w.show()
    doc = ProjectDocument.create(tmp_path / "s.causes", "S", "P", display_name="T")
    doc.now = lambda: "2026-12-01T00:00:00.000Z"
    w._set_doc(doc)
    w.show_mode("events")
    w.events_panel.show_view("timeline")
    yield w
    w.close()


def shown_whole(widget) -> bool:
    QApplication.processEvents()
    return widget.isVisible() and widget.visibleRegion().boundingRect() == widget.rect()


def choose(box: QComboBox, text: str) -> None:
    box.setCurrentIndex(box.findText(text))
    box.activated.emit(box.currentIndex())


# ----- top toolbar ---------------------------------------------------------- #

def test_theme_is_only_in_settings_and_problem_is_compact(win):
    main = next(b for b in win.findChildren(QToolBar) if b.windowTitle() == "Main")
    assert main.findChildren(QComboBox) == []
    assert win.problem_edit.width() <= 280
    win.doc.set_project_fields(problem_statement="Seals <b>fail</b> " + LONG)
    assert LONG in win.problem_edit.toolTip()
    assert "&lt;b&gt;" in win.problem_edit.toolTip()  # shown as typed


# ----- flags ---------------------------------------------------------------- #

@pytest.mark.parametrize("seed", range(6))
def test_flags_of_any_height_never_overlap(seed):
    rng = random.Random(seed)
    line = layout_events([EventBox(i, rng.randrange(10 ** 6), rng.uniform(60, 190),
                                   rng.uniform(34, 160)) for i in range(60)], None, 0.001)
    for above in (True, False):
        side = [p for p in line.events if p.above is above]
        for i, a in enumerate(side):
            assert a.top + a.height < 0 if above else a.top > 0
            assert (line.above if above else line.below) >= (
                -a.top if above else a.top + a.height)
            for b in side[i + 1:]:
                assert (a.x + a.width <= b.x or b.x + b.width <= a.x
                        or a.top + a.height <= b.top or b.top + b.height <= a.top)


@pytest.mark.parametrize("title", [LONG, "x" * 150])
def test_long_titles_wrap_in_full(win, title):
    view = win.events_panel.timeline
    short, long = win.doc.add_event("Trip", T.format(1)), win.doc.add_event(title, T.format(3))
    lines = view._shown[long].title.split("\n")
    assert len(lines) > 3
    if title == LONG:
        assert " ".join(lines) == LONG  # breaks only between words
    else:
        assert "".join(lines) == title
    a, b = view.label_rect(short), view.label_rect(long)
    assert b.height() > 2 * a.height() and b.width() <= FLAG_MAX
    assert view.event_at(b.bottomRight().toPoint() - QPoint(4, 4)) == long  # clickable there too


# ----- max width ------------------------------------------------------------- #

def two(doc):
    return doc.add_event("First", T.format(1), 1), doc.add_event("Last", T.format(7), 2)


def test_max_width_narrows_centers_saves_and_undoes(win):
    panel, view, doc = win.events_panel, win.events_panel.timeline, win.doc
    a, b = two(doc)
    wide = view.marker_pos(b).x() - view.marker_pos(a).x()
    assert panel.width_box.currentText() == "Fill window"
    view.zoom(3)
    choose(panel.width_box, "800 px")
    assert view.auto_fit  # so that the choice shows
    assert view.marker_pos(b).x() - view.marker_pos(a).x() < min(wide, 800)
    side = (view.viewport().width() - 800) / 2
    assert view.origin().x() == pytest.approx(side)
    assert view.label_rect(b).right() <= side + 800
    assert view.event_at(view.marker_pos(b).toPoint()) == b
    assert doc.repo.project().event_max_width == 800
    assert project_dict(doc)["project"]["event_max_width"] == 800
    doc.undo_stack.undo()
    assert panel.width_box.currentText() == "Fill window" and view.origin().x() == 0


def test_many_shortened_gaps_still_respect_the_width(win):
    # Ten days apart: every gap is a break, eight of them.
    ids = [win.doc.add_event(f"Event {i}", f"2026-{1 + i // 3:02}-{1 + i % 3 * 10:02}T08:00:00Z")
           for i in range(9)]
    ids.append(win.doc.add_event("Soon after", "2026-01-01T19:00:00Z"))
    win.doc.set_project_fields(event_max_width=800)
    assert len(win.events_panel.timeline.line.breaks()) == 8
    assert win.events_panel.timeline.line.width <= 800
    scene = build_event_scene(win.doc, ids, default_options(win.doc))
    assert scene.timeline.line.width <= 800


def test_dates_close_together_are_shortened():
    marks = [Tick(0, "10:00", "2026-09-21"), Tick(100, "09:05", "2026-10-14"),
             Tick(160, "03:15", "2026-11-02"), Tick(300, "07:00", "2026-11-30")]
    assert [m.context for m in ruler_texts(marks, None)] == [
        "2026-09-21", "Oct 14", "Nov 2", "2026-11-30"]


def test_titles_with_emoji_wrap(win):
    e = win.doc.add_event("🔧 Seal 🔧 " * 12, T.format(1))
    title = win.events_panel.timeline._shown[e].title
    assert "�" not in title and title.count("🔧") == 24


def test_zoom_stays_on_the_pointer_with_a_max_width(win):
    view = win.events_panel.timeline
    a, b = two(win.doc)
    win.doc.set_project_fields(event_max_width=800)
    view.zoom(8, view.marker_pos(b).x())  # until it fits, it grows from the center instead
    assert view.line.width > view.viewport().width()
    at = view.marker_pos(b).x()
    view.zoom(1.25, at)
    assert abs(view.marker_pos(b).x() - at) < 3


def test_a_width_of_your_own(win, monkeypatch):
    panel = win.events_panel
    two(win.doc)
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_a, **_k: (950, True))
    choose(panel.width_box, "Custom…")
    assert win.doc.project.event_max_width == 950
    assert panel.width_box.currentText() == "950 px"
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_a, **_k: (0, False))
    choose(panel.width_box, "Custom…")
    assert win.doc.project.event_max_width == 950
    assert panel.width_box.currentText() == "950 px"


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
def test_old_files_fill_the_window(tmp_path, version, qapp):
    path = tmp_path / f"v{version}.fishy"
    shutil.copy(DATA / path.name, path)
    doc = ProjectDocument.open(path)
    assert db.schema_version(doc.repo.conn) == db.latest_version() == 7
    assert doc.project.event_max_width == 0
    doc.close()


# ----- copy and export -------------------------------------------------------- #

def colors(image, step=1) -> set[str]:
    return {image.pixelColor(x, y).name() for x in range(0, image.width(), step)
            for y in range(0, image.height(), step)}


def test_copy_follows_the_mode(win):
    two(win.doc)
    win.doc.add_bone(None, "Machine")
    red = win.doc.event_category(win.doc.add_event("Third", T.format(4), 1)).color
    win.copy_image_act.trigger()
    events = QApplication.clipboard().image()
    assert QColor(red).name() in colors(events)
    assert "event" in win.copy_image_act.text()
    win.show_mode("causes")
    assert "event" not in win.copy_image_act.text()
    win.copy_image_act.trigger()
    assert QApplication.clipboard().image().size() != events.size()


def test_exports_use_max_width_whatever_the_window_or_zoom(win):
    ids = list(two(win.doc))
    opts = default_options(win.doc)
    natural = build_event_scene(win.doc, ids, opts)
    assert DEFAULT_WIDTH - 200 < natural.timeline.line.width <= DEFAULT_WIDTH
    win.doc.set_project_fields(event_max_width=800)
    win.events_panel.timeline.zoom(9)
    scene = build_event_scene(win.doc, ids, opts)
    assert 600 < scene.timeline.line.width <= 800
    win.resize(1100, 700)
    assert build_event_scene(win.doc, ids, opts).sceneRect() == scene.sceneRect()


def test_exports_are_light_and_hold_everything(win, monkeypatch):
    ids = [win.doc.add_event(LONG, T.format(d), 1 + d % 3) for d in range(1, 12)]
    monkeypatch.setattr(theme, "_current", theme.DARK)
    scene = build_event_scene(win.doc, ids, default_options(win.doc))
    image = render_image(scene, 1.0)
    assert image.pixelColor(2, 2).name() == "#ffffff"
    assert not {theme.DARK.base, theme.DARK.card} & colors(image)
    for item in scene.items():
        assert scene.sceneRect().contains(item.sceneBoundingRect())


def test_only_events_that_match_the_filter(win, monkeypatch):
    a, _b = two(win.doc)
    win.events_panel.search.setText("First")
    seen = []
    monkeypatch.setattr(export_dialog.ExportDialog, "exec",
                        lambda self: seen.append(self.event_ids) or 0)
    win.export_act.trigger()
    win.show_mode("causes")
    win.export_act.trigger()
    assert seen == [[a], None]


def test_nothing_to_export(win):
    QApplication.clipboard().setText("mine")
    win.copy_image_act.trigger()
    win.export_act.trigger()  # doesn't open the dialog, which would block here
    assert QApplication.clipboard().text() == "mine"
    assert "No events" in win.statusBar().currentMessage()


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_the_dialog_writes_each_format(win, tmp_path, fmt):
    ids = list(two(win.doc))
    win.settings.setValue("export/expanded", True)
    dlg = ExportDialog(win.doc, win.measure, win.settings, str(win.doc.path), win, event_ids=ids)
    dlg.format_buttons[fmt].setChecked(True)
    assert dlg.suggested_path().endswith(f"_S_events.{fmt}")
    assert dlg.status.isHidden() and dlg.expanded.isHidden()
    dlg.legend.setChecked(False)
    out = tmp_path / f"out.{fmt}"
    assert dlg.export(str(out)) and out.stat().st_size > 500
    assert str(win.settings.value("export/expanded")).lower() == "true"  # left alone
    again = ExportDialog(win.doc, win.measure, win.settings, None, win, event_ids=ids)
    assert not again.legend.isChecked()
    assert ExportDialog(win.doc, win.measure, win.settings).legend.isChecked()


def test_svg_text_is_text(win, tmp_path):
    scene = build_event_scene(win.doc, list(two(win.doc)), default_options(win.doc))
    export_file(scene, tmp_path / "e.svg")
    svg = (tmp_path / "e.svg").read_text(encoding="utf-8")
    assert "First" in svg and "Incident" in svg


def test_the_popped_out_window_copies_and_exports_events(win, monkeypatch):
    two(win.doc)
    panel = win.events_panel
    assert not panel.image_act.isVisible()
    win._toggle_events_window()
    window = win.events_window
    assert panel.image_act.isVisible()
    assert shown_whole(panel.pop_btn)
    QApplication.clipboard().clear()
    panel.image_menu.actions()[1].trigger()
    assert not QApplication.clipboard().image().isNull()
    assert "copied" in window.statusBar().currentMessage()
    seen = []
    monkeypatch.setattr(export_dialog.ExportDialog, "exec",
                        lambda self: seen.append((self.event_ids, self.parent())) or 0)
    panel.image_menu.actions()[0].trigger()
    assert len(seen[0][0]) == 2 and seen[0][1] is window
    keys = {s.key() for s in window.findChildren(QShortcut)}
    assert {QKeySequence("Ctrl+Shift+E"), QKeySequence("Ctrl+Shift+C")} <= keys
    window.close()
    assert not panel.image_act.isVisible()
