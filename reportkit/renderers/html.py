"""HTML 렌더러. 디자인은 templates/ 의 Jinja 파일과 report.css 에 있다.

- 블록 하나 = templates/blocks/<kind>.html.j2 하나.
- 색·글꼴은 테마에서 CSS 변수(--primary 등)로 주입되므로 CSS 에 색을 하드코딩하지 않는다.
- 결과물은 이미지·차트까지 포함한 단일 파일이다 (외부 리소스 없음).
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from ..charts import render_chart
from ..ir import Document, Paragraph, RBackground, RBand, RChart, RImage
from ..layout import group_rows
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

    def __init__(self, print_mode: bool = False):
        self.print_mode = print_mode
        self.env = Environment(
            loader=FileSystemLoader(TEMPLATE_DIR),
            autoescape=select_autoescape(["html", "j2"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def to_string(self, doc: Document) -> str:
        cw = doc.content_width_in

        def chart_svg(ch: RChart) -> Markup:
            return Markup(render_chart(ch, doc.theme, width_in=cw * ch.width, fmt="svg").decode("utf-8"))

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

        def band_css(band: RBand) -> str:
            return bg_css(RBackground(image=band.image, color=band.background, fit=band.image_fit))

        # 페이지 번호: 화면 HTML 에서는 섹션 하나 = 한 페이지
        page_no = {p.id: i for i, p in enumerate(doc.pages, start=1)}
        for p in doc.pages:
            for b in p.blocks:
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
            theme=doc.theme,
            print_mode=self.print_mode,
            rows=group_rows,
            rich=_rich,
            chart_svg=chart_svg,
            image_uri=image_uri,
            bg_css=bg_css,
            band_css=band_css,
            page_no=page_no,
            cell_style=cell_style,
            gap=GAP_PX,
            font_css=font_css,
            css=(TEMPLATE_DIR / "report.css").read_text(encoding="utf-8"),
        )

    def render(self, doc: Document, out: Path) -> Path:
        out.write_text(self.to_string(doc), encoding="utf-8")
        return out
