"""PDF 엔진(선택): HTML(print 모드)을 헤드리스 Chrome 으로 인쇄한다.

장점: HTML 과 완전히 같은 디자인. 단점: Chrome 설치 필요, 배경 이미지·목차 쪽 번호 미지원.

HTML 과 같은 디자인을 그대로 쓰므로 PDF 전용 디자인 작업이 없다.
Chrome 위치는 REPORTKIT_CHROME 환경변수로 지정할 수 있다.
지정이 없으면 Playwright 의 Chromium → 시스템 Chrome 순서로 찾는다.
"""

from __future__ import annotations

import html
import os
import shutil
from pathlib import Path

from ..ir import Document, RBand
from . import Renderer
from .html import HtmlRenderer

_CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")


def _find_chrome() -> str | None:
    env = os.environ.get("REPORTKIT_CHROME")
    if env:
        return env
    for name in _CHROME_CANDIDATES:
        p = shutil.which(name)
        if p:
            return p
    return None


def _band_template(doc: Document, band: RBand | None, where: str) -> str:
    """Chrome 머리글/바닥글 템플릿. 텍스트·로고·배경색만 지원 (배경 이미지는 ReportLab 엔진에서)."""
    if band is None:
        return "<span></span>"
    font = ", ".join(f"'{f}'" if f not in ("sans-serif", "serif") else f for f in doc.theme.fonts.body)

    def cell(text: str | None, align: str) -> str:
        t = html.escape(text or "")
        t = t.replace("{page}", '<span class="pageNumber"></span>').replace(
            "{pages}", '<span class="totalPages"></span>'
        )
        return f'<span style="flex:1; text-align:{align}">{t}</span>'

    logo = ""
    if band.logo:
        logo = f'<img src="{band.logo.data_uri()}" style="height:{band.logo_height_mm}mm">'
    left = (logo if band.logo_position == "left" else "") + cell(band.left, "left")
    right = cell(band.right, "right") + (logo if band.logo_position == "right" else "")
    bg = f"background:{band.background};" if band.background else ""
    pos = "margin-top:0;" if where == "head" else "margin-bottom:0;"
    return (
        f'<div style="width:100%; height:{band.height_mm}mm; {bg} {pos} -webkit-print-color-adjust:exact;'
        f" font-family:{font}; font-size:{band.font_size}pt; color:{band.color};"
        f' padding:0 {doc.setup.margin_mm}mm; display:flex; align-items:center; gap:3mm; box-sizing:border-box;">'
        f"{left}{cell(band.center, 'center')}{right}</div>"
    )


class ChromePdfRenderer(Renderer):
    extension = "pdf"

    def render(self, doc: Document, out: Path) -> Path:
        from playwright.sync_api import sync_playwright

        markup = HtmlRenderer(print_mode=True).to_string(doc)
        tmp = out.with_suffix(".print.html")
        tmp.write_text(markup, encoding="utf-8")
        try:
            with sync_playwright() as pw:
                browser = self._launch(pw)
                page = browser.new_page()
                page.goto(tmp.resolve().as_uri(), wait_until="load")
                page.evaluate("document.fonts.ready")
                page.pdf(
                    path=str(out),
                    prefer_css_page_size=True,
                    print_background=True,
                    display_header_footer=True,
                    header_template=_band_template(doc, doc.header, "head"),
                    footer_template=_band_template(doc, doc.footer, "foot"),
                )
                browser.close()
        finally:
            tmp.unlink(missing_ok=True)
        return out

    @staticmethod
    def _launch(pw):
        exe = _find_chrome()
        try:
            if exe and os.environ.get("REPORTKIT_CHROME"):
                return pw.chromium.launch(executable_path=exe)
            return pw.chromium.launch()
        except Exception:
            if exe:
                return pw.chromium.launch(executable_path=exe)
            raise RuntimeError(
                "PDF 출력에 Chrome/Chromium 이 필요합니다. `playwright install chromium` 을 실행하거나 "
                "REPORTKIT_CHROME 환경변수에 Chrome 경로를 지정하세요."
            )
