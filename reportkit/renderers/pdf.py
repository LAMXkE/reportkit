"""PDF 출력. 엔진을 고를 수 있다.

    reportlab (기본) : 순수 Python. 브라우저·시스템 라이브러리 불필요 → Linux 서버/컨테이너에 적합.
                       목차 쪽 번호, PDF 책갈피, 머리글/바닥글 배경 이미지 지원.
    chrome           : HTML 을 헤드리스 Chrome 으로 인쇄. HTML 과 완전히 같은 모양.

선택: render(..., options={"pdf_engine": "chrome"}) / CLI --pdf-engine / 환경변수 REPORTKIT_PDF_ENGINE
"""

from __future__ import annotations

import os
from pathlib import Path

from ..ir import Document
from . import Renderer

ENGINES = ("reportlab", "chrome")


class PdfRenderer(Renderer):
    extension = "pdf"

    def __init__(self, pdf_engine: str | None = None, **_: object):
        self.engine = (pdf_engine or os.environ.get("REPORTKIT_PDF_ENGINE") or "reportlab").lower()
        if self.engine not in ENGINES:
            raise ValueError(f"알 수 없는 PDF 엔진: {self.engine} (가능: {', '.join(ENGINES)})")

    def render(self, doc: Document, out: Path) -> Path:
        if self.engine == "chrome":
            from .pdf_chrome import ChromePdfRenderer

            return ChromePdfRenderer().render(doc, out)
        from .pdf_reportlab import ReportLabPdfRenderer

        return ReportLabPdfRenderer().render(doc, out)
