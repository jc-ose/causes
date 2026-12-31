"""Phase 2 (2026-12): evidence offered after level changes and task closures.

Plan: docs/superpowers/plans/2026-12-22-phase-2-evidence-prompts.md
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QDialog, QInputDialog, QLabel

from causes.app import MainWindow, create_sample_project
from causes.domain import Task
from causes.evidence_offer import level_offer, quote_plain, task_offer
from causes.markdown_render import render, summary_line, task_ids
from causes.models.task_table_model import TaskCol
from causes.task_markup import pending_tasks
from causes.views.evidence import EntryEditor


@pytest.fixture
def win(qtbot, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    w = MainWindow(settings)
    qtbot.addWidget(w)
    w.show()
    w._set_doc(create_sample_project(tmp_path / "s.causes"))
    return w


def cause(doc, title="c", parent=None):
    return doc.add_bone(doc.tree.roots()[0] if parent is None else parent, title)


def level(doc, name):
    return next(lv.id for lv in doc.levels.values() if lv.name == name)


def answer_editor(monkeypatch, *results):
    """Answer EntryEditor.exec in turn; returns the editors' (title, body)."""
    seen, answers = [], list(results)

    def exec_(self):
        seen.append((self.entry_title(), self.body()))
        return answers.pop(0)

    monkeypatch.setattr(EntryEditor, "exec", exec_)
    return seen


def test_level_template():
    offer = level_offer("Potential_Contributor", "Root Cause", 7, 2)
    assert offer.message == offer.title == \
        "Level changed: Potential_Contributor → Root Cause"
    assert offer.body == "**Level:** Potential\\_Contributor → Root Cause\n\n## Details\n\n"
    assert (offer.bone_ids, offer.level_id, offer.task_id) == ((7,), 2, None)


def test_task_template():
    task = Task(id=14, title="Inspect pump seal", state_id=4, notes="Seal *worn*",
                assignee="A | B", due_date="2026-12-20", critical=True)
    offer = task_offer(task, "2026-12-22 09:15", [5], [2, 5])
    assert offer.title == "Task closed: Inspect pump seal"
    assert offer.body == (
        "[[task:14]]\n\n"
        "| Closed | Assignee | Due | Critical | Bones |\n"
        "|---|---|---|---|---|\n"
        "| 2026-12-22 09:15 | A \\| B | 2026-12-20 | Yes | [[bone:2]], [[bone:5]] |\n\n"
        "> Seal \\*worn\\*\n\n"
        "## Details\n\n")
    assert offer.bone_ids == (5,) and offer.task_id == 14
    html = render(offer.body, {2: "1 People", 5: "1.1 Seal"}.get)
    assert "<td>A | B</td>" in html and "1.1 Seal" in html


def test_empty_task_fields_show_a_dash_and_no_quote():
    offer = task_offer(Task(id=1, title="t", state_id=4), "now", [5], [5])
    assert "| now | — | — | No | [[bone:5]] |" in offer.body and ">" not in offer.body


NOTES = ("- [ ] call vendor\n- [[task:new]] order part\nsee [[task:5]] and [[bone:3]]\n"
         "\n# not a heading\n1. first\n```\n<b>x</b> & a|b\n---\nhead\n:-:")


def test_copied_notes_are_inert(qapp):
    assert quote_plain("") == quote_plain("\n") == ""
    quoted = quote_plain(NOTES)
    assert pending_tasks(quoted) == [] and task_ids(quoted) == []
    page = QTextDocument()
    page.setHtml(render(quoted, {3: "WRONG"}.get))
    shown = [line.strip() for line in page.toPlainText().splitlines() if line.strip()]
    assert shown == [line for line in NOTES.splitlines() if line]


def test_level_change_offers_and_undo_withdraws(doc):
    bone = cause(doc)
    doc.set_level(bone, level(doc, "Root Cause"))
    assert doc.evidence_offer.message == "Level changed: Potential Contributor → Root Cause"
    assert doc.evidence_offer.bone_ids == (bone,)
    doc.add_task("unrelated")
    assert doc.evidence_offer is not None
    doc.undo_stack.undo()
    assert doc.evidence_offer is not None
    doc.undo_stack.undo()
    assert doc.evidence_offer is None
    doc.undo_stack.redo()
    assert doc.evidence_offer is None


def test_only_the_changed_bone_is_offered(doc):
    parent = cause(doc, "P")
    child = cause(doc, "C", parent)
    doc.set_level(child, level(doc, "Root Cause"))
    assert doc.evidence_offer.bone_ids == (child,)  # not the parent it rolls up to
    doc.dismiss_evidence_offer()
    doc.set_pinned(parent, True)
    doc.set_pinned(parent, False)
    doc.set_level(parent, level(doc, "Root Cause"))  # pins the level already shown
    doc.set_level(child, level(doc, "Root Cause"))
    assert doc.evidence_offer is None
    doc.set_level(parent, level(doc, "Ruled Out"))
    assert doc.evidence_offer.title == "Level changed: Root Cause → Ruled Out"


def test_task_closure_offers_and_reopening_withdraws(doc):
    bone = cause(doc)
    task = doc.add_task("Inspect", [bone])
    doc.toggle_task(task)
    assert doc.evidence_offer.title == "Task closed: Inspect"
    doc.toggle_task(task)
    assert doc.evidence_offer is None
    doc.toggle_task(task)
    doc.delete_task(task)
    assert doc.evidence_offer is None
    doc.toggle_task(doc.add_task("Inspect again", [bone]))
    doc.delete_bone(bone)
    assert doc.evidence_offer is None


def test_who_receives_task_evidence(doc):
    cat, other = doc.tree.roots()[:2]
    a, b = cause(doc, "a"), cause(doc, "b")
    sub = cause(doc, "sub", a)
    elsewhere = cause(doc, "e", other)

    def offered(bones, from_bone=None):
        doc.dismiss_evidence_offer()
        doc.toggle_task(doc.add_task("t", bones), from_bone)
        return doc.evidence_offer and doc.evidence_offer.bone_ids

    assert offered([cat]) is None and offered([]) is None
    assert offered([b, a, cat]) == (a, b)  # causes only, in section order
    assert offered([a, b], from_bone=b) == (b,)
    assert offered([a, elsewhere], from_bone=cat) == (a,)
    assert offered([sub, b], from_bone=a) == (sub,)  # rolled up to a parent cause
    assert offered([cat, elsewhere], from_bone=cat) == (elsewhere,)


def first_cause(win):
    return next(b for b in win.doc.tree.walk()
                if not win.doc.bone(b).is_category and not win.doc.tree.kids(b))


def change_level(win, bone):
    target = next(lv for lv in win.doc.levels if lv != win.doc.effective[bone])
    win.doc.set_level(bone, target)


def test_bar_appears_without_taking_focus(win, qtbot):
    bone = first_cause(win)
    win.select_bone(bone)
    win.activateWindow()
    win.tree.setFocus()
    before = win.focusWidget()
    bar = win.details.offer_bar
    assert not bar.isVisible()
    change_level(win, bone)
    assert bar.isVisible() and bar.label.text() == win.doc.evidence_offer.message
    assert win.focusWidget() is before
    bar.close_btn.click()
    assert not bar.isVisible() and win.doc.evidence_offer is None
    change_level(win, bone)
    win.select_bone(win.doc.tree.roots()[1])
    assert not bar.isVisible() and win.doc.evidence_offer is None


def test_cancel_keeps_the_offer_and_save_uses_it(win, monkeypatch):
    bone = first_cause(win)
    win.select_bone(bone)
    change_level(win, bone)
    offer, entries = win.doc.evidence_offer, len(win.doc.log_entries(bone))
    seen = answer_editor(monkeypatch, QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted)
    win.details.offer_bar.add_btn.click()
    assert len(win.doc.log_entries(bone)) == entries and win.doc.evidence_offer is offer
    win.details.offer_bar.add_btn.click()
    assert seen == [(offer.title, offer.body)] * 2
    entry = win.doc.log_entries(bone)[-1]
    assert entry.title == offer.title and win.doc.evidence_offer is None
    assert win.details.evidence.card_for(entry.id) is not None
    level_now = win.doc.effective[bone]
    win.doc.undo_stack.undo()  # the entry only, not the level change
    assert len(win.doc.log_entries(bone)) == entries and win.doc.effective[bone] == level_now


def test_several_causes_ask_which(win, monkeypatch):
    a, b = [x for x in win.doc.tree.walk() if not win.doc.bone(x).is_category][:2]
    win.doc.toggle_task(win.doc.add_task("t", [a, b]))
    asked = []

    def pick(_parent, _title, _label, names, *_a, **_k):
        asked.append(names)
        return names[1], len(asked) > 1  # cancelled the first time

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(pick))
    answer_editor(monkeypatch, QDialog.DialogCode.Accepted)
    win.details.offer_bar.add_btn.click()
    assert win.doc.evidence_offer is not None
    win.details.offer_bar.add_btn.click()
    assert len(asked[0]) == 2 and win.doc.log_entries(b)[-1].title == "Task closed: t"
    assert win.tree.current_bone() == b


@pytest.mark.parametrize("how", ["click", "cycle", "menu"])
def test_task_list_offers_its_own_bone(win, how):
    a, b = [x for x in win.doc.tree.walk() if not win.doc.bone(x).is_category][:2]
    task = win.doc.add_task("t", [a, b])
    win.select_bone(b)
    section = win.details.tasks
    section.list.setCurrentItem(section.item_for(task))
    if how == "click":
        section._clicked(section.item_for(task), section.COL_SYMBOL)
    elif how == "cycle":
        while not win.doc.is_task_done(task):
            section.cycle_current()
    else:
        done = next(s for s in win.doc.ordered_task_states() if s.role == "done")
        menu = section.state_menu_for(task)
        next(x for x in menu.actions() if x.text().endswith(done.name)).trigger()
    assert win.doc.evidence_offer.bone_ids == (b,)


def test_tasks_window_shows_the_same_offer(win, qtbot, monkeypatch):
    bone = first_cause(win)
    task = win.doc.add_task("t", [bone])
    win.tasks_act.trigger()
    window = win.tasks_window
    index = window.proxy.mapFromSource(window.model.index(window.model.row_for(task),
                                                          TaskCol.STATE))
    qtbot.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton,
                     pos=window.table.visualRect(index).center())
    assert win.doc.is_task_done(task)
    assert window.offer_bar.isVisible() and win.details.offer_bar.isVisible()
    answer_editor(monkeypatch, QDialog.DialogCode.Accepted)
    window.offer_bar.add_btn.click()
    assert win.doc.log_entries(bone)[-1].title == "Task closed: t"
    assert not window.offer_bar.isVisible() and not win.details.offer_bar.isVisible()


def test_offer_goes_when_its_bone_becomes_a_category(doc):
    bone, other = cause(doc, "a"), cause(doc, "b")
    doc.set_level(bone, level(doc, "Root Cause"))
    doc.move_bone(bone, None, 0)
    assert doc.evidence_offer is None  # categories can't hold evidence
    third = cause(doc, "c")
    doc.toggle_task(doc.add_task("t", [other, third]))
    doc.move_bone(other, None, 0)
    assert doc.offer_causes() == [third]


def test_opening_an_existing_entry_keeps_the_cursor_at_the_start(doc, qtbot):
    bone = cause(doc)
    entry = doc.repo.log_entry(doc.add_log_entry(bone, "first\nsecond"))
    editor = EntryEditor(doc, bone, entry)
    qtbot.addWidget(editor)
    assert editor.source.textCursor().position() == 0


# ----- review fixes ---------------------------------------------------------- #


def click_state(qtbot, window, task) -> None:
    """Press on a task's checkbox and release at the same place on screen."""
    index = window.proxy.mapFromSource(
        window.model.index(window.model.row_for(task), TaskCol.STATE))
    port = window.table.viewport()
    screen = port.mapToGlobal(window.table.visualRect(index).center())
    qtbot.mousePress(port, Qt.MouseButton.LeftButton, pos=port.mapFromGlobal(screen))
    qtbot.wait(20)
    qtbot.mouseRelease(port, Qt.MouseButton.LeftButton, pos=port.mapFromGlobal(screen))
    qtbot.wait(20)


def test_the_bar_never_moves_rows_in_the_tasks_window(win, qtbot):
    causes = [b for b in win.doc.tree.walk() if not win.doc.bone(b).is_category][:4]
    tasks = [win.doc.add_task(f"t{i} " + "long " * 60, [b]) for i, b in enumerate(causes)]
    win.tasks_act.trigger()
    window = win.tasks_window
    window.hide_done.setChecked(False)
    qtbot.wait(20)
    port = window.table.viewport()
    before = (port.mapToGlobal(QPoint(0, 0)), window.table.height(), window.width())
    for task in tasks:
        click_state(qtbot, window, task)
        assert win.doc.is_task_done(task) and window.offer_bar.isVisible()
        assert (port.mapToGlobal(QPoint(0, 0)), window.table.height(),
                window.width()) == before
    win.doc.dismiss_evidence_offer()
    qtbot.wait(20)
    assert window.table.height() == before[1] and not window.offer_bar.isVisible()


def test_the_bar_does_not_move_the_details(win, qtbot):
    bone = first_cause(win)
    win.select_bone(bone)
    qtbot.wait(20)
    before = win.details.level.mapToGlobal(QPoint(0, 0))
    change_level(win, bone)
    qtbot.wait(20)
    assert win.details.offer_bar.isVisible()
    assert win.details.level.mapToGlobal(QPoint(0, 0)) == before


def test_long_messages_stay_short_with_the_rest_in_a_tooltip(win):
    bone = first_cause(win)
    title = "https://example.com/" + "x" * 1500
    win.doc.toggle_task(win.doc.add_task(title, [bone]))
    bar = win.details.offer_bar
    assert len(bar.label.text()) < 200 and title in bar.label.toolTip()
    assert bar.minimumSizeHint().width() < 250


def test_bone_names_with_pipes_keep_the_table_whole():
    body = task_offer(Task(id=1, title="t", state_id=4), "now", [5], [2, 5]).body
    html = render(body, {2: "1 Pump A|B", 5: "1.1 Seal"}.get)
    assert '">1 Pump A|B</a>' in html and '">1.1 Seal</a>' in html


def test_offer_follows_the_task_links(doc):
    a, b = cause(doc, "a"), cause(doc, "b")
    task = doc.add_task("t", [a, b])
    doc.toggle_task(task)
    doc.unlink_task(task, a)
    assert doc.offer_causes() == [b]
    doc.unlink_task(task, b)
    assert doc.evidence_offer is None


def test_unpinning_withdraws_the_level_offer(doc):
    parent = cause(doc, "P")
    cause(doc, "C", parent)
    doc.set_level(parent, level(doc, "Ruled Out"))
    assert doc.evidence_offer is not None
    doc.set_pinned(parent, False)
    assert doc.evidence_offer is None


def test_offer_survives_unrelated_undo_at_the_undo_limit(doc):
    bone, other = cause(doc, "a"), cause(doc, "b")
    for i in range(doc.undo_stack.undoLimit()):
        doc.update_bone(other, title=f"n{i}")
    doc.set_level(bone, level(doc, "Root Cause"))
    doc.update_bone(other, title="last")
    doc.undo_stack.undo()
    assert doc.evidence_offer is not None
    doc.undo_stack.undo()
    assert doc.evidence_offer is None
    task = doc.add_task("t", [bone])
    for i in range(3):
        doc.update_bone(other, title=f"m{i}")
    doc.toggle_task(task)
    doc.toggle_task(task)
    assert doc.evidence_offer is None  # reopened by hand


def test_titles_and_summaries_show_plain_text(win):
    bone = first_cause(win)
    win.select_bone(bone)
    title = "Check <b>bold</b> & <img src=x>"
    entry = win.doc.add_log_entry(bone, "**Level:** a", title)
    log = win.details.evidence
    log.collapsed.add(entry)
    log.refresh()
    card = log.card_for(entry)
    assert card.title.text() == title
    assert all(x.textFormat() == Qt.TextFormat.PlainText for x in card.findChildren(QLabel))
    offer = level_offer("Potential_Contributor", "R&D [x]", 1, 2)
    assert summary_line(offer.body) == "Level: Potential_Contributor → R&D [x]"
    assert summary_line(r"C:\new\*x\* and **y**") == r"C:\new*x* and y"
