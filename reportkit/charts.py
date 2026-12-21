"""matplotlib 차트 렌더링 (HTML은 SVG, ReportLab PDF·DOCX·HWPX는 PNG).

PPTX·XLSX는 기본적으로 편집 가능한 네이티브 차트를 사용한다.
차트 종류를 추가하려면 `_DRAWERS` 에 함수 하나를 등록하고 pptx 렌더러의 매핑에도 추가.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from unicodedata import east_asian_width

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.transforms import Bbox

from .formatting import format_value
from .images import ImageData, load_image
from .ir import Document, RChart
from .theme import Theme

_MARGIN_PT = 7.5
_MIN_PLOT_IN = 1.25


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


def _measure_line_pt(
    line: str, fonts: tuple[str, ...], size: float, weight: str = "normal"
) -> tuple[float, float]:
    """단일 줄 문자열의 예상 크기(pt). 브라우저/대체 글꼴 오차용 여유(6%)를 둔다."""
    if not line or not line.strip():
        return (0.0, size * 1.2)
    prop = FontProperties(family=list(fonts), size=size, weight=weight)
    ext = TextPath((0, 0), line, prop=prop).get_extents()
    return (float(ext.width) * 1.06, max(float(ext.height), size))


def _wrap_text(
    text: str, max_width_pt: float, fonts: tuple[str, ...], size: float, weight: str = "normal"
) -> str:
    """폭(max_width_pt)에 맞춰 줄바꿈. 공백이 없는 한글 긴 단어도 글자 단위로 자른다."""
    if not text:
        return text
    limit = max(max_width_pt, size * 2.2)
    out_lines: list[str] = []
    for raw_line in text.splitlines() or [text]:
        if _measure_line_pt(raw_line, fonts, size, weight)[0] <= limit:
            out_lines.append(raw_line)
            continue
        tokens = raw_line.split(" ")
        cur = ""
        for tok in tokens:
            cand = f"{cur} {tok}".strip() if cur else tok
            if _measure_line_pt(cand, fonts, size, weight)[0] <= limit:
                cur = cand
                continue
            if cur:
                out_lines.append(cur)
                cur = ""
            if _measure_line_pt(tok, fonts, size, weight)[0] <= limit:
                cur = tok
                continue
            for ch in tok:
                cand_ch = cur + ch
                if cur and _measure_line_pt(cand_ch, fonts, size, weight)[0] > limit:
                    out_lines.append(cur)
                    cur = ch
                else:
                    cur = cand_ch
        if cur:
            out_lines.append(cur)
    return "\n".join(out_lines)


def _available_legend_ncols(
    labels: list[str], avail_w_pt: float, fonts: tuple[str, ...], size: float, max_cols: int = 4
) -> int:
    if not labels:
        return 1
    max_w = max(
        max((_measure_line_pt(line, fonts, size)[0] for line in lab.splitlines()), default=0.0)
        for lab in labels
    )
    item_w = max_w + 26.0
    for k in range(min(len(labels), max_cols), 0, -1):
        total = k * item_w + (k - 1) * 8.0
        if total <= avail_w_pt:
            return k
    return 1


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
    ax.margins(x=0.06 if ch.show_values else 0.03)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(ch.value_format)(v)))
    _style_axes(ax, theme)


def _draw_pie(ax, ch: RChart, theme: Theme, donut: bool = False) -> None:
    s = ch.series[0] if ch.series else None
    vals = _vals(s.values) if s else []
    total = sum(vals)
    if total <= 0:
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlim(-1.05, 1.05)
        ax.set_ylim(-1.05, 1.05)
        ax.set_aspect("equal")
        ax.axis("off")
        return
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
        center = ax.text(
            0,
            0,
            label,
            ha="center",
            va="center",
            fontsize=theme.sizes.large,
            fontweight="bold",
            color=theme.colors.text,
        )
        center.set_gid("donut_center")
    for w, lab in zip(wedges, ch.categories):
        w.set_label(lab)
    ax.set_xlim(-1.05, 1.05)
    ax.set_ylim(-1.05, 1.05)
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


def _align_title(fig, ax, title_obj, ch: RChart, theme: Theme, fonts: tuple[str, ...], dpi: int) -> None:
    """제목이 오른쪽을 넘치지 않게 줄바꿈 및 왼쪽 위치를 맞춘다."""
    if title_obj is None or not ch.title:
        return
    width_in, _ = fig.get_size_inches()
    margin_px = (_MARGIN_PT / 72.0) * dpi
    fig_w_px = width_in * dpi
    avail_full_pt = width_in * 72.0 - 2 * _MARGIN_PT

    fig.canvas.draw()
    fig.canvas.get_renderer()
    ax_x0_px = ax.bbox.x0
    avail_from_ax_pt = (fig_w_px - margin_px - ax_x0_px) * 72.0 / dpi

    if avail_from_ax_pt < avail_full_pt * 0.62:
        wrapped = _wrap_text(ch.title, avail_full_pt, fonts, theme.sizes.body, "bold")
        title_obj.set_text(wrapped)
        title_obj.set_x((margin_px - ax_x0_px) / max(ax.bbox.width, 1.0))
    else:
        wrapped = _wrap_text(ch.title, avail_from_ax_pt, fonts, theme.sizes.body, "bold")
        title_obj.set_text(wrapped)
        title_obj.set_x(0.0)

    fig.canvas.draw()
    t_bb = title_obj.get_window_extent(fig.canvas.get_renderer())
    if t_bb.x1 > fig_w_px - margin_px:
        wrapped = _wrap_text(ch.title, avail_full_pt, fonts, theme.sizes.body, "bold")
        title_obj.set_text(wrapped)
        fig.canvas.draw()
        t_bb = title_obj.get_window_extent(fig.canvas.get_renderer())
        target_x0 = max(margin_px, fig_w_px - margin_px - t_bb.width)
        title_obj.set_x((target_x0 - ax.bbox.x0) / max(ax.bbox.width, 1.0))


def _fit_pie_layout(
    fig, ax, ch: RChart, theme: Theme, fonts: tuple[str, ...], dpi: int
) -> None:
    width_in, height_in = fig.get_size_inches()
    fig_w_pt = width_in * 72.0
    margin_in = _MARGIN_PT / 72.0

    def make_legend(mode: str):
        avail_pt = fig_w_pt - 2 * _MARGIN_PT
        if mode == "right":
            wrapped = [_wrap_text(c, fig_w_pt * 0.36, fonts, theme.sizes.small) for c in ch.categories]
            for w, lab in zip(ax.patches, wrapped):
                w.set_label(lab)
            return ax.legend(
                loc="center left",
                bbox_to_anchor=(1.02, 0.5),
                frameon=False,
                fontsize=theme.sizes.small,
                handletextpad=0.5,
            )
        wrapped = [_wrap_text(c, avail_pt - 28.0, fonts, theme.sizes.small) for c in ch.categories]
        for w, lab in zip(ax.patches, wrapped):
            w.set_label(lab)
        ncols = _available_legend_ncols(wrapped, avail_pt, fonts, theme.sizes.small, max_cols=4)
        return ax.legend(
            loc="upper center",
            bbox_to_anchor=(0.5, -0.02),
            frameon=False,
            ncols=ncols,
            fontsize=theme.sizes.small,
            columnspacing=1.0,
            handletextpad=0.5,
        )

    legend = None
    legend_mode: str | None = None
    if ch.legend and ch.categories and ax.patches:
        max_item_pt = max(_measure_line_pt(c, fonts, theme.sizes.small)[0] for c in ch.categories) + 26.0
        use_right = (
            width_in >= 4.4
            and len(ch.categories) <= 8
            and max_item_pt <= fig_w_pt * 0.42
            and (fig_w_pt - 2 * _MARGIN_PT - max_item_pt - 14.0) >= min(height_in * 72.0 * 0.65, 130.0)
        )
        legend_mode = "right" if use_right else "bottom"
        legend = make_legend(legend_mode)

    title_obj = (
        ax.set_title(
            ch.title,
            loc="left",
            fontsize=theme.sizes.body,
            fontweight="bold",
            color=theme.colors.text,
            pad=8,
        )
        if ch.title
        else None
    )

    fig.subplots_adjust(left=0.06, right=0.94, bottom=0.06, top=0.90)
    _align_title(fig, ax, title_obj, ch, theme, fonts, dpi)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()

    title_h_in = (title_obj.get_window_extent(r).height / dpi + 0.10) if title_obj else 0.0
    leg_w_in = 0.0
    leg_h_in = 0.0
    if legend is not None:
        l_bb = legend.get_window_extent(r)
        leg_w_in = l_bb.width / dpi + 0.14
        leg_h_in = l_bb.height / dpi + 0.08
        if legend_mode == "right" and (
            leg_h_in > height_in - title_h_in - 2 * margin_in or width_in - leg_w_in - margin_in < 1.35
        ):
            legend.remove()
            legend_mode = "bottom"
            legend = make_legend("bottom")
            fig.canvas.draw()
            l_bb = legend.get_window_extent(fig.canvas.get_renderer())
            leg_w_in = l_bb.width / dpi + 0.14
            leg_h_in = l_bb.height / dpi + 0.08

    if legend_mode == "bottom":
        min_pie_h = min(1.4, width_in * 0.65)
        needed_h = title_h_in + leg_h_in + min_pie_h + 2 * margin_in
        if needed_h > height_in:
            height_in = needed_h
            fig.set_size_inches(width_in, height_in)

    top = 1.0 - (title_h_in + margin_in) / height_in if title_obj else 1.0 - margin_in / height_in
    left = margin_in / width_in
    if legend_mode == "bottom":
        bottom = (leg_h_in + margin_in) / height_in
        right = 1.0 - margin_in / width_in
        ax.set_anchor("C")
    elif legend_mode == "right":
        bottom = margin_in / height_in
        right = max(left + 0.25, 1.0 - (leg_w_in + margin_in) / width_in)
        ax.set_anchor("E")
    else:
        bottom = margin_in / height_in
        right = 1.0 - margin_in / width_in
        ax.set_anchor("C")

    if top <= bottom + 0.18:
        top = min(0.95, bottom + 0.25)
    fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)

    # 최종 보정: bottom 범례가 좌우로 넘치면 열 수를 줄이고, 제목 위치를 다시 맞춘다
    if legend is not None and legend_mode == "bottom":
        fig.canvas.draw()
        l_bb = legend.get_window_extent(fig.canvas.get_renderer())
        margin_px = margin_in * dpi
        fig_w_px = width_in * dpi
        while (l_bb.x0 < margin_px or l_bb.x1 > fig_w_px - margin_px) and legend._ncols > 1:
            ncols = legend._ncols - 1
            legend.remove()
            legend = ax.legend(
                loc="upper center",
                bbox_to_anchor=(0.5, -0.02),
                frameon=False,
                ncols=ncols,
                fontsize=theme.sizes.small,
                columnspacing=1.0,
                handletextpad=0.5,
            )
            fig.canvas.draw()
            l_bb = legend.get_window_extent(fig.canvas.get_renderer())
            leg_h_in = l_bb.height / dpi + 0.08
            needed_h = title_h_in + leg_h_in + min(1.4, width_in * 0.65) + 2 * margin_in
            if needed_h > height_in:
                height_in = needed_h
                fig.set_size_inches(width_in, height_in)
            bottom = (leg_h_in + margin_in) / height_in
            top_target = (
                1.0 - (title_h_in + margin_in) / height_in
                if title_obj
                else 1.0 - margin_in / height_in
            )
            top = max(bottom + 0.2, top_target)
            fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
            fig.canvas.draw()
            l_bb = legend.get_window_extent(fig.canvas.get_renderer())

    _align_title(fig, ax, title_obj, ch, theme, fonts, dpi)
    fig.canvas.draw()

    # 최종 축 너비에 따라 제목이 한 줄 더 생길 수 있다. 도표와 범례의 실제 위치는 유지한다.
    if title_obj is not None:
        title_top = title_obj.get_window_extent(fig.canvas.get_renderer()).y1
        needed = title_top / dpi + margin_in
        if needed > height_in:
            position = ax.get_position(original=True)
            ratio = height_in / needed
            fig.set_figheight(needed)
            ax.set_position([position.x0, position.y0 * ratio, position.width, position.height * ratio])
            fig.canvas.draw()

    # 도넛 중앙 합계 & 조각 퍼센트 글자 크기 조정
    p0, p1 = ax.transData.transform([(0, 0), (1, 0)])
    pie_r_px = abs(p1[0] - p0[0])
    pie_r_in = pie_r_px / dpi
    center_txt = next((t for t in ax.texts if t.get_gid() == "donut_center"), None)
    if pie_r_in < 0.72:
        scaled = max(6.0, theme.sizes.small * pie_r_in / 0.72)
        for t in ax.texts:
            if t is not center_txt:
                t.set_fontsize(scaled)
    if center_txt is not None:
        inner_d_px = pie_r_px * 0.58 * 2.0
        fig.canvas.draw()
        cbb = center_txt.get_window_extent(fig.canvas.get_renderer())
        if cbb.width > inner_d_px * 0.84 or cbb.height > inner_d_px * 0.78:
            scale = min(
                (inner_d_px * 0.84) / max(cbb.width, 1.0),
                (inner_d_px * 0.78) / max(cbb.height, 1.0),
            )
            center_txt.set_fontsize(max(5.5, theme.sizes.large * scale))


def _fit_xtick_labels(
    fig, ax, ch: RChart, theme: Theme, fonts: tuple[str, ...], dpi: int
) -> None:
    if not ch.categories:
        return
    width_in, _ = fig.get_size_inches()
    margin_px = (_MARGIN_PT / 72.0) * dpi
    fig_w_px = width_in * dpi

    def has_problem() -> bool:
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        bbs = [t.get_window_extent(r) for t in ax.get_xticklabels() if t.get_text()]
        if not bbs:
            return False
        if bbs[0].x0 < margin_px or bbs[-1].x1 > fig_w_px - margin_px:
            return True
        return any(bbs[i].x1 + 3.0 > bbs[i + 1].x0 for i in range(len(bbs) - 1))

    if not has_problem():
        return

    slot_w_pt = (ax.bbox.width * 72.0 / dpi) / max(len(ch.categories), 1) * 0.90
    if len(ch.categories) <= 8 and slot_w_pt >= theme.sizes.small * 2.3:
        wrapped = [_wrap_text(c, slot_w_pt, fonts, theme.sizes.small) for c in ch.categories]
        if all(lab.count("\n") <= 2 for lab in wrapped):
            ax.set_xticks(list(range(len(ch.categories))), wrapped)
            if not has_problem():
                return

    tick_size = (
        max(6.5, theme.sizes.small - 1.5)
        if len(ch.categories) > 12 and width_in < 4.0
        else theme.sizes.small
    )
    max_rot_pt = max(48.0, min(width_in * 72.0 * 0.48, 115.0))
    wrapped = [_wrap_text(c, max_rot_pt, fonts, tick_size) for c in ch.categories]
    ax.set_xticks(list(range(len(ch.categories))), wrapped)
    plt.setp(
        ax.get_xticklabels(),
        rotation=38,
        ha="right",
        rotation_mode="anchor",
        fontsize=tick_size,
    )


def _expand_data_limits(fig, ax, ch: RChart, dpi: int) -> None:
    """show_values=True 일 때 값 라벨이 축 경계를 넘지 않게 xlim/ylim 여유를 확보한다."""
    if not ch.show_values:
        return
    for _ in range(3):
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        texts = [t for t in ax.texts if t.get_text()]
        if not texts:
            return
        bbs = [t.get_window_extent(r) for t in texts]
        changed = False
        if ch.chart == "hbar":
            xmin, xmax = ax.get_xlim()
            span = xmax - xmin or 1.0
            ax_w = max(ax.bbox.width, 1.0)
            over_r = [bb for bb in bbs if bb.x1 > ax.bbox.x1 - 4.0]
            if over_r:
                need_scale = 1.05
                for bb in over_r:
                    tip_px = bb.x0 - 3.0 * dpi / 72.0
                    bar_frac = max(0.05, (tip_px - ax.bbox.x0) / ax_w)
                    label_w = bb.x1 - tip_px + 6.0
                    avail_frac = max(0.18, 1.0 - label_w / ax_w)
                    need_scale = max(need_scale, bar_frac / avail_frac)
                xmax = xmin + span * need_scale
                ax.set_xlim(xmin, xmax)
                changed = True
            over_l = [bb for bb in bbs if bb.x0 < ax.bbox.x0 + 4.0]
            if over_l:
                need_scale = 1.05
                for bb in over_l:
                    tip_px = bb.x1 + 3.0 * dpi / 72.0
                    bar_frac = max(0.05, (ax.bbox.x1 - tip_px) / ax_w)
                    label_w = tip_px - bb.x0 + 6.0
                    avail_frac = max(0.18, 1.0 - label_w / ax_w)
                    need_scale = max(need_scale, bar_frac / avail_frac)
                xmin = xmax - (xmax - xmin) * need_scale
                ax.set_xlim(xmin, xmax)
                changed = True
        else:
            ymin, ymax = ax.get_ylim()
            yspan = ymax - ymin or 1.0
            ax_h = max(ax.bbox.height, 1.0)
            over_t = [bb for bb in bbs if bb.y1 > ax.bbox.y1 - 3.0]
            if over_t:
                need_scale = 1.06
                for bb in over_t:
                    pt_frac = max(0.05, (bb.y0 - ax.bbox.y0) / ax_h)
                    label_h = bb.height + 8.0
                    avail_frac = max(0.20, 1.0 - label_h / ax_h)
                    need_scale = max(need_scale, pt_frac / avail_frac)
                ymax = ymin + yspan * need_scale
                ax.set_ylim(ymin, ymax)
                changed = True
            over_b = [bb for bb in bbs if bb.y0 < ax.bbox.y0 + 3.0]
            if over_b:
                need_scale = 1.06
                for bb in over_b:
                    pt_frac = max(0.05, (ax.bbox.y1 - bb.y1) / ax_h)
                    label_h = bb.height + 8.0
                    avail_frac = max(0.20, 1.0 - label_h / ax_h)
                    need_scale = max(need_scale, pt_frac / avail_frac)
                ymin = ymax - (ymax - ymin) * need_scale
                ax.set_ylim(ymin, ymax)
                changed = True

            # 선/영역/막대의 좌우 끝 라벨이 축 또는 그림 경계를 넘지 않게 x 여유 확보
            xmin, xmax = ax.get_xlim()
            xspan = xmax - xmin or 1.0
            ax_w = max(ax.bbox.width, 1.0)
            over_l = [bb for bb in bbs if bb.x0 < ax.bbox.x0 + 2.0]
            over_r = [bb for bb in bbs if bb.x1 > ax.bbox.x1 - 2.0]
            if over_l:
                max_over = max((ax.bbox.x0 + 4.0) - bb.x0 for bb in over_l)
                xmin -= xspan * (max_over / ax_w) * 1.2
                ax.set_xlim(xmin, xmax)
                changed = True
            if over_r:
                max_over = max(bb.x1 - (ax.bbox.x1 - 4.0) for bb in over_r)
                xmax += xspan * (max_over / ax_w) * 1.2
                ax.set_xlim(xmin, xmax)
                changed = True
        if not changed:
            break


def _collect_outside_extents(fig, ax, renderer, title_obj=None) -> tuple[float, float, float, float]:
    """축 경계(ax.bbox) 바깥으로 나간 모든 아티스트의 좌/우/하/상 돌출량(px)."""
    artists = [
        *[t for t in ax.get_xticklabels() if t.get_text()],
        *[t for t in ax.get_yticklabels() if t.get_text()],
        *[t for t in ax.texts if t.get_text()],
    ]
    if title_obj is not None and title_obj.get_text():
        artists.append(title_obj)
    elif ax.title.get_text():
        artists.append(ax.title)
    leg = ax.get_legend()
    if leg is not None:
        artists.append(leg)

    ax_bb = ax.bbox
    left_ext = right_ext = bottom_ext = top_ext = 0.0
    for art in artists:
        bb = art.get_window_extent(renderer)
        left_ext = max(left_ext, ax_bb.x0 - bb.x0)
        right_ext = max(right_ext, bb.x1 - ax_bb.x1)
        bottom_ext = max(bottom_ext, ax_bb.y0 - bb.y0)
        top_ext = max(top_ext, bb.y1 - ax_bb.y1)
    return left_ext, right_ext, bottom_ext, top_ext


def _fit_cartesian_layout(
    fig, ax, ch: RChart, theme: Theme, fonts: tuple[str, ...], dpi: int
) -> None:
    width_in, height_in = fig.get_size_inches()
    fig_w_pt = width_in * 72.0
    margin_in = _MARGIN_PT / 72.0

    fig.subplots_adjust(
        left=0.24 if ch.chart == "hbar" else 0.14,
        right=0.95,
        bottom=0.16,
        top=0.86,
    )

    if ch.chart == "hbar":
        max_ylab_pt = max(54.0, min(fig_w_pt * 0.42, 165.0))
        wrapped_cats = [_wrap_text(c, max_ylab_pt, fonts, theme.sizes.small) for c in ch.categories]
        ax.set_yticks(list(range(len(ch.categories))), wrapped_cats)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4 if width_in < 4.0 else 5, min_n_ticks=2))
    else:
        _fit_xtick_labels(fig, ax, ch, theme, fonts, dpi)

    # 범례
    legend = None
    leg_h_pt = 0.0
    if ch.legend and ch.series:
        avail_leg_pt = fig_w_pt - 2 * _MARGIN_PT
        wrapped_series = [
            _wrap_text(s.label, avail_leg_pt - 28.0, fonts, theme.sizes.small) for s in ch.series
        ]
        handles, _ = ax.get_legend_handles_labels()
        ncols = _available_legend_ncols(wrapped_series, avail_leg_pt, fonts, theme.sizes.small, max_cols=4)
        legend = ax.legend(
            handles,
            wrapped_series,
            loc="lower right",
            bbox_to_anchor=(1.0, 1.02),
            frameon=False,
            ncols=ncols,
            fontsize=theme.sizes.small,
            columnspacing=1.0,
            handletextpad=0.5,
        )
        fig.canvas.draw()
        l_bb = legend.get_window_extent(fig.canvas.get_renderer())
        margin_px = margin_in * dpi
        if l_bb.x0 < margin_px:
            legend.set_bbox_to_anchor(((margin_px - ax.bbox.x0) / max(ax.bbox.width, 1.0), 1.02))
            legend._loc = 3  # lower left
            fig.canvas.draw()
            l_bb = legend.get_window_extent(fig.canvas.get_renderer())
        leg_h_pt = max(l_bb.height, l_bb.y1 - ax.bbox.y1) * 72.0 / dpi
    else:
        leg_h_pt = 0.0

    # 제목 (범례 위에 위치)
    title_obj = None
    if ch.title:
        title_pad = (leg_h_pt + 10.0) if legend is not None else 10.0
        title_obj = ax.set_title(
            ch.title,
            loc="left",
            fontsize=theme.sizes.body,
            fontweight="bold",
            color=theme.colors.text,
            pad=title_pad,
        )
        _align_title(fig, ax, title_obj, ch, theme, fonts, dpi)

    # 여백 계산 및 필요 시 높이 보정
    for _ in range(2):
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        if legend is not None and title_obj is not None:
            l_bb = legend.get_window_extent(r)
            t_bb = title_obj.get_window_extent(r)
            if t_bb.y0 < l_bb.y1 + 4.0:
                extra_pt = (l_bb.y1 + 5.0 - t_bb.y0) * 72.0 / dpi
                title_pad += extra_pt
                cur_x = title_obj.get_position()[0]
                title_obj = ax.set_title(
                    title_obj.get_text(),
                    loc="left",
                    fontsize=theme.sizes.body,
                    fontweight="bold",
                    color=theme.colors.text,
                    pad=title_pad,
                )
                title_obj.set_x(cur_x)
                fig.canvas.draw()
                r = fig.canvas.get_renderer()
        l_ext, r_ext, b_ext, t_ext = _collect_outside_extents(fig, ax, r, title_obj)
        need_l = l_ext / dpi + margin_in
        need_r = r_ext / dpi + margin_in
        need_b = b_ext / dpi + margin_in
        need_t = t_ext / dpi + margin_in

        min_h_for_plot = min(_MIN_PLOT_IN, ch.height * 0.5)
        if ch.chart == "hbar":
            ybbs = [t.get_window_extent(r) for t in ax.get_yticklabels() if t.get_text()]
            if ybbs:
                max_yh = max(bb.height for bb in ybbs)
                min_h_for_plot = max(min_h_for_plot, len(ybbs) * (max_yh + 6.0) / dpi)
        if height_in - need_t - need_b < min_h_for_plot:
            height_in = need_t + need_b + min_h_for_plot
            fig.set_size_inches(width_in, height_in)

        left = min(0.55, need_l / width_in)
        right = max(left + 0.25, 1.0 - need_r / width_in)
        bottom = min(0.50, need_b / height_in)
        top = max(bottom + 0.25, 1.0 - need_t / height_in)
        fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)

        if legend is not None and legend._loc == 3:
            fig.canvas.draw()
            margin_px = margin_in * dpi
            legend.set_bbox_to_anchor(((margin_px - ax.bbox.x0) / max(ax.bbox.width, 1.0), 1.02))
        if title_obj is not None:
            _align_title(fig, ax, title_obj, ch, theme, fonts, dpi)

    _expand_data_limits(fig, ax, ch, dpi)

    # 최종 여백 검증 (xlim 확장 후 hbar 우측 x-tick 등이 삐져나오지 않도록)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    l_ext, r_ext, b_ext, t_ext = _collect_outside_extents(fig, ax, r, title_obj)
    fig_w_px, fig_h_px = width_in * dpi, height_in * dpi
    margin_px = margin_in * dpi
    cur_l = ax.bbox.x0
    cur_r = fig_w_px - ax.bbox.x1
    cur_b = ax.bbox.y0
    cur_t = fig_h_px - ax.bbox.y1
    if (
        cur_l < l_ext + margin_px
        or cur_r < r_ext + margin_px
        or cur_b < b_ext + margin_px
        or cur_t < t_ext + margin_px
    ):
        left = min(0.55, max(cur_l, l_ext + margin_px) / fig_w_px)
        right = max(left + 0.25, 1.0 - max(cur_r, r_ext + margin_px) / fig_w_px)
        bottom = min(0.50, max(cur_b, b_ext + margin_px) / fig_h_px)
        top = max(bottom + 0.25, 1.0 - max(cur_t, t_ext + margin_px) / fig_h_px)
        fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
        if title_obj is not None:
            _align_title(fig, ax, title_obj, ch, theme, fonts, dpi)


def office_chart_image(doc: Document, ch: RChart, width: float, height: float, fmt: str) -> ImageData | None:
    """Use the measured layout only when Office is likely to elide labels."""
    size = doc.theme.sizes.small + 1
    pie = ch.chart in ("pie", "donut")
    labels = ch.categories if pie else [s.label for s in ch.series]

    def points(text: str) -> float:
        return size * sum(1 if east_asian_width(c) in "WF" else 0.58 for c in text)

    w, h = width * 72, height * 72
    legend = [points(label) + 3 * size for label in labels] if ch.legend else []
    wide = max(legend, default=0) > w * (0.42 if pie else 0.9)
    crowded = sum(legend) > w * max(1, int(h * 0.28 / (size * 1.5)))
    ticks = not pie and (
        max(map(points, ch.categories), default=0) > (w * 0.48 if ch.chart == "hbar" else h * 0.55)
        or len(ch.categories) * size * 1.3 > (h * 0.8 if ch.chart == "hbar" else w * 0.9)
    )
    if not (wide or crowded or ticks):
        return None
    doc.warnings.append(f"{fmt.upper()} · {ch.title or ch.chart}: 범례와 범주가 잘리지 않도록 차트를 이미지로 삽입했습니다.")
    png = render_chart(ch, doc.theme, width_in=max(2.5, min(width, 12)), fmt="png")
    return load_image(png, Path("."))


def render_chart(ch: RChart, theme: Theme, width_in: float, fmt: str = "svg", dpi: int = 200) -> bytes:
    fonts = tuple(_available_fonts(tuple(theme.fonts.body)))
    rc = {
        "font.family": "sans-serif",
        "font.sans-serif": list(fonts),
        "font.size": theme.sizes.small,
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "text.color": theme.colors.text,
    }
    with plt.rc_context(rc):
        fig, ax = plt.subplots(figsize=(width_in, ch.height), dpi=dpi)
        _DRAWERS[ch.chart](ax, ch, theme)
        if ch.chart in ("pie", "donut"):
            _fit_pie_layout(fig, ax, ch, theme, fonts, dpi)
        else:
            _fit_cartesian_layout(fig, ax, ch, theme, fonts, dpi)

        if ch.chart not in ("pie", "donut", "hbar"):
            # Final axis margins can leave less space than the initial tick fit.
            fig.canvas.draw()
            ticks = [t for t in ax.get_xticklabels() if t.get_text()]
            boxes = [t.get_window_extent(fig.canvas.get_renderer()) for t in ticks]
            if any(a.x1 + 2 > b.x0 for a, b in pairwise(boxes)):
                plt.setp(ticks, rotation=90, ha="right", va="center", rotation_mode="anchor")
                fig.canvas.draw()
                boxes = [t.get_window_extent(fig.canvas.get_renderer()) for t in ticks]
                needed = (max(bb.width for bb in boxes) + 4) * len(ch.categories)
                if needed > ax.bbox.width:
                    fig.set_figwidth(min(max(width_in, 16), width_in * needed / max(1, ax.bbox.width)))
        # Keep the requested canvas, extending only edges crossed by real glyphs,
        # rotated tick labels, or a multi-row legend after the final layout pass.
        fig.canvas.draw()
        bounds = fig.get_tightbbox(fig.canvas.get_renderer()).padded(_MARGIN_PT / 72)
        canvas = Bbox.union([fig.bbox_inches, bounds])
        buf = io.BytesIO()
        try:
            fig.savefig(
                buf,
                format=fmt,
                dpi=dpi,
                bbox_inches=canvas,
                transparent=ch.transparent_background,
                facecolor="none" if ch.transparent_background else "white",
            )
        finally:
            plt.close(fig)

    data = buf.getvalue()
    if fmt == "svg":
        data = _clean_svg(data.decode("utf-8")).encode("utf-8")
    return data


def _replace_svg_font(match: re.Match[str]) -> str:
    weight, size = match.group(1), match.group(2)
    prefix = f"font-weight: {weight}; " if weight else ""
    return f"{prefix}font-size: {size}; font-family:inherit"


def _clean_svg(svg: str) -> str:
    """HTML 안에 인라인으로 넣기 좋게: XML 헤더 제거, 폰트는 페이지 CSS 를 따르도록."""
    svg = re.sub(r"^.*?(<svg)", r"\1", svg, flags=re.DOTALL)
    svg = re.sub(r"font-family:[^;\"]*", "font-family:inherit", svg)
    svg = re.sub(r"font: (?:(\d+) )?(\d+(?:\.\d+)?px) [^;\"]*", _replace_svg_font, svg)
    svg = re.sub(r'(<svg[^>]*?) width="[^"]*" height="[^"]*"', r'\1 width="100%"', svg, count=1)
    return svg
