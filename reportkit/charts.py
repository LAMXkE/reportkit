"""matplotlib 차트 렌더링 (HTML은 SVG, ReportLab PDF·DOCX·HWPX는 PNG).

PPTX 는 이 모듈을 쓰지 않고 PowerPoint 네이티브 차트로 그린다 (편집 가능).
차트 종류를 추가하려면 `_DRAWERS` 에 함수 하나를 등록하고 pptx 렌더러의 매핑에도 추가.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from functools import lru_cache

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from .formatting import format_value  # noqa: E402
from .ir import RChart  # noqa: E402
from .theme import Theme  # noqa: E402


@lru_cache(maxsize=32)
def _available_fonts(families: tuple[str, ...]) -> list[str]:
    installed = {f.name for f in font_manager.fontManager.ttflist}
    found = [f for f in families if f in installed]
    return found + ["DejaVu Sans"]


def _fmt(spec: str | None) -> Callable[[float], str]:
    return lambda v: format_value(v, spec) if spec else format_value(float(v))


def _style_axes(ax, theme: Theme, horizontal: bool = False) -> None:
    c = theme.colors
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(c.border)
    if horizontal:
        ax.spines["bottom"].set_visible(False)
        ax.spines["left"].set_visible(True)
        ax.spines["left"].set_color(c.border)
    ax.tick_params(colors=c.muted, length=0, pad=4)
    ax.grid(axis="x" if horizontal else "y", color=c.border, linewidth=0.6)
    ax.set_axisbelow(True)


def _vals(values: list[float | None]) -> list[float]:
    return [0.0 if v is None else v for v in values]


def _draw_bar(ax, ch: RChart, theme: Theme) -> None:
    n = len(ch.series)
    x = range(len(ch.categories))
    width = 0.75 / max(n, 1)
    for i, s in enumerate(ch.series):
        pos = [xi - 0.375 + width * (i + 0.5) for xi in x]
        bars = ax.bar(pos, _vals(s.values), width * 0.92, color=s.color, label=s.label)
        if ch.show_values:
            ax.bar_label(
                bars,
                labels=[_fmt(ch.value_format)(v) for v in _vals(s.values)],
                padding=2,
                fontsize=theme.sizes.small - 1,
                color=theme.colors.text,
            )
    ax.set_xticks(list(x), ch.categories)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(ch.value_format)(v)))
    _style_axes(ax, theme)


def _draw_stacked(ax, ch: RChart, theme: Theme) -> None:
    x = list(range(len(ch.categories)))
    bottom = [0.0] * len(x)
    for s in ch.series:
        v = _vals(s.values)
        bars = ax.bar(x, v, 0.6, bottom=bottom, color=s.color, label=s.label)
        if ch.show_values:
            ax.bar_label(
                bars,
                labels=[_fmt(ch.value_format)(t) for t in v],
                label_type="center",
                fontsize=theme.sizes.small - 1,
                color="white",
            )
        bottom = [a + b for a, b in zip(bottom, v)]
    ax.set_xticks(x, ch.categories)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(ch.value_format)(v)))
    _style_axes(ax, theme)


def _draw_hbar(ax, ch: RChart, theme: Theme) -> None:
    n = len(ch.series)
    y = range(len(ch.categories))
    h = 0.75 / max(n, 1)
    for i, s in enumerate(ch.series):
        pos = [yi - 0.375 + h * (i + 0.5) for yi in y]
        bars = ax.barh(pos, _vals(s.values), h * 0.92, color=s.color, label=s.label)
        if ch.show_values:
            ax.bar_label(
                bars,
                labels=[_fmt(ch.value_format)(v) for v in _vals(s.values)],
                padding=3,
                fontsize=theme.sizes.small - 1,
                color=theme.colors.text,
            )
    ax.set_yticks(list(y), ch.categories)
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(ch.value_format)(v)))
    _style_axes(ax, theme, horizontal=True)


def _draw_line(ax, ch: RChart, theme: Theme, area: bool = False) -> None:
    x = list(range(len(ch.categories)))
    for s in ch.series:
        ax.plot(
            x,
            s.values,
            color=s.color,
            label=s.label,
            linewidth=2,
            marker=None if area else "o",
            markersize=3.5,
        )
        if area:
            ax.fill_between(x, _vals(s.values), color=s.color, alpha=0.18, linewidth=0)
        if ch.show_values:
            for xi, v in zip(x, s.values):
                if v is not None:
                    ax.annotate(
                        _fmt(ch.value_format)(v),
                        (xi, v),
                        textcoords="offset points",
                        xytext=(0, 6),
                        ha="center",
                        fontsize=theme.sizes.small - 1,
                        color=theme.colors.text,
                    )
    ax.set_xticks(x, ch.categories)
    ax.margins(x=0.03)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(ch.value_format)(v)))
    _style_axes(ax, theme)


def _draw_pie(ax, ch: RChart, theme: Theme, donut: bool = False) -> None:
    s = ch.series[0]
    vals = _vals(s.values)
    total = sum(vals) or 1
    wedges, *_ = ax.pie(
        vals,
        colors=ch.point_colors,
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.42 if donut else 1, "edgecolor": "white", "linewidth": 1.5},
        autopct=lambda p: f"{p:.0f}%" if p >= 4 else "",
        pctdistance=0.79 if donut else 0.65,
        textprops={"color": "white", "fontsize": theme.sizes.small, "fontweight": "bold"},
    )
    if donut and not (ch.value_format or "").lstrip("+").startswith("percent"):
        label = _fmt(ch.value_format)(total)
        ax.text(
            0,
            0,
            label,
            ha="center",
            va="center",
            fontsize=theme.sizes.large,
            fontweight="bold",
            color=theme.colors.text,
        )
    for w, lab in zip(wedges, ch.categories):
        w.set_label(lab)
    ax.set_aspect("equal")


_DRAWERS: dict[str, Callable] = {
    "bar": _draw_bar,
    "stacked_bar": _draw_stacked,
    "hbar": _draw_hbar,
    "line": _draw_line,
    "area": lambda ax, ch, th: _draw_line(ax, ch, th, area=True),
    "pie": _draw_pie,
    "donut": lambda ax, ch, th: _draw_pie(ax, ch, th, donut=True),
}


def render_chart(ch: RChart, theme: Theme, width_in: float, fmt: str = "svg", dpi: int = 200) -> bytes:
    fonts = _available_fonts(tuple(theme.fonts.body))
    rc = {
        "font.family": "sans-serif",
        "font.sans-serif": fonts,
        "font.size": theme.sizes.small,
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "text.color": theme.colors.text,
    }
    with plt.rc_context(rc):
        fig, ax = plt.subplots(figsize=(width_in, ch.height), dpi=dpi)
        _DRAWERS[ch.chart](ax, ch, theme)
        if ch.title:
            ax.set_title(
                ch.title,
                loc="left",
                fontsize=theme.sizes.body,
                fontweight="bold",
                color=theme.colors.text,
                pad=10,
            )
        if ch.legend:
            if ch.chart in ("pie", "donut"):
                ax.legend(
                    loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=theme.sizes.small
                )
            else:
                ax.legend(
                    loc="upper right",
                    frameon=False,
                    ncols=min(len(ch.series), 4),
                    fontsize=theme.sizes.small,
                    bbox_to_anchor=(1, 1.13 if ch.title else 1.08),
                )
        if len(ch.categories) > 8 and ch.chart in ("bar", "stacked_bar", "line", "area"):
            longest = max((len(c) for c in ch.categories), default=0)
            if longest * len(ch.categories) > width_in * 9:
                plt.setp(ax.get_xticklabels(), rotation=40, ha="right")
        fig.tight_layout(pad=0.4)
        buf = io.BytesIO()
        fig.savefig(
            buf, format=fmt, dpi=dpi, transparent=ch.transparent_background,
            facecolor="none" if ch.transparent_background else "white",
        )
        plt.close(fig)

    data = buf.getvalue()
    if fmt == "svg":
        data = _clean_svg(data.decode("utf-8")).encode("utf-8")
    return data


def _clean_svg(svg: str) -> str:
    """HTML 안에 인라인으로 넣기 좋게: XML 헤더 제거, 폰트는 페이지 CSS 를 따르도록."""
    svg = re.sub(r"^.*?(<svg)", r"\1", svg, flags=re.S)
    svg = re.sub(r"font-family:[^;\"]*", "font-family:inherit", svg)
    svg = re.sub(r"font: (\d+(?:\.\d+)?px) [^;\"]*", r"font-size: \1; font-family:inherit", svg)
    svg = re.sub(r'(<svg[^>]*?) width="[^"]*" height="[^"]*"', r'\1 width="100%"', svg, count=1)
    return svg
