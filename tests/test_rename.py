"""The app used to be called fishy. What people made with it then still works."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QFileDialog, QMessageBox

from causes.app import MainWindow, carry_over_settings
from causes.storage import Repository

DATA = Path(__file__).parent / "data"


@pytest.fixture
def win(qtbot, tmp_settings):
    w = MainWindow(settings=tmp_settings)
    qtbot.addWidget(w)
    w.show()
    yield w
    w.close()


def test_old_projects_open_and_copies_get_the_new_ending(win, tmp_path, monkeypatch):
    old = tmp_path / "pump.fishy"
    shutil.copy(DATA / "v5.fishy", old)
    seen = []

    def choose(_parent, _title, _folder, file_filter):
        seen.append(file_filter)
        return str(old), file_filter

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    assert win.open_project()
    assert "*.causes" in seen[0] and "*.fishy" in seen[0]
    assert win.windowTitle().startswith("Causes — ")

    def save(_parent, _title, suggested, _filter):
        seen.append(suggested)
        return suggested, ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save)
    win.save_copy()
    assert seen[1].endswith(".causes")
    copy = Repository.open(seen[1])
    assert len(copy.bones()) == len(win.doc.tree.bones)
    copy.close()


def test_a_renamed_old_project_opens(win, tmp_path):
    shutil.copy(DATA / "v5.fishy", tmp_path / "pump.causes")
    assert win.open_project(tmp_path / "pump.causes")


def test_settings_carry_over_once(tmp_path):
    def ini(name):
        return QSettings(str(tmp_path / name), QSettings.Format.IniFormat)

    old, new = ini("old.ini"), ini("new.ini")
    old.setValue("theme", "dark")
    old.setValue("activity/kinds", ["evidence", "tasks"])
    carry_over_settings(old, new)
    assert new.value("theme") == "dark"
    assert new.value("activity/kinds") == ["evidence", "tasks"]
    new.setValue("theme", "light")
    carry_over_settings(old, new)
    assert new.value("theme") == "light" and old.value("theme") == "dark"


@pytest.mark.parametrize("typed, made", [
    ("a.causes", "a.causes"), ("a", "a.causes"), ("a.fishy", "a.causes"),
    ("Line 3.5", "Line 3.5.causes"), ("A.CAUSES", "A.CAUSES")])
def test_new_projects_get_the_ending(win, tmp_path, monkeypatch, typed, made):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / typed), ""))
    assert win._ask_path("Create project") == tmp_path / made


def test_a_changed_name_never_replaces_a_file_without_asking(win, tmp_path, monkeypatch):
    kept = tmp_path / "a.causes"
    kept.write_text("mine")
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: answers.pop(0))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "a.fishy"), ""))
    assert win._ask_path("Create project") is None and kept.exists()
    assert win._ask_path("Create project") == kept and not kept.exists()
