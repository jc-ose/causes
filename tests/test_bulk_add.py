"""Bulk add: reading pasted lists, adding them as one step, and the dialog."""

from __future__ import annotations

from datetime import datetime

import pytest

from causes.bulk_add import read_causes, read_events, read_tasks


@pytest.fixture(autouse=True)
def _discard(monkeypatch):
    """Closing a dialog with text in it asks first."""
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)


def shape(text):
    return [(x.depth, x.title) for x in read_causes(text)]


@pytest.mark.parametrize("text", [
    "A\n\tB\n\t\tC\n\tD\nE", "A\n  B\n    C\n  D\nE", "- A\n  - B\n    * C\n  - D\n- E",
    "1. A\n  1.1. B\n    1.1.1. C\n  1.2. D\n2. E", "1 A\n1.1 B\n1.1.1 C\n1.2 D\n2 E",
    "•\tA\no\tB".replace("o\t", "\to\t") + "\n\t\t▪\tC\n\to\tD\n•\tE",
    "\n   A\n     B\n\n       C\n     D\n   E\n", "a) A\n  b) B\n    (c) C\n  d) D\ne) E",
    "\ufeffA\n\u00a0\u00a0B\r\n\u00a0\u00a0\u00a0C\n\u00a0\u00a0D\nE"])
def test_causes_from_common_list_styles(text):
    assert shape(text) == [(0, "A"), (1, "B"), (2, "C"), (1, "D"), (0, "E")]


def test_uneven_indents_still_nest():
    assert shape("A\n        B\n    C\n  D\nE") == [
        (0, "A"), (1, "B"), (1, "C"), (1, "D"), (0, "E")]
    assert shape("    A\nB") == [(0, "A"), (0, "B")]


@pytest.mark.parametrize("title", [
    "1.5 bar pressure drop", "3 pumps failed", "-5 °C overnight", "E. coli found",
    "A. Smith was away", "2024 model only", "*Important* note", "o-ring worn", "12:30 shift"])
def test_numbers_and_letters_that_belong_to_the_text_stay(title):
    assert shape(title) == [(0, title)]
    assert shape(f"- {title}\n- Other") == [(0, title), (0, "Other")]


def test_measurements_that_happen_to_line_up_stay():
    assert [t for _, t in shape("3 pumps failed\n4 valves failed")] == [
        "3 pumps failed", "4 valves failed"]
    assert [t for _, t in shape("1.5 bar drop\n3.5 bar drop")] == ["1.5 bar drop", "3.5 bar drop"]


def test_blank_lines_and_drawn_lines_are_skipped():
    assert shape("A\n\n-\n----\n===\n - \nB") == [(0, "A"), (0, "B")]
    assert read_causes("A\n\nB")[1].number == 2


def test_own_outline_reads_back(doc_with_cause):
    from causes.export import outline_text

    doc, cause = doc_with_cause
    doc.add_bone(cause, "sub — with a dash")
    lines = read_causes(outline_text(doc))
    assert [(x.depth, x.title) for x in lines] == [
        (doc.tree.depth(b) - 1, doc.bone(b).title) for b in doc.tree.walk()]


def test_tasks():
    got = read_tasks("- [ ] Call vendor\n- [x] Photograph  seal\n3. Check logs\n[] Order parts\n"
                     "- [ ]\n  Interview shift\n2 people to train")
    assert [(x.title, x.done) for x in got] == [
        ("Call vendor", False), ("Photograph seal", True), ("Check logs", False),
        ("Order parts", False), ("Interview shift", False), ("2 people to train", False)]


@pytest.mark.parametrize("line", [
    "2026-12-03 14:30: Pump tripped", "2026-12-03 14:30 Pump tripped",
    "- 2026/12/3 14:30 - Pump tripped", "2026-12-03\t14:30\tPump tripped",
    "2026-12-03, 2:30 PM: Pump tripped", "12/3/2026 2:30pm: Pump tripped",
    "12/3/26 14:30: Pump tripped", "3 Dec 2026 14:30: Pump tripped",
    "Dec 3, 2026 at 2:30 p.m.: Pump tripped", "Thursday, December 3rd, 2026 14:30 – Pump tripped",
    "3-Dec-2026 14:30:59: Pump tripped", "2026-12-03T14:30 Pump tripped",
    "2026-12-03: 14:30 Pump tripped", "1. 2026-12-03 14:30: Pump tripped"])
def test_event_lines(line):
    (got,) = read_events(line)
    assert (got.error, got.title, got.when, got.timed, got.utc) == (
        None, "Pump tripped", datetime(2026, 12, 3, 14, 30), True, False)


def test_event_without_a_time():
    for line in ("2026-12-03: 2 pumps tripped", "2026-12-03 2 pumps tripped"):
        (got,) = read_events(line)
        assert (got.title, got.when, got.timed) == ("2 pumps tripped", datetime(2026, 12, 3), False)


def test_event_time_zones_from_logs():
    for line in ("2026-12-03T14:30:05Z x", "2026-12-03T09:30:05.123-05:00: x",
                 "2026-12-03 16:30:05+0200 x"):
        (got,) = read_events(line)
        assert (got.when, got.utc, got.title) == (datetime(2026, 12, 3, 14, 30), True, "x")
    (got,) = read_events("2026-12-03 02:30-05:00 Outage")  # a range, not an offset
    assert (got.when.hour, got.utc, got.title) == (2, False, "05:00 Outage")


def test_day_and_month_order():
    assert read_events("03/04/2026: x", "mdy")[0].when == datetime(2026, 3, 4)
    assert read_events("03/04/2026: x", "dmy")[0].when == datetime(2026, 4, 3)
    assert read_events("03.04.2026: x", "dmy")[0].when == datetime(2026, 4, 3)
    # never quietly swapped: the next line could then be read the other way
    assert "month/day/year" in read_events("25/12/2026: x", "mdy")[0].error


@pytest.mark.parametrize("line, why", [
    ("Pump tripped", "Doesn't start with a date"), ("14:35: Alarm", "Doesn't start with a date"),
    ("Dec 3: Alarm", "The date needs a year"), ("12/3: Alarm", "The date needs a year"),
    ("2026-02-30: Alarm", "“2026-02-30” isn't a date"), ("2026-12-03", "Needs a title"),
    ("2026-12-03 25:00: Alarm", "“25:00” isn't a time"), ("2026-12-03 14:30:", "Needs a title"),
    ("0026-12-03: Alarm", "The year must be 1900 to 2999"),
    ("2026-12-03 13:00 PM: Alarm", "isn't a time")])
def test_event_problems(line, why):
    assert why in read_events(line)[0].error


# ----- the document -------------------------------------------------------- #


def _state(doc):
    r = doc.repo
    return (r.bones(), r.tasks(), r.task_links(), r.events())


def test_add_bones_is_one_step(qtbot, doc_with_cause, qtmodeltester):
    doc, cause = doc_with_cause
    other = doc.add_bone(cause, "existing")
    before, steps = _state(doc), doc.undo_stack.count()
    ids = doc.add_bones(cause, [(0, "A"), (1, "B"), (2, "C"), (1, "D"), (0, "E")])
    assert doc.undo_stack.count() == steps + 1 and doc.undo_stack.undoText() == "Add 5 causes"
    a, b, c, d, e = ids
    assert doc.tree.kids(cause) == [other, a, e]
    assert doc.tree.kids(a) == [b, d] and doc.tree.kids(b) == [c]
    after = _state(doc)
    task = doc.add_task("t", [c])
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    assert _state(doc) == before and task not in doc.tasks
    doc.undo_stack.redo()
    assert _state(doc) == after  # the same ids, stamps and order
    doc.undo_stack.redo()
    assert list(doc.tasks[task].bone_ids) == [c]
    qtmodeltester.check(doc.model)


def test_add_bones_at_the_top_level(doc):
    cats = len(doc.tree.roots())
    a, b, c = doc.add_bones(None, [(0, "A"), (1, "B"), (0, "C")])
    assert doc.tree.roots()[cats:] == [a, c]
    assert doc.bone(a).is_category and doc.bone(a).level_id is None
    assert not doc.bone(b).is_category and doc.bone(b).level_id
    doc.undo_stack.undo()
    assert len(doc.tree.roots()) == cats


def test_model_rows_stay_in_step(doc_with_cause):
    """A view keeps other rows' positions through the add, the undo and the redo."""
    from PySide6.QtCore import QPersistentModelIndex

    from causes.models.bone_tree_model import BoneIdRole

    doc, cause = doc_with_cause
    sibling = doc.add_bone(doc.bone(cause).parent_id, "after")
    kept = {i: QPersistentModelIndex(doc.model.index_for(i)) for i in (cause, sibling)}
    ids = doc.add_bones(cause, [(0, "A"), (1, "B"), (0, "C")])
    kept[ids[0]] = QPersistentModelIndex(doc.model.index_for(ids[0]))
    doc.undo_stack.undo()
    assert not kept.pop(ids[0]).isValid()
    doc.undo_stack.redo()
    for bone_id, index in kept.items():
        assert index.isValid() and index.data(BoneIdRole) == bone_id


def test_add_tasks_and_events(doc_with_cause):
    doc, cause = doc_with_cause
    before = _state(doc)
    tasks = doc.add_tasks([("a", False), ("b", True)], [cause])
    assert [doc.is_task_done(t) for t in tasks] == [False, True]
    assert doc.undo_stack.undoText() == "Add 2 tasks"
    cat = doc.ordered_event_categories()[0].id
    events = doc.add_events([("x", "2026-12-03T14:30:00.000Z")], cat)
    assert doc.undo_stack.undoText() == "Add 1 event" and doc.events[events[0]].category_id == cat
    after = _state(doc)
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    assert _state(doc) == before
    doc.undo_stack.redo()
    doc.undo_stack.redo()
    assert _state(doc) == after


def test_nothing_is_added_if_one_fails(doc):
    before, steps = _state(doc), doc.undo_stack.count()
    assert doc.add_events([("ok", "2026-12-03T14:30:00.000Z"), (" ", "2026-12-03T14:30:00Z")]) \
        is None
    assert doc.add_bones(9999, [(0, "x")]) is None
    assert _state(doc) == before and doc.undo_stack.count() == steps
    assert doc.add_tasks([]) == [] and doc.undo_stack.count() == steps


# ----- the dialog ---------------------------------------------------------- #


def _dialog(qtbot, doc, kind="causes", bone=None):
    from causes.views.bulk_add import BulkAddDialog

    dlg = BulkAddDialog(doc, kind, bone)
    qtbot.addWidget(dlg)
    dlg.show()
    return dlg


def _rows(tree):
    out = []

    def walk(item, depth):
        out.append((depth, *(item.text(c) for c in range(tree.columnCount()))))
        for i in range(item.childCount()):
            walk(item.child(i), depth + 1)

    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i), 0)
    return out


def test_causes_preview_shows_the_numbers_they_get(qtbot, doc_with_cause):
    doc, cause = doc_with_cause
    doc.add_bone(cause, "existing")
    dlg = _dialog(qtbot, doc, "causes", cause)
    assert not dlg.add_btn.isEnabled()
    dlg.causes.text.setPlainText("- A\n  - B\n    - C\n- D")
    assert dlg.add_btn.text() == "Add 4 causes"  # at once; the preview follows
    qtbot.waitUntil(lambda: len(_rows(dlg.causes.preview)) == 4)
    shown = _rows(dlg.causes.preview)
    assert shown == [(0, "1.1.2  A"), (1, "1.1.2.1  B"), (2, "1.1.2.1.1  C"), (0, "1.1.3  D")]
    dlg.add_btn.click()
    assert not dlg.isVisible()
    assert [f"{doc.numbers[i]}  {doc.bone(i).title}" for i in dlg.added["causes"]] == \
        [text for _, text in shown]


def test_causes_at_the_top_level_are_called_categories(qtbot, doc):
    dlg = _dialog(qtbot, doc)
    dlg.causes.text.setPlainText("A\n  B\n  C\nD")
    assert dlg.add_btn.text() == "Add 2 categories and 2 causes"
    dlg.causes.parent_box.setCurrentIndex(1)
    dlg.causes.parent_box.activated.emit(1)
    assert dlg.add_btn.text() == "Add 4 causes"
    assert _rows(dlg.causes.preview)[0] == (0, "1.1  A")


def test_events_preview_and_errors(qtbot, doc):
    dlg = _dialog(qtbot, doc, "events")
    page = dlg.events
    page.order.setCurrentIndex(page.order.findData("mdy"))
    page.text.setPlainText("03/04/2026 2:30 PM: Tripped\nnonsense\n2026-12-03: Replaced")
    page.refresh()
    rows = _rows(page.preview)
    assert rows[0] == (0, "4 Mar 2026  14:30", "Tripped")
    assert rows[1][1] == "⚠ Line 2" and "nonsense" in rows[1][2]
    assert not dlg.add_btn.isEnabled() and "1 line to fix" in dlg.summary.text()
    dlg.accept()  # Ctrl+Enter
    assert dlg.isVisible() and not doc.events
    page.preview.itemClicked.emit(page.preview.topLevelItem(1), 0)
    assert page.text.textCursor().selectedText() == "nonsense"
    page.text.insertPlainText("2026-12-05 08:00: Restarted")
    assert dlg.add_btn.text() == "Add 3 events" and "1 without a time" in dlg.summary.text()
    page.order.setCurrentIndex(page.order.findData("dmy"))
    page.order.activated.emit(1)
    assert _rows(page.preview)[0][1] == "3 Apr 2026  14:30"
    dlg.accept()
    from causes.event_time import event_time
    assert [event_time(e.happened_at) for e in doc.events.values()] == [
        "2026-04-03 14:30", "2026-12-03 00:00", "2026-12-05 08:00"]


def test_utc_events_are_shown_and_stored_right(qtbot, doc):
    dlg = _dialog(qtbot, doc, "events")
    dlg.events.text.setPlainText("2026-12-03T14:30:05Z Tripped")
    dlg.accept()
    assert [e.happened_at for e in doc.events.values()] == ["2026-12-03T14:30:00.000Z"]


def test_tasks_link_to_the_chosen_bone(qtbot, doc_with_cause):
    doc, cause = doc_with_cause
    dlg = _dialog(qtbot, doc, "tasks", cause)
    dlg.tasks.text.setPlainText("[x] a\nb")
    dlg.accept()
    assert [(t.title, list(t.bone_ids)) for t in doc.tasks.values()] == [("a", [cause]),
                                                                        ("b", [cause])]


def test_text_on_another_tab_is_kept(qtbot, doc):
    dlg = _dialog(qtbot, doc, "tasks")
    dlg.events.text.setPlainText("2026-12-03: x")
    dlg.tasks.text.setPlainText("a")
    dlg.accept()
    assert dlg.isVisible() and dlg.page is dlg.events and len(doc.tasks) == 1
    assert dlg.tasks.text.toPlainText() == ""
    dlg.accept()
    assert not dlg.isVisible() and {k: len(v) for k, v in dlg.added.items()} == {
        "tasks": 1, "events": 1}


def test_cancel_asks_only_when_something_was_typed(qtbot, doc, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    asked = []
    answer = QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    dlg = _dialog(qtbot, doc)
    dlg.causes.text.setPlainText("A")
    dlg.reject()
    assert asked and dlg.isVisible()
    dlg.causes.text.clear()
    dlg.reject()
    assert len(asked) == 1 and not dlg.isVisible()


# ----- the app ------------------------------------------------------------- #


@pytest.fixture
def win(qtbot, tmp_path, tmp_settings):
    from causes.app import MainWindow, create_sample_project

    path = tmp_path / "s.causes"
    create_sample_project(path).close()
    w = MainWindow(settings=tmp_settings)
    qtbot.addWidget(w)
    w.show()
    w.open_project(path)
    yield w
    w.close()


def _answer(monkeypatch, text, seen):
    from causes.views.bulk_add import BulkAddDialog

    def run(dlg):
        seen.append((dlg.KINDS[dlg.tabs.currentIndex()], dlg.causes.parent_box.currentData(),
                     dlg.tasks.bone_box.currentData(), dlg.parent()))
        dlg.page.text.setPlainText(text)
        dlg.accept()

    monkeypatch.setattr(BulkAddDialog, "exec", run)


def test_from_causes_mode(win, monkeypatch):
    seen = []
    _answer(monkeypatch, "A\n  B\n    C", seen)
    cause = win.doc.tree.kids(win.doc.tree.roots()[0])[0]
    win.select_bone(cause)
    win.bulk_add("causes")
    assert seen == [("causes", cause, cause, win)]
    a = win.doc.tree.kids(cause)[-1]
    assert win.tree.current_bone() == a
    b = win.doc.tree.kids(a)[0]
    for bone in (a, b):  # opened up, so all of them show
        assert win.tree.isExpanded(win.doc.model.index_for(bone))
    assert "Added 3 causes" in win.statusBar().currentMessage()
    win.doc.undo_stack.undo()
    assert a not in win.doc.tree.bones


def test_from_events_mode_and_the_tasks_window(win, monkeypatch):
    seen = []
    _answer(monkeypatch, "2026-12-03: x\n2026-12-04: y", seen)
    win.show_mode("events")
    before = set(win.doc.events)
    win.events_panel.search.setText("nothing has this")
    win.events_panel.bulk_btn.click()
    assert seen[-1][0] == "events" and seen[-1][3] is win
    assert win.events_panel.current_event() == min(set(win.doc.events) - before)
    assert len(win.events_panel.proxy.visible_event_ids()) == len(before) + 2
    win.bulk_add("causes")  # Ctrl+Shift+B here means events
    assert seen[-1][0] == "events"
    win.show_tasks()
    win.select_bone(win.doc.tree.roots()[0])
    win.tasks_window.bulk_btn.click()
    assert seen[-1][0] == "tasks" and seen[-1][2] is None and seen[-1][3] is win.tasks_window


def test_the_filter_is_mentioned_when_it_hides_some(win, monkeypatch):
    from causes.filtering import BoneFilter

    _answer(monkeypatch, "A\nB", [])
    win.bone_filter = BoneFilter(text="zzzz")
    win._reapply_filter()
    win.select_bone(win.doc.tree.roots()[0])
    win.bulk_add("causes")
    assert "hiding some" in win.statusBar().currentMessage()


# ----- pasting from Word, and typing nested lists --------------------------- #


def test_word_lists_lose_their_indents_but_not_their_levels():
    expected = [(0, "A"), (1, "B"), (2, "C"), (1, "D"), (0, "E")]
    assert shape("•\tA\no\tB\n▪\tC\no\tD\n•\tE") == expected
    assert shape("\uf0b7\tA\no\tB\n\uf0a7\tC\no\tD\n\uf0b7\tE") == expected
    assert shape("·\tA\no\tB\n§\tC\no\tD\n·\tE") == expected
    assert shape("- A\n* B") == [(0, "A"), (0, "B")]  # typed by hand: just two styles
    assert shape("1.\tA\na.\tB\nii)\tC") == [(0, "A"), (0, "B"), (0, "C")]


def test_tab_indents_the_selected_lines(qtbot, doc):
    from PySide6.QtCore import Qt

    dlg = _dialog(qtbot, doc)
    text = dlg.causes.text
    text.setPlainText("A\nB\nC")
    text.moveCursor(text.textCursor().MoveOperation.Down)
    text.moveCursor(text.textCursor().MoveOperation.End, text.textCursor().MoveMode.KeepAnchor)
    qtbot.keyClick(text, Qt.Key.Key_Tab)
    assert text.toPlainText() == "A\n\tB\n\tC"
    qtbot.keyClick(text, Qt.Key.Key_Tab)
    qtbot.keyClick(text, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert text.toPlainText() == "A\n\tB\n\tC"
    text.undo()  # each is one step
    assert text.toPlainText() == "A\n\t\tB\n\t\tC"


def test_a_new_line_keeps_the_indent(qtbot, doc):
    from PySide6.QtCore import Qt

    dlg = _dialog(qtbot, doc)
    text = dlg.causes.text
    for key in (Qt.Key.Key_A, Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_B, Qt.Key.Key_Return,
                Qt.Key.Key_C, Qt.Key.Key_Return, Qt.Key.Key_Backtab, Qt.Key.Key_D):
        qtbot.keyClick(text, key)
    assert text.toPlainText() == "a\n\tb\n\tc\nd"
