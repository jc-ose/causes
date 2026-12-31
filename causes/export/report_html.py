"""The full report as one HTML file: pictures are embedded, and it needs no scripts or network."""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QGraphicsScene

from causes import theme
from causes.export.diagram import render_image
from causes.export.report import IMAGE, Report, Section
from causes.markdown_render import TASK_ICON_SCHEME, stylesheet

ICON = re.compile(rf'src="{TASK_ICON_SCHEME}:([\w-]+)/(\w+)"')
SAFE_MIME = re.compile(r"image/[\w.+-]+")

STYLE = stylesheet() + """
:root { color-scheme: light; }
body { font: 15px/1.5 'Segoe UI', system-ui, sans-serif; color: #1f2328; background: #ffffff;
  max-width: 1040px; margin: 0 auto; padding: 32px 24px 64px; overflow-wrap: break-word; }
h1.title { font-size: 28px; line-height: 1.25; margin: 0 0 8px; }
.problem { font-size: 17px; margin: 0 0 8px; }
h2 { font-size: 22px; margin: 48px 0 12px; padding-bottom: 6px; border-bottom: 1px solid #d8dee4; }
h3 { font-size: 17px; margin: 28px 0 6px; }
h3.bone { margin-top: 36px; padding: 6px 10px; background: #eef1f4; border-radius: 4px; }
h4.bone { font-size: 16px; margin: 24px 0 4px; }
h5 { font-size: 14px; margin: 14px 0 4px; }
h6 { font-size: 14px; margin: 0 0 4px; }
h6.mdh { margin: 12px 0 4px; }
h6 .muted { font-weight: normal; }
.md { overflow-x: auto; }
.md img { max-height: 900px; }
.md p { margin: 6px 0; }
.muted { color: #5f6b74; }
.flag { color: #b3261e; font-size: 13px; }
.state { margin: 0 0 6px; }
.task { margin: 2px 0; }
.entry { margin: 8px 0 12px; padding: 10px 14px; border: 1px solid #d8dee4; border-radius: 6px; }
img { max-width: 100%; height: auto; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; }
table { border-collapse: collapse; }
table.grid { table-layout: fixed; }
table.grid, table.grid th, table.grid td { border: 1px solid #d0d7de; }
nav ul { margin: 4px 0; padding-left: 20px; }
nav details ul { list-style: none; }
figure { margin: 12px 0 20px; }
figure .frame { overflow: auto; border: 1px solid #d8dee4; }
figure img { display: block; }
figure input:checked ~ .frame img { max-width: none; }
:target { scroll-margin-top: 12px; outline: 2px solid #2f74d0; outline-offset: 2px; }
@media (max-width: 700px) {
  table.grid, .grid tbody, .grid tr, .grid td { display: block; width: auto; }
  .grid thead { display: none; }
  .grid tr + tr { border-top: 2px solid #5f6b74; }
}
@media print {
  body { max-width: none; padding: 0; font-size: 11pt; }
  figure label, figure input { display: none; }
  h2, h3, h4, h5, h6 { break-after: avoid; }
  figure, tr { break-inside: avoid; }
}
"""


def data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _png(image: QImage) -> str:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return data_uri(bytes(buffer.data()), "image/png")


def _embed(report: Report, body: str) -> str:
    repo = report.doc.repo

    def image(m: re.Match) -> str:
        try:
            att, data = repo.attachment(int(m[1])), repo.attachment_data(int(m[1]))
        except KeyError:
            return f"<i>[image not found{': ' + m[2] if m[2] else ''}]</i>"
        mime = att.mime if SAFE_MIME.fullmatch(att.mime) else "image/png"
        return f'<img src="{data_uri(data, mime)}" alt="{m[2]}">'

    body = IMAGE.sub(image, body)
    return ICON.sub(lambda m: f'src="{_png(theme.task_icon_image(m[1], f"#{m[2]}", 36))}"', body)


def _figure(section: Section, scene: QGraphicsScene) -> str:
    key = section.key
    # A picture, not SVG: SVG text would use, and need, the reader's own fonts.
    return (f'<figure><input type="checkbox" id="{key}-size"> '
            f'<label for="{key}-size">Actual size</label>'
            f'<div class="frame"><img src="{_png(render_image(scene, 2.0))}" '
            f'width="{round(scene.sceneRect().width())}" '
            f'alt="{html.escape(section.figure_alt)}"></div></figure>\n')


def _contents(report: Report) -> str:
    items = []
    for s in report.sections:
        inner = ""
        if s.entries:
            inner = "<details><summary>Bones</summary><ul>" + "".join(
                f'<li style="margin-left: {(depth - 1) * 18}px;">'
                f'<a href="#{anchor}">{html.escape(label)}</a></li>'
                for anchor, label, depth in s.entries) + "</ul></details>"
        items.append(f'<li><a href="#{s.key}">{html.escape(s.title)}</a>{inner}</li>')
    return f'<nav aria-label="Contents"><ul>{"".join(items)}</ul></nav>\n'


def report_html(report: Report) -> str:
    title = html.escape(report.title)
    problem = f'<p class="problem">{html.escape(report.problem)}</p>\n' if report.problem else ""
    meta = (f'<p class="muted">{html.escape(" · ".join(report.meta))}</p>\n'
            if report.meta else "")
    sections = "".join(
        f'<section>\n<h2 id="{s.key}">{html.escape(s.title)}</h2>\n'
        f'{_figure(s, s.figure) if s.figure else ""}{_embed(report, s.body)}</section>\n'
        for s in report.sections)
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        # Nothing in the file can load or run anything, whatever was pasted into the project.
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        'img-src data:; style-src \'unsafe-inline\'">\n'
        f"<title>{title}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n"
        f'<header>\n<h1 class="title">{title}</h1>\n{problem}{meta}{_contents(report)}</header>\n'
        f"<main>\n{sections}</main>\n</body>\n</html>\n")


def write_report_html(report: Report, path: str | Path) -> None:
    Path(path).write_text(report_html(report), encoding="utf-8", newline="\n")
