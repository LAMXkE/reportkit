"""블록을 '줄(row)' 단위로 묶는다. 모든 렌더러가 같은 규칙을 쓴다.

width 합이 1 을 넘지 않는 동안 같은 줄에 놓는다.
    [chart width=1/2] [chart width=1/2] [table width=1]  ->  [[chart, chart], [table]]
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import TypeVar

T = TypeVar("T")


def parse_width(value: float | str | None) -> float:
    if value is None:
        return 1.0
    if isinstance(value, (int, float)):
        w = float(value)
    else:
        s = value.strip()
        if s.endswith("%"):
            w = float(s[:-1]) / 100
        else:
            w = float(Fraction(s))
    if not 0 < w <= 1:
        raise ValueError(f"width 는 0 초과 1 이하여야 함: {value}")
    return w


def group_rows(blocks: Sequence[T]) -> list[list[T]]:
    rows: list[list[T]] = []
    current: list[T] = []
    used = 0.0
    for b in blocks:
        w = getattr(b, "width", 1.0)
        if current and used + w > 1.0001:
            rows.append(current)
            current, used = [], 0.0
        current.append(b)
        used += w
    if current:
        rows.append(current)
    return rows


# ---------------------------------------------------------------- flex
# CSS flex 의 핵심(방향, justify, align, gap, 항목별 grow/width)만 구현한다.
# 모든 렌더러가 이 계산 결과를 그대로 써서 HTML/PDF/DOCX/PPTX 배치가 같아진다.

Justify = str  # start | center | end | between | around
Align = str  # start | center | end | stretch


@dataclass
class Size:
    """항목 크기 지정. width: 0.3 / "30%" / "1/3" (부모 대비 비율) 또는 "40mm"."""

    mm: float | None = None
    frac: float | None = None

    def resolve(self, container: float) -> float | None:
        if self.mm is not None:
            return self.mm
        if self.frac is not None:
            return self.frac * container
        return None


def parse_size(value: float | str | None) -> Size | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().endswith("mm"):
        mm = float(value.strip()[:-2])
        if mm <= 0:
            raise ValueError(f"크기는 0 보다 커야 함: {value}")
        return Size(mm=mm)
    return Size(frac=parse_width(value))


@dataclass
class FlexItem:
    fixed: float | None  # 지정 크기 (주축 방향)
    grow: float  # 남는 공간 몫 (0 이면 자연 크기)
    natural: float = 0.0  # 내용 크기 (grow 0 이고 fixed 없을 때)


def distribute(
    total: float, gap: float, items: list[FlexItem], justify: Justify = "start"
) -> list[tuple[float, float]]:
    """주축 방향 (시작 위치, 크기) 목록.

    1) width 가 있는 항목은 그 크기, grow 항목은 0, 나머지는 자연 크기
    2) 남는 공간을 grow 비율로 나눔
    3) grow 항목이 없으면 남는 공간을 justify 로 배치
    4) 넘치면 고정되지 않은 항목부터 비율대로 줄이고, 그래도 넘치면 전부 줄임
    """
    n = len(items)
    if n == 0:
        return []
    sizes = [it.fixed if it.fixed is not None else (0.0 if it.grow > 0 else it.natural) for it in items]
    free = total - sum(sizes) - gap * (n - 1)
    growers = [i for i, it in enumerate(items) if it.fixed is None and it.grow > 0]
    if growers and free > 0:
        g = sum(items[i].grow for i in growers)
        for i in growers:
            sizes[i] += free * items[i].grow / g
        free = 0.0
    if free < 0:
        flexible = [i for i, it in enumerate(items) if it.fixed is None]
        for group in (flexible, list(range(n))):
            amount = sum(sizes[i] for i in group)
            if amount <= 0 or free >= 0:
                continue
            factor = max(0.0, (amount + free) / amount)
            for i in group:
                sizes[i] *= factor
            free = total - sum(sizes) - gap * (n - 1)
        free = max(free, 0.0)

    lead, step = 0.0, gap
    if free > 0:
        if justify == "center":
            lead = free / 2
        elif justify == "end":
            lead = free
        elif justify == "between" and n > 1:
            step = gap + free / (n - 1)
        elif justify == "around":
            step = gap + free / n
            lead = free / n / 2
    out, pos = [], lead
    for s in sizes:
        out.append((pos, s))
        pos += s + step
    return out


def cross(total: float, size: float, align: Align) -> tuple[float, float]:
    """교차축 방향 (시작 위치, 크기)."""
    if align == "stretch":
        return 0.0, total
    size = min(size, total)
    if align == "center":
        return (total - size) / 2, size
    if align == "end":
        return total - size, size
    return 0.0, size
