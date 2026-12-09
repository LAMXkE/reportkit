"""블록을 '줄(row)' 단위로 묶는다. 모든 렌더러가 같은 규칙을 쓴다.

width 합이 1 을 넘지 않는 동안 같은 줄에 놓는다.
    [chart width=1/2] [chart width=1/2] [table width=1]  ->  [[chart, chart], [table]]
"""

from __future__ import annotations

from collections.abc import Sequence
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
