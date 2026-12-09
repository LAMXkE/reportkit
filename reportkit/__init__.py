"""reportkit: YAML 템플릿 + JSON 데이터로 HTML/PDF/DOCX/PPTX 리포트를 만든다.

from reportkit import Report

report = Report.load("examples/monthly_sales/report.yaml")
report.render(data, formats=["pdf", "pptx"], out_dir="out",
              pages={"appendix": False}, profile=None)
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ir import Document
from .loader import TemplateError, load_template
from .renderers import FORMATS, get_renderer
from .resolve import ResolveError, Resolver
from .schema import Template
from .theme import Theme, load_theme

__all__ = ["Report", "Document", "TemplateError", "ResolveError", "FORMATS"]
__version__ = "0.1.0"


@dataclass
class Report:
    template: Template
    base_dir: Path
    theme: Theme
    last_warnings: list[str] | None = None

    @classmethod
    def load(cls, path: str | Path, *, theme: str | dict[str, Any] | None = None) -> Report:
        """템플릿 로드. theme 를 주면 템플릿의 테마 대신 사용."""
        tpl, base = load_template(path)
        return cls(tpl, base, load_theme(theme or tpl.theme or "default", base))

    def build(
        self,
        data: dict[str, Any] | str | Path | None,
        *,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
    ) -> Document:
        """데이터를 채운 중간 문서(IR) 생성. 렌더링 없이 검사/테스트할 때 유용."""
        if isinstance(data, (str, Path)):
            data = json.loads(Path(data).read_text(encoding="utf-8"))
        return Resolver(self.template, self.base_dir, self.theme, strict).resolve(
            data, profile=profile, pages=pages
        )

    def render(
        self,
        data: dict[str, Any] | str | Path | None,
        *,
        formats: Iterable[str] = ("html",),
        out_dir: str | Path = "out",
        name: str | None = None,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Path]:
        """options: 렌더러 옵션. 예) {"pdf_engine": "chrome"}"""
        doc = self.build(data, profile=profile, pages=pages, strict=strict)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = name or doc.id
        results: dict[str, Path] = {}
        for fmt in formats:
            r = get_renderer(fmt, **(options or {}))
            results[fmt] = r.render(doc, out_dir / f"{stem}.{r.extension}")
        self.last_warnings = doc.warnings
        return results

    def render_bytes(
        self,
        data: dict[str, Any] | str | Path | None,
        fmt: str,
        *,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
        options: dict[str, Any] | None = None,
    ) -> bytes:
        """파일을 남기지 않고 결과를 bytes 로 돌려준다 (웹 서버 응답용)."""
        import tempfile

        with tempfile.TemporaryDirectory(prefix="reportkit-") as tmp:
            out = self.render(
                data, formats=[fmt], out_dir=tmp, profile=profile, pages=pages, strict=strict, options=options
            )[fmt]
            return out.read_bytes()

    def page_ids(self) -> list[str]:
        return [p.id for p in self.template.pages]
