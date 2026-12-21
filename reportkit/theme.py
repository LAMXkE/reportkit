"""테마: 색상, 글꼴, 크기. 모든 렌더러가 같은 테마 객체를 본다.

템플릿에서는
    theme: default                 # 내장 테마 이름
    theme: themes/brand.yaml       # 템플릿 폴더 기준 파일
    theme: {extends: default, colors: {primary: "#0B5"}}   # 일부만 덮어쓰기
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from .loader import read_yaml

BUILTIN_DIR = Path(__file__).parent / "themes"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Colors(_M):
    primary: str = "#1F4E79"
    accent: str = "#E07A1F"
    text: str = "#1F2933"
    muted: str = "#6B7280"
    border: str = "#D9DEE5"
    surface: str = "#F4F6F9"
    background: str = "#FFFFFF"
    positive: str = "#1A7F4B"
    negative: str = "#C0392B"
    palette: list[str] = ["#1F4E79", "#E07A1F", "#3A9D8F", "#8E6BBF", "#D4A72C", "#6B7280"]


class Fonts(_M):
    body: list[str] = ["Pretendard", "Malgun Gothic", "Noto Sans CJK KR", "sans-serif"]
    """HTML/PDF/차트용 글꼴 우선순위."""
    office: str = "맑은 고딕"
    """DOCX/PPTX 에 지정할 글꼴 이름."""
    pdf_regular: str | None = None
    pdf_bold: str | None = None
    """PDF(ReportLab) 에 임베드할 TTF 파일 경로. 없으면 시스템에서 찾는다 (renderers/pdf_fonts.py)."""


class Sizes(_M):
    """pt 단위."""

    small: float = 8.5
    body: float = 10
    large: float = 12
    h1: float = 18
    h2: float = 13.5
    h3: float = 11.5
    title: float = 32
    metric: float = 20


class TableStyle(_M):
    header_bg: str | None = None  # None 이면 primary
    header_text: str = "#FFFFFF"
    stripe: str | None = None  # None 이면 surface


class Theme(_M):
    name: str = "default"
    colors: Colors = Colors()
    fonts: Fonts = Fonts()
    sizes: Sizes = Sizes()
    table: TableStyle = TableStyle()

    @property
    def header_bg(self) -> str:
        return self.table.header_bg or self.colors.primary

    @property
    def stripe(self) -> str:
        return self.table.stripe or self.colors.surface

    def series_color(self, i: int) -> str:
        p = self.colors.palette
        return p[i % len(p)]


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_raw(ref: str, base_dir: Path, stack: tuple[Path, ...] = ()) -> dict[str, Any]:
    if not isinstance(ref, str):
        raise ValueError("theme.extends must be a string")
    candidates = [base_dir / ref, BUILTIN_DIR / f"{ref}.yaml", BUILTIN_DIR / ref]
    for p in candidates:
        if p.is_file():
            if p.resolve() in stack:
                raise ValueError(f"Circular theme.extends: {p}")
            raw = read_yaml(p)
            if raw is None:
                raw = {}
            if not isinstance(raw, dict):
                raise ValueError(f"Expected theme mapping: {p}")
            if "extends" in raw:
                parent = _load_raw(raw.pop("extends"), p.parent, (*stack, p.resolve()))
                raw = _deep_merge(parent, raw)
            return raw
    raise FileNotFoundError(f"테마를 찾을 수 없음: {ref}")


def load_theme(spec: str | dict[str, Any] | None, base_dir: Path) -> Theme:
    if spec is None:
        return Theme()
    if isinstance(spec, str):
        return Theme(**_load_raw(spec, base_dir))
    spec = dict(spec)
    parent = _load_raw(spec.pop("extends"), base_dir) if "extends" in spec else {}
    return Theme(**_deep_merge(parent, spec))
