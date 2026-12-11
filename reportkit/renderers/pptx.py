"""PPTX 렌더러 (python-pptx).

- 페이지 하나 = 슬라이드 하나. 내용이 넘치면 '(계속)' 슬라이드로 자동 분할한다.
  긴 표는 행 단위로 나뉘고 머리글이 반복된다.
- 차트는 PowerPoint 네이티브 차트로 생성 → PowerPoint 에서 데이터 편집 가능.
- 배치 규칙: 블록마다 '필요 높이'를 추정하고, 차트·이미지처럼 늘어날 수 있는 블록이
  남는 공간을 나눠 가진다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import (
    XL_AXIS_CROSSES,
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
)
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from ..band_layout import PImage, layout_band
from ..formatting import chart_scale
from ..images import fit_image
from ..ir import (
    RKV,
    Document,
    Paragraph,
    RBlock,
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
    Run,
)
from ..layout import FlexItem, cross, distribute, group_rows
from ..theme import Theme
from . import Renderer

SLIDE_SIZES = {"16:9": (13.333, 7.5), "4:3": (10.0, 7.5)}
PAD_X = 0.55
TITLE_TOP = 0.38
CONTENT_TOP = 1.3
FOOTER_H = 0.45
ROW_GAP = 0.18
COL_GAP = 0.25
TABLE_ROW_H = 0.3
NO_STYLE_TABLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"

ALIGN = {
    "left": PP_ALIGN.LEFT,
    "center": PP_ALIGN.CENTER,
    "right": PP_ALIGN.RIGHT,
    "justify": PP_ALIGN.JUSTIFY,
}

CHART_TYPES = {
    "bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "stacked_bar": XL_CHART_TYPE.COLUMN_STACKED,
    "hbar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "area": XL_CHART_TYPE.AREA,
    "pie": XL_CHART_TYPE.PIE,
    "donut": XL_CHART_TYPE.DOUGHNUT,
}


def _rgb(c: str) -> RGBColor:
    return RGBColor.from_string(c.lstrip("#").upper())


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float


@dataclass
class Sized:
    """블록 + 높이 정보."""

    block: RBlock
    min_h: float
    pref_h: float
    flexible: bool


# ------------------------------------------------------------------ 렌더러
class PptxRenderer(Renderer):
    extension = "pptx"

    def render(self, doc: Document, out: Path) -> Path:
        self.doc = doc
        self.theme: Theme = doc.theme
        self.continued = "continued" if doc.lang.lower().split("-", 1)[0] == "en" else "계속"
        self.prs = Presentation()
        if doc.setup.slide == "paper":
            self.sw, self.sh = (x / 25.4 for x in doc.paper_mm)
        else:
            self.sw, self.sh = SLIDE_SIZES[doc.setup.slide]
        self.prs.slide_width, self.prs.slide_height = Inches(self.sw), Inches(self.sh)
        self.blank = self.prs.slide_layouts[6]
        self.content_w = self.sw - 2 * PAD_X
        self.page_links = []
        # 머리글/바닥글 띠가 있으면 그만큼 본문 영역을 줄인다
        foot_h = doc.footer.height_mm / 25.4 if doc.footer else 0
        self.footer_h = max(FOOTER_H, foot_h + 0.05)

        slides: list[tuple[RPage, str | None, list[list[Sized]], bool]] = []
        for page in doc.pages:
            self._setup_body(page)
            if page.layout == "cover":
                slides.append((page, page.title, [], True))
                continue
            for i, chunk in enumerate(self._paginate(page)):
                title = page.title if i == 0 else f"{page.title or ''} ({self.continued})"
                slides.append((page, title, chunk, False))

        total = len(slides)
        first_slide: dict[str, object] = {}
        toc_links: list[tuple[object, str]] = []
        for n, (page, title, rows, is_cover) in enumerate(slides, start=1):
            self._setup_body(page)
            slide = self.prs.slides.add_slide(self.blank)
            first_slide.setdefault(page.id, slide)
            if page.background:
                self._background(slide, page.background)
            if is_cover:
                self._cover(slide, page)
            else:
                self._chrome(slide, title, page.subtitle if title == page.title else None)
                if page.layout == "toc":
                    toc_links += self._toc(slide, page)
                self._place(slide, rows)
            if header := self.doc.page_header(page):
                self._band(slide, header, "head", n, total)
            if self.doc.page_has_footer(page):
                self._band(slide, self.doc.footer, "foot", n, total)

        # 목차 항목 → 해당 슬라이드로 이동하는 링크
        slide_no = {id(sl): i for i, sl in enumerate(self.prs.slides, start=1)}
        for shape, page_id in toc_links:
            target = first_slide.get(page_id)
            if target is not None:
                shape.click_action.target_slide = target
                num = shape.text_frame.paragraphs[0].runs[-1]
                num.text = str(slide_no[id(target)])
        for shape, target in self.page_links:
            shape.click_action.target_slide = first_slide[target]

        self.prs.core_properties.title = doc.title
        if doc.author:
            self.prs.core_properties.author = doc.author
        self.prs.save(str(out))
        return out

    # ================================================================ 배치
    def _setup_body(self, page: RPage) -> None:
        band = self.doc.header if page.header is None else self.doc.page_header(page)
        height = band.height_mm / 25.4 if band else 0
        self.title_top = max(TITLE_TOP, height + 0.15)
        self.content_top = self.title_top + (CONTENT_TOP - TITLE_TOP)
        self.content_h = self.sh - self.content_top - self.footer_h - 0.15

    def _measure(self, b: RBlock, width: float) -> Sized:
        size = self._natural_size(b, width)
        if b.min_height:
            size = replace(size, min_h=max(size.min_h, b.min_height), pref_h=max(size.pref_h, b.min_height))
        return size

    def _natural_size(self, b: RBlock, width: float) -> Sized:
        if isinstance(b, RLink):
            return replace(self._natural_size(RText(paragraphs=[Paragraph([Run(b.text)])]), width), block=b)
        if isinstance(b, RHeading):
            h = {1: 0.5, 2: 0.42, 3: 0.36}[b.level]
            return Sized(b, h, h, False)
        if isinstance(b, RText):
            size = self._text_size(b)
            cpl = max(8, width * 72 / (size * 0.82))
            lines = sum(max(1, math.ceil(len(p.plain) / cpl)) for p in b.paragraphs)
            h = lines * size * 1.45 / 72 + 0.06 * len(b.paragraphs) + (0.3 if b.tone == "callout" else 0.05)
            return Sized(b, h, h, False)
        if isinstance(b, RMetrics):
            h = math.ceil(len(b.items) / b.columns) * 1.2
            return Sized(b, h, h, False)
        if isinstance(b, RTable):
            h = (1 + len(b.rows or [0]) + (1 if b.total else 0)) * TABLE_ROW_H + (0.32 if b.title else 0)
            return Sized(b, h, h, False)
        if isinstance(b, RChart):
            return Sized(b, 2.0 + (0.3 if b.title else 0), b.height + (0.3 if b.title else 0), True)
        if isinstance(b, RImage):
            h = b.height + (0.3 if b.caption else 0)
            # cover(썸네일)는 정해진 높이, contain 은 공간에 따라 늘어난다
            return Sized(b, h if b.fit == "cover" else 1.4, h, b.fit != "cover")
        if isinstance(b, RKV):
            h = math.ceil(len(b.items) / b.columns) * 0.34
            return Sized(b, h, h, False)
        if isinstance(b, RFlex):
            gap = b.gap / 25.4
            if b.direction == "row":
                spans = self._flex_spans(b, width)
                kids = [self._measure(c, w) for c, (_, w) in zip(b.items, spans, strict=True)]
                return Sized(
                    b, max(k.min_h for k in kids), max(k.pref_h for k in kids), any(k.flexible for k in kids)
                )
            kids = [
                self._measure(c, c.basis.resolve(width * 25.4) / 25.4 if c.basis else width) for c in b.items
            ]
            gaps = gap * (len(kids) - 1)
            return Sized(
                b,
                sum(k.min_h for k in kids) + gaps,
                sum(k.pref_h for k in kids) + gaps,
                any(k.flexible for k in kids),
            )
        if isinstance(b, RSpacer):
            return Sized(b, b.size, b.size, False)
        if isinstance(b, RDivider):
            return Sized(b, 0.15, 0.15, False)
        raise NotImplementedError(b.kind)

    def _split_tables(self, blocks: list[RBlock]) -> list[RBlock]:
        out: list[RBlock] = []
        for b in blocks:
            if not isinstance(b, RTable):
                out.append(b)
                continue
            title_h = 0.32 if b.title else 0
            fit = max(1, int((self.content_h - title_h) / TABLE_ROW_H) - 2)  # 머리글 + 합계 여유
            if len(b.rows) <= fit:
                out.append(b)
                continue
            chunks = [b.rows[i : i + fit] for i in range(0, len(b.rows), fit)]
            for i, rows in enumerate(chunks):
                last = i == len(chunks) - 1
                out.append(
                    replace(
                        b,
                        rows=rows,
                        min_height=b.min_height if i == 0 else None,
                        total=b.total if last else None,
                        title=b.title if i == 0 else (f"{b.title} ({self.continued})" if b.title else None),
                    )
                )
        return out

    def _paginate(self, page: RPage) -> list[list[list[Sized]]]:
        rows = group_rows(self._split_tables(page.blocks))
        slides: list[list[list[Sized]]] = []
        current: list[list[Sized]] = []
        used = 0.0
        for row in rows:
            total_w = sum(b.width for b in row)
            sized = [self._measure(b, self._cell_w(b.width, total_w, len(row))) for b in row]
            need = max(s.min_h for s in sized) + (ROW_GAP if current else 0)
            if current and used + need > self.content_h:
                # 제목(heading)만 있는 줄이 슬라이드 끝에 홀로 남지 않도록 다음 슬라이드로 넘긴다
                carry: list[list[Sized]] = []
                while len(current) > 1 and all(isinstance(x.block, RHeading) for x in current[-1]):
                    carry.insert(0, current.pop())
                slides.append(current)
                current = carry
                used = sum(max(x.min_h for x in r) for r in carry) + ROW_GAP * len(carry)
                if not carry:
                    need -= ROW_GAP
            current.append(sized)
            used += need
        if current or not slides:
            slides.append(current)
        return slides

    def _cell_w(self, w: float, total: float, n: int) -> float:
        avail = self.content_w - COL_GAP * (n - 1)
        return avail * w / max(total, 1.0) if n > 1 else self.content_w * w

    def _place(self, slide, rows: list[list[Sized]]) -> None:
        if not rows:
            return
        # 1) 줄 높이 결정: 고정 줄은 필요한 만큼, 유연한 줄은 남는 공간을 나눠 갖는다.
        fixed = [max(s.pref_h for s in r) if not any(s.flexible for s in r) else None for r in rows]
        gaps = ROW_GAP * (len(rows) - 1)
        leftover = self.content_h - gaps - sum(h for h in fixed if h is not None)
        flex_rows = [i for i, h in enumerate(fixed) if h is None]
        pref_sum = sum(max(s.pref_h for s in rows[i]) for i in flex_rows) or 1
        heights = []
        for i, r in enumerate(rows):
            if fixed[i] is not None:
                heights.append(fixed[i])
            else:
                pref = max(s.pref_h for s in r)
                mn = max(s.min_h for s in r)
                heights.append(max(mn, min(leftover * pref / pref_sum, pref * 1.7)))

        # 2) 그리기
        y = self.content_top
        for r, h in zip(rows, heights):
            total_w = sum(s.block.width for s in r)
            x = PAD_X
            for s in r:
                w = self._cell_w(s.block.width, total_w, len(r))
                bh = h if s.flexible else min(h, s.pref_h)
                self.dispatch(s.block, slide, Box(x, y, w, bh))
                x += w + COL_GAP
            y += h + ROW_GAP

    # ================================================================ 슬라이드 틀
    def _chrome(self, slide, title: str | None, subtitle: str | None) -> None:
        """슬라이드 제목 영역."""
        t = self.theme
        top = self.title_top
        if title:
            tb = self._textbox(slide, Box(PAD_X, top, self.content_w, 0.55))
            self._para(
                tb.text_frame.paragraphs[0], title, size=t.sizes.h1 + 6, bold=True, color=t.colors.primary
            )
        bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(PAD_X), Inches(top + 0.6), Inches(0.6), Inches(0.05)
        )
        self._fill(bar, t.colors.accent)
        if subtitle:
            tb = self._textbox(slide, Box(PAD_X + 0.75, top + 0.5, self.content_w - 0.75, 0.3))
            self._para(tb.text_frame.paragraphs[0], subtitle, size=t.sizes.small + 1, color=t.colors.muted)

    def _background(self, slide, bg) -> None:
        """슬라이드 배경. 가장 먼저 추가해서 맨 뒤에 깔리게 한다."""
        if bg.color:
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(self.sw), Inches(self.sh))
            self._fill(rect, bg.color)
        if bg.image:
            placed = fit_image(bg.image, self.sw, self.sh, bg.fit)
            slide.shapes.add_picture(
                placed.image.stream(), Inches(placed.x), Inches(placed.y), Inches(placed.w), Inches(placed.h)
            )

    def _band(self, slide, band, where: str, n: int, total: int) -> None:
        h = band.height_mm / 25.4
        y = 0.0 if where == "head" else self.sh - h
        if band.filled:
            if band.background:
                rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(y), Inches(self.sw), Inches(h))
                self._fill(rect, band.background)
            if band.image:
                placed = fit_image(band.image, self.sw, h, band.image_fit)
                slide.shapes.add_picture(
                    placed.image.stream(),
                    Inches(placed.x),
                    Inches(y + placed.y),
                    Inches(placed.w),
                    Inches(placed.h),
                )
        elif band.border:
            ly = y + h - 0.02 if where == "head" else y + 0.02
            line = slide.shapes.add_connector(
                MSO_CONNECTOR.STRAIGHT, Inches(PAD_X), Inches(ly), Inches(self.sw - PAD_X), Inches(ly)
            )
            line.line.color.rgb = _rgb(self.theme.colors.border)
            line.line.width = Pt(0.75)

        # flex 배치 결과(mm, 띠 왼쪽 위 기준)를 슬라이드 좌표(인치)로 옮겨 그린다
        for p in layout_band(band, self.sw * 25.4, PAD_X * 25.4, n, total):
            px, py, pw, ph = p.x / 25.4, y + p.y / 25.4, p.w / 25.4, p.h / 25.4
            if isinstance(p, PImage):
                slide.shapes.add_picture(p.image.stream(), Inches(px), Inches(py), Inches(pw), Inches(ph))
                continue
            if not p.text:
                continue
            tb = self._textbox(slide, Box(px, py, max(pw, 0.05), max(ph, 0.05)))
            tf = tb.text_frame
            tf.word_wrap = False
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            para = tf.paragraphs[0]
            para.alignment = ALIGN.get(p.align, PP_ALIGN.LEFT)
            self._para(para, p.text, size=p.size_pt, bold=p.bold, color=p.color)

    def _toc(self, slide, page: RPage) -> list[tuple[object, str]]:
        """목차 슬라이드. (항목 도형, 대상 페이지 id) 목록을 돌려주면 render() 가 링크와 번호를 채운다."""
        t = self.theme
        entries = page.toc
        row_h = 0.42
        per_col = max(1, int(self.content_h / row_h))
        cols = min(2, math.ceil(len(entries) / per_col)) or 1
        per_col = math.ceil(len(entries) / cols) if entries else 1
        row_h = min(row_h, self.content_h / per_col)
        col_w = (self.content_w - COL_GAP * (cols - 1)) / cols
        out = []
        for i, e in enumerate(entries):
            c, r = divmod(i, per_col)
            indent = 0.35 if e.level == 2 else 0
            box = Box(
                PAD_X + c * (col_w + COL_GAP) + indent, self.content_top + r * row_h, col_w - indent, row_h
            )
            shape = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Inches(box.x), Inches(box.y), Inches(box.w), Inches(box.h)
            )
            shape.fill.background()
            shape.line.fill.background()
            shape.shadow.inherit = False
            tf = shape.text_frame
            tf.margin_left = tf.margin_right = Inches(0.05)
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            size = t.sizes.large + 2 if e.level == 1 else t.sizes.body + 1
            self._para(
                p,
                e.title,
                size=size,
                bold=e.level == 1,
                color=t.colors.text if e.level == 1 else t.colors.muted,
            )
            # 오른쪽 탭 위치에 쪽 번호 (render() 에서 채움)
            ppr = p._p.get_or_add_pPr()
            tabs = etree.SubElement(ppr, qn("a:tabLst"))
            tab = etree.SubElement(tabs, qn("a:tab"))
            tab.set("pos", str(int(Inches(box.w - 0.12))))
            tab.set("algn", "r")
            self._para(p, "\t", size=size)
            self._para(p, "", size=size, bold=e.level == 1, color=t.colors.primary)
            if e.level == 1:
                line = slide.shapes.add_connector(
                    MSO_CONNECTOR.STRAIGHT,
                    Inches(box.x),
                    Inches(box.y + box.h),
                    Inches(box.x + box.w),
                    Inches(box.y + box.h),
                )
                line.line.color.rgb = _rgb(t.colors.border)
                line.line.width = Pt(0.5)
            out.append((shape, e.page_id))
        return out

    def _cover(self, slide, page: RPage) -> None:
        t = self.theme
        if not page.background:
            band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.35), Inches(self.sh))
            self._fill(band, t.colors.primary)
        x, w = 1.0, self.sw - 2.0
        y = 2.0
        logo = self.doc.logo
        if logo:
            lh = 0.6
            slide.shapes.add_picture(
                logo.stream(), Inches(x), Inches(0.8), Inches(lh * logo.aspect), Inches(lh)
            )
        if page.subtitle:
            tb = self._textbox(slide, Box(x, y, w, 0.4))
            self._para(
                tb.text_frame.paragraphs[0],
                page.subtitle,
                size=t.sizes.body + 2,
                bold=True,
                color=t.colors.accent,
            )
            y += 0.5
        tb = self._textbox(slide, Box(x, y, w, 1.2))
        tb.text_frame.vertical_anchor = MSO_ANCHOR.TOP
        self._para(
            tb.text_frame.paragraphs[0],
            page.title or self.doc.title,
            size=t.sizes.title + 8,
            bold=True,
            color=t.colors.primary,
        )
        y += 1.3
        if self.doc.subtitle:
            tb = self._textbox(slide, Box(x, y, w, 0.5))
            self._para(
                tb.text_frame.paragraphs[0], self.doc.subtitle, size=t.sizes.large + 4, color=t.colors.muted
            )
            y += 0.7
        for b in page.blocks:
            s = self._measure(b, min(w, 7.5))
            self.dispatch(b, slide, Box(x, y, min(w, 7.5), s.pref_h))
            y += s.pref_h + 0.1
        meta = "   ·   ".join(v for v in (self.doc.author, self.doc.date) if v)
        if meta:
            tb = self._textbox(slide, Box(x, self.sh - 1.1, w, 0.4))
            self._para(tb.text_frame.paragraphs[0], meta, size=t.sizes.body + 1, color=t.colors.muted)

    # ================================================================ 도우미
    def _textbox(self, slide, box: Box):
        tb = slide.shapes.add_textbox(Inches(box.x), Inches(box.y), Inches(box.w), Inches(box.h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        return tb

    def _font(self, run, size: float | None = None, bold: bool = False, color: str | None = None) -> None:
        f = run.font
        if color:
            f.color.rgb = _rgb(color)
        if size:
            f.size = Pt(size)
        f.bold = bold
        f.name = self.theme.fonts.office
        # 한글이 지정 글꼴로 나오도록 동아시아(ea)·복합(cs) 글꼴도 같이 지정
        rpr = run._r.get_or_add_rPr()
        prev = rpr.find(qn("a:latin"))
        for tag in ("a:ea", "a:cs"):
            el = rpr.find(qn(tag))
            if el is None:
                el = etree.Element(qn(tag))
                prev.addnext(el)
            el.set("typeface", self.theme.fonts.office)
            prev = el

    def _para(self, p, text: str, *, size=None, bold=False, color=None) -> None:
        run = p.add_run()
        run.text = text
        self._font(run, size or self.theme.sizes.body, bold, color or self.theme.colors.text)

    @staticmethod
    def _fill(shape, color: str) -> None:
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb(color)
        shape.line.fill.background()
        shape.shadow.inherit = False

    def _text_size(self, b: RText) -> float:
        s = self.theme.sizes
        base = {"small": s.small, "normal": s.body, "large": s.large}[b.size]
        return base + 2  # 슬라이드는 문서보다 조금 크게

    # ================================================================ 블록
    def _block_link(self, block: RLink, slide, box: Box) -> None:
        text = self._textbox(slide, box)
        color = self.theme.colors.primary if block.url or block.page_id else self.theme.colors.text
        self._para(text.text_frame.paragraphs[0], block.text, size=self.theme.sizes.body, color=color)
        if block.page_id:
            self.page_links.append((text, block.page_id))
        elif block.url:
            text.click_action.hyperlink.address = block.url

    def _block_heading(self, b: RHeading, slide, box: Box) -> None:
        t = self.theme
        size = {1: t.sizes.h1, 2: t.sizes.h2 + 2, 3: t.sizes.h3 + 1}[b.level]
        tb = self._textbox(slide, box)
        tb.text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM
        self._para(
            tb.text_frame.paragraphs[0],
            b.text,
            size=size,
            bold=True,
            color=t.colors.primary if b.level == 1 else t.colors.text,
        )

    def _block_text(self, b: RText, slide, box: Box) -> None:
        t = self.theme
        if b.tone == "callout":
            bg = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Inches(box.x), Inches(box.y), Inches(box.w), Inches(box.h)
            )
            self._fill(bg, t.colors.surface)
            edge = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Inches(box.x), Inches(box.y), Inches(0.05), Inches(box.h)
            )
            self._fill(edge, t.colors.accent)
            box = Box(box.x + 0.2, box.y + 0.12, box.w - 0.35, box.h - 0.24)
        tb = self._textbox(slide, box)
        tf = tb.text_frame
        size = self._text_size(b)
        color = t.colors.muted if b.tone == "muted" else t.colors.text
        for i, para in enumerate(b.paragraphs):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = ALIGN[b.align]
            p.space_after = Pt(4)
            if para.bullet:
                self._bullet(p)
            for run in para.runs:
                r = p.add_run()
                r.text = run.text
                self._font(r, size, run.bold, color)

    def _bullet(self, p) -> None:
        ppr = p._p.get_or_add_pPr()
        ppr.set("marL", str(Emu(Inches(0.2))))
        ppr.set("indent", str(-Emu(Inches(0.16))))
        bu = etree.SubElement(ppr, qn("a:buChar"))
        bu.set("char", "•")

    def _block_metrics(self, b: RMetrics, slide, box: Box) -> None:
        t = self.theme
        cols = b.columns
        nrows = math.ceil(len(b.items) / cols)
        gap = 0.18
        cw = (box.w - gap * (cols - 1)) / cols
        ch = (box.h - gap * (nrows - 1)) / max(nrows, 1)
        for i, m in enumerate(b.items):
            r, c = divmod(i, cols)
            x, y = box.x + c * (cw + gap), box.y + r * (ch + gap)
            card = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(cw), Inches(ch))
            self._fill(card, t.colors.surface)
            top = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(cw), Inches(0.05))
            self._fill(top, t.colors.primary)
            tb = self._textbox(slide, Box(x + 0.18, y + 0.16, cw - 0.3, ch - 0.25))
            tf = tb.text_frame
            self._para(tf.paragraphs[0], m.label, size=t.sizes.small + 1, color=t.colors.muted)
            p = tf.add_paragraph()
            self._para(p, m.value, size=t.sizes.metric + 2, bold=True)
            if m.delta:
                color = (
                    t.colors.positive
                    if m.sentiment > 0
                    else t.colors.negative
                    if m.sentiment < 0
                    else t.colors.muted
                )
                p = tf.add_paragraph()
                self._para(p, m.delta, size=t.sizes.small + 1, bold=True, color=color)
                if m.delta_label:
                    self._para(p, " " + m.delta_label, size=t.sizes.small + 1, color=t.colors.muted)
            if m.note:
                p = tf.add_paragraph()
                self._para(p, m.note, size=t.sizes.small, color=t.colors.muted)

    def _cell_lines(self, cell, top: tuple[str, float] | None, bottom: tuple[str, float] | None) -> None:
        tcpr = cell._tc.get_or_add_tcPr()
        for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
            for old in tcpr.findall(qn(tag)):
                tcpr.remove(old)
        specs = [("a:lnL", None), ("a:lnR", None), ("a:lnT", top), ("a:lnB", bottom)]
        for idx, (tag, spec) in enumerate(specs):
            ln = etree.Element(qn(tag))
            if spec is None:
                ln.set("w", "0")
                etree.SubElement(ln, qn("a:noFill"))
            else:
                color, width_pt = spec
                ln.set("w", str(int(Pt(width_pt))))
                fill = etree.SubElement(ln, qn("a:solidFill"))
                clr = etree.SubElement(fill, qn("a:srgbClr"))
                clr.set("val", color.lstrip("#").upper())
            tcpr.insert(idx, ln)

    def _table_frame(self, slide, nrows: int, ncols: int, box: Box, widths: list[float]):
        gf = slide.shapes.add_table(
            nrows, ncols, Inches(box.x), Inches(box.y), Inches(box.w), Inches(TABLE_ROW_H * nrows)
        )
        tbl = gf.table
        style = tbl._tbl.tblPr.find(qn("a:tableStyleId"))
        if style is None:
            style = etree.SubElement(tbl._tbl.tblPr, qn("a:tableStyleId"))
        style.text = NO_STYLE_TABLE
        tbl.first_row = False
        tbl.horz_banding = False
        for j, w in enumerate(widths):
            tbl.columns[j].width = Inches(w)
        for r in tbl.rows:
            r.height = Inches(TABLE_ROW_H)
        return tbl

    def _write_cell(
        self,
        cell,
        text: str,
        *,
        align="left",
        size=None,
        bold=False,
        color=None,
        bg=None,
        top=None,
        bottom=None,
    ) -> None:
        t = self.theme
        cell.margin_left = cell.margin_right = Inches(0.08)
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        if bg:
            cell.fill.solid()
            cell.fill.fore_color.rgb = _rgb(bg)
        else:
            cell.fill.background()
        p = cell.text_frame.paragraphs[0]
        p.alignment = ALIGN.get(align, PP_ALIGN.LEFT)
        self._para(p, text, size=size or t.sizes.small + 1, bold=bold, color=color or t.colors.text)
        self._cell_lines(cell, top, bottom)

    def _block_table(self, b: RTable, slide, box: Box) -> None:
        t = self.theme
        y = box.y
        if b.title:
            tb = self._textbox(slide, Box(box.x, y, box.w, 0.3))
            self._para(tb.text_frame.paragraphs[0], b.title, size=t.sizes.body + 1, bold=True)
            y += 0.32
        ncols = max(len(b.header), 1)
        body = b.rows or [["데이터 없음"] + [""] * (ncols - 1)]
        nrows = 1 + len(body) + (1 if b.total else 0)
        rel = b.col_widths or [1] * ncols
        widths = [box.w * w / sum(rel) for w in rel]
        tbl = self._table_frame(slide, nrows, ncols, Box(box.x, y, box.w, 0), widths)
        line = (t.colors.border, 0.75)
        for j, h in enumerate(b.header):
            self._write_cell(
                tbl.cell(0, j), h, align=b.aligns[j], bold=True, color=t.table.header_text, bg=t.header_bg
            )
        for i, row in enumerate(body, start=1):
            bg = t.stripe if b.striped and i % 2 == 0 else t.colors.background
            for j in range(ncols):
                self._write_cell(
                    tbl.cell(i, j),
                    row[j] if j < len(row) else "",
                    align=b.aligns[j],
                    bg=bg,
                    bottom=line,
                    color=t.colors.muted if not b.rows else None,
                )
        if b.total:
            for j, v in enumerate(b.total):
                self._write_cell(
                    tbl.cell(nrows - 1, j), v, align=b.aligns[j], bold=True,
                    bg=t.colors.background, top=(t.colors.text, 1.25),
                )

    def _block_kv(self, b: RKV, slide, box: Box) -> None:
        t = self.theme
        cols = b.columns
        nrows = max(math.ceil(len(b.items) / cols), 1)
        unit = box.w / (cols * 3)
        tbl = self._table_frame(slide, nrows, cols * 2, box, [unit, unit * 2] * cols)
        for r in tbl.rows:
            r.height = Inches(0.34)
        line = (t.colors.border, 0.75)
        for i in range(nrows * cols):
            r, k = divmod(i, cols)
            label, value = b.items[i] if i < len(b.items) else ("", "")
            self._write_cell(
                tbl.cell(r, k * 2),
                label,
                bold=True,
                color=t.colors.muted,
                bg=t.colors.surface,
                top=line,
                bottom=line,
            )
            self._write_cell(tbl.cell(r, k * 2 + 1), value, top=line, bottom=line)

    def _block_chart(self, b: RChart, slide, box: Box) -> None:
        t = self.theme
        y, h = box.y, box.h
        if b.title:
            tb = self._textbox(slide, Box(box.x, y, box.w, 0.3))
            self._para(tb.text_frame.paragraphs[0], b.title, size=t.sizes.body + 1, bold=True)
            y, h = y + 0.32, h - 0.32

        all_values = [v for s in b.series for v in s.values]
        scale, num_fmt = (1, "0%") if b.chart in ("pie", "donut") else chart_scale(b.value_format, all_values)
        cd = CategoryChartData(number_format=num_fmt)
        cd.categories = b.categories
        for s in b.series:
            cd.add_series(s.label, [None if v is None else v / scale for v in s.values])
        gf = slide.shapes.add_chart(
            CHART_TYPES[b.chart], Inches(box.x), Inches(y), Inches(box.w), Inches(h), cd
        )
        chart = gf.chart
        if b.transparent_background:
            # python-pptx does not expose fills for the chart space or plot area.
            chart_space = chart._chartSpace
            chart_props = etree.Element(qn("c:spPr"))
            etree.SubElement(chart_props, qn("a:noFill"))
            chart_space.insert_element_before(
                chart_props, "c:txPr", "c:externalData", "c:printSettings", "c:userShapes", "c:extLst"
            )
            plot_props = etree.Element(qn("c:spPr"))
            etree.SubElement(plot_props, qn("a:noFill"))
            chart_space.chart.plotArea.insert_element_before(plot_props, "c:extLst")
        chart.font.size = Pt(t.sizes.small + 1)
        chart.font.name = t.fonts.office
        chart.font.color.rgb = _rgb(t.colors.muted)
        chart.has_title = False

        chart.has_legend = b.legend
        if b.legend:
            chart.legend.position = (
                XL_LEGEND_POSITION.RIGHT if b.chart in ("pie", "donut") else XL_LEGEND_POSITION.TOP
            )
            chart.legend.include_in_layout = False
            chart.legend.font.size = Pt(t.sizes.small + 1)

        plot = chart.plots[0]
        if b.chart in ("pie", "donut"):
            self._style_pie(chart, plot, b)
            return

        for s, series in zip(b.series, plot.series):
            if b.chart == "line":
                series.format.line.color.rgb = _rgb(s.color)
                series.format.line.width = Pt(2.25)
                series.smooth = False
                series.marker.size = 5
                series.marker.format.fill.solid()
                series.marker.format.fill.fore_color.rgb = _rgb(s.color)
                series.marker.format.line.color.rgb = _rgb(s.color)
            else:
                series.format.fill.solid()
                series.format.fill.fore_color.rgb = _rgb(s.color)
                series.format.line.fill.background()

        if b.chart in ("bar", "hbar", "stacked_bar"):
            plot.gap_width = 70
            plot.overlap = 100 if b.chart == "stacked_bar" else -5

        va, ca = chart.value_axis, chart.category_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = _rgb(t.colors.border)
        va.major_gridlines.format.line.width = Pt(0.5)
        va.format.line.fill.background()
        va.tick_labels.number_format = num_fmt
        va.tick_labels.number_format_is_linked = False
        ca.format.line.color.rgb = _rgb(t.colors.border)
        ca.has_major_gridlines = False
        if (
            b.chart in ("bar", "hbar", "stacked_bar", "area")
            and min((v for v in all_values if v is not None), default=0) >= 0
        ):
            va.minimum_scale = 0  # 막대는 0 부터 (축 잘림으로 차이가 과장되지 않도록)
        if b.chart == "hbar":
            ca.reverse_order = True  # 첫 항목이 위로
            ca.crosses = XL_AXIS_CROSSES.MAXIMUM  # 값 축은 아래에 유지

        if b.show_values:
            plot.has_data_labels = True
            dl = plot.data_labels
            dl.number_format = num_fmt
            dl.number_format_is_linked = False
            dl.font.size = Pt(t.sizes.small)
            if b.chart == "stacked_bar":
                dl.position = XL_LABEL_POSITION.CENTER
                dl.font.color.rgb = _rgb("#FFFFFF")
            elif b.chart in ("bar", "hbar"):
                dl.position = XL_LABEL_POSITION.OUTSIDE_END
            elif b.chart == "line":
                dl.position = XL_LABEL_POSITION.ABOVE

    def _style_pie(self, chart, plot, b: RChart) -> None:
        series = plot.series[0]
        for i, color in enumerate(b.point_colors):
            pt = series.points[i]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = _rgb(color)
            pt.format.line.color.rgb = _rgb("#FFFFFF")
            pt.format.line.width = Pt(1.5)
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.show_percentage = True
        dl.show_value = False
        dl.show_category_name = False
        dl.number_format = "0%"
        dl.number_format_is_linked = False
        dl.font.size = Pt(self.theme.sizes.small + 1)
        dl.font.bold = True
        dl.font.color.rgb = _rgb("#FFFFFF")
        if b.chart == "donut":
            hole = chart._chartSpace.find(".//" + qn("c:holeSize"))
            if hole is not None:
                hole.set("val", "55")

    def _block_image(self, b: RImage, slide, box: Box) -> None:
        cap_h = 0.3 if b.caption else 0
        avail_h = box.h - cap_h
        if b.fit == "cover":
            w, h = box.w, avail_h
            img = fit_image(b.image, w, h, "cover").image
        else:
            img = b.image
            h = avail_h
            w = h * img.aspect
            if w > box.w:
                w, h = box.w, box.w / img.aspect
        x = {"left": box.x, "right": box.x + box.w - w}.get(b.align, box.x + (box.w - w) / 2)
        pic = slide.shapes.add_picture(img.stream(), Inches(x), Inches(box.y), Inches(w), Inches(h))
        if b.border:
            pic.line.color.rgb = _rgb(self.theme.colors.border)
            pic.line.width = Pt(0.75)
        if b.caption:
            tb = self._textbox(slide, Box(box.x, box.y + h + 0.05, box.w, 0.25))
            p = tb.text_frame.paragraphs[0]
            p.alignment = ALIGN.get(b.align, PP_ALIGN.CENTER)
            self._para(p, b.caption, size=self.theme.sizes.small, color=self.theme.colors.muted)

    def _flex_spans(self, b: RFlex, width: float) -> list[tuple[float, float]]:
        items = [
            FlexItem(fixed=c.basis.resolve(width * 25.4) / 25.4 if c.basis else None, grow=b.child_grow(c))
            for c in b.items
        ]
        return distribute(width, b.gap / 25.4, items, b.justify)

    def _block_flex(self, b: RFlex, slide, box: Box) -> None:
        if b.direction == "row":
            for child, (start, size) in zip(b.items, self._flex_spans(b, box.w), strict=True):
                s = self._measure(child, size)
                h = box.h if (s.flexible or b.align == "stretch") else min(s.pref_h, box.h)
                off, h = cross(box.h, h, "start" if b.align == "stretch" else b.align)
                self.dispatch(child, slide, Box(box.x + start, box.y + off, size, h))
            return
        # column: 늘어날 수 있는 자식(차트·이미지)이 남는 높이를 나눠 갖고, 나머지는 justify 로 배치
        gap = b.gap / 25.4
        widths = [min(c.basis.resolve(box.w * 25.4) / 25.4, box.w) if c.basis else box.w for c in b.items]
        kids = [self._measure(c, w) for c, w in zip(b.items, widths, strict=True)]
        fixed = sum(k.pref_h for k in kids if not k.flexible)
        flex_pref = sum(k.pref_h for k in kids if k.flexible) or 1
        leftover = box.h - fixed - gap * (len(kids) - 1)
        heights = [max(k.min_h, leftover * k.pref_h / flex_pref) if k.flexible else k.pref_h for k in kids]
        spans = distribute(box.h, gap, [FlexItem(fixed=h, grow=0) for h in heights], b.justify)
        for child, k, cw, (start, h) in zip(b.items, kids, widths, spans, strict=True):
            off, cw = cross(box.w, cw, "start" if b.align == "stretch" else b.align)
            self.dispatch(child, slide, Box(box.x + off, box.y + start, cw, h))

    def _block_spacer(self, b: RSpacer, slide, box: Box) -> None:
        return None

    def _block_divider(self, b: RDivider, slide, box: Box) -> None:
        y = box.y + box.h / 2
        line = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Inches(box.x), Inches(y), Inches(box.x + box.w), Inches(y)
        )
        line.line.color.rgb = _rgb(self.theme.colors.border)
        line.line.width = Pt(0.75)
