"""reportkit: YAML 템플릿 + JSON 데이터로 HTML/PDF/DOCX/PPTX/XLSX/HWPX 리포트를 만든다.

from reportkit import Report

report = Report.load("examples/monthly_sales/report.yaml")
report.render(data, formats=["pdf", "pptx"], out_dir="out",
              pages={"appendix": False}, profile=None)
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ir import Document
from .loader import TemplateError, TranslationCatalog, load_template, load_translations
from .renderers import FORMATS, get_renderer
from .resolve import ResolveError, Resolver
from .schema import Template
from .theme import Theme, load_theme

__all__ = ["Report", "Document", "TemplateError", "ResolveError", "FORMATS"]
__version__ = "0.3.0"


@dataclass
class Report:
    template: Template
    base_dir: Path
    theme: Theme
    last_warnings: list[str] | None = None
    _translations: dict[str, TranslationCatalog] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._translations = load_translations(self.template, self.base_dir)

    @classmethod
    def load(cls, path: str | Path, *, theme: str | dict[str, Any] | None = None) -> Report:
        """템플릿 로드. theme 를 주면 템플릿의 테마 대신 사용."""
        tpl, base = load_template(path)
        return cls(tpl, base, load_theme(theme or tpl.theme or "default", base))

    def build(
        self,
        data: dict[str, Any] | str | Path | None,
        *,
        lang: str | None = None,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
        fmt: str | None = None,
        editor_preview: bool = False,
    ) -> Document:
        """데이터를 채운 중간 문서(IR) 생성. 렌더링 없이 검사/테스트할 때 유용.

        fmt 를 주면 그 포맷에서 실제로 나올 페이지/블록만 담는다 (formats 제한 반영).
        """
        if fmt is not None:
            self.check_format(fmt)
        default_lang = self.template.report.lang
        lang = default_lang if lang is None else lang
        available = sorted(self._translations) or [default_lang]
        if lang not in available:
            raise ResolveError(f"없는 언어: {lang!r} (있는 언어: {', '.join(available)})")
        if isinstance(data, (str, Path)):
            data = json.loads(Path(data).read_text(encoding="utf-8"))
        return Resolver(
            self.template, self.base_dir, self.theme, strict, editor_preview=editor_preview,
        ).resolve(
            data,
            profile=profile,
            pages=pages,
            fmt=fmt,
            lang=lang,
            translations=deepcopy(self._translations.get(lang)),
        )

    @property
    def allowed_formats(self) -> tuple[str, ...]:
        """이 리포트가 허용하는 출력 포맷 (템플릿 formats, 없으면 전부)."""
        return tuple(self.template.formats or FORMATS)

    def check_format(self, fmt: str) -> None:
        if fmt not in FORMATS:
            raise ValueError(f"지원하지 않는 포맷: {fmt} (지원: {', '.join(FORMATS)})")
        if fmt not in self.allowed_formats:
            raise ValueError(
                f"이 리포트는 {fmt} 출력을 허용하지 않습니다 (허용: {', '.join(self.allowed_formats)})"
            )

    def render(
        self,
        data: dict[str, Any] | str | Path | None,
        *,
        formats: Iterable[str] | None = None,
        out_dir: str | Path = "out",
        name: str | None = None,
        lang: str | None = None,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Path]:
        """formats 를 생략하면 템플릿의 formats 전부 (템플릿에도 없으면 html).
        options: 렌더러 옵션. 예) {"pdf_engine": "chrome"}"""
        self.last_warnings = None
        if isinstance(formats, str):
            formats = [formats]
        if formats is None:
            formats = self.template.formats or ["html"]
        formats = list(dict.fromkeys(formats))
        if not formats:
            raise ValueError("출력 포맷을 한 개 이상 지정하세요.")
        for fmt in formats:  # 하나라도 허용되지 않으면 아무것도 만들지 않는다
            self.check_format(fmt)
        if isinstance(data, (str, Path)):
            data = json.loads(Path(data).read_text(encoding="utf-8"))
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        results: dict[str, Path] = {}
        warnings: list[str] = []
        for fmt in formats:
            # 포맷마다 문서를 따로 만든다: 포맷 전용 페이지/블록, 목차, {{ format }} 이 반영되도록
            doc = self.build(data, lang=lang, profile=profile, pages=pages, strict=strict, fmt=fmt)
            r = get_renderer(fmt, **(options or {}))
            results[fmt] = r.render(doc, out_dir / f"{name or doc.id}.{r.extension}")
            warnings += [w for w in doc.warnings if w not in warnings]
        self.last_warnings = warnings
        return results

    def render_bytes(
        self,
        data: dict[str, Any] | str | Path | None,
        fmt: str,
        *,
        lang: str | None = None,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        strict: bool = False,
        options: dict[str, Any] | None = None,
    ) -> bytes:
        """파일을 남기지 않고 결과를 bytes 로 돌려준다 (웹 서버 응답용)."""
        import tempfile

        with tempfile.TemporaryDirectory(prefix="reportkit-") as tmp:
            out = self.render(
                data,
                formats=[fmt],
                out_dir=tmp,
                lang=lang,
                profile=profile,
                pages=pages,
                strict=strict,
                options=options,
            )[fmt]
            return out.read_bytes()

    def page_ids(self) -> list[str]:
        return [p.id for p in self.template.pages]
