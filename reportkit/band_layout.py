"""머리글/바닥글 flex 배치 → 절대 좌표(mm) 목록.

PDF·PPTX·HTML 은 이 결과(PText/PImage)를 그대로 그린다. 그래서 세 포맷의 머리글이 같은 위치에 나온다.
DOCX 는 Word 머리글 안에 표로 그리되, 칸 너비는 여기와 같은 distribute 계산을 쓴다.

글자 너비는 글꼴 없이 추정한다 (한글 1em, 영문·숫자 0.55em). 자리를 정확히 잡아야 하는 항목은
width 를 지정하거나 grow 로 칸을 주고 align 으로 정렬하면 추정 오차의 영향이 없다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .images import ImageData
from .ir import RBand, RBandFlex, RBandImage, RBandItem, RBandSpacer, RBandText, expand_tokens
from .layout import FlexItem, cross, distribute

PT_TO_MM = 25.4 / 72
LINE = 1.3  # 줄 높이 배수


@dataclass
class PText:
    x: float
    y: float
    w: float
    h: float
    text: str
    size_pt: float
    bold: bool
    color: str
    align: str


@dataclass
class PImage:
    x: float
    y: float
    w: float
    h: float
    image: ImageData


Prim = PText | PImage


def text_width_mm(text: str, size_pt: float, bold: bool = False) -> float:
    em = size_pt * PT_TO_MM
    units = 0.0
    for ch in text:
        o = ord(ch)
        if ch == " ":
            units += 0.3
        elif o >= 0x1100 and not (0x2000 <= o <= 0x206F):  # 한글·한자·전각
            units += 1.0
        elif ch in "il.,:;'|!":
            units += 0.3
        elif ch.isupper() or ch in "mwMW@%":
            units += 0.68
        else:
            units += 0.55
    return units * em * (1.05 if bold else 1.0)


def _text(item: RBandText, page: int | str, pages: int | str) -> str:
    return expand_tokens(item.text, page, pages)


def measure(item: RBandItem, page: int | str, pages: int | str) -> tuple[float, float]:
    """자연 크기 (가로, 세로) mm."""
    if isinstance(item, RBandText):
        sample = expand_tokens(item.text, "88", "88")  # 쪽 번호 자리는 넉넉히
        return text_width_mm(sample, item.size_pt, item.bold), item.size_pt * PT_TO_MM * LINE
    if isinstance(item, RBandImage):
        return item.height_mm * item.image.aspect, item.height_mm
    if isinstance(item, RBandFlex):
        sizes = [measure(c, page, pages) for c in item.items]
        if not sizes:
            return 0.0, 0.0
        gaps = item.gap * (len(sizes) - 1)
        if item.direction == "row":
            return sum(w for w, _ in sizes) + gaps, max(h for _, h in sizes)
        return max(w for w, _ in sizes), sum(h for _, h in sizes) + gaps
    return 0.0, 0.0  # spacer


def main_axis(
    items: list[RBandItem],
    length: float,
    gap: float,
    justify: str,
    row: bool,
    page: int | str,
    pages: int | str,
) -> list[tuple[float, float]]:
    flex_items = []
    for it in items:
        w, h = measure(it, page, pages)
        fixed = it.size.resolve(length) if it.size else None
        flex_items.append(FlexItem(fixed=fixed, grow=it.grow, natural=w if row else h))
    return distribute(length, gap, flex_items, justify)


def place(
    item: RBandItem,
    x: float,
    y: float,
    w: float,
    h: float,
    page: int | str,
    pages: int | str,
    out: list[Prim],
) -> None:
    if isinstance(item, RBandText):
        out.append(
            PText(x, y, w, h, _text(item, page, pages), item.size_pt, item.bold, item.color, item.align)
        )
    elif isinstance(item, RBandImage):
        iw, ih = item.height_mm * item.image.aspect, item.height_mm
        if iw > w > 0:  # 칸보다 넓으면 비율 유지하며 줄임
            iw, ih = w, w / item.image.aspect
        out.append(PImage(x, y + (h - ih) / 2, iw, ih, item.image))
    elif isinstance(item, RBandFlex):
        place_flex(
            item.items, item.direction, item.justify, item.align, item.gap, x, y, w, h, page, pages, out
        )
    elif isinstance(item, RBandSpacer):
        pass


def place_flex(
    items: list[RBandItem],
    direction: str,
    justify: str,
    align: str,
    gap: float,
    x: float,
    y: float,
    w: float,
    h: float,
    page: int | str,
    pages: int | str,
    out: list[Prim],
) -> None:
    row = direction == "row"
    spans = main_axis(items, w if row else h, gap, justify, row, page, pages)
    for it, (pos, size) in zip(items, spans, strict=True):
        nw, nh = measure(it, page, pages)
        if row:
            off, ch = cross(h, nh, align)
            place(it, x + pos, y + off, size, ch, page, pages, out)
        else:
            off, cw = cross(w, nw, align if not isinstance(it, RBandText) else "stretch")
            if isinstance(it, RBandText):  # 세로 배치의 글자는 칸 전체 폭 + align 로 정렬
                it = RBandText(
                    **{
                        **it.__dict__,
                        "align": {"start": "left", "center": "center", "end": "right"}.get(align, it.align),
                    }
                )
            place(it, x + off, y + pos, cw, size, page, pages, out)


def layout_band(
    band: RBand, page_w_mm: float, margin_mm: float, page: int | str, pages: int | str
) -> list[Prim]:
    """띠 안의 모든 항목 위치. 좌표는 띠 왼쪽 위 기준 mm."""
    pad = margin_mm if band.padding_mm is None else band.padding_mm
    out: list[Prim] = []
    place_flex(
        band.items,
        "row",
        band.justify,
        band.align,
        band.gap,
        pad,
        0,
        page_w_mm - 2 * pad,
        band.height_mm,
        page,
        pages,
        out,
    )
    return out
