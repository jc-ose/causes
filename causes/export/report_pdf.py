"""The full report as a PDF. `QTextDocument` lays out the text, as it does evidence on screen,
and the diagrams get pages of their own, drawn as vectors and turned to suit their shape."""

from __future__ import annotations

import html
import re
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPalette,
    QPdfWriter,
    QTextBlock,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import QGraphicsScene

from causes import theme
from causes.export.diagram import (
    INK,
    LOGICAL_DPI,
    PAGE_SIZES,
    SUBTLE,
    render_into,
    resolve_orientation,
)
from causes.export.report import IMAGE, Report, Section
from causes.markdown_render import TASK_ICON_SCHEME, stylesheet
from causes.views.diagram_view import make_font

MARGIN_MM = 16.0
FOOTER = 28.0  # px at the bottom of every page
HEADING = 34.0  # px above a diagram
ICON = re.compile(rf'src="({TASK_ICON_SCHEME}:([\w-]+)/(\w+))"')
SMALL_HEADING = re.compile(r"<(/?)h[56]\b")  # Qt shrinks these on top of any size set
INTERNAL_LINK = re.compile(r'<a href="#[^"]*">(.*?)</a>', re.DOTALL)

STYLE = stylesheet() + """
h1 { font-size: 20pt; margin-top: 0; margin-bottom: 6px; }
h2 { font-size: 15pt; margin-top: 0; margin-bottom: 8px; }
h3 { font-size: 12pt; margin-top: 16px; margin-bottom: 4px; }
h4 { font-size: 11pt; margin-top: 14px; margin-bottom: 2px; }
.label { font-size: 10pt; margin-top: 10px; margin-bottom: 2px; color: #5f6b74; }
.entry-title { font-size: 10pt; margin-top: 8px; margin-bottom: 0; }
.mdh { font-size: 10.5pt; margin-top: 8px; margin-bottom: 2px; }
.summary { margin-top: 28px; }
h3.bone { background-color: #eef1f4; margin-top: 22px; }
p { margin-top: 4px; margin-bottom: 4px; }
.task { margin-top: 1px; margin-bottom: 1px; }
pre { white-space: pre-wrap; }
.muted { color: #5f6b74; font-weight: normal; }
.flag { color: #b3261e; }
.problem { font-size: 12pt; }
.grid { border-collapse: collapse; }
.grid th, .grid td { border: 1px solid #d0d7de; }
"""


class _Pdf:
    def __init__(self, report: Report, writer: QPdfWriter, page: str) -> None:
        self.report, self.writer, self.page_size = report, writer, page
        self.page = 0
        self.total = 0

    # ----- pages ------------------------------------------------------------ #

    def layout(self, orientation: QPageLayout.Orientation) -> QPageLayout:
        margins = QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM)
        return QPageLayout(QPageSize(PAGE_SIZES.get(self.page_size, PAGE_SIZES["Letter"])),
                           orientation, margins, QPageLayout.Unit.Millimeter)

    def area(self) -> QSizeF:
        """For text: a portrait page without its footer."""
        r = self.layout(QPageLayout.Orientation.Portrait).paintRectPixels(LOGICAL_DPI)
        return QSizeF(r.width(), r.height() - FOOTER)

    def write(self) -> None:
        # The summary goes on the first page, below the contents.
        rest = [s for s in self.report.sections if s.key != "summary"]
        texts = {s.key: self.text(s) for s in rest if s.body}
        front = self.front({})
        for _ in range(3):  # until the contents, which name pages, stop moving them
            starts, at = {"summary": 1}, front.pageCount() + 1
            for s in rest:
                starts[s.key] = at
                at += bool(s.figure) + (texts[s.key].pageCount() if s.body else 0)
            pages, front = front.pageCount(), self.front(starts)
            if front.pageCount() == pages:
                break
        self.total = at - 1
        self.writer.setPageLayout(self.layout(QPageLayout.Orientation.Portrait))
        painter = QPainter(self.writer)
        if not painter.isActive():
            raise OSError("Could not write the PDF. Is it open in another program?")
        try:
            self.draw_text(painter, front)
            for s in rest:
                if s.figure:
                    self.draw_figure(painter, s, s.figure)
                if s.body:
                    self.draw_text(painter, texts[s.key])
        finally:
            ok = painter.end()
        if not ok:
            raise OSError("Could not finish writing the PDF. Is the disk full?")

    def next_page(self, painter: QPainter, orientation: QPageLayout.Orientation) -> None:
        if self.page:
            self.writer.setPageLayout(self.layout(orientation))
            self.writer.newPage()
        self.page += 1
        width, height = self.writer.width(), self.writer.height()
        font = make_font(8.5)
        painter.setFont(font)
        painter.setPen(SUBTLE)
        line = QRectF(0, height - FOOTER + 10, width, FOOTER - 10)
        number = f"Page {self.page} of {self.total}"
        fm = QFontMetricsF(font)
        title = fm.elidedText(self.report.title.replace("\n", " "), Qt.TextElideMode.ElideRight,
                              width - fm.horizontalAdvance(number) - 24)
        painter.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, title)
        painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, number)

    def draw_text(self, painter: QPainter, text: QTextDocument) -> None:
        height = text.pageSize().height()
        for i in range(text.pageCount()):
            self.next_page(painter, QPageLayout.Orientation.Portrait)
            clip = QRectF(0, i * height, text.pageSize().width(), height)
            painter.save()
            painter.translate(0, -i * height)
            painter.setClipRect(clip)
            context = QAbstractTextDocumentLayout.PaintContext()
            # Not quite to the edge, or the next page's first line is here too: unseen, but
            # searchable.
            context.clip = clip.adjusted(0, 0, 0, -1)
            context.palette.setColor(QPalette.ColorRole.Text, QColor(theme.LIGHT.text))
            text.documentLayout().draw(painter, context)
            painter.restore()

    def draw_figure(self, painter: QPainter, section: Section, scene: QGraphicsScene) -> None:
        self.next_page(painter, resolve_orientation(scene, "auto"))
        width, height = self.writer.width(), self.writer.height()
        painter.setFont(make_font(15, bold=True))
        painter.setPen(INK)
        painter.drawText(QRectF(0, 0, width, HEADING), Qt.AlignmentFlag.AlignLeft, section.title)
        painter.save()
        render_into(scene, painter, QRectF(0, HEADING, width, height - HEADING - FOOTER))
        painter.restore()

    # ----- text ------------------------------------------------------------- #

    def front(self, starts: dict[str, int]) -> QTextDocument:
        r = self.report
        out = [f"<h1>{html.escape(r.title)}</h1>"]
        if r.problem:
            out.append(f'<p class="problem">{html.escape(r.problem)}</p>')
        if r.meta:
            out.append(f'<p class="muted">{html.escape(" · ".join(r.meta))}</p>')
        out.append('<h3>Contents</h3><table width="60%" cellspacing="0" cellpadding="3">')
        out += [f'<tr><td>{html.escape(s.title)}</td>'
                f'<td align="right">{starts.get(s.key, 0)}</td></tr>' for s in r.sections]
        out.append("</table>")
        out += [f"<h2 class='summary'>{html.escape(s.title)}</h2>{s.body}"
                for s in r.sections if s.key == "summary"]
        return self.lay_out("".join(out))

    def text(self, s: Section) -> QTextDocument:
        # A diagram's page already has the heading.
        heading = "" if s.figure else f"<h2>{html.escape(s.title)}</h2>"
        return self.lay_out(heading + s.body)

    def lay_out(self, body: str) -> QTextDocument:
        text = QTextDocument()
        text.setUndoRedoEnabled(False)
        text.setUseDesignMetrics(True)  # spacing for paper, not for screen pixels
        text.documentLayout().setPaintDevice(self.writer)
        font = make_font(10)
        # Some fonts swap in other marks between digits, which can't be searched or copied.
        font.setFeature(QFont.Tag("calt"), 0)
        text.setDefaultFont(font)
        text.setDefaultStyleSheet(STYLE)
        text.setDocumentMargin(0)
        option = QTextOption(text.defaultTextOption())
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        text.setDefaultTextOption(option)
        # Qt would write these as links to a web page called "#bone-12".
        body = SMALL_HEADING.sub(r"<\1h4", body)
        body = INTERNAL_LINK.sub(r"\1", body)
        text.setHtml(ICON.sub(lambda m: self.icon(text, m), IMAGE.sub(
            lambda m: self.image(text, m), body)))
        text.setPageSize(self.area())
        _tidy_page_ends(text)
        return text

    def image(self, text: QTextDocument, m: re.Match) -> str:
        try:
            image = QImage.fromData(self.report.doc.repo.attachment_data(int(m[1])))
        except KeyError:
            image = QImage()
        if image.isNull():
            return f"<i>[image not found{': ' + m[2] if m[2] else ''}]</i>"
        src = f"attachment:{m[1]}"
        text.addResource(QTextDocument.ResourceType.ImageResource.value, QUrl(src), image)
        area = self.area()
        size = image.size().toSizeF()
        k = min(1.0, (area.width() - 60) / size.width(), area.height() * 0.6 / size.height())
        return (f'<img src="{src}" width="{max(1, round(size.width() * k))}" '
                f'height="{max(1, round(size.height() * k))}">')

    def icon(self, text: QTextDocument, m: re.Match) -> str:
        text.addResource(QTextDocument.ResourceType.ImageResource.value, QUrl(m[1]),
                         theme.task_icon_image(m[2], f"#{m[3]}", 64))
        return m[0]


def _page_of(text: QTextDocument, block: QTextBlock, last: bool = False) -> int:
    """The page its first (or last) line is on. Its top won't do: a block can start on one page
    and be pushed to the next."""
    top = text.documentLayout().blockBoundingRect(block).top()
    if lines := block.layout().lineCount():
        top += block.layout().lineAt(lines - 1 if last else 0).y()
    return int((top + 1) // text.pageSize().height())


def _tidy_page_ends(text: QTextDocument) -> None:
    """Start a new page before a heading, or the edge of a table, that would be left behind at
    the bottom of one."""
    text.pageCount()  # lays it out
    first = None  # of a run of headings
    block = text.begin()
    while block.isValid():
        if block.blockFormat().headingLevel():
            first = first or block
        elif first is not None:
            if _page_of(text, first) != _page_of(text, block) and first.blockNumber():
                fmt = first.blockFormat()
                fmt.setPageBreakPolicy(QTextFormat.PageBreakFlag.PageBreak_AlwaysBefore)
                QTextCursor(first).setBlockFormat(fmt)
                text.pageCount()
            first = None
        _keep_table_top(text, block)
        block = block.next()


def _keep_table_top(text: QTextDocument, block: QTextBlock) -> None:
    """If `block` starts a table and is on a new page, start the whole table there. Otherwise an
    empty strip of it, such as the shading of a code block, can be left behind."""
    table = QTextCursor(block).currentTable()
    if table is None or table.firstCursorPosition().block() != block or not block.blockNumber():
        return
    # Not by the table's own position: Qt gives that of the text in its first cell.
    if _page_of(text, block.previous(), last=True) != _page_of(text, block):
        fmt = table.format()
        fmt.setPageBreakPolicy(QTextFormat.PageBreakFlag.PageBreak_AlwaysBefore)
        table.setFormat(fmt)
        text.pageCount()


def write_report_pdf(report: Report, path: str | Path, page: str = "Letter") -> None:
    writer = QPdfWriter(str(path))
    writer.setResolution(LOGICAL_DPI)  # still vector; see diagram.LOGICAL_DPI
    writer.setTitle(report.title)
    writer.setCreator("Causes")
    _Pdf(report, writer, page).write()
