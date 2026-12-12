"""HTML 렌더러. 디자인은 templates/ 의 Jinja 파일과 report.css 에 있다.

- 블록 하나 = templates/blocks/<kind>.html.j2 하나.
- 색·글꼴은 테마에서 CSS 변수(--primary 등)로 주입되므로 CSS 에 색을 하드코딩하지 않는다.
- 결과물은 이미지·차트까지 포함한 단일 파일이다 (외부 리소스 없음).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from ..band_layout import layout_band
from ..charts import render_chart
from ..ir import Document, Paragraph, RBackground, RBand, RChart, RFlex, RImage, walk_blocks
from ..layout import FlexItem, distribute, group_rows
from . import Renderer

TEMPLATE_DIR = Path(__file__).parent / "templates"
GAP_PX = 16


def _rich(paragraph: Paragraph) -> Markup:
    parts = []
    for r in paragraph.runs:
        t = escape(r.text)
        parts.append(Markup(f"<strong>{t}</strong>") if r.bold else t)
    return Markup("").join(parts)


class HtmlRenderer(Renderer):
    extension = "html"

    def __init__(self, print_mode: bool = False, *, editor_preview: bool = False):
        self.print_mode = print_mode
        self.editor_preview = editor_preview
        self.env = Environment(
            loader=FileSystemLoader(TEMPLATE_DIR),
            autoescape=select_autoescape(["html", "j2"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def to_string(self, doc: Document, *, print_css: str = "", slide_preview: bool = False) -> str:
        page_mm = doc.paper_mm
        if slide_preview and doc.setup.slide != "paper":
            w, h = doc.slide_inches
            page_mm = (round(w * 25.4, 6), round(h * 25.4, 6))
        cw = (page_mm[0] - 2 * doc.setup.margin_mm) / 25.4

        # 차트 SVG 는 그려질 실제 폭으로 만들어야 글자 크기가 맞는다 → flex 자식 폭을 미리 계산
        widths: dict[int, float] = {}

        def assign(blocks, avail: float) -> None:
            for b in blocks:
                w = avail * b.width if avail == cw else avail
                widths.setdefault(id(b), w)
                if isinstance(b, RFlex):
                    if b.direction == "row":
                        items = [
                            FlexItem(
                                fixed=c.basis.resolve(w * 25.4) / 25.4 if c.basis else None,
                                grow=b.child_grow(c),
                            )
                            for c in b.items
                        ]
                        for c, (_, size) in zip(
                            b.items, distribute(w, b.gap / 25.4, items, b.justify), strict=True
                        ):
                            widths[id(c)] = size
                            assign([c], size)
                    else:
                        for c in b.items:
                            cw_ = min(c.basis.resolve(w * 25.4) / 25.4, w) if c.basis else w
                            widths[id(c)] = cw_
                            assign([c], cw_)

        for page in doc.pages:
            assign(page.blocks, cw)

        def chart_svg(ch: RChart) -> Markup:
            width = widths.get(id(ch), cw * ch.width)
            return Markup(render_chart(ch, doc.theme, width_in=width, fmt="svg").decode("utf-8"))

        def image_uri(img: RImage) -> str:
            return img.image.data_uri()

        def bg_css(bg: RBackground | None) -> str:
            if bg is None:
                return ""
            parts = []
            if bg.color:
                parts.append(f"background-color: {bg.color};")
            if bg.image:
                size = {"cover": "cover", "contain": "contain", "stretch": "100% 100%"}[bg.fit]
                parts.append(
                    f"background-image: url('{bg.image.data_uri()}'); background-size: {size};"
                    " background-position: center; background-repeat: no-repeat;"
                )
            return " ".join(parts)

        def band_prims(band: RBand, n: int, total: int):
            return layout_band(band, page_mm[0], doc.setup.margin_mm, n, total)

        def band_css(band: RBand) -> str:
            return bg_css(RBackground(image=band.image, color=band.background, fit=band.image_fit))

        justify_css = {
            "start": "flex-start",
            "center": "center",
            "end": "flex-end",
            "between": "space-between",
            "around": "space-around",
        }
        align_css = {"start": "flex-start", "center": "center", "end": "flex-end", "stretch": "stretch"}

        def flex_css(flex: RFlex) -> str:
            return (
                f"display: flex; flex-direction: {flex.direction}; "
                f"justify-content: {justify_css[flex.justify]}; align-items: {align_css[flex.align]}; "
                f"gap: {flex.gap}mm"
            )

        def flex_item_css(flex: RFlex, child) -> str:
            size = child.basis
            basis = None
            if size is not None:
                basis = f"{size.mm:g}mm" if size.mm is not None else f"{size.frac * 100:.4g}%"
            if flex.direction == "row":
                grow = flex.child_grow(child)
                return f"flex: {grow:g} 1 {basis or '0'}; min-width: 0"
            return (
                f"width: {basis}; max-width: 100%"
                if basis
                else "width: 100%"
                if flex.align == "stretch"
                else ""
            )

        # 페이지 번호: 화면 HTML 에서는 섹션 하나 = 한 페이지
        page_no = {p.id: i for i, p in enumerate(doc.pages, start=1)}
        for p in doc.pages:
            for b in walk_blocks(p.blocks):
                if getattr(b, "anchor", None):
                    page_no[b.anchor] = page_no[p.id]

        def cell_style(w: float) -> str:
            if w >= 0.999:
                return "flex: 1 1 100%"
            return f"flex: 0 0 calc({w * 100:.4f}% - {(1 - w) * GAP_PX:.2f}px)"

        generic = {"sans-serif", "serif", "monospace", "system-ui"}
        font_css = ", ".join(f if f in generic else f'"{f}"' for f in doc.theme.fonts.body)

        tpl = self.env.get_template("report.html.j2")
        return tpl.render(
            doc=doc,
            page_mm=page_mm,
            theme=doc.theme,
            print_mode=self.print_mode,
            editor_preview=self.editor_preview,
            print_css=print_css,
            rows=group_rows,
            rich=_rich,
            chart_svg=chart_svg,
            image_uri=image_uri,
            bg_css=bg_css,
            band_css=band_css,
            band_prims=band_prims,
            flex_css=flex_css,
            flex_item_css=flex_item_css,
            fragment=lambda value: "#" + quote(value, safe=""),
            page_no=page_no,
            cell_style=cell_style,
            gap=GAP_PX,
            font_css=font_css,
            css=(TEMPLATE_DIR / "report.css").read_text(encoding="utf-8"),
        )

    def render(self, doc: Document, out: Path) -> Path:
        out.write_text(self.to_string(doc), encoding="utf-8")
        return out
