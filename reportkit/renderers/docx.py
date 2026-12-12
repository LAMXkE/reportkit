"""DOCX 렌더러 (python-docx).

- 페이지 하나 = 페이지 나누기로 구분된 구간. 페이지 제목은 Word '제목 1' 스타일 → 탐색 창/목차에 잡힌다.
- width < 1 인 블록들은 테두리 없는 레이아웃 표의 셀에 나란히 배치된다.
- 차트는 matplotlib PNG (HTML/PDF 와 같은 모양).
"""

from __future__ import annotations

import copy
import io
import math
import re
from pathlib import Path

from docx import Document as new_docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor

from ..band_layout import main_axis
from ..charts import render_chart
from ..images import ImageData, fit_image, limit_height, solid
from ..ir import (
    RKV,
    Document,
    RBandFlex,
    RBandImage,
    RBandText,
    RFlex,
    RChart,
    RDivider,
    RHeading,
    RImage,
    RLink,
    RMetrics,
    RSpacer,
    RTable,
    RText,
)
from ..layout import FlexItem, distribute, group_rows
from ..theme import Theme
from . import Renderer

ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


# ------------------------------------------------------------------ XML 도우미
def _hex(c: str) -> str:
    return c.lstrip("#").upper()


def _rgb(c: str) -> RGBColor:
    return RGBColor.from_string(_hex(c))


def _set_east_asian(rpr_owner, font: str) -> None:
    rpr = rpr_owner.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), font)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        rfonts.attrib.pop(qn(attr), None)


def _shade(cell, color: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    for old in tcpr.findall(qn("w:shd")):
        tcpr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), _hex(color))
    tcpr.append(shd)


def _cell_borders(cell, **edges: tuple[str, int] | None) -> None:
    """edges: top=(color, size_eighths_pt) / None 이면 테두리 없음."""
    tcpr = cell._tc.get_or_add_tcPr()
    borders = tcpr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tcpr.append(borders)
    for side, spec in edges.items():
        el = borders.find(qn(f"w:{side}"))
        if el is None:
            el = OxmlElement(f"w:{side}")
            borders.append(el)
        if spec is None:
            el.set(qn("w:val"), "nil")
        else:
            color, size = spec
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(size))
            el.set(qn("w:color"), _hex(color))


def _table_no_borders(table) -> None:
    tblpr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "nil")
        borders.append(el)
    tblpr.append(borders)


def _table_cell_margins(table, top=40, bottom=40, left=80, right=80) -> None:
    tblpr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(v))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblpr.append(mar)


def _fixed_widths(table, widths_in: list[float]) -> None:
    table.autofit = False
    tblpr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblpr.append(layout)
    for row in table.rows:
        for cell, w in zip(row.cells, widths_in):
            cell.width = Inches(w)
    for col, w in zip(table.columns, widths_in):
        col.width = Inches(w)


def _repeat_header(row) -> None:
    trpr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trpr.append(el)


def _cant_split(row) -> None:
    trpr = row._tr.get_or_add_trPr()
    trpr.append(OxmlElement("w:cantSplit"))


def _para_bottom_border(p, color: str, size: int = 6) -> None:
    ppr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    el = OxmlElement("w:bottom")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(size))
    el.set(qn("w:space"), "1")
    el.set(qn("w:color"), _hex(color))
    bdr.append(el)
    ppr.append(bdr)


def _field(paragraph, instr: str) -> None:
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)


def _style_border(style, color: str) -> None:
    ppr = style.element.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    el = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "12"), ("w:space", "4"), ("w:color", _hex(color))):
        el.set(qn(k), v)
    bdr.append(el)
    ppr.append(bdr)


def _para_border(p, side: str, color: str, size: int = 4) -> None:
    ppr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    el = OxmlElement(f"w:{side}")
    for k, v in (("w:val", "single"), ("w:sz", str(size)), ("w:space", "4"), ("w:color", _hex(color))):
        el.set(qn(k), v)
    bdr.append(el)
    ppr.append(bdr)


def _fld_char(p, kind: str) -> None:
    r = OxmlElement("w:r")
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), kind)
    r.append(fc)
    p._p.append(r)


def _instr(p, text: str) -> None:
    r = OxmlElement("w:r")
    it = OxmlElement("w:instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = f" {text} "
    r.append(it)
    p._p.append(r)


def _field_run(para, run, instr: str) -> None:
    """서식이 지정된 run 자리에 필드(PAGE 등)를 넣는다. run 의 서식을 필드 결과에도 쓴다."""
    rpr = run._r.find(qn("w:rPr"))
    seq = []
    for kind, payload in (
        ("begin", None),
        ("instr", instr),
        ("separate", None),
        ("text", "1"),
        ("end", None),
    ):
        r = OxmlElement("w:r")
        if rpr is not None:
            r.append(copy.deepcopy(rpr))
        if kind == "instr":
            el = OxmlElement("w:instrText")
            el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            el.text = f" {payload} "
        elif kind == "text":
            el = OxmlElement("w:t")
            el.text = payload
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        r.append(el)
        seq.append(r)
    anchor = run._r
    for r in seq:
        anchor.addnext(r)
        anchor = r
    run._r.getparent().remove(run._r)


def _baseline_center(run, band) -> None:
    """로고를 글자 줄 가운데쯤으로 내린다."""
    rpr = run._r.get_or_add_rPr()
    pos = OxmlElement("w:position")
    shift_pt = -(band.logo_height_mm * 72 / 25.4 - band.font_size) / 2
    pos.set(qn("w:val"), str(int(shift_pt * 2)))  # half-points
    rpr.append(pos)


def _picture_border(run, color: str) -> None:
    pic = run._r.find(".//" + qn("pic:spPr"))
    if pic is None:
        return
    ln = OxmlElement("a:ln")
    ln.set("w", "6350")
    fill = OxmlElement("a:solidFill")
    clr = OxmlElement("a:srgbClr")
    clr.set("val", _hex(color))
    fill.append(clr)
    ln.append(fill)
    pic.append(ln)


_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"


def _anchor_picture(
    run, image: ImageData, x_in: float, y_in: float, w_in: float, h_in: float, z: int = 3
) -> None:
    """페이지 기준 절대 위치, '텍스트 뒤' 이미지. 머리글 안에 넣으면 모든 쪽에 반복된다."""
    run.add_picture(image.stream(), width=Inches(w_in), height=Inches(h_in))
    inline = run._r.find(".//" + qn("wp:inline"))
    anchor = OxmlElement("wp:anchor")
    for k, v in (
        ("distT", "0"),
        ("distB", "0"),
        ("distL", "0"),
        ("distR", "0"),
        ("simplePos", "0"),
        ("relativeHeight", str(z)),
        ("behindDoc", "1"),
        ("locked", "1"),
        ("layoutInCell", "1"),
        ("allowOverlap", "1"),
    ):
        anchor.set(k, v)
    sp = OxmlElement("wp:simplePos")
    sp.set("x", "0")
    sp.set("y", "0")
    anchor.append(sp)
    for axis, val in (("H", x_in), ("V", y_in)):
        pos = OxmlElement(f"wp:position{axis}")
        pos.set("relativeFrom", "page")
        off = OxmlElement("wp:posOffset")
        off.text = str(int(Inches(val)))
        pos.append(off)
        anchor.append(pos)
    anchor.append(copy.deepcopy(inline.find(qn("wp:extent"))))
    eff = OxmlElement("wp:effectExtent")
    for k in ("l", "t", "r", "b"):
        eff.set(k, "0")
    anchor.append(eff)
    anchor.append(OxmlElement("wp:wrapNone"))
    for tag in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
        el = inline.find(qn(tag))
        if el is not None:
            anchor.append(el)
    inline.getparent().replace(inline, anchor)


def _shrink_following_para(table) -> None:
    nxt = table._tbl.getnext()
    if nxt is None or nxt.tag != qn("w:p") or nxt.xpath(".//w:t"):
        return
    ppr = nxt.get_or_add_pPr()
    spacing = OxmlElement("w:spacing")
    for k, v in (("w:before", "0"), ("w:after", "0"), ("w:line", "20"), ("w:lineRule", "exact")):
        spacing.set(qn(k), v)
    ppr.append(spacing)
    rpr = OxmlElement("w:rPr")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "2")
    rpr.append(sz)
    ppr.append(rpr)


def _table_indent(table, inches: float) -> None:
    tblpr = table._tbl.tblPr
    el = OxmlElement("w:tblInd")
    el.set(qn("w:w"), str(int(inches * 1440)))
    el.set(qn("w:type"), "dxa")
    tblpr.append(el)


def _table_border(table, side: str, color: str, size: int = 4) -> None:
    tblpr = table._tbl.tblPr
    borders = tblpr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tblpr.append(borders)
    el = borders.find(qn(f"w:{side}"))
    if el is None:
        el = OxmlElement(f"w:{side}")
        borders.append(el)
    for k, v in (("w:val", "single"), ("w:sz", str(size)), ("w:space", "0"), ("w:color", _hex(color))):
        el.set(qn(k), v)


def _renumber_drawings(d) -> None:
    """본문/머리글/바닥글 전체에서 그림 id 가 겹치지 않게 다시 매긴다 (Word 경고 방지)."""
    parts = [d.part] + [
        rel.target_part for rel in d.part.rels.values() if rel.reltype.endswith(("/header", "/footer"))
    ]
    n = 1
    for part in parts:
        for el in part.element.iter(qn("wp:docPr")):
            el.set("id", str(n))
            n += 1


# ------------------------------------------------------------------ 렌더러
class DocxRenderer(Renderer):
    extension = "docx"

    def render(self, doc: Document, out: Path) -> Path:
        self.doc = doc
        self.theme: Theme = doc.theme
        self.d = new_docx()
        self._setup_page()
        self._setup_styles()
        self._prev_sig: tuple | None = None
        self.link_bookmarks = {target: i for i, target in enumerate(sorted(doc.linked_pages), start=1)}

        for i, page in enumerate(doc.pages):
            self.content_h = doc.content_height_in(page) - 0.25  # inline baseline and paragraph spacing
            # 리포트 페이지마다 Word 구역(section) 하나 → 페이지별 머리글/바닥글/배경을 다르게 할 수 있다
            section = self.d.sections[0] if i == 0 else self.d.add_section(WD_SECTION.NEW_PAGE)
            self._section_chrome(section, page, first=i == 0)
            if bookmark := self.link_bookmarks.get(page.id):
                paragraph = self.d.add_paragraph()
                paragraph.paragraph_format.line_spacing = Pt(1)
                paragraph.paragraph_format.space_after = Pt(0)
                start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
                start.set(qn("w:id"), str(bookmark))
                start.set(qn("w:name"), f"reportkit_{bookmark}")
                end.set(qn("w:id"), str(bookmark))
                paragraph._p.extend((start, end))
            self._page_depth = page.depth
            if page.layout == "cover":
                self._cover(page)
                continue
            if page.title:
                if page.layout == "toc":  # 목차 제목은 목차에 다시 잡히지 않게 일반 문단으로
                    p = self.d.add_paragraph(style="TOC Title")
                    p.add_run(page.title)
                else:
                    if page.breadcrumb:
                        cp = self.d.add_paragraph()
                        cp.paragraph_format.space_after = Pt(2)
                        cp.paragraph_format.keep_with_next = True
                        self._run(
                            cp,
                            " › ".join(page.breadcrumb),
                            size=self.theme.sizes.small,
                            color=self.theme.colors.muted,
                        )
                    self.d.add_paragraph(page.title, style=f"Heading {min(page.depth + 1, 4)}")
                if page.subtitle:
                    p = self.d.add_paragraph()
                    self._run(p, page.subtitle, color=self.theme.colors.muted)
            if page.layout == "toc":
                self._toc(page)
            for row in group_rows(page.blocks):
                self._row(row)

        if any(p.layout == "toc" for p in doc.pages):
            self._update_fields_on_open()
        _renumber_drawings(self.d)
        self.d.core_properties.title = doc.title
        if doc.author:
            self.d.core_properties.author = doc.author
        self.d.save(str(out))
        return out

    # ---- 설정
    def _setup_page(self) -> None:
        s = self.d.sections[0]
        w, h = self.doc.paper_mm
        s.orientation = (
            WD_ORIENT.LANDSCAPE if self.doc.setup.orientation == "landscape" else WD_ORIENT.PORTRAIT
        )
        s.page_width, s.page_height = Mm(w), Mm(h)
        m = Mm(self.doc.setup.margin_mm)
        s.left_margin = s.right_margin = m
        s.top_margin = Mm(self.doc.margin_top_mm)
        s.bottom_margin = Mm(self.doc.margin_bottom_mm)
        s.header_distance = s.footer_distance = Mm(self.doc.setup.margin_mm / 2)
        self.content_w = self.doc.content_width_in

    def _setup_styles(self) -> None:
        t, font = self.theme, self.theme.fonts.office
        styles = self.d.styles

        normal = styles["Normal"]
        normal.font.name = font
        normal.font.size = Pt(t.sizes.body)
        normal.font.color.rgb = _rgb(t.colors.text)
        _set_east_asian(normal.element, font)
        normal.paragraph_format.space_after = Pt(4)
        normal.paragraph_format.line_spacing = 1.2

        heading_spec = {
            1: (t.sizes.h1, t.colors.primary, 0, 8),
            2: (t.sizes.h2, t.colors.text, 8, 4),
            3: (t.sizes.h3, t.colors.text, 6, 3),
            4: (t.sizes.h3, t.colors.muted, 4, 2),
            5: (t.sizes.small, t.colors.muted, 4, 2),
        }
        for lvl, (size, color, before, after) in heading_spec.items():
            st = styles[f"Heading {lvl}"]
            st.font.name = font
            st.font.size = Pt(size)
            st.font.bold = True
            st.font.italic = False
            st.font.color.rgb = _rgb(color)
            _set_east_asian(st.element, font)
            st.paragraph_format.space_before = Pt(before)
            st.paragraph_format.space_after = Pt(after)
            st.paragraph_format.keep_with_next = True

        _style_border(styles["Heading 1"], t.colors.primary)  # 페이지 제목 아래 선

        for name in ("List Bullet",):
            st = styles[name]
            st.font.name = font
            _set_east_asian(st.element, font)

        # 목차 스타일 (Word 가 목차를 갱신할 때 이 스타일을 쓴다)
        content_w = Inches(self.content_w)
        for lvl, (size, bold, indent) in {
            1: (t.sizes.large, True, 0),
            2: (t.sizes.body, False, 0.25),
            3: (t.sizes.body, False, 0.5),
            4: (t.sizes.small, False, 0.75),
        }.items():
            name = f"TOC {lvl}"
            st = (
                styles[name]
                if name in [x.name for x in styles]
                else styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            )
            st.base_style = styles["Normal"]
            st.font.size = Pt(size)
            st.font.bold = bold
            pf = st.paragraph_format
            pf.left_indent = Inches(indent)
            pf.space_before = Pt(6 if lvl == 1 else 1)
            pf.space_after = Pt(2)
            pf.tab_stops.add_tab_stop(content_w, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        st = styles.add_style("TOC Title", WD_STYLE_TYPE.PARAGRAPH)
        st.base_style = styles["Normal"]
        st.font.size = Pt(t.sizes.h1)
        st.font.bold = True
        st.font.color.rgb = _rgb(t.colors.primary)
        st.paragraph_format.space_after = Pt(12)
        _style_border(st, t.colors.primary)

    # ---- 머리글/바닥글/배경
    def _section_chrome(self, section, page, first: bool) -> None:
        """구역의 머리글/바닥글을 채운다. 앞 구역과 같으면 '이전과 연결'로 두어 파일을 작게 유지."""
        d = self.doc
        header = d.page_header(page)
        section.top_margin = Mm(d.page_margin_top_mm(page))
        sig = (header, d.page_has_footer(page), id(page.background))
        if not first and sig == self._prev_sig:
            return
        self._prev_sig = sig
        _, has_f, _ = sig
        for part, band, has, where in (
            (section.header, header, header is not None, "head"),
            (section.footer, d.footer, has_f, "foot"),
        ):
            part.is_linked_to_previous = False
            for p in list(part.paragraphs)[1:]:
                p._p.getparent().remove(p._p)
            para = part.paragraphs[0]
            if has and band:
                self._band(part, para, band, where)
            # 페이지 배경은 머리글에 '텍스트 뒤' 이미지로 넣는다 (Word 에서 페이지 배경 이미지를 넣는 표준 방법)
            if where == "head" and page.background:
                self._page_background(para, page.background)

    def _band(self, part, para, band, where: str) -> None:
        """머리글/바닥글. Word 는 좌표 배치가 어려우므로 표로 그리되, 칸 너비는 다른 포맷과 같은
        flex 계산(band_layout)을 쓴다. 표 행 높이를 띠 높이로 고정해 띠 안에 정확히 들어가게 한다."""
        t = self.theme
        w_mm, h_mm = self.doc.paper_mm
        margin = self.doc.setup.margin_mm
        pad = margin if band.padding_mm is None else band.padding_mm
        sec = self.d.sections[-1]
        if where == "head":
            sec.header_distance = Mm(0)
        else:
            sec.footer_distance = Mm(0)

        # 앵커 그림을 담는 문단은 거의 높이가 없게
        pf = para.paragraph_format
        pf.space_after = pf.space_before = Pt(0)
        pf.line_spacing = Pt(1)

        if band.filled:
            bg = band.image or solid(band.background or t.colors.primary)
            box_w, box_h = w_mm / 25.4, band.height_mm / 25.4
            placed = fit_image(bg, box_w, box_h, band.image_fit if band.image else "stretch")
            y = 0 if where == "head" else h_mm / 25.4 - box_h
            _anchor_picture(para.add_run(), placed.image, placed.x, y + placed.y, placed.w, placed.h)

        inner_w = w_mm - 2 * pad
        tbl = self._band_row(part, band.items, inner_w, band.height_mm, band.gap, band.justify, band.align)
        if pad != margin:
            _table_indent(tbl, (pad - margin) / 25.4)
        if band.border:
            _table_border(tbl, "bottom" if where == "head" else "top", t.colors.border)
        para._p.addprevious(tbl._tbl)  # 표를 앞에, 앵커 문단(높이 거의 0)은 뒤에

    def _band_row(
        self, container, items, width_mm: float, height_mm: float | None, gap: float, justify: str, align: str
    ):
        """flex row → 1행 표. 남는 공간(justify)은 빈 칸으로 채운다."""
        spans = main_axis(items, width_mm, gap, justify, True, 1, 1)
        cols: list[tuple[float, object | None]] = []
        pos = 0.0
        for it, (start, size) in zip(items, spans, strict=True):
            if start - pos > 0.05:
                cols.append((start - pos, None))  # gap/justify 여백
            cols.append((max(size, 0.5), it))
            pos = start + size
        if width_mm - pos > 0.05:
            cols.append((width_mm - pos, None))
        if not cols:
            cols = [(width_mm, None)]
        tbl = (
            container.add_table(rows=1, cols=len(cols), width=Mm(width_mm))
            if hasattr(container, "is_linked_to_previous")
            else container.add_table(rows=1, cols=len(cols))
        )
        _table_no_borders(tbl)
        _table_cell_margins(tbl, 0, 0, 0, 0)
        _fixed_widths(tbl, [w / 25.4 for w, _ in cols])
        _shrink_following_para(tbl)  # 셀 안 표 뒤에 Word 가 붙이는 빈 문단 → 높이 거의 0
        row = tbl.rows[0]
        if height_mm:
            row.height = Mm(height_mm)
            row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
        valign = {"start": WD_CELL_VERTICAL_ALIGNMENT.TOP, "end": WD_CELL_VERTICAL_ALIGNMENT.BOTTOM}.get(
            align, WD_CELL_VERTICAL_ALIGNMENT.CENTER
        )
        for cell, (w, it) in zip(row.cells, cols, strict=True):
            cell.vertical_alignment = valign
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            if it is not None:
                self._band_item(cell, it, w, valign)
            self._tidy_cell(cell)
        return tbl

    def _band_item(self, cell, it, width_mm: float, valign) -> None:
        if isinstance(it, RBandText):
            p = cell.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            p.alignment = ALIGN[it.align]
            self._tokens(p, it.text, it.size_pt, it.color, it.bold)
        elif isinstance(it, RBandImage):
            p = cell.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            h = it.height_mm
            w = h * it.image.aspect
            if w > width_mm:
                w, h = width_mm, width_mm / it.image.aspect
            p.add_run().add_picture(it.image.stream(), width=Mm(w), height=Mm(h))
        elif isinstance(it, RBandFlex):
            if it.direction == "row":
                self._band_row(cell, it.items, width_mm, None, it.gap, it.justify, it.align)
            else:
                for child in it.items:  # 세로 배치: 문단을 차례로 (가로 정렬은 align)
                    if isinstance(child, RBandText):
                        child = RBandText(
                            **{
                                **child.__dict__,
                                "align": {"start": "left", "center": "center", "end": "right"}.get(
                                    it.align, child.align
                                ),
                            }
                        )
                    self._band_item(cell, child, width_mm, valign)

    def _tokens(self, para, text: str, size: float, color: str, bold: bool = False) -> None:
        """{page}, {pages} 를 Word 필드(PAGE, NUMPAGES)로 바꿔 넣는다."""
        for piece in re.split(r"(\{page\}|\{pages\})", text):
            if not piece:
                continue
            if piece in ("{page}", "{pages}"):
                run = self._run(para, "", size=size, color=color, bold=bold)
                _field_run(para, run, "PAGE" if piece == "{page}" else "NUMPAGES")
            else:
                self._run(para, piece, size=size, color=color, bold=bold)

    def _page_background(self, para, bg) -> None:
        w_in, h_in = (x / 25.4 for x in self.doc.paper_mm)
        if bg.color:
            _anchor_picture(para.add_run(), solid(bg.color), 0, 0, w_in, h_in, z=1)
        if bg.image:
            placed = fit_image(bg.image, w_in, h_in, bg.fit)
            _anchor_picture(para.add_run(), placed.image, placed.x, placed.y, placed.w, placed.h, z=2)

    # ---- 목차
    def _toc(self, page) -> None:
        depth = max((e.level for e in page.toc), default=1)
        # Word 의 TOC 필드. 결과 영역에는 미리 항목을 채워 두고(번호 없음),
        # 파일을 열 때 Word 가 필드를 갱신해 쪽 번호를 넣는다.
        instr = f'TOC \\o "1-{min(max(depth + 1, 2), 5)}" \\h \\z \\u'
        entries = page.toc or []
        first = self.d.add_paragraph(style="TOC 1")
        _fld_char(first, "begin")
        _instr(first, instr)
        _fld_char(first, "separate")
        paras = [first]
        for i, e in enumerate(entries):
            p = first if i == 0 else self.d.add_paragraph()
            p.style = self.d.styles[f"TOC {e.level}"]
            p.add_run(e.title + "\t")
            if p is not first:
                paras.append(p)
        if not entries:
            first.add_run("목차 항목 없음")
        _fld_char(paras[-1], "end")
        note = self.d.add_paragraph()
        self._run(
            note,
            "쪽 번호가 비어 있으면 목차를 마우스 오른쪽 버튼으로 눌러 '필드 업데이트'를 선택하세요.",
            size=self.theme.sizes.small - 1,
            color=self.theme.colors.muted,
        )

    def _update_fields_on_open(self) -> None:
        settings = self.d.settings.element
        el = settings.find(qn("w:updateFields"))
        if el is None:
            el = OxmlElement("w:updateFields")
            settings.append(el)
        el.set(qn("w:val"), "true")

    # ---- 공통 도우미
    def _run(self, p, text: str, *, size: float | None = None, bold: bool = False, color: str | None = None):
        r = p.add_run(text)
        r.font.name = self.theme.fonts.office
        _set_east_asian(r._element, self.theme.fonts.office)
        if size:
            r.font.size = Pt(size)
        r.font.bold = bold or None
        if color:
            r.font.color.rgb = _rgb(color)
        return r

    def _row(self, row: list, container=None) -> None:
        container = container or self.d
        minimum = max((b.min_height or 0) for b in row)
        if len(row) == 1 and not minimum:
            self.dispatch(row[0], container, self.content_w * row[0].width)
        else:
            total = sum(b.width for b in row)
            table = container.add_table(rows=1, cols=len(row))
            _cant_split(table.rows[0])
            if minimum:
                table.rows[0].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
                table.rows[0].height = Inches(minimum)
            _table_no_borders(table)
            _table_cell_margins(table, 0, 0, 60, 60)
            widths = [self.content_w * b.width / max(total, 1) for b in row]
            _fixed_widths(table, widths)
            for cell, block, w in zip(table.rows[0].cells, row, widths):
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                self.dispatch(block, cell, w - 0.12)
                self._tidy_cell(cell)
        gap = container.add_paragraph()
        gap.paragraph_format.space_after = Pt(4)
        gap.paragraph_format.line_spacing = Pt(6)

    @staticmethod
    def _tidy_cell(cell) -> None:
        """셀 기본 빈 문단 제거. Word 규칙상 셀의 마지막 요소는 문단이어야 하므로 표로 끝나면 빈 문단 추가."""

        def body():
            return [e for e in cell._tc.iterchildren() if e.tag in (qn("w:p"), qn("w:tbl"))]

        items = body()
        if len(items) > 1 and items[0].tag == qn("w:p") and not items[0].xpath(".//w:t | .//w:drawing"):
            cell._tc.remove(items[0])
        items = body()
        if items and items[-1].tag == qn("w:tbl"):
            cell._tc.append(OxmlElement("w:p"))

    # ---- 표지
    def _cover(self, page) -> None:
        t = self.theme
        logo = self.doc.logo
        if logo:
            lp = self.d.add_paragraph()
            lp.add_run().add_picture(logo.stream(), height=Mm(14))
        else:
            bar = self.d.add_table(rows=1, cols=1)
            _table_no_borders(bar)
            _fixed_widths(bar, [1.6])
            _shade(bar.cell(0, 0), t.colors.primary)
            bar.rows[0].height = Mm(8)
        p = self.d.add_paragraph()
        p.paragraph_format.space_before = Pt(130 if logo else 150)
        if page.subtitle:
            self._run(p, page.subtitle, size=t.sizes.body, bold=True, color=t.colors.accent)
            p = self.d.add_paragraph()
        p.paragraph_format.space_after = Pt(10)
        self._run(p, page.title or self.doc.title, size=t.sizes.title, bold=True, color=t.colors.primary)
        if self.doc.subtitle:
            sp = self.d.add_paragraph()
            sp.paragraph_format.space_after = Pt(24)
            self._run(sp, self.doc.subtitle, size=t.sizes.large, color=t.colors.muted)
        for b in page.blocks:
            if b.min_height:
                self._row([b])
            else:
                self.dispatch(b, self.d, min(self.content_w, 5.5))
        meta = " · ".join(x for x in (self.doc.author, self.doc.date) if x)
        if meta:
            mp = self.d.add_paragraph()
            mp.paragraph_format.space_before = Pt(120)
            self._run(mp, meta, color=t.colors.muted)

    # ---- 블록
    def _block_link(self, block: RLink, container, width: float) -> None:
        paragraph = container.add_paragraph()
        if not (block.page_id or block.url):
            self._run(paragraph, block.text)
            return
        link = OxmlElement("w:hyperlink")
        if block.page_id:
            link.set(qn("w:anchor"), f"reportkit_{self.link_bookmarks[block.page_id]}")
        else:
            link.set(qn("r:id"), paragraph.part.relate_to(block.url, RT.HYPERLINK, is_external=True))
        run = self._run(paragraph, block.text, color=self.theme.colors.primary)
        run.underline = True
        link.append(run._r)
        paragraph._p.append(link)

    def _block_heading(self, b: RHeading, c, width: float) -> None:
        c.add_paragraph(b.text, style=f"Heading {min(self._page_depth + 1 + b.level, 5)}")

    def _block_text(self, b: RText, c, width: float) -> None:
        t = self.theme
        size = {"small": t.sizes.small, "normal": None, "large": t.sizes.large}[b.size]
        color = t.colors.muted if b.tone == "muted" else None
        target = c
        if b.tone == "callout":
            tbl = c.add_table(rows=1, cols=1)
            _cant_split(tbl.rows[0])
            _fixed_widths(tbl, [width])
            _table_cell_margins(tbl, 100, 100, 160, 160)
            cell = tbl.cell(0, 0)
            _shade(cell, t.colors.surface)
            _cell_borders(cell, left=(t.colors.accent, 18), top=None, bottom=None, right=None)
            target = cell
        for i, para in enumerate(b.paragraphs):
            p = target.add_paragraph(style="List Bullet" if para.bullet else None)
            p.paragraph_format.keep_together = True
            p.paragraph_format.keep_with_next = i + 1 < len(b.paragraphs)
            p.alignment = ALIGN[b.align]
            for run in para.runs:
                self._run(p, run.text, size=size, bold=run.bold, color=color)
        if target is not c:
            self._tidy_cell(target)

    def _block_metrics(self, b: RMetrics, c, width: float) -> None:
        t = self.theme
        cols = b.columns
        nrows = math.ceil(len(b.items) / cols) or 1
        tbl = c.add_table(rows=nrows, cols=cols)
        for row in tbl.rows:
            _cant_split(row)
        _fixed_widths(tbl, [width / cols] * cols)
        _table_cell_margins(tbl, 90, 90, 120, 120)
        white = (t.colors.background, 24)
        for i in range(nrows * cols):
            cell = tbl.cell(i // cols, i % cols)
            if i >= len(b.items):
                _cell_borders(cell, top=None, left=None, bottom=None, right=None)
                continue
            m = b.items[i]
            _shade(cell, t.colors.surface)
            _cell_borders(cell, top=(t.colors.primary, 18), left=white, right=white, bottom=white)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            self._run(p, m.label, size=t.sizes.small, color=t.colors.muted)
            p = cell.add_paragraph()
            p.paragraph_format.space_after = Pt(1)
            self._run(p, m.value, size=t.sizes.metric, bold=True)
            if m.delta:
                color = (
                    t.colors.positive
                    if m.sentiment > 0
                    else t.colors.negative
                    if m.sentiment < 0
                    else t.colors.muted
                )
                p = cell.add_paragraph()
                p.paragraph_format.space_after = Pt(0)
                self._run(p, m.delta, size=t.sizes.small, bold=True, color=color)
                if m.delta_label:
                    self._run(p, " " + m.delta_label, size=t.sizes.small, color=t.colors.muted)
            if m.note:
                p = cell.add_paragraph()
                self._run(p, m.note, size=t.sizes.small, color=t.colors.muted)

    def _block_table(self, b: RTable, c, width: float) -> None:
        t = self.theme
        if b.title:
            p = c.add_paragraph()
            p.paragraph_format.keep_with_next = True
            self._run(p, b.title, bold=True)
        ncols = max(len(b.header), 1)
        nrows = 1 + max(len(b.rows), 1) + (1 if b.total else 0)
        tbl = c.add_table(rows=nrows, cols=ncols)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        rel = b.col_widths or [1] * ncols
        _fixed_widths(tbl, [width * w / sum(rel) for w in rel])
        _table_cell_margins(tbl, 50, 50, 90, 90)
        size = t.sizes.small
        line = (t.colors.border, 4)

        def fill(row_idx: int, values: list[str], *, bold=False, color=None, bg=None, top=None):
            row = tbl.rows[row_idx]
            _cant_split(row)
            for j, cell in enumerate(row.cells):
                v = values[j] if j < len(values) else ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                if row_idx == 0 or (nrows <= 12 and row_idx < nrows - 1):
                    p.paragraph_format.keep_with_next = True
                p.alignment = ALIGN.get(b.aligns[j] if j < len(b.aligns) else "left")
                self._run(p, v, size=size, bold=bold, color=color)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                if bg:
                    _shade(cell, bg)
                _cell_borders(cell, left=None, right=None, top=top, bottom=line)

        fill(0, b.header, bold=True, color=t.table.header_text, bg=t.header_bg)
        _repeat_header(tbl.rows[0])
        if b.rows:
            for i, r in enumerate(b.rows, start=1):
                bg = t.stripe if b.striped and i % 2 == 0 else t.colors.background
                fill(i, r, bg=bg)
        else:
            merged = tbl.rows[1].cells[0].merge(tbl.rows[1].cells[-1])
            _shade(merged, t.colors.background)
            p = merged.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            self._run(p, "데이터 없음", size=size, color=t.colors.muted)
        if b.total:
            fill(nrows - 1, b.total, bold=True, bg=t.colors.background, top=(t.colors.text, 10))

    def _block_chart(self, b: RChart, c, width: float) -> None:
        png = render_chart(b, self.theme, width_in=width, fmt="png", dpi=200)
        p = c.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        picture = p.add_run().add_picture(io.BytesIO(png), width=Inches(width))
        w, h = limit_height(width, picture.height.inches, self.content_h)
        picture.width, picture.height = Inches(w), Inches(h)

    def _block_image(self, b: RImage, c, width: float) -> None:
        w, h = b.size_in(width)
        w, h = limit_height(w, h, self.content_h - (0.35 if b.caption else 0))
        img = fit_image(b.image, w, h, "cover").image if b.fit == "cover" else b.image
        p = c.add_paragraph()
        p.alignment = ALIGN[b.align]
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.keep_with_next = bool(b.caption)
        run = p.add_run()
        run.add_picture(img.stream(), width=Inches(w), height=Inches(h))
        if b.border:
            _picture_border(run, self.theme.colors.border)
        if b.caption:
            cp = c.add_paragraph()
            cp.alignment = ALIGN[b.align]
            self._run(cp, b.caption, size=self.theme.sizes.small, color=self.theme.colors.muted)

    def _block_kv(self, b: RKV, c, width: float) -> None:
        t = self.theme
        cols = b.columns
        nrows = math.ceil(len(b.items) / cols) or 1
        tbl = c.add_table(rows=nrows, cols=cols * 2)
        for row in tbl.rows:
            _cant_split(row)
        unit = width / (cols * 3)
        _fixed_widths(tbl, [unit, unit * 2] * cols)
        _table_cell_margins(tbl, 60, 60, 90, 90)
        line = (t.colors.border, 4)
        for i in range(nrows * cols):
            r, k = divmod(i, cols)
            lc, vc = tbl.cell(r, k * 2), tbl.cell(r, k * 2 + 1)
            for cell in (lc, vc):
                _cell_borders(cell, top=line, bottom=line, left=None, right=None)
                cell.paragraphs[0].paragraph_format.space_after = Pt(0)
            _shade(lc, t.colors.surface)
            if i < len(b.items):
                label, value = b.items[i]
                self._run(lc.paragraphs[0], label, size=t.sizes.small, bold=True, color=t.colors.muted)
                self._run(vc.paragraphs[0], value, size=t.sizes.small)

    def _block_flex(self, b: RFlex, c, width: float) -> None:
        gap_in = b.gap / 25.4
        if b.direction == "row":
            items = [
                FlexItem(
                    fixed=ch.basis.resolve(width * 25.4) / 25.4 if ch.basis else None, grow=b.child_grow(ch)
                )
                for ch in b.items
            ]
            spans = distribute(width, gap_in, items, b.justify)
            cols: list[tuple[float, object | None]] = []
            pos = 0.0
            for child, (start, size) in zip(b.items, spans, strict=True):
                if start - pos > 0.005:
                    cols.append((start - pos, None))
                cols.append((size, child))
                pos = start + size
            if width - pos > 0.005:
                cols.append((width - pos, None))
            tbl = c.add_table(rows=1, cols=len(cols))
            _cant_split(tbl.rows[0])
            _table_no_borders(tbl)
            _table_cell_margins(tbl, 0, 0, 0, 0)
            _fixed_widths(tbl, [w for w, _ in cols])
            valign = {
                "center": WD_CELL_VERTICAL_ALIGNMENT.CENTER,
                "end": WD_CELL_VERTICAL_ALIGNMENT.BOTTOM,
            }.get(b.align, WD_CELL_VERTICAL_ALIGNMENT.TOP)
            for cell, (w, child) in zip(tbl.rows[0].cells, cols, strict=True):
                cell.vertical_alignment = valign
                if child is not None:
                    self.dispatch(child, cell, w)
                self._tidy_cell(cell)
            return
        start = len(c.paragraphs)
        for i, child in enumerate(b.items):
            if i:
                sp = c.add_paragraph()
                sp.paragraph_format.space_after = Pt(0)
                sp.paragraph_format.line_spacing = Pt(max(1, b.gap * 72 / 25.4))
            cw = min(child.basis.resolve(width * 25.4) / 25.4, width) if child.basis else width
            if cw < width - 0.005:  # 좁은 자식은 1칸 표로 감싸 가로 정렬
                box = c.add_table(rows=1, cols=1)
                _table_no_borders(box)
                _table_cell_margins(box, 0, 0, 0, 0)
                _fixed_widths(box, [cw])
                box.alignment = {"center": WD_TABLE_ALIGNMENT.CENTER, "end": WD_TABLE_ALIGNMENT.RIGHT}.get(
                    b.align, WD_TABLE_ALIGNMENT.LEFT
                )
                self.dispatch(child, box.cell(0, 0), cw)
                self._tidy_cell(box.cell(0, 0))
            else:
                self.dispatch(child, c, cw)
        for paragraph in c.paragraphs[start:-1]:
            paragraph.paragraph_format.keep_with_next = True

    def _block_spacer(self, b: RSpacer, c, width: float) -> None:
        p = c.add_paragraph()
        p.paragraph_format.space_after = Pt(b.size * 72)
        p.paragraph_format.line_spacing = Pt(1)

    def _block_divider(self, b: RDivider, c, width: float) -> None:
        p = c.add_paragraph()
        p.paragraph_format.line_spacing = Pt(2)
        _para_bottom_border(p, self.theme.colors.border)
