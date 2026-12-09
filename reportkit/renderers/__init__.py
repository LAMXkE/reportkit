"""출력 포맷 레지스트리.

새 포맷을 추가하려면 Renderer 를 상속한 클래스를 만들고 아래 _REGISTRY 에 모듈 경로를 등록.
렌더러는 필요할 때만 import 된다 (pptx 만 쓰는데 Chrome 이 없어도 되도록).
"""

from __future__ import annotations

import importlib
from pathlib import Path

from ..ir import Document, RBlock

_REGISTRY: dict[str, str] = {
    "html": "reportkit.renderers.html:HtmlRenderer",
    "pdf": "reportkit.renderers.pdf:PdfRenderer",
    "docx": "reportkit.renderers.docx:DocxRenderer",
    "pptx": "reportkit.renderers.pptx:PptxRenderer",
    "xlsx": "reportkit.renderers.xlsx:XlsxRenderer",
    "hwpx": "reportkit.renderers.hwpx:HwpxRenderer",
}

FORMATS = tuple(_REGISTRY)


class Renderer:
    extension = ""

    def render(self, doc: Document, out: Path) -> Path:  # pragma: no cover - 인터페이스
        raise NotImplementedError

    def dispatch(self, block: RBlock, *args, **kwargs):
        """블록 종류별 `_block_<kind>` 메서드 호출."""
        fn = getattr(self, f"_block_{block.kind}", None)
        if fn is None:
            raise NotImplementedError(f"{type(self).__name__} 는 '{block.kind}' 블록을 지원하지 않음")
        return fn(block, *args, **kwargs)


def get_renderer(fmt: str, **options) -> Renderer:
    """options 는 해당 렌더러가 받는 것만 전달된다 (예: pdf_engine)."""
    fmt = fmt.lower()
    if fmt not in _REGISTRY:
        raise ValueError(f"지원하지 않는 포맷: {fmt} (지원: {', '.join(FORMATS)})")
    module, cls = _REGISTRY[fmt].split(":")
    klass = getattr(importlib.import_module(module), cls)
    if fmt == "pdf":
        return klass(**options)
    return klass()
