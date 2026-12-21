"""템플릿 + JSON 데이터 -> 문서(IR).

여기서 하는 일
  1. 어떤 페이지를 출력할지 결정 (enabled / profile / 실행 시 on·off / when / repeat)
  2. 블록마다 표현식을 평가하고 값 포맷까지 끝낸다.

페이지 출력 여부 결정 순서 (뒤에 오는 것이 이긴다)
  page.enabled  ->  profile  ->  pages 오버라이드(데이터 _report.pages, 그 다음 함수 인자)
  그 다음 page.when 조건이 거짓이면 제외 (데이터가 없으면 페이지도 없다).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import schema as S
from .expr import Evaluator, ExpressionError, extract_spec_vars
from .formatting import format_value, to_number
from .images import ImageData, ImageError, load_image, with_opacity
from .ir import (
    PAPER_MM,
    RKV,
    Document,
    RBandFlex,
    RBandImage,
    RBandItem,
    RBandSpacer,
    RBandText,
    RFlex,
    RBackground,
    RBand,
    TocEntry,
    Paragraph,
    RBlock,
    RCell,
    RChart,
    RDivider,
    RHeading,
    RImage,
    RLink,
    RMetric,
    RMetrics,
    RPage,
    RSeries,
    RSpacer,
    RTable,
    RText,
    Run,
    walk_blocks,
)
from .layout import parse_size
from .loader import TranslationCatalog
from .theme import Theme


class ResolveError(ValueError):
    pass


Ctx = dict[str, Any]

_ON = {"on", "true", "yes", "1", "y"}
_OFF = {"off", "false", "no", "0", "n"}


def _to_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in _ON:
        return True
    if s in _OFF:
        return False
    raise ResolveError(f"on/off 값을 이해할 수 없음: {v!r}")


def get_field(row: Any, path: str, *, strict: bool = False) -> Any:
    """'a.b.c' 경로로 dict/객체에서 값 꺼내기."""
    missing = object()
    cur = row
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part, missing)
        elif isinstance(cur, (list, tuple)) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if idx < len(cur) else missing
        else:
            cur = getattr(cur, part, missing)
        if cur is missing:
            if strict:
                raise ResolveError(f"Missing field: {path}")
            return None
    return cur


# --------------------------------------------------------------- 페이지 선택
def select_pages(tpl: S.Template, profile: str | None, overrides: dict[str, Any]) -> list[S.Page]:
    ids = {p.id for p in tpl.pages}
    unknown = [k for k in overrides if k not in ids]
    if unknown:
        raise ResolveError(f"pages 오버라이드에 없는 페이지 id: {unknown} (있는 id: {sorted(ids)})")

    profile_set: set[str] | None = None
    if profile:
        if profile not in tpl.profiles:
            raise ResolveError(f"없는 프로필: {profile} (있는 프로필: {sorted(tpl.profiles)})")
        members = tpl.profiles[profile]
        profile_set = None if "*" in members else set(members)

    selected = []
    for p in tpl.pages:
        if p.id in overrides:
            on = _to_bool(overrides[p.id])
        elif profile_set is not None:
            on = p.id in profile_set
        else:
            on = p.enabled
        if on:
            selected.append(p)
    return selected


# --------------------------------------------------------------- 텍스트
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def parse_rich_text(text: str) -> list[Paragraph]:
    """아주 작은 마크다운: **굵게**, '- ' 글머리표, 빈 줄 = 문단."""
    paragraphs: list[Paragraph] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        buf: list[str] = []

        def flush() -> None:
            if buf:
                paragraphs.append(Paragraph(_runs(" ".join(s.strip() for s in buf))))
                buf.clear()

        for line in lines:
            stripped = line.strip()
            if stripped.startswith(("- ", "• ", "* ")):
                flush()
                paragraphs.append(Paragraph(_runs(stripped[2:].strip()), bullet=True))
            elif stripped:
                buf.append(stripped)
        flush()
    return paragraphs


def _runs(s: str) -> list[Run]:
    runs: list[Run] = []
    pos = 0
    for m in _BOLD.finditer(s):
        if m.start() > pos:
            runs.append(Run(s[pos : m.start()]))
        runs.append(Run(m.group(1), bold=True))
        pos = m.end()
    if pos < len(s):
        runs.append(Run(s[pos:]))
    return runs or [Run("")]


def _legacy_band_items(left, center, right, logo, logo_pos, logo_h, color, size) -> list[RBandItem]:
    """left/center/right/logo 방식을 flex 항목으로 바꾼다: [왼쪽 묶음 | 가운데 | 오른쪽 묶음] 3등분."""
    logo_item = [RBandImage(image=logo, height_mm=logo_h)] if logo else []
    text = lambda t, align: [RBandText(text=t, size_pt=size, color=color, align=align)] if t else []  # noqa: E731
    left_items = (logo_item if logo_pos == "left" else []) + text(left, "left")
    right_items = text(right, "right") + (logo_item if logo_pos == "right" else [])
    return [
        RBandFlex(grow=1, justify="start", gap=3, items=left_items),
        RBandText(grow=1, text=center or "", size_pt=size, color=color, align="center"),
        RBandFlex(grow=1, justify="end", gap=3, items=right_items),
    ]


# --------------------------------------------------------------- 리졸버
class Resolver:
    def __init__(
        self,
        tpl: S.Template,
        base_dir: Path,
        theme: Theme,
        strict: bool = False,
        *,
        editor_preview: bool = False,
    ):
        self.tpl = tpl
        self.base_dir = base_dir
        self.theme = theme
        self.ev = Evaluator(strict=strict)
        self.editor_preview = editor_preview
        self.warnings: list[str] = []
        self.fmt: str | None = None
        self._data_labels: dict[str, str] = {}
        self._format_aliases: dict[str, str] = {}
        self._img_cache: dict[str, ImageData] = {}
        self._toc_depth = {p.id: p.toc_depth for p in tpl.pages if p.layout == "toc"}
        self._block_fns: dict[str, Callable[[Any, Ctx], RBlock | None]] = {
            "heading": self._heading,
            "text": self._text,
            "link": self._link,
            "metrics": self._metrics,
            "table": self._table,
            "chart": self._chart,
            "image": self._image,
            "kv": self._kv,
            "spacer": self._spacer,
            "divider": self._divider,
            "flex": self._flex,
        }

    # ---- 진입점
    def resolve(
        self,
        data: dict[str, Any] | None,
        *,
        profile: str | None = None,
        pages: dict[str, Any] | None = None,
        fmt: str | None = None,
        lang: str | None = None,
        translations: TranslationCatalog | None = None,
    ) -> Document:
        """fmt 를 주면 그 포맷용 문서를 만든다 (formats 로 제한된 페이지/블록 반영)."""
        self.fmt = fmt
        if data is not None and not isinstance(data, dict):
            raise ResolveError("데이터 최상위 값은 JSON 객체여야 합니다.")
        data = dict(data or {})
        ctrl = data.pop("_report", {})
        if not isinstance(ctrl, dict):
            raise ResolveError("_report는 객체여야 합니다.")
        if not isinstance(ctrl.get("pages", {}), dict):
            raise ResolveError("_report.pages는 페이지 ID를 키로 하는 객체여야 합니다.")
        if not isinstance(ctrl.get("profile", ""), str):
            raise ResolveError("_report.profile은 문자열이어야 합니다.")
        profile = profile or ctrl.get("profile")
        overrides = {**(ctrl.get("pages") or {}), **(pages or {})}

        ctx: Ctx = {**data, "data": data, "format": fmt}
        if translations is not None:
            ctx["i18n"] = translations
        self._data_labels, self._format_aliases = self._translation_maps(translations)
        meta = self.tpl.report
        t = lambda s: self._safe(lambda: self.ev.text(s, ctx), "report")  # noqa: E731
        report_info = {
            "id": meta.id,
            "title": t(meta.title),
            "subtitle": t(meta.subtitle),
            "author": t(meta.author),
            "date": t(meta.date),
        }
        ctx["report"] = report_info

        header = self._safe(lambda: self._band(self.tpl.header, ctx, "header"), "header")
        footer = self._safe(lambda: self._band(self.tpl.footer, ctx, "footer"), "footer")
        doc_bg = self._safe(lambda: self._background(self.tpl.background, ctx), "background")

        parent_map = {p.id: p.parent for p in self.tpl.pages}
        out_pages: list[RPage] = []
        emitted_ids = set()
        for page in select_pages(self.tpl, profile, overrides):
            if not self._for_format(page.formats):
                continue
            for pid, pctx in self._expand_repeat(page, ctx):
                where = f"page '{pid}'"
                try:
                    pctx = self._safe(lambda: self._with_vars(page.with_, pctx), where)
                    if not self._safe(lambda: self.ev.truthy(page.when, pctx), where):
                        continue
                except ResolveError as err:
                    if not self.editor_preview:
                        raise
                    self.warnings.append(str(err))
                if pid in emitted_ids:
                    raise ResolveError(f"Duplicate output page id: {pid}")
                emitted_ids.add(pid)
                rpage = self._page(page, pid, pctx)
                if isinstance(page.header, (str, S.Band)):
                    rpage.header = self._safe(
                        lambda spec=page.header, context=pctx: self._page_header(spec, header, context),
                        f"{where} header",
                    )
                rpage.background = self._safe(lambda: self._page_background(page, pctx, doc_bg), where)
                out_pages.append(rpage)
        self._apply_hierarchy(out_pages, parent_map)
        self._fill_toc(out_pages)
        self._resolve_links(out_pages)

        return Document(
            id=meta.id,
            title=report_info["title"] or "",
            subtitle=report_info["subtitle"],
            author=report_info["author"],
            date=report_info["date"],
            lang=meta.lang if lang is None else lang,
            header=header,
            footer=footer,
            setup=self.tpl.page_setup,
            theme=self.theme,
            pages=out_pages,
            logo=self._safe(lambda: self._img(meta.logo, ctx), "report.logo")
            or (header.logo if header else None),
            warnings=self.warnings,
        )

    # ---- 공통
    def _safe(self, fn: Callable[[], Any], where: str) -> Any:
        try:
            return fn()
        except (ExpressionError, ValueError, TypeError) as e:
            raise ResolveError(f"[{where}] {e}") from e

    @staticmethod
    def _translation_maps(translations: TranslationCatalog | None) -> tuple[dict[str, str], dict[str, str]]:
        """번역 카탈로그의 선택적 data_labels / format_aliases 매핑을 추출한다."""
        if not isinstance(translations, dict):
            return {}, {}
        labels: dict[str, str] = {}

        def collect(node: Any) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, str):
                        labels[k] = v
                    elif isinstance(v, dict):
                        collect(v)

        collect(translations.get("data_labels"))
        raw_formats = translations.get("format_aliases")
        formats = (
            {k: v for k, v in raw_formats.items() if isinstance(k, str) and isinstance(v, str)}
            if isinstance(raw_formats, dict)
            else {}
        )
        return labels, formats

    def _tr_label(self, text: str | None) -> str | None:
        return self._data_labels.get(text, text) if text is not None else None

    def _tr_format(self, spec: str | None) -> str | None:
        return self._format_aliases.get(spec, spec) if spec is not None else None

    def _expand_repeat(self, page: S.Page, ctx: Ctx) -> Iterable[tuple[str, Ctx]]:
        if not page.repeat:
            yield page.id, ctx
            return
        items = self._repeat_items(page.repeat.over, ctx, f"page '{page.id}' repeat")
        n = len(items)
        for i, item in enumerate(items):
            loop = {"index": i + 1, "index0": i, "first": i == 0, "last": i == n - 1, "length": n}
            yield f"{page.id}-{i + 1}", {**ctx, page.repeat.as_: item, "loop": loop}

    def _missing_block_vars(self, b: Any, ctx: Ctx) -> list[str]:
        """블록 표현식이 참조하지만 현재 컨텍스트에 없는 변수 이름을 순서대로 돌려준다."""
        spec = b.model_dump(by_alias=True, exclude_none=True)
        return [
            name
            for name in extract_spec_vars(spec, skip_flex_items=True)
            if name not in ctx
        ]

    def _preview_placeholder(
        self, b: Any, where: str, msg: str, warning: str, source_index: int
    ) -> RText:
        self.warnings.append(warning)
        rb = RText(paragraphs=parse_rich_text(msg), tone="callout", size="small")
        try:
            self._safe(lambda: self._apply_size(rb, b), where)
        except ResolveError:
            rb.width = 1.0
        rb.id = b.id
        rb.min_height = b.min_height
        rb.source_index = source_index
        return rb

    def _preview_error_block(self, b: Any, where: str, err: Exception, ctx: Ctx, source_index: int) -> RText:
        missing = self._missing_block_vars(b, ctx)
        if missing:
            joined = ", ".join(missing)
            return self._preview_placeholder(
                b,
                where,
                f"**컴포넌트 Props 필요: {joined}**\n\n오른쪽 '블록 → Props (with)'에서 값을 입력하세요.",
                f"[{where}] 입력 필요한 Props: {joined}",
                source_index,
            )
        return self._preview_placeholder(
            b, where, f"**미리보기 오류 ({b.type})**\n\n{err}", str(err), source_index
        )

    def _blocks(self, specs: list[Any], ctx: Ctx, where_prefix: str) -> list[RBlock]:
        """블록 목록 해석 (페이지 본문과 flex 자식이 같이 쓴다)."""
        blocks: list[RBlock] = []
        for i, b in enumerate(specs):
            where = f"{where_prefix} block #{i + 1} ({b.type}{' ' + b.id if b.id else ''})"
            if not self._for_format(b.formats):
                continue
            try:
                contexts = self._block_contexts(b, ctx, where)
            except ResolveError as err:
                if not self.editor_preview:
                    raise
                blocks.append(self._preview_error_block(b, where, err, ctx, i))
                continue
            for bctx in contexts:
                try:
                    bctx = self._safe(lambda: self._with_vars(b.with_, bctx), where)
                    if not self._safe(lambda: self.ev.truthy(b.when, bctx), where):
                        continue
                    self._where = where  # flex 가 자식 위치를 오류 메시지에 쓰도록
                    rb = self._safe(lambda: self._block_fns[b.type](b, bctx), where)
                except ResolveError as err:
                    if not self.editor_preview:
                        raise
                    blocks.append(self._preview_error_block(b, where, err, bctx, i))
                    continue
                if rb is None:
                    if self.editor_preview and b.type == "text":
                        missing = self._missing_block_vars(b, bctx)
                        if missing:
                            joined = ", ".join(missing)
                            blocks.append(
                                self._preview_placeholder(
                                    b,
                                    where,
                                    f"**컴포넌트 Props 필요: {joined}**\n\n오른쪽 '블록 → Props (with)'에서 값을 입력하세요.",
                                    f"[{where}] 입력 필요한 Props: {joined}",
                                    i,
                                )
                            )
                    continue
                self._safe(lambda rb=rb, b=b: self._apply_size(rb, b), where)
                rb.id = b.id
                rb.min_height = b.min_height
                rb.source_index = i
                blocks.append(rb)
        return blocks

    def _apply_size(self, rb: RBlock, b: Any) -> None:
        rb.basis = parse_size(b.width)
        rb.grow = b.grow
        if rb.basis is None:
            rb.width = 1.0
        elif rb.basis.frac is not None:
            rb.width = rb.basis.frac
        else:  # mm → 본문 폭 대비 비율 (페이지 줄 배치용)
            w, _ = PAPER_MM[self.tpl.page_setup.size]
            if self.tpl.page_setup.orientation == "landscape":
                w = PAPER_MM[self.tpl.page_setup.size][1]
            content = w - 2 * self.tpl.page_setup.margin_mm
            rb.width = min(1.0, rb.basis.mm / content)

    def _flex(self, b: S.FlexBlock, ctx: Ctx) -> RFlex | None:
        items = self._blocks(b.items, ctx, f"{self._where} >")
        if not items:
            return None
        return RFlex(direction=b.direction, justify=b.justify, align=b.align, gap=b.gap, items=items)

    def _page_text(self, source: Any, ctx: Ctx, where: str, fallback: str | None = None) -> str | None:
        try:
            return self._safe(lambda: self.ev.text(source, ctx), where)
        except ResolveError as err:
            if not self.editor_preview:
                raise
            self.warnings.append(str(err))
            return fallback

    def _page(self, page: S.Page, pid: str, ctx: Ctx) -> RPage:
        blocks = self._blocks(page.blocks, ctx, f"page '{pid}'")
        return RPage(
            id=pid,
            source_id=page.id,
            title=self._page_text(page.title, ctx, f"page '{pid}' title", fallback=pid),
            subtitle=self._page_text(page.subtitle, ctx, f"page '{pid}' subtitle"),
            layout=page.layout,
            blocks=blocks,
            show_header=page.header is not False,
            show_footer=page.footer,
        )

    def _for_format(self, formats: list[str] | None) -> bool:
        return formats is None or self.fmt is None or self.fmt in formats

    def _with_vars(self, with_: dict[str, Any], ctx: Ctx) -> Ctx:
        """with: 변수를 현재 컨텍스트에서 평가해 덧붙인다 (앞의 변수를 뒤에서 참조 가능)."""
        if not with_:
            return ctx
        out = dict(ctx)
        for k, v in with_.items():
            out[k] = self.ev.value(v, out) if isinstance(v, str) else v
        return out

    def _repeat_items(self, source: str, ctx: Ctx, where: str) -> list:
        def collect():
            value = self.ev.expr(source, ctx)
            if isinstance(value, (str, dict)):
                raise ResolveError("repeat.over must yield a list")
            return [] if value is None else list(value)

        return self._safe(collect, where)

    def _block_contexts(self, b: Any, ctx: Ctx, where: str) -> list[Ctx]:
        """블록 repeat: 리스트 항목마다 컨텍스트 하나."""
        if not b.repeat:
            return [ctx]
        items = self._repeat_items(b.repeat.over, ctx, where)
        n = len(items)
        return [
            {
                **ctx,
                b.repeat.as_: it,
                "loop": {"index": i + 1, "index0": i, "first": i == 0, "last": i == n - 1, "length": n},
            }
            for i, it in enumerate(items)
        ]

    def _resolve_links(self, pages: list[RPage]) -> None:
        targets = {}
        for page in pages:
            targets.setdefault(page.source_id, page.id)
        targets.update({page.id: page.id for page in pages})
        for page in pages:
            for block in walk_blocks(page.blocks):
                if isinstance(block, RLink) and block.target.startswith("#"):
                    block.page_id = targets.get(block.target[1:])
                    if block.page_id is None:
                        self.warnings.append(f"[page '{page.id}'] 링크 대상이 출력되지 않습니다: {block.target}")

    # ---- 계층 / 목차
    @staticmethod
    def _apply_hierarchy(pages: list[RPage], parent_map: dict[str, str | None]) -> None:
        rendered_by_source: dict[str, RPage] = {}
        for p in pages:
            rendered_by_source.setdefault(p.source_id, p)
        for p in pages:
            p.parent_id = parent_map.get(p.source_id)
            ancestors: list[RPage] = []
            seen = {p.source_id}
            cur = p.parent_id
            while cur is not None and cur not in seen:
                seen.add(cur)
                if anc := rendered_by_source.get(cur):
                    ancestors.append(anc)
                cur = parent_map.get(cur)
            ancestors.reverse()
            p.depth = len(ancestors)
            p.breadcrumb = [anc.title for anc in ancestors if anc.title]

    def _fill_toc(self, pages: list[RPage]) -> None:
        tocs = [p for p in pages if p.layout == "toc"]
        if not tocs:
            return
        depth = max(self._toc_depth.get(p.source_id, 1) for p in tocs)
        tagged: list[tuple[TocEntry, bool]] = []
        for p in pages:
            if p.layout in ("cover", "toc") or not p.title:
                continue
            tagged.append((TocEntry(min(p.depth + 1, 4), p.title, p.id, p.id), False))
            if depth >= 2:
                for j, b in enumerate(walk_blocks(p.blocks)):
                    if isinstance(b, RHeading) and b.level <= 2:
                        b.anchor = f"{p.id}--h{j}"
                        tagged.append((TocEntry(min(p.depth + 2, 4), b.text, b.anchor, p.id), True))
        for t in tocs:
            d = self._toc_depth.get(t.source_id, 1)
            t.toc = [e for e, is_heading in tagged if d >= 2 or not is_heading]

    # ---- 머리글/바닥글/배경
    def _img(self, src: Any, ctx: Ctx) -> ImageData | None:
        v = self.ev.value(src, ctx) if isinstance(src, str) else src
        if v in (None, ""):
            return None
        key = v if isinstance(v, str) and len(v) < 2048 else None
        if key and key in self._img_cache:
            return self._img_cache[key]
        img = load_image(v, self.base_dir)
        if key:
            self._img_cache[key] = img
        return img

    def _number(
        self, value: Any, ctx: Ctx, name: str, minimum: float | None = None, maximum: float | None = None
    ) -> float:
        """숫자 설정값. 표현식("{{ brand.header_height }}")도 받는다."""
        v = to_number(self.ev.value(value, ctx) if isinstance(value, str) else value)
        if v is None:
            raise ResolveError(f"{name}: 숫자가 아님 ({value!r})")
        if (minimum is not None and v < minimum) or (maximum is not None and v > maximum):
            raise ResolveError(f"{name}: {v} 는 범위({minimum}~{maximum}) 밖")
        return v

    def _page_header(self, override: S.Band | str, inherited: RBand | None, ctx: Ctx) -> RBand:
        if isinstance(override, str):
            override = S.Band(right=override)
        parent = self.tpl.header
        if isinstance(parent, str):
            parent = S.Band(right=parent)
        fields = {key: getattr(override, key) for key in override.model_fields_set}
        spec = (parent or S.Band()).model_copy(update=fields)
        return self._band(spec, ctx, "header", inherited=inherited, overrides=fields)

    def _band(
        self, spec: S.Band | str | None, ctx: Ctx, kind: str, *,
        inherited: RBand | None = None, overrides: Collection[str] = (),
    ) -> RBand | None:
        if spec is None:
            if kind == "header":
                return None
            spec = S.Band(right="{page} / {pages}")
        elif isinstance(spec, str):
            spec = S.Band(right=spec) if kind == "header" else S.Band(left=spec, right="{page} / {pages}")
        t = self.theme
        def dynamic(key: str, resolve: Callable) -> Any:
            if inherited is not None and key not in overrides:
                return getattr(inherited, key)
            return resolve(getattr(spec, key), ctx)

        background = dynamic("background", self.ev.text) or None
        image = dynamic("image", self._img)
        filled = bool(background or image)
        font_size = (
            self._number(spec.font_size, ctx, f"{kind}.font_size") if spec.font_size is not None else None
        )
        explicit_color = dynamic("color", self.ev.text) if spec.color is not None else None
        color = explicit_color or ("#FFFFFF" if filled else t.colors.muted)
        font_size = font_size or t.sizes.small - 0.5
        logo = dynamic("logo", self._img)
        logo_h = self._number(spec.logo_height_mm, ctx, f"{kind}.logo_height_mm", minimum=1)
        left, center, right = (dynamic(key, self.ev.text) for key in ("left", "center", "right"))

        if spec.items is not None:
            items = inherited.items if inherited and "items" not in overrides else self._band_items(
                spec.items, ctx, kind, color, font_size
            )
            justify, align, gap = spec.justify, spec.align, spec.gap
        else:
            items = _legacy_band_items(
                left, center, right, logo, spec.logo_position, logo_h, color, font_size
            )
            justify, align, gap = "start", "center", 3.0
        return RBand(
            items=items,
            justify=justify,
            align=align,
            gap=gap,
            padding_mm=None
            if spec.padding_mm is None
            else self._number(spec.padding_mm, ctx, f"{kind}.padding_mm", minimum=0),
            left=left,
            center=center,
            right=right,
            logo=logo,
            logo_position=spec.logo_position,
            logo_height_mm=logo_h,
            height_mm=self._number(spec.height_mm, ctx, f"{kind}.height_mm", minimum=3),
            background=background,
            image=image,
            image_fit=spec.image_fit,
            color=color,
            font_size=font_size,
            border=spec.border and not filled,
            show_on_cover=spec.show_on_cover,
            uses_items=spec.items is not None,
        )

    def _band_items(self, specs: list[Any], ctx: Ctx, where: str, color: str, size: float) -> list[RBandItem]:
        out: list[RBandItem] = []
        for i, it in enumerate(specs):
            w = f"{where}.items[{i}]"
            if not self._safe(lambda: self.ev.truthy(it.when, ctx), w):
                continue
            common = {"size": self._safe(lambda: parse_size(it.width), w)}
            default_grow = 1.0 if it.type == "spacer" and it.width is None else 0.0
            common["grow"] = it.grow if it.grow is not None else default_grow
            if it.type == "text":
                out.append(
                    RBandText(
                        text=self._safe(lambda: self.ev.text(it.text, ctx), w) or "",
                        size_pt=size
                        if it.size is None
                        else self._number(it.size, ctx, f"{w}.size", minimum=1),
                        bold=it.bold,
                        color=self.ev.text(it.color, ctx) or color,
                        align=it.align,
                        **common,
                    )
                )
            elif it.type == "image":
                img = self._safe(lambda: self._img(it.src, ctx), w)
                if img is None:
                    continue
                out.append(
                    RBandImage(
                        image=img,
                        height_mm=self._number(it.height_mm, ctx, f"{w}.height_mm", minimum=1),
                        **common,
                    )
                )
            elif it.type == "spacer":
                out.append(RBandSpacer(**common))
            else:
                out.append(
                    RBandFlex(
                        direction=it.direction,
                        justify=it.justify,
                        align=it.align,
                        gap=it.gap,
                        items=self._band_items(it.items, ctx, w, color, size),
                        **common,
                    )
                )
        return out

    def _background(self, spec: S.Background | str | None, ctx: Ctx) -> RBackground | None:
        if spec is None:
            return None
        if isinstance(spec, str):
            spec = S.Background(image=spec)
        img = self._img(spec.image, ctx)
        opacity = self._number(spec.opacity, ctx, "background.opacity", minimum=0, maximum=1)
        if img is not None:
            img = with_opacity(img, opacity)
        color = self.ev.text(spec.color, ctx) or None
        if img is None and not color:
            return None
        return RBackground(image=img, color=color, fit=spec.fit)

    def _page_background(self, page: S.Page, ctx: Ctx, doc_bg: RBackground | None) -> RBackground | None:
        if page.background is False:
            return None
        if page.background is None or page.background is True:
            spec = self.tpl.background
            if page.layout == "cover" and not (isinstance(spec, S.Background) and spec.include_cover):
                return None
            return doc_bg
        return self._background(page.background, ctx)

    def _rows(self, source: Any, ctx: Ctx, what: str) -> list[Any]:
        rows = self.ev.expr(source, ctx) if isinstance(source, str) else source
        if rows is None:
            self.warnings.append(f"{what}: 데이터가 비어 있음 ({source!r})")
            return []
        if isinstance(rows, dict):
            rows = [{"key": k, "value": v} for k, v in rows.items()]
        if not isinstance(rows, (list, tuple)):
            raise ResolveError(f"{what}: 리스트가 아님 ({type(rows).__name__})")
        return list(rows)

    def _items(self, source: Any, ctx: Ctx, model: type) -> list[Any]:
        """metrics/kv 처럼 '항목 리스트'를 받는 필드: 표현식이든 YAML 리스트든 지원."""
        from_data = isinstance(source, str)
        raw = self.ev.expr(source, ctx) if from_data else source
        out = []
        if raw is not None and (isinstance(raw, (str, dict)) or not isinstance(raw, Iterable)):
            raise ResolveError("items must resolve to a list")
        for it in raw or []:
            # 템플릿(YAML)에 적은 항목만 표현식을 평가한다. 데이터에서 온 값은 그대로 쓴다
            # (데이터 안의 "{{ }}" 가 실행되지 않도록).
            if not from_data:
                it = {k: self.ev.value(v, ctx) for k, v in it.model_dump(exclude_unset=True).items()}
            out.append(model.model_validate(it))
        return out

    # ---- 블록별
    def _heading(self, b: S.HeadingBlock, ctx: Ctx) -> RHeading:
        return RHeading(text=self.ev.text(b.text, ctx) or "", level=b.level)

    def _link(self, b: S.LinkBlock, ctx: Ctx) -> RLink:
        target = (self.ev.text(b.target, ctx) or "").strip()
        text = self.ev.text(b.text, ctx) or target
        if target.startswith("#") and len(target) > 1:
            return RLink(text=text, target=target)
        parsed = urlsplit(target)
        if parsed.scheme in ("https", "http") and parsed.hostname:
            return RLink(text=text, target=target, url=target)
        raise ResolveError("링크 대상은 #페이지-id 또는 http://·https:// 주소여야 합니다.")

    def _text(self, b: S.TextBlock, ctx: Ctx) -> RText | None:
        text = self.ev.text(b.text, ctx) or ""
        if not text.strip():
            return None
        return RText(paragraphs=parse_rich_text(text), align=b.align, size=b.size, tone=b.tone)

    def _metrics(self, b: S.MetricsBlock, ctx: Ctx) -> RMetrics:
        from_data = isinstance(b.items, str)
        items = []
        for m in self._items(b.items, ctx, S.Metric):
            label = self._tr_label(str(m.label)) if from_data else str(m.label)
            fmt = self._tr_format(m.format) if from_data else m.format
            delta_fmt = self._tr_format(m.delta_format) if from_data else m.delta_format
            delta_label = self._tr_label(m.delta_label) if from_data else m.delta_label
            note = (self._tr_label(str(m.note)) if from_data else str(m.note)) if m.note is not None else None
            delta_n = to_number(m.delta)
            sentiment = 0
            if delta_n:
                sentiment = (1 if delta_n > 0 else -1) * (1 if m.good == "up" else -1)
            items.append(
                RMetric(
                    label=label or "",
                    value=format_value(m.value, fmt),
                    delta=None if m.delta is None else format_value(m.delta, delta_fmt),
                    delta_label=delta_label,
                    sentiment=sentiment,
                    note=note,
                    value_cell=RCell(m.value, fmt),
                    delta_cell=RCell(m.delta, delta_fmt),
                )
            )
        return RMetrics(items=items, columns=b.columns or min(max(len(items), 1), 4))

    def _table(self, b: S.TableBlock, ctx: Ctx) -> RTable:
        rows = self._rows(b.data, ctx, "table")
        if b.sort_by:
            key, desc = b.sort_by.lstrip("-"), b.sort_by.startswith("-")

            def sort_key(r: Any) -> tuple[int, Any]:
                v = get_field(r, key, strict=self.ev.strict)
                n = to_number(v)
                return (0, n) if n is not None else (1, str(v))

            present = [r for r in rows if get_field(r, key, strict=self.ev.strict) is not None]
            missing = [r for r in rows if get_field(r, key, strict=self.ev.strict) is None]  # 값 없는 행은 항상 뒤로
            rows = sorted(present, key=sort_key, reverse=desc) + missing
        if b.max_rows:
            rows = rows[: b.max_rows]

        cols = b.columns
        if not cols:
            keys = list(rows[0].keys()) if rows and isinstance(rows[0], dict) else []
            cols = [S.Column(field=k) for k in keys] or [S.Column(label="")]  # 데이터·컬럼 모두 없을 때

        def cell_raw(row: Any, c: S.Column) -> Any:
            if c.value:
                return self.ev.value(c.value, {**ctx, "row": row})
            return get_field(row, c.field, strict=self.ev.strict and bool(b.columns)) if c.field else None

        raw = [[cell_raw(r, c) for c in cols] for r in rows]
        fmts = [self.ev.text(c.format, ctx) for c in cols]  # 컴포넌트에서 "{{ unit }}" 처럼 넘길 수 있게
        body = [[format_value(v, f) for v, f in zip(rr, fmts)] for rr in raw]

        aligns = []
        for j, c in enumerate(cols):
            if c.align:
                aligns.append(c.align)
            else:
                sample = next((rr[j] for rr in raw if rr[j] is not None), None)
                aligns.append(
                    "right" if isinstance(sample, (int, float)) and not isinstance(sample, bool) else "left"
                )

        total = None
        total_cells = None
        if b.total:
            total = []
            total_cells = [None] * len(cols)
            for j, c in enumerate(cols):
                if j == 0:
                    total.append(self.ev.text(b.total.label, ctx) or "")
                elif c.field and c.field in b.total.sum:
                    s = sum(to_number(rr[j]) or 0 for rr in raw)
                    total.append(format_value(s, fmts[j]))
                    total_cells[j] = RCell(s, fmts[j])
                else:
                    total.append("")

        widths = [c.width for c in cols]
        return RTable(
            title=self.ev.text(b.title, ctx),
            header=[self.ev.text(c.label, ctx) or c.field or "" for c in cols],
            rows=body,
            aligns=aligns,
            col_widths=widths if all(w for w in widths) else None,
            total=total,
            striped=b.striped,
            cells=[[RCell(v, fmt) for v, fmt in zip(rr, fmts)] for rr in raw],
            total_cells=total_cells,
        )

    def _chart(self, b: S.ChartBlock, ctx: Ctx) -> RChart:
        rows = self._rows(b.data, ctx, "chart")
        cats = [self._tr_label(format_value(get_field(r, b.x, strict=self.ev.strict), None, null="")) or "" for r in rows]
        series = [
            RSeries(
                label=self.ev.text(s.label, ctx) or s.field,
                values=[to_number(get_field(r, s.field, strict=self.ev.strict)) for r in rows],
                color=s.color or self.theme.series_color(i),
            )
            for i, s in enumerate(b.series)
        ]
        is_pie = b.chart in ("pie", "donut")
        if is_pie and len(series) != 1:
            raise ResolveError("pie/donut 차트는 series 가 1개여야 함")
        legend = b.legend if b.legend is not None else (is_pie or len(series) > 1)
        return RChart(
            chart=b.chart,
            title=self.ev.text(b.title, ctx),
            categories=cats,
            series=series,
            point_colors=[self.theme.series_color(i) for i in range(len(cats))] if is_pie else [],
            height=b.height,
            value_format=self.ev.text(b.value_format, ctx),
            show_values=b.show_values,
            legend=legend,
            transparent_background=b.transparent_background,
        )

    def _image(self, b: S.ImageBlock, ctx: Ctx) -> RImage | None:
        try:
            img = self._img(b.src, ctx)
        except ImageError as e:
            if self.ev.strict:
                raise
            self.warnings.append(str(e))
            return None
        if img is None:
            self.warnings.append(f"이미지 소스가 비어 있음: {b.src!r}")
            return None
        return RImage(
            image=img,
            caption=self.ev.text(b.caption, ctx),
            height=b.height,
            align=b.align,
            fit=b.fit,
            border=b.border,
        )

    def _kv(self, b: S.KVBlock, ctx: Ctx) -> RKV:
        items = self._items(b.items, ctx, S.KVItem)
        return RKV(
            items=[(str(it.label), format_value(it.value, it.format)) for it in items],
            columns=b.columns,
            value_cells=[RCell(it.value, it.format) for it in items],
        )

    def _spacer(self, b: S.SpacerBlock, ctx: Ctx) -> RSpacer:
        return RSpacer(size=b.size)

    def _divider(self, b: S.DividerBlock, ctx: Ctx) -> RDivider:
        return RDivider()
