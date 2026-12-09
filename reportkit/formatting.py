"""값 포맷팅.

템플릿의 `format:` 값은 모두 이 모듈 하나에서 해석된다.
HTML/PDF/DOCX/PPTX 어디서 출력하든 숫자가 똑같이 보이도록 하기 위함이다.

지원하는 포맷 문자열
    number[:소수자리]        1234.5      -> "1,235" / number:1 -> "1,234.5"
    percent[:소수자리]       0.1234      -> "12%"   / percent:1 -> "12.3%"
    currency[:통화코드]      1234        -> "₩1,234" / currency:USD -> "$1,234.00"
    won                      1234        -> "1,234원"
    compact_ko[:소수자리]    123456789   -> "1.2억"
    compact[:소수자리]       1234567     -> "1.2M"
    date[:strftime]          "2026-12-01"-> "2026-12-01" / date:%Y년 %m월
    "{:,.2f}" 처럼 중괄호가 있으면 str.format 으로 처리
    앞에 '+'를 붙이면 양수에 부호 표시 (예: +percent:1)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

CURRENCIES: dict[str, tuple[str, int]] = {
    "KRW": ("₩", 0),
    "USD": ("$", 2),
    "EUR": ("€", 2),
    "JPY": ("¥", 0),
    "CNY": ("¥", 2),
}

NUMERIC_KINDS = {"number", "percent", "currency", "won", "compact_ko", "compact"}


def to_number(value: Any) -> float | None:
    """숫자로 변환할 수 있으면 float, 아니면 None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _trim(s: str) -> str:
    return s.rstrip("0").rstrip(".") if "." in s else s


def compact_ko(n: float, digits: int = 1) -> str:
    units = ((1e12, "조"), (1e8, "억"), (1e4, "만"))
    for size, unit in units:
        if abs(n) >= size:
            return _trim(f"{n / size:,.{digits}f}") + unit
    return f"{n:,.0f}"


def compact_en(n: float, digits: int = 1) -> str:
    units = ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K"))
    for size, unit in units:
        if abs(n) >= size:
            return _trim(f"{n / size:,.{digits}f}") + unit
    return f"{n:,.0f}"


def _to_date(value: Any) -> date | datetime | None:
    if isinstance(value, (date, datetime)):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def format_value(value: Any, spec: str | None = None, *, null: str = "-") -> str:
    """값 하나를 포맷 문자열에 맞춰 텍스트로 만든다."""
    if value is None:
        return null
    if not spec:
        if isinstance(value, bool):
            return "예" if value else "아니오"
        if isinstance(value, int):
            return f"{value:,}"
        if isinstance(value, float):
            return f"{value:,.0f}" if value.is_integer() else _trim(f"{value:,.2f}")
        return str(value)

    if "{" in spec:
        return spec.format(value)

    signed = spec.startswith("+")
    if signed:
        spec = spec[1:]
    kind, _, arg = spec.partition(":")

    if kind == "date":
        d = _to_date(value)
        return d.strftime(arg or "%Y-%m-%d") if d else str(value)

    if kind not in NUMERIC_KINDS:
        raise ValueError(f"알 수 없는 format '{spec}'")

    n = to_number(value)
    if n is None:
        return str(value)

    if kind == "number":
        s = f"{n:,.{int(arg or 0)}f}"
    elif kind == "percent":
        s = f"{n * 100:,.{int(arg or 0)}f}%"
    elif kind == "currency":
        code = (arg or "KRW").upper()
        sym, digits = CURRENCIES.get(code, (code + " ", 2))
        s = ("-" if n < 0 else "") + f"{sym}{abs(n):,.{digits}f}"
    elif kind == "won":
        s = f"{n:,.0f}원"
    elif kind == "compact_ko":
        s = compact_ko(n, int(arg or 1))
    else:  # compact
        s = compact_en(n, int(arg or 1))

    if signed and n > 0:
        s = "+" + s
    return s


def excel_number_format(spec: str | None) -> str:
    """PPTX 네이티브 차트 축/라벨용 Excel 숫자 서식으로 변환 (근사치)."""
    if not spec or "{" in spec:
        return "#,##0"
    spec = spec.lstrip("+")
    kind, _, arg = spec.partition(":")
    digits = int(arg) if arg.isdigit() else 0
    dec = ("." + "0" * digits) if digits else ""
    if kind == "percent":
        return f"0{dec}%"
    if kind == "currency":
        sym, d = CURRENCIES.get((arg or "KRW").upper(), ("", 2))
        return f'"{sym}"#,##0' + ("." + "0" * d if d else "")
    if kind == "won":
        return '#,##0"원"'
    if kind == "number":
        return f"#,##0{dec}"
    return "#,##0"


def chart_scale(spec: str | None, values: list[float | None]) -> tuple[float, str]:
    """PPTX 네이티브 차트용 (나눌 값, Excel 서식).

    Excel 서식만으로는 '억' 단위 표시가 안 되므로 compact 계열은 값을 나눠서 넣는다.
    """
    kind = (spec or "").lstrip("+").partition(":")[0]
    peak = max((abs(v) for v in values if v is not None), default=0)
    if kind == "compact_ko":
        for size, unit in ((1e12, "조"), (1e8, "억"), (1e4, "만")):
            if peak >= size:
                return size, f'#,##0.0"{unit}"' if peak < size * 10 else f'#,##0"{unit}"'
        return 1, "#,##0"
    if kind == "compact":
        for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if peak >= size:
                return size, f'#,##0.0"{unit}"' if peak < size * 10 else f'#,##0"{unit}"'
        return 1, "#,##0"
    return 1, excel_number_format(spec)
