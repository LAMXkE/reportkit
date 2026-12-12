"""PDF 렌더러 (ReportLab). 브라우저 없이 순수 Python 으로 PDF 를 만든다.

- 리포트 페이지마다 PageTemplate 하나 → 페이지별 배경/머리글/바닥글을 다르게 그릴 수 있다.
- 머리글/바닥글은 전체 쪽수({pages})를 알아야 하므로 마지막에 한꺼번에 그린다 (_DeferredCanvas).
- 목차는 ReportLab TableOfContents 로 실제 쪽 번호와 링크를 넣고, PDF 책갈피(outline)도 만든다.
- 차트는 matplotlib PNG, 디자인 값(색·크기)은 모두 테마에서 온다.
"""

from __future__ import annotations

import math
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch, mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.flowables import _listWrapOn
from reportlab.platypus.tableofcontents import TableOfContents

from ..band_layout import PImage, layout_band
from ..charts import render_chart
from ..images import fit_image, limit_height
from ..ir import (
    RKV,
    Document,
    Paragraph as RParagraph,
    RBand,
    RChart,
    RDivider,
    RFlex,
    RHeading,
    RImage,
    RLink,
    RMetrics,
    RPage,
    RSpacer,
    RTable,
    RText,
)
from ..layout import FlexItem, distribute, group_rows
from ..theme import Theme
from . import Renderer
from .pdf_fonts import register_fonts

ALIGN = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT, "justify": TA_JUSTIFY}
CELL_GAP = 4 * mm


def _c(hex_color: str) -> colors.Color:
    return colors.HexColor(hex_color)


def _unwrap(items: list[Flowable]) -> list[Flowable]:
    """표 셀 안에서는 KeepTogether 를 쓸 수 없으므로 풀어낸다."""
    out: list[Flowable] = []
    for f in items:
        out += _unwrap(f._content) if isinstance(f, KeepTogether) else [f]
    return out


# ------------------------------------------------------------------ 캔버스/문서
class _DeferredCanvas(Canvas):
    """각 쪽 상태를 모아 두었다가 save() 에서 전체 쪽수를 알고 나서 머리글/바닥글을 그린다."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._pages: list[dict[str, Any]] = []
        self.overlay = None

    def showPage(self) -> None:  # noqa: N802 - ReportLab API
        self._pages.append(dict(self.__dict__))
        self.overlay = None
        self._startPage()

    def save(self) -> None:
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            if self.overlay:
                self.overlay(self, self._pageNumber, total)
            super().showPage()
        super().save()


class _Marker(Flowable):
    """크기 0. 목차/책갈피 위치 표시용."""

    def __init__(self, key: str, title: str | None, level: int, in_toc: bool):
        super().__init__()
        self.key, self.title, self.level, self.in_toc = key, title, level, in_toc
        self.width = self.height = 0

    def draw(self) -> None:
        pass


class _Doc(BaseDocTemplate):
    def afterFlowable(self, flowable: Flowable) -> None:  # noqa: N802 - ReportLab API
        if isinstance(flowable, _Marker):
            c = self.canv
            c.bookmarkPage(flowable.key)
            if flowable.title is not None:
                c.addOutlineEntry(flowable.title, flowable.key, level=flowable.level - 1, closed=False)
            if flowable.in_toc:
                self.notify("TOCEntry", (flowable.level - 1, flowable.title, self.page, flowable.key))


# ------------------------------------------------------------------ 렌더러
class ReportLabPdfRenderer(Renderer):
    extension = "pdf"

    def render(self, doc: Document, out: Path) -> Path:
        self.doc = doc
        self.theme: Theme = doc.theme
        self.fonts = register_fonts(self.theme.fonts.pdf_regular, self.theme.fonts.pdf_bold)
        if not self.fonts.embedded:
            doc.warnings.append(
                "PDF: 한글 TTF 글꼴을 찾지 못해 내장 CID 글꼴을 사용했습니다 (뷰어에 따라 깨질 수 있음). "
                "Linux 에서는 `apt install fonts-nanum` 을 권장합니다."
            )
        self._styles()

        pw, ph = (x * mm for x in doc.paper_mm)
        self.pw, self.ph = pw, ph
        ml = mr = doc.setup.margin_mm * mm
        mt, mb = doc.margin_top_mm * mm, doc.margin_bottom_mm * mm
        self.content_w = pw - ml - mr

        templates = []
        for i, page in enumerate(doc.pages):
            page_mt = doc.page_margin_top_mm(page) * mm
            frame = Frame(
                ml,
                mb,
                self.content_w,
                ph - page_mt - mb,
                id=f"f{i}",
                leftPadding=0,
                rightPadding=0,
                topPadding=0,
                bottomPadding=0,
            )
            templates.append(PageTemplate(id=f"p{i}", frames=[frame], onPage=self._on_page(page)))
        if not templates:
            templates.append(PageTemplate(id="empty", frames=[Frame(ml, mb, self.content_w, ph - mt - mb)]))

        toc_targets = {e.target for p in doc.pages for e in p.toc}
        self.linked_pages = doc.linked_pages
        story: list[Flowable] = []
        for i, page in enumerate(doc.pages):
            if i > 0:
                story += [NextPageTemplate(f"p{i}"), PageBreak()]
            story += self._page(page, toc_targets)

        pdf = _Doc(
            str(out),
            pagesize=(pw, ph),
            pageTemplates=templates,
            title=doc.title,
            author=doc.author or "",
            leftMargin=ml,
            rightMargin=mr,
            topMargin=mt,
            bottomMargin=mb,
        )
        if toc_targets:
            pdf.multiBuild(story, canvasmaker=_DeferredCanvas)
        else:
            pdf.build(story, canvasmaker=_DeferredCanvas)
        return out

    # ================================================================ 스타일
    def _styles(self) -> None:
        t, f = self.theme, self.fonts
        text = _c(t.colors.text)

        def ps(name: str, **kw: Any) -> ParagraphStyle:
            base = dict(
                fontName=f.regular,
                fontSize=t.sizes.body,
                leading=t.sizes.body * 1.55,
                textColor=text,
                wordWrap="CJK",
            )
            base.update(kw)
            return ParagraphStyle(name, **base)

        self.st = {
            "body": ps("body"),
            "small": ps("small", fontSize=t.sizes.small, leading=t.sizes.small * 1.45),
            "large": ps("large", fontSize=t.sizes.large, leading=t.sizes.large * 1.5),
            "muted": ps("muted", textColor=_c(t.colors.muted)),
            "page_title": ps(
                "page_title",
                fontName=f.bold,
                fontSize=t.sizes.h1,
                leading=t.sizes.h1 * 1.3,
                textColor=_c(t.colors.primary),
            ),
            "page_crumb": ps(
                "page_crumb", fontSize=t.sizes.small, leading=t.sizes.small * 1.3, textColor=_c(t.colors.muted)
            ),
            "page_sub": ps("page_sub", textColor=_c(t.colors.muted), fontSize=t.sizes.body),
            "h1": ps(
                "h1",
                fontName=f.bold,
                fontSize=t.sizes.h1,
                leading=t.sizes.h1 * 1.3,
                textColor=_c(t.colors.primary),
                spaceBefore=4,
                spaceAfter=6,
            ),
            "h2": ps(
                "h2",
                fontName=f.bold,
                fontSize=t.sizes.h2,
                leading=t.sizes.h2 * 1.3,
                spaceBefore=4,
                spaceAfter=5,
            ),
            "h3": ps(
                "h3",
                fontName=f.bold,
                fontSize=t.sizes.h3,
                leading=t.sizes.h3 * 1.3,
                textColor=_c(t.colors.muted),
                spaceBefore=3,
                spaceAfter=4,
            ),
            "metric_label": ps(
                "ml", fontSize=t.sizes.small, textColor=_c(t.colors.muted), leading=t.sizes.small * 1.3
            ),
            "metric_value": ps("mv", fontName=f.bold, fontSize=t.sizes.metric, leading=t.sizes.metric * 1.3),
            "metric_delta": ps("md", fontSize=t.sizes.small, leading=t.sizes.small * 1.3),
            "cell": ps("cell", fontSize=t.sizes.small, leading=t.sizes.small * 1.35),
            "th": ps(
                "th",
                fontName=f.bold,
                fontSize=t.sizes.small,
                leading=t.sizes.small * 1.35,
                textColor=_c(t.table.header_text),
            ),
            "block_title": ps("bt", fontName=f.bold, spaceAfter=4),
            "caption": ps("cap", fontSize=t.sizes.small, textColor=_c(t.colors.muted), alignment=TA_CENTER),
            "cover_title": ps(
                "ct",
                fontName=f.bold,
                fontSize=t.sizes.title,
                leading=t.sizes.title * 1.25,
                textColor=_c(t.colors.primary),
            ),
            "cover_eyebrow": ps("ce", fontName=f.bold, textColor=_c(t.colors.accent)),
            "cover_sub": ps(
                "cs", fontSize=t.sizes.large, leading=t.sizes.large * 1.5, textColor=_c(t.colors.muted)
            ),
            "toc1": ps("toc1", fontName=f.bold, fontSize=t.sizes.large, leading=t.sizes.large * 2.0),
            "toc2": ps(
                "toc2",
                fontSize=t.sizes.body,
                leading=t.sizes.body * 1.9,
                leftIndent=8 * mm,
                textColor=_c(t.colors.muted),
            ),
            "toc3": ps(
                "toc3",
                fontSize=t.sizes.small,
                leading=t.sizes.small * 1.8,
                leftIndent=14 * mm,
                textColor=_c(t.colors.muted),
            ),
            "toc4": ps(
                "toc4",
                fontSize=t.sizes.small,
                leading=t.sizes.small * 1.7,
                leftIndent=20 * mm,
                textColor=_c(t.colors.muted),
            ),
        }

    def _style(self, name: str, **override: Any) -> ParagraphStyle:
        base = self.st[name]
        if not override:
            return base
        return ParagraphStyle(f"{name}-{id(override)}", parent=base, **override)

    # ================================================================ 페이지 장식
    def _on_page(self, page: RPage):
        def draw(canv: Canvas, _doc: BaseDocTemplate) -> None:
            if page.background:
                self._draw_background(canv, page.background)
            if page.layout == "cover":
                self._draw_cover_decor(canv, page)

            def overlay(c: Canvas, n: int, total: int) -> None:
                if header := self.doc.page_header(page):
                    self._draw_band(c, header, "head", n, total)
                if self.doc.page_has_footer(page):
                    self._draw_band(c, self.doc.footer, "foot", n, total)

            canv.overlay = overlay

        return draw

    def _draw_image(self, canv: Canvas, img, x: float, y: float, w: float, h: float) -> None:
        canv.drawImage(ImageReader(img.stream()), x, y, w, h, mask="auto")

    def _draw_background(self, canv: Canvas, bg) -> None:
        canv.saveState()
        if bg.color:
            canv.setFillColor(_c(bg.color))
            canv.rect(0, 0, self.pw, self.ph, stroke=0, fill=1)
        if bg.image:
            pl = fit_image(bg.image, self.pw / inch, self.ph / inch, bg.fit)
            # fit_image 는 위쪽 기준 좌표 → PDF 는 아래쪽 기준
            self._draw_image(
                canv, pl.image, pl.x * inch, self.ph - (pl.y + pl.h) * inch, pl.w * inch, pl.h * inch
            )
        canv.restoreState()

    def _draw_band(self, canv: Canvas, band: RBand, where: str, n: int, total: int) -> None:
        h = band.height_mm * mm
        y = self.ph - h if where == "head" else 0
        margin = self.doc.setup.margin_mm * mm
        canv.saveState()
        if band.background:
            canv.setFillColor(_c(band.background))
            canv.rect(0, y, self.pw, h, stroke=0, fill=1)
        if band.image:
            pl = fit_image(band.image, self.pw / inch, h / inch, band.image_fit)
            self._draw_image(
                canv, pl.image, pl.x * inch, y + h - (pl.y + pl.h) * inch, pl.w * inch, pl.h * inch
            )
        if band.border:
            canv.setStrokeColor(_c(self.theme.colors.border))
            canv.setLineWidth(0.6)
            ly = y + 1.5 if where == "head" else y + h - 1.5
            canv.line(margin, ly, self.pw - margin, ly)

        # flex 배치 결과(mm, 띠 왼쪽 위 기준)를 그대로 그린다
        top = y + h  # PDF 좌표는 아래가 0
        for p in layout_band(band, self.pw / mm, self.doc.setup.margin_mm, n, total):
            px, pw_, ph_ = p.x * mm, p.w * mm, p.h * mm
            py = top - (p.y * mm) - ph_
            if isinstance(p, PImage):
                self._draw_image(canv, p.image, px, py, pw_, ph_)
                continue
            if not p.text:
                continue
            canv.setFont(self.fonts.bold if p.bold else self.fonts.regular, p.size_pt)
            canv.setFillColor(_c(p.color))
            base = py + ph_ / 2 - p.size_pt * 0.35
            if p.align == "center":
                canv.drawCentredString(px + pw_ / 2, base, p.text)
            elif p.align == "right":
                canv.drawRightString(px + pw_, base, p.text)
            else:
                canv.drawString(px, base, p.text)
        canv.restoreState()

    def _draw_cover_decor(self, canv: Canvas, page: RPage) -> None:
        t = self.theme
        margin = self.doc.setup.margin_mm * mm
        logo = self.doc.logo
        top = self.ph - self.doc.page_margin_top_mm(page) * mm
        canv.saveState()
        if logo:
            lh = 14 * mm
            self._draw_image(canv, logo, margin, top - lh, lh * logo.aspect, lh)
        elif not page.background:
            canv.setFillColor(_c(t.colors.primary))
            canv.rect(margin, top - 10 * mm, 40 * mm, 10 * mm, stroke=0, fill=1)
        meta = "   ·   ".join(v for v in (self.doc.author, self.doc.date) if v)
        if meta:
            yb = self.doc.margin_bottom_mm * mm + 6 * mm
            canv.setStrokeColor(_c(t.colors.border))
            canv.setLineWidth(0.6)
            canv.line(margin, yb + 5 * mm, self.pw - margin, yb + 5 * mm)
            canv.setFont(self.fonts.regular, t.sizes.body)
            canv.setFillColor(_c(t.colors.muted))
            canv.drawString(margin, yb, meta)
        canv.restoreState()

    # ================================================================ 페이지 내용
    def _page(self, page: RPage, toc_targets: set[str]) -> list[Flowable]:
        self.content_h = self.doc.content_height_in(page) * inch
        self._page_depth = page.depth
        out: list[Flowable] = []
        if page.id in self.linked_pages and (not page.title or page.layout != "default"):
            out.append(_Marker(page.id, None, 1, False))
        if page.layout == "cover":
            return out + self._cover(page)
        if page.title:
            if page.layout != "toc":
                out.append(_Marker(page.id, page.title, min(page.depth + 1, 4), page.id in toc_targets))
            head: list[Flowable] = []
            if page.breadcrumb:
                head += [
                    Paragraph(escape(" › ".join(page.breadcrumb)), self.st["page_crumb"]),
                    Spacer(1, 1 * mm),
                ]
            head.append(Paragraph(escape(page.title), self.st["page_title"]))
            if page.subtitle:
                head += [Spacer(1, 1 * mm), Paragraph(escape(page.subtitle), self.st["page_sub"])]
            head += [
                Spacer(1, 2.5 * mm),
                HRFlowable(width="100%", thickness=1.6, color=_c(self.theme.colors.primary)),
                Spacer(1, 6 * mm),
            ]
            out.append(KeepTogether(head))
        if page.layout == "toc":
            out.append(self._toc())
        for index, row in enumerate(group_rows(page.blocks)):
            if index:
                out.append(Spacer(1, 4.5 * mm))
            out += self._row(row, toc_targets)
        return out

    def _toc(self) -> TableOfContents:
        toc = TableOfContents(dotsMinLevel=0)
        toc.levelStyles = [self.st["toc1"], self.st["toc2"], self.st["toc3"], self.st["toc4"]]
        return toc

    def _cover(self, page: RPage) -> list[Flowable]:
        out: list[Flowable] = [Spacer(1, 62 * mm)]
        if page.subtitle:
            out += [Paragraph(escape(page.subtitle), self.st["cover_eyebrow"]), Spacer(1, 3 * mm)]
        out += [Paragraph(escape(page.title or self.doc.title), self.st["cover_title"]), Spacer(1, 4 * mm)]
        if self.doc.subtitle:
            out += [Paragraph(escape(self.doc.subtitle), self.st["cover_sub"]), Spacer(1, 8 * mm)]
        for b in page.blocks:
            out += self._sized_block(b, min(self.content_w, 140 * mm), set())
        return out

    def _sized_block(self, block, width: float, toc_targets: set[str]) -> list[Flowable]:
        items = self.dispatch(block, width, toc_targets)
        if block.min_height:
            _, height = _listWrapOn(_unwrap(items), width, None)
            if height < block.min_height * inch:
                items.append(Spacer(1, block.min_height * inch - height))
        return items

    def _row(self, row: list, toc_targets: set[str]) -> list[Flowable]:
        if len(row) == 1:
            b = row[0]
            items = self._sized_block(b, self.content_w * b.width, toc_targets)
            if b.width < 0.999 or isinstance(b, (RText, RTable, RFlex, RMetrics, RKV)):
                flows = _unwrap(items)
                _, height = _listWrapOn(flows, self.content_w * b.width, None)
                if height <= self.content_h:
                    if b.width < 0.999:
                        items = [self._layout_table([flows], [self.content_w * b.width])]
                    else:
                        items = [KeepTogether(flows)]
            return items
        total = sum(b.width for b in row)
        avail = self.content_w - CELL_GAP * (len(row) - 1)
        widths = [avail * b.width / max(total, 1.0) for b in row]
        cells = [_unwrap(self._sized_block(b, w, toc_targets)) for b, w in zip(row, widths, strict=True)]
        if any(_listWrapOn(cell, w, None)[1] > self.content_h for cell, w in zip(cells, widths)):
            self.doc.warnings.append("PDF: 한 쪽보다 긴 다단 행을 블록별로 배치했습니다.")
            return [flow for block in row for flow in self._row([block], toc_targets)]
        col_w = [w + (CELL_GAP if i < len(row) - 1 else 0) for i, w in enumerate(widths)]
        return [self._layout_table(cells, col_w)]

    @staticmethod
    def _layout_table(cells: list[list[Flowable]], col_w: list[float]) -> Table:
        t = Table([cells], colWidths=col_w, hAlign="LEFT")
        cmds = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]
        if len(col_w) > 1:
            cmds.append(("RIGHTPADDING", (0, 0), (-2, -1), CELL_GAP))
        t.setStyle(TableStyle(cmds))
        return t

    # ================================================================ 블록
    def _markup(self, p: RParagraph) -> str:
        return "".join(f"<b>{escape(r.text)}</b>" if r.bold else escape(r.text) for r in p.runs)

    def _block_link(self, block: RLink, width: float, targets: set[str]) -> list[Flowable]:
        destination = f"#{block.page_id}" if block.page_id else block.url
        text = escape(block.text)
        if destination:
            text = f"<link href={quoteattr(destination)} color={quoteattr(self.theme.colors.primary)}><u>{text}</u></link>"
        return [Paragraph(text, self.st["body"])]

    def _block_heading(self, b: RHeading, width: float, toc_targets: set[str]) -> list[Flowable]:
        out: list[Flowable] = []
        if b.anchor:
            out.append(_Marker(b.anchor, b.text, min(self._page_depth + 2, 4), b.anchor in toc_targets))
        out.append(Paragraph(escape(b.text), self.st[f"h{b.level}"]))
        return out

    def _block_text(self, b: RText, width: float, _: set[str]) -> list[Flowable]:
        t = self.theme
        base = {"small": "small", "normal": "body", "large": "large"}[b.size]
        style = self._style(
            base,
            alignment=ALIGN[b.align],
            textColor=_c(t.colors.muted) if b.tone == "muted" else _c(t.colors.text),
        )
        bullet = self._style(
            base,
            alignment=ALIGN[b.align],
            leftIndent=4.5 * mm,
            bulletIndent=1 * mm,
            textColor=style.textColor,
        )
        paras: list[Flowable] = []
        for i, p in enumerate(b.paragraphs):
            st = bullet if p.bullet else style
            if i < len(b.paragraphs) - 1:
                st = ParagraphStyle(f"{st.name}-sp", parent=st, spaceAfter=1.5 * mm)
            paras.append(Paragraph(self._markup(p), st, bulletText="•" if p.bullet else None))
        if b.tone != "callout":
            return paras
        box = Table([[paras]], colWidths=[width], splitInRow=1)
        box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), _c(t.colors.surface)),
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, _c(t.colors.accent)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4 * mm),
                    ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
                ]
            )
        )
        return [box]

    def _block_metrics(self, b: RMetrics, width: float, _: set[str]) -> list[Flowable]:
        t = self.theme
        cols = b.columns
        gap = 3 * mm
        card_w = (width - gap * (cols - 1)) / cols
        rows = []
        for r in range(math.ceil(len(b.items) / cols)):
            line: list[Any] = []
            for c in range(cols):
                i = r * cols + c
                if c:
                    line.append("")
                if i >= len(b.items):
                    line.append("")
                    continue
                m = b.items[i]
                cell: list[Flowable] = [
                    Paragraph(escape(m.label), self.st["metric_label"]),
                    Paragraph(escape(m.value), self.st["metric_value"]),
                ]
                if m.delta:
                    color = (
                        t.colors.positive
                        if m.sentiment > 0
                        else t.colors.negative
                        if m.sentiment < 0
                        else t.colors.muted
                    )
                    label = (
                        f' <font color="{t.colors.muted}">{escape(m.delta_label)}</font>'
                        if m.delta_label
                        else ""
                    )
                    cell.append(
                        Paragraph(
                            f'<font color="{color}"><b>{escape(m.delta)}</b></font>{label}',
                            self.st["metric_delta"],
                        )
                    )
                if m.note:
                    cell.append(Paragraph(escape(m.note), self.st["metric_label"]))
                line.append(cell)
            rows.append(line)
        col_w = []
        for c in range(cols):
            if c:
                col_w.append(gap)
            col_w.append(card_w)
        tbl = Table(rows, colWidths=col_w, hAlign="LEFT")
        cmds = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5 * mm),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
            ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
        ]
        for r in range(len(rows)):
            for c in range(cols):
                i = r * cols + c
                if i < len(b.items):
                    col = c * 2
                    cmds += [
                        ("BACKGROUND", (col, r), (col, r), _c(t.colors.surface)),
                        ("LINEABOVE", (col, r), (col, r), 2, _c(t.colors.primary)),
                    ]
        if len(rows) > 1:
            cmds.append(("BOTTOMPADDING", (0, 0), (-1, -2), 3 * mm))
        tbl.setStyle(TableStyle(cmds))
        return [tbl]

    def _block_table(self, b: RTable, width: float, _: set[str]) -> list[Flowable]:
        t = self.theme
        ncols = max(len(b.header), 1)
        rel = b.col_widths or [1] * ncols
        col_w = [width * w / sum(rel) for w in rel]

        def cell(text: str, j: int, style: str = "cell", bold: bool = False) -> Paragraph:
            st = self._style(
                style, alignment=ALIGN.get(b.aligns[j] if j < len(b.aligns) else "left", TA_LEFT)
            )
            return Paragraph(f"<b>{escape(text)}</b>" if bold else escape(text), st)

        data = [[cell(h, j, "th") for j, h in enumerate(b.header)]]
        for r in b.rows:
            data.append([cell(v, j) for j, v in enumerate(r)])
        if not b.rows:
            data.append(
                [
                    Paragraph(
                        "데이터 없음", self._style("cell", alignment=TA_CENTER, textColor=_c(t.colors.muted))
                    )
                ]
                + [""] * (ncols - 1)
            )
        if b.total:
            data.append([cell(v, j, bold=True) for j, v in enumerate(b.total)])

        tbl = Table(data, colWidths=col_w, repeatRows=1, hAlign="LEFT", splitInRow=1)
        cmds: list[tuple] = [
            ("BACKGROUND", (0, 0), (-1, 0), _c(t.header_bg)),
            ("BACKGROUND", (0, 1), (-1, -1), _c(t.colors.background)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
            ("TOPPADDING", (0, 0), (-1, -1), 1.6 * mm),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6 * mm),
            ("LINEBELOW", (0, 1), (-1, -1), 0.5, _c(t.colors.border)),
        ]
        last_body = len(data) - (2 if b.total else 1)
        if b.striped:
            for r in range(2, last_body + 1, 2):
                cmds.append(("BACKGROUND", (0, r), (-1, r), _c(t.stripe)))
        if not b.rows:
            cmds.append(("SPAN", (0, 1), (-1, 1)))
        if b.total:
            cmds += [
                ("LINEABOVE", (0, -1), (-1, -1), 1.2, _c(t.colors.text)),
                ("LINEBELOW", (0, -1), (-1, -1), 0, colors.white),
            ]
        tbl.setStyle(TableStyle(cmds))
        if not b.title:
            return [tbl]
        title = Paragraph(escape(b.title), self.st["block_title"])
        # 짧은 표는 제목과 붙여서 쪽이 갈리지 않게, 긴 표는 자연스럽게 나뉘도록
        return [KeepTogether([title, tbl])] if len(b.rows) < 12 else [title, tbl]

    def _block_chart(self, b: RChart, width: float, _: set[str]) -> list[Flowable]:
        png = render_chart(b, self.theme, width_in=width / inch, fmt="png", dpi=220)
        pw, ph = ImageReader(BytesIO(png)).getSize()
        w, h = limit_height(width, width * ph / max(pw, 1), self.content_h - 1)
        return [Image(BytesIO(png), width=w, height=h)]

    def _block_image(self, b: RImage, width: float, _: set[str]) -> list[Flowable]:
        w_in, h_in = b.size_in(width / inch)
        caption = None
        available = self.content_h - 1
        if b.caption:
            caption = Paragraph(escape(b.caption), self._style("caption", alignment=ALIGN[b.align]))
            available -= caption.wrap(width, self.content_h)[1] + 1.5 * mm
        w_in, h_in = limit_height(w_in, h_in, available / inch)
        img = fit_image(b.image, w_in, h_in, "cover").image if b.fit == "cover" else b.image
        flow: Flowable = Image(img.stream(), width=w_in * inch, height=h_in * inch)
        flow.hAlign = b.align.upper()
        if b.border:
            box = Table([[flow]], colWidths=[w_in * inch], hAlign=b.align.upper())
            box.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 0.6, _c(self.theme.colors.border)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]
                )
            )
            flow = box
        out = [flow]
        if caption:
            out += [Spacer(1, 1.5 * mm), caption]
        return [KeepTogether(out)]

    def _block_kv(self, b: RKV, width: float, _: set[str]) -> list[Flowable]:
        t = self.theme
        cols = b.columns
        unit = width / (cols * 3)
        rows = []
        for r in range(math.ceil(len(b.items) / cols)):
            line: list[Any] = []
            for c in range(cols):
                i = r * cols + c
                label, value = b.items[i] if i < len(b.items) else ("", "")
                line += [
                    Paragraph(f"<b>{escape(label)}</b>", self._style("cell", textColor=_c(t.colors.muted))),
                    Paragraph(escape(value), self.st["cell"]),
                ]
            rows.append(line)
        tbl = Table(rows, colWidths=[unit, unit * 2] * cols, hAlign="LEFT")
        cmds = [
            ("LINEABOVE", (0, 0), (-1, 0), 0.5, _c(t.colors.border)),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, _c(t.colors.border)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm),
        ]
        for c in range(cols):
            cmds.append(("BACKGROUND", (c * 2, 0), (c * 2, -1), _c(t.colors.surface)))
        tbl.setStyle(TableStyle(cmds))
        return [tbl]

    def _block_flex(self, b: RFlex, width: float, toc_targets: set[str]) -> list[Flowable]:
        gap = b.gap * mm
        if b.direction == "row":
            items = [
                FlexItem(fixed=c.basis.resolve(width / mm) * mm if c.basis else None, grow=b.child_grow(c))
                for c in b.items
            ]
            spans = distribute(width, gap, items, b.justify)
            cols: list[tuple[float, list[Flowable] | str]] = []
            pos = 0.0
            for child, (start, size) in zip(b.items, spans, strict=True):
                if start - pos > 0.1:
                    cols.append((start - pos, ""))  # gap / justify 여백 칸
                cols.append((size, _unwrap(self.dispatch(child, size, toc_targets))))
                pos = start + size
            if width - pos > 0.1:
                cols.append((width - pos, ""))
            if any(_listWrapOn(c, w, None)[1] > self.content_h for w, c in cols if c):
                self.doc.warnings.append("PDF: 한 쪽보다 높은 flex 행을 자식 블록 단위로 나눴습니다.")
                return [flow for child in b.items for flow in self.dispatch(child, width, toc_targets)]
            t = Table([[c for _, c in cols]], colWidths=[w for w, _ in cols], hAlign="LEFT")
            valign = {"center": "MIDDLE", "end": "BOTTOM"}.get(b.align, "TOP")
            t.setStyle(
                TableStyle(
                    [("VALIGN", (0, 0), (-1, -1), valign)]
                    + [
                        (k, (0, 0), (-1, -1), 0)
                        for k in ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING")
                    ]
                )
            )
            return [t]
        # column: 위에서 아래로. width 가 있는 자식은 align 에 따라 가로 위치를 정한다
        out: list[Flowable] = []
        for i, child in enumerate(b.items):
            if i:
                out.append(Spacer(1, gap))
            cw = child.basis.resolve(width / mm) * mm if child.basis else width
            flows = self.dispatch(child, min(cw, width), toc_targets)
            if cw < width - 0.1:
                box = self._layout_table([_unwrap(flows)], [cw])
                box.hAlign = {"center": "CENTER", "end": "RIGHT"}.get(b.align, "LEFT")
                flows = [box]
            out += flows
        return out

    def _block_spacer(self, b: RSpacer, width: float, _: set[str]) -> list[Flowable]:
        return [Spacer(1, b.size * inch)]

    def _block_divider(self, b: RDivider, width: float, _: set[str]) -> list[Flowable]:
        return [
            HRFlowable(
                width="100%",
                thickness=0.6,
                color=_c(self.theme.colors.border),
                spaceBefore=1 * mm,
                spaceAfter=1 * mm,
            )
        ]
