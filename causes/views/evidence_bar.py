"""The bar that offers a pre-filled evidence entry after a change (spec §4).

It shows `ProjectDocument.evidence_offer`, so every bar on screen agrees and using or
dismissing the offer in one clears them all. It never takes the keyboard focus.

Place it where showing it moves nothing above it: a bar that pushes a list down makes
the second of two quick clicks land on another row.
"""

from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from causes.document import ProjectDocument
from causes.views.evidence import EntryEditor, bone_label_fn


def record_offer(doc: ProjectDocument, parent: QWidget | None) -> tuple[int, int] | None:
    """Edit and save the offered entry; returns its (bone id, entry id).

    Cancelling returns None and keeps the offer, so a stray Escape loses nothing.
    """
    offer = doc.evidence_offer
    bone_id = _choose_cause(doc, parent)
    if offer is None or bone_id is None:
        return None
    editor = EntryEditor(doc, bone_id, parent=parent, draft=(offer.title, offer.body))
    try:
        while editor.exec() == QDialog.DialogCode.Accepted:
            entry_id = doc.save_log_entry(bone_id, None, editor.body(), editor.entry_title(),
                                          editor.new_attachments)
            if entry_id is not None:
                doc.dismiss_evidence_offer()
                return bone_id, entry_id
            # Rejected by a rule (the message is in the status bar): keep the text.
        return None
    finally:
        editor.deleteLater()


def _choose_cause(doc: ProjectDocument, parent: QWidget | None) -> int | None:
    ids = doc.offer_causes()
    if len(ids) < 2:
        return ids[0] if ids else None
    label = bone_label_fn(doc)
    names = [label(b) for b in ids]
    choice, ok = QInputDialog.getItem(parent, "Add evidence", "Add it to:", names, 0, False)
    return ids[names.index(choice)] if ok else None


class _Message(QLabel):
    """The offer's text, shortened to fit; the whole text is in the tooltip."""

    MAX_CHARS = 90
    MAX_WORD = 24  # longer ones (a URL) may break anywhere

    def __init__(self, one_line: bool) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(not one_line)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._message = ""

    def set_message(self, message: str) -> None:
        self._message = " ".join(message.split())
        self.setToolTip(html.escape(self._message))
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self.wordWrap():
            self._fit()

    def _fit(self) -> None:
        text = self._message
        if not self.wordWrap():
            text = self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                 self.width())
        else:
            if len(text) > self.MAX_CHARS:
                text = text[:self.MAX_CHARS - 1].rstrip() + "…"
            text = re.sub(rf"(\S{{{self.MAX_WORD}}})(?=\S)", "\\1\u200b", text)
        self.setText(text)


class EvidenceBar(QFrame):
    """`one_line` keeps the height fixed, for a bar that shares a row with other things."""

    recorded = Signal(int, int)  # bone id, entry id

    def __init__(self, parent: QWidget | None = None, one_line: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("evidenceBar")
        self.doc: ProjectDocument | None = None

        self.label = _Message(one_line)
        self.add_btn = QPushButton("Add evidence")
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self._add)
        self.close_btn = QToolButton()
        self.close_btn.setText("✕")
        self.close_btn.setToolTip("Dismiss")
        self.close_btn.setAccessibleName("Dismiss")
        self.close_btn.setAutoRaise(True)
        self.close_btn.clicked.connect(self._dismiss)
        for button in (self.add_btn, self.close_btn):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 6, 6)
        row.addWidget(self.label, 1)
        row.addWidget(self.add_btn)
        row.addWidget(self.close_btn)
        self.hide()

    def set_document(self, doc: ProjectDocument | None) -> None:
        self.doc = doc
        if doc is not None:
            doc.evidenceOfferChanged.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        offer = self.doc.evidence_offer if self.doc else None
        self.label.set_message(offer.message if offer else "")
        self.setVisible(offer is not None)

    def _dismiss(self) -> None:
        if self.doc is not None:
            self.doc.dismiss_evidence_offer()

    def _add(self) -> None:
        saved = record_offer(self.doc, self.window()) if self.doc else None
        if saved is not None:
            self.recorded.emit(*saved)
