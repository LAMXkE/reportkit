"""Local template editor backed by the same resolver and renderer as the CLI."""

from __future__ import annotations

import json
import re
import secrets
import webbrowser
from copy import deepcopy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

import yaml
from pydantic import TypeAdapter

from . import FORMATS, Report
from .editor_includes import Include, Origin, expand_list, include_name, retain_includes
from .expr import Evaluator, ExpressionError, extract_spec_vars
from .ir import Document
from .layout import parse_size
from .loader import IncludeTrace, expand_template_source, merge_include_override, read_yaml, validate_template
from .proof import Proof
from .renderers.html import HtmlRenderer
from .schema import Block, KVItem, Metric, Page
from .theme import load_theme

ASSETS = Path(__file__).with_name("editor_assets")
PAGE_FIELDS = {"title", "subtitle", "header", "layout", "background", "toc_depth", "parent", "with"}
_RESERVED_PROP_NAMES = frozenset({"loop", "item", "page", "pages", "i18n", "report", "data", "format", "fmt"})
_COMPONENT_NAME_RE = re.compile(r"^[A-Za-z0-9가-힣_-]+$")
_EDITOR_ONLY_KEYS = frozenset({"includeName", "includePath", "source", "edits"})
BLOCK_ADAPTER = TypeAdapter(Block)
BLOCK_SCHEMA = BLOCK_ADAPTER.json_schema(by_alias=True)
BLOCK_SCHEMA["$defs"].update(Metric=Metric.model_json_schema(), KVItem=KVItem.model_json_schema())
BLOCK_FIELDS = {
    kind: BLOCK_SCHEMA["$defs"][reference.rsplit("/", 1)[-1]]["properties"].keys() - {"type"}
    for kind, reference in BLOCK_SCHEMA["discriminator"]["mapping"].items()
}
SAMPLE_ROWS = [{"name": "항목 A", "value": 12}, {"name": "항목 B", "value": 24}]
BLOCK_DEFAULTS = {
    "heading": {"text": "제목"},
    "text": {"text": "내용을 입력하세요."},
    "link": {"text": "이동하기", "target": "https://example.com"},
    "metrics": {"items": [{"label": "지표", "value": 0}]},
    "table": {"data": SAMPLE_ROWS},
    "chart": {"chart": "bar", "data": SAMPLE_ROWS, "x": "name", "series": [{"field": "value"}]},
    "image": {"src": ""},
    "kv": {"items": [{"label": "항목", "value": "값"}]},
    "flex": {"items": [{"type": "text", "text": "내용을 입력하세요."}]},
    "spacer": {"size": 0.2},
    "divider": {},
}
ASSET_TYPES = {
    "": ("index.html", "text/html; charset=utf-8"),
    "editor.js": ("editor.js", "text/javascript; charset=utf-8"),
    "proof.js": ("proof.js", "text/javascript; charset=utf-8"),
    "block-options.js": ("block-options.js", "text/javascript; charset=utf-8"),
    "grid-dnd.js": ("grid-dnd.js", "text/javascript; charset=utf-8"),
    "editor.css": ("editor.css", "text/css; charset=utf-8"),
}
EDITOR_REVISION = 8


def _component_fallback_label(raw: Any, stem: str) -> str:
    if isinstance(raw, dict):
        for candidate in (
            raw.get("title"),
            raw.get("with", {}).get("title") if isinstance(raw.get("with"), dict) else None,
        ):
            if isinstance(candidate, str):
                text = candidate.strip()
                if text and "{{" not in text and "{%" not in text:
                    return text
    cleaned = re.sub(r"[_-]+", " ", stem).strip()
    return cleaned or stem


def _strip_editor_keys(spec: dict[str, Any], *, is_page: bool = False) -> dict[str, Any]:
    cleaned = {k: deepcopy(v) for k, v in spec.items() if k not in _EDITOR_ONLY_KEYS}
    if is_page and isinstance(cleaned.get("blocks"), list):
        cleaned["blocks"] = [
            _strip_editor_keys(b) if isinstance(b, dict) else b for b in cleaned["blocks"]
        ]
    if not is_page and cleaned.get("type") == "flex" and isinstance(cleaned.get("items"), list):
        cleaned["items"] = [
            _strip_editor_keys(it) if isinstance(it, dict) else it for it in cleaned["items"]
        ]
    return cleaned


def _extract_props(raw: Any) -> tuple[list[str], dict[str, Any]]:
    defaults: dict[str, Any] = {}
    props: list[str] = []
    seen: set[str] = set()

    if isinstance(raw, dict) and isinstance(raw.get("with"), dict):
        for k, v in raw["with"].items():
            if isinstance(k, str):
                defaults[k] = v
                if k not in seen:
                    seen.add(k)
                    props.append(k)

    target = {k: v for k, v in raw.items() if k != "with"} if isinstance(raw, dict) else raw
    for name in extract_spec_vars(target, reserved=_RESERVED_PROP_NAMES):
        if name not in seen:
            seen.add(name)
            props.append(name)

    return props, defaults


def _unexpanded_pages(entries: list, base_path: Path, stack: tuple[Path, ...] = ()) -> list[tuple[dict, Path]]:
    """Return each expanded page's unexpanded dict and the file path that owns its blocks."""
    result: list[tuple[dict, Path]] = []
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("include"), str):
            target = (base_path.parent / entry["include"]).resolve()
            if target in stack:
                continue
            loaded = read_yaml(target)
            if isinstance(loaded, dict):
                nested = (
                    _unexpanded_pages([loaded], target, stack + (target,))
                    if isinstance(loaded.get("include"), str)
                    else [(loaded, target)]
                )
            elif isinstance(loaded, list):
                nested = _unexpanded_pages(loaded, target, stack + (target,))
            else:
                continue
            for page, page_file in nested:
                result.append((entry, base_path) if "blocks" in entry else (page, page_file))
        elif isinstance(entry, dict):
            result.append((entry, base_path))
    return result


class Editor:
    def __init__(self, path: Path | None, data_path: Path | None, *, directory: Path | None = None):
        self.creating = path is None
        self.path = path.resolve() if path is not None else (directory or Path.cwd()).resolve() / "report.yaml"
        source = self._blank() if self.creating else read_yaml(self.path)
        if not isinstance(source, dict) or not isinstance(source.get("pages"), list):
            validate_template(source, self.path)
        self.trace: IncludeTrace = {}
        pages, self.page_origins = expand_list(source["pages"], self.path, trace=self.trace)
        self.source_settings = {k: v for k, v in source.items() if k != "pages"}
        settings = expand_template_source(self.source_settings, self.path)
        self.raw = {**settings, "pages": pages}
        self.template = validate_template(self.raw, self.path)
        unexpanded = _unexpanded_pages(source["pages"], self.path, (self.path,))
        self.block_origins = {
            page["id"]: self._block_origins_for(unexp.get("blocks", []), page_file)
            for page, (unexp, page_file) in zip(pages, unexpanded, strict=True)
        }
        self.theme = load_theme(self.template.theme or "default", self.path.parent)
        self.renderer = HtmlRenderer(editor_preview=True)
        self.data_path = data_path
        if self.data_path is None and not self.creating:
            adjacent = self.path.with_name("data.json")
            if adjacent.is_file():
                self.data_path = adjacent

    @staticmethod
    def _blank() -> dict:
        return {"report": {"title": "새 보고서"}, "pages": []}

    def state(self) -> dict[str, Any]:
        pages = [
            self._page_state(page, raw, origin, self.trace)
            for page, raw, origin in zip(self.template.pages, self.raw["pages"], self.page_origins, strict=True)
        ]
        report_settings = self.template.model_dump(mode="json", include={"header", "background"})
        data_snapshot = self._load_data_snapshot()
        report = Report(self.template, self.path.parent, self.theme)
        records = self._scan_components()
        components = [item for item, _ in records]
        resolved_title, resolved_page_titles, resolved_page_subtitles = self._resolved_labels(
            report, data_snapshot, self.template.report.lang,
        )
        resolved_component_labels = self._resolved_component_labels(
            report, data_snapshot, self.template.report.lang, records=records,
        )
        return {
            "revision": EDITOR_REVISION,
            "filename": self.path.name,
            "creating": self.creating,
            "title": self.template.report.title,
            "resolvedTitle": resolved_title,
            "resolvedPageTitles": resolved_page_titles,
            "resolvedPageSubtitles": resolved_page_subtitles,
            "resolvedComponentLabels": resolved_component_labels,
            "blocks": BLOCK_DEFAULTS,
            "blockSchema": BLOCK_SCHEMA,
            "data": self.data_path.name if self.data_path else None,
            "dataSnapshot": data_snapshot,
            **report_settings,
            "pages": pages,
            "languages": list(self.template.translations) or [self.template.report.lang],
            "defaultLanguage": self.template.report.lang,
            "profiles": list(self.template.profiles),
            "formats": self.template.formats or FORMATS,
            "availableFormats": FORMATS,
            "components": components,
        }

    @staticmethod
    def _classify_component(expanded: Any) -> tuple[str, str | None] | None:
        try:
            if isinstance(expanded, dict):
                if "type" in expanded:
                    block = BLOCK_ADAPTER.validate_python(expanded)
                    return "block", block.type
                if "id" in expanded:
                    Page.model_validate(expanded)
                    return "page", None
            elif isinstance(expanded, list) and expanded and all(isinstance(it, dict) for it in expanded):
                if all("type" in it for it in expanded):
                    blocks = [BLOCK_ADAPTER.validate_python(it) for it in expanded]
                    return "block", blocks[0].type if len(blocks) == 1 else "group"
                if all("id" in it for it in expanded):
                    for it in expanded:
                        Page.model_validate(it)
                    return "page", None
        except (ValueError, TypeError):
            return None
        return None

    def _scan_components(self) -> list[tuple[dict[str, Any], Any]]:
        base = self.path.parent.resolve()
        self_resolved = self.path.resolve()
        seen_paths: set[Path] = set()
        found: list[tuple[dict[str, Any], Any]] = []
        for folder_name in ("components", "pages"):
            folder = base / folder_name
            if not folder.is_dir():
                continue
            candidates = sorted(
                p for p in folder.rglob("*")
                if p.suffix.lower() in (".yaml", ".yml") and p.is_file()
            )
            for path in candidates:
                resolved = path.resolve()
                if resolved in seen_paths or resolved == self_resolved:
                    continue
                if not resolved.is_relative_to(base):
                    continue
                seen_paths.add(resolved)
                try:
                    raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
                    expanded = expand_template_source(raw, resolved)
                except (OSError, UnicodeError, yaml.YAMLError, ValueError):
                    continue
                info = self._classify_component(expanded)
                if info is None:
                    continue
                kind, block_type = info
                props, defaults = _extract_props(raw)
                item = {
                    "name": resolved.stem,
                    "label": _component_fallback_label(raw, resolved.stem),
                    "path": resolved.relative_to(base).as_posix(),
                    "kind": kind,
                    "blockType": block_type,
                    "props": props,
                    "defaults": defaults,
                }
                found.append((item, raw))
        found.sort(key=lambda pair: (pair[0]["kind"], pair[0]["path"]))
        return found

    def _discover_components(self) -> list[dict[str, Any]]:
        return [item for item, _ in self._scan_components()]

    def create_component(self, request: dict) -> dict[str, Any]:
        name = str(request.get("name") or "").strip()
        if not _COMPONENT_NAME_RE.fullmatch(name):
            raise ValueError("컴포넌트 이름은 영문, 숫자, 한글, '-', '_'만 사용할 수 있습니다.")
        kind = request.get("kind") or ("page" if "page" in request and "block" not in request else "block")
        if kind not in ("block", "page"):
            raise ValueError("컴포넌트 종류는 'block' 또는 'page'여야 합니다.")

        if kind == "block":
            payload = request.get("block")
            if not isinstance(payload, dict):
                raise ValueError("컴포넌트로 저장할 블록 정보가 필요합니다.")
            cleaned = _strip_editor_keys(payload, is_page=False)
            BLOCK_ADAPTER.validate_python(cleaned)
            folder = self.path.parent / "components"
        else:
            payload = request.get("page")
            if not isinstance(payload, dict):
                raise ValueError("컴포넌트로 저장할 페이지 정보가 필요합니다.")
            cleaned = _strip_editor_keys(payload, is_page=True)
            Page.model_validate(cleaned)
            folder = self.path.parent / "pages"

        base = self.path.parent.resolve()
        target = (folder / f"{name}.yaml").resolve()
        if not target.is_relative_to(base) or target.is_reserved():
            raise ValueError("사용할 수 없는 컴포넌트 이름입니다.")
        folder.mkdir(parents=True, exist_ok=True)
        contents = yaml.safe_dump(cleaned, allow_unicode=True, sort_keys=False, width=100)
        try:
            with target.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(contents)
        except FileExistsError as exc:
            raise ValueError("이미 같은 이름의 컴포넌트가 있습니다.") from exc
        except OSError:
            target.unlink(missing_ok=True)
            raise

        components = self._discover_components()
        rel = target.relative_to(base).as_posix()
        created = next((c for c in components if c["path"] == rel), None)
        return {"component": created, "components": components}

    def _page_state(self, page: Page, raw: dict, origin: Origin, trace: IncludeTrace) -> dict:
        source = page.model_dump(
            mode="json",
            by_alias=True,
            exclude_unset=True,
            include=PAGE_FIELDS | {"id", "with_"},
        )
        path = include_name(origin)
        source["includeName"] = path
        source["includePath"] = str((self.path.parent / path).resolve()) if path else None
        source["blocks"] = [
            self._block_state(block, raw_block, trace)
            for block, raw_block in zip(page.blocks, raw.get("blocks", []), strict=True)
        ]
        return source

    def _block_state(self, block: Block, raw: dict, trace: IncludeTrace) -> dict:
        source = block.model_dump(mode="json", by_alias=True, exclude_unset=True)
        path = trace[id(raw)][1] if id(raw) in trace else None
        source["includeName"] = self._relative(path) if path else None
        source["includePath"] = str(path) if path else None
        return source

    def _load_data_snapshot(self) -> dict[str, Any]:
        if not self.data_path or not self.data_path.is_file():
            return {}
        try:
            data = json.loads(self.data_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _block_origins_for(self, entries: list, base_path: Path) -> list[Origin]:
        _, origins = expand_list(entries, base_path)
        if base_path.parent.resolve() == self.path.parent.resolve():
            return origins
        remapped: dict[Include, Include] = {}
        out: list[Origin] = []
        for origin in origins:
            if origin is None:
                out.append(None)
                continue
            group, index = origin
            if group not in remapped:
                target = (base_path.parent / group.entry["include"]).resolve()
                remapped[group] = Include({**group.entry, "include": self._relative(target)}, group.items)
            out.append((remapped[group], index))
        return out

    def _relative(self, path: Path) -> str:
        base = self.path.parent
        return path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path)

    def include(self, request: dict) -> dict:
        path = request["path"].strip()
        kind = request["kind"]
        if not path:
            raise ValueError("포함할 YAML 파일 경로를 입력하세요.")
        if kind not in ("page", "block"):
            raise ValueError("페이지 또는 블록 YAML을 선택하세요.")
        trace: IncludeTrace = {}
        items, origins = expand_list([{"include": path}], self.path, trace=trace)
        if not items:
            raise ValueError("포함할 페이지 또는 블록이 없습니다.")
        if kind == "page":
            result = [
                self._page_state(Page.model_validate(item), item, origin, trace)
                for item, origin in zip(items, origins, strict=True)
            ]
        else:
            result = [self._block_state(BLOCK_ADAPTER.validate_python(item), item, trace) for item in items]
        return {"items": result}

    def _apply(self, request: dict) -> tuple[dict, list[Origin], list[list[Origin]]]:
        creating = self.creating or request.get("new") is True
        source = self._blank() if creating else self.raw
        # A list include can share one override between several pages.
        raw = {**source, "pages": [deepcopy(page) for page in source["pages"]]}
        if "background" in request:
            raw["background"] = request["background"]
        if "title" in request:
            raw["report"] = {**raw["report"], "title": request["title"]}
        if "structure" in request:
            page_refs, block_refs = self._structure(raw, request["structure"], creating=creating)
        else:
            page_refs = [] if creating else self.page_origins
            block_refs = [
                self.block_origins.get(page["id"]) or [None] * len(page.get("blocks", []))
                for page in raw["pages"]
            ]
        pages = {page["id"]: (idx, page) for idx, page in enumerate(raw["pages"])}
        for page_id, page_edit in request.get("edits", {}).items():
            page_idx, page = pages[page_id]
            page_origin = page_refs[page_idx]
            for field, value in page_edit.get("fields", {}).items():
                if field not in PAGE_FIELDS:
                    raise ValueError(f"수정할 수 없는 페이지 설정: {field}")
                if field == "parent" and (value is None or value == ""):
                    page.pop("parent", None)
                elif field == "with":
                    self._apply_with_override(page, value, page_origin, clear_empty=True)
                else:
                    page[field] = value
            page_block_refs = block_refs[page_idx]
            for index, block_edit in page_edit.get("blocks", {}).items():
                block_index = int(index)
                if block_index < 0:
                    raise ValueError("잘못된 블록 번호입니다.")
                block = page["blocks"][block_index]
                block_origin = page_block_refs[block_index] if block_index < len(page_block_refs) else None
                for field, value in block_edit.items():
                    if field not in BLOCK_FIELDS[block["type"]]:
                        raise ValueError(f"수정할 수 없는 블록 설정: {field}")
                    if field == "width":
                        parse_size(value)
                    if field == "with":
                        self._apply_with_override(block, value, block_origin)
                    elif value is None:
                        block.pop(field, None)
                    else:
                        block[field] = value
        return raw, page_refs, block_refs

    @staticmethod
    def _apply_with_override(target: dict, value: Any, origin: Origin, *, clear_empty: bool = False) -> None:
        base_with = (
            origin[0].items[origin[1]].get("with")
            if origin is not None and isinstance(origin[0].items[origin[1]].get("with"), dict)
            else None
        )
        if base_with is not None:
            if value is None or (clear_empty and value == {}):
                target["with"] = deepcopy(base_with)
            elif isinstance(value, dict):
                target["with"] = merge_include_override({"with": base_with}, {"with": value})["with"]
            else:
                target["with"] = value
            return
        if value is None or (clear_empty and value == {}):
            target.pop("with", None)
        else:
            target["with"] = value

    def _structure(
        self, raw: dict, structure: list[dict], *, creating: bool,
    ) -> tuple[list[Origin], list[list[Origin]]]:
        originals = {page["id"]: page for page in raw["pages"]}
        original_refs = {} if creating else dict(zip(originals, self.page_origins))
        imports = {}
        arranged = []
        page_refs = []
        block_refs = []

        def imported(ref: dict) -> tuple[dict, Origin]:
            path = ref["path"]
            key = (ref["group"], path)
            if key not in imports:
                entry = {"include": path}
                items, _ = expand_list([entry], self.path)
                imports[key] = Include(entry, items)
            group = imports[key]
            index = ref["index"]
            if not 0 <= index < len(group.items):
                raise ValueError(f"포함 파일의 항목 위치가 바뀌었습니다: {path}")
            return deepcopy(group.items[index]), (group, index)

        for spec in structure:
            page_id = spec["id"]
            if "include" in spec:
                page, origin = imported(spec["include"])
                if page["id"] != page_id:
                    raise ValueError(f"포함 파일의 페이지 ID가 바뀌었습니다: {page_id}")
                included_pages = _unexpanded_pages(
                    [{"include": spec["include"]["path"]}], self.path, (self.path,)
                )
                idx = spec["include"]["index"]
                if 0 <= idx < len(included_pages):
                    unexp_page, page_file = included_pages[idx]
                    original_blocks = self._block_origins_for(unexp_page.get("blocks", []), page_file)
                else:
                    original_blocks = []
            else:
                page, origin = originals.get(page_id, {"id": page_id}), original_refs.get(page_id)
                original_blocks = [] if creating else self.block_origins.get(page_id, [])
            blocks, refs = [], []
            for ref in spec["blocks"]:
                if isinstance(ref, dict):
                    block, block_origin = imported(ref)
                elif isinstance(ref, int):
                    block = deepcopy(page.get("blocks", [])[ref])
                    block_origin = original_blocks[ref] if 0 <= ref < len(original_blocks) else None
                else:
                    block, block_origin = {"type": ref, **deepcopy(BLOCK_DEFAULTS[ref])}, None
                blocks.append(block)
                refs.append(block_origin)
            if blocks or "blocks" in page:
                page["blocks"] = blocks
            arranged.append(page)
            page_refs.append(origin)
            block_refs.append(refs)
        raw["pages"] = arranged
        if "profiles" in raw:
            retained = {page["id"] for page in arranged} | {"*"}
            raw["profiles"] = {
                name: [member for member in members if member in retained]
                for name, members in raw["profiles"].items()
            }
        return page_refs, block_refs

    def _report(self, request: dict) -> tuple[Report, dict]:
        raw, _, _ = self._apply(request)
        template = validate_template(raw, self.path)
        creating = self.creating or request.get("new") is True
        theme = load_theme("default", self.path.parent) if creating and not self.creating else self.theme
        report = Report(template, self.path.parent, theme)
        data = json.loads(self.data_path.read_text(encoding="utf-8-sig")) if self.data_path else {}
        if not isinstance(data, dict):
            raise TypeError("데이터 JSON의 최상위 값은 객체여야 합니다.")
        if creating or "structure" in request:
            controls = data.get("_report") or {}
            if removed := set(controls.get("pages") or {}) - set(report.page_ids()):
                data["_report"] = {
                    **controls, "pages": {k: v for k, v in controls["pages"].items() if k not in removed},
                }
            if creating and controls.get("profile"):
                data["_report"] = {**data.get("_report", {}), "profile": None}
        return report, data

    @staticmethod
    def _eval_label_text(ev: Evaluator, source: str | None, ctx: dict[str, Any]) -> str | None:
        if source is None:
            return None
        try:
            result = ev.text(source, ctx)
        except (ExpressionError, ValueError, TypeError):
            return source
        if result is None or (not result.strip() and ("{{" in source or "{%" in source)):
            return source if ("{{" in source or "{%" in source) else None
        return result

    @staticmethod
    def _eval_strict_label(ev: Evaluator, source: Any, ctx: dict[str, Any]) -> str | None:
        if not isinstance(source, str):
            return None
        text = source.strip()
        if not text:
            return None
        if "{{" not in text and "{%" not in text:
            return text
        try:
            result = ev.text(text, ctx)
        except (ExpressionError, ValueError, TypeError):
            return None
        if not isinstance(result, str):
            return None
        cleaned = result.strip()
        if not cleaned or "{{" in cleaned or "{%" in cleaned:
            return None
        return cleaned

    @staticmethod
    def _build_label_context(report: Report, data: dict[str, Any], lang: str | None) -> dict[str, Any]:
        default_lang = report.template.report.lang
        resolved_lang = default_lang if lang is None else lang
        translations = deepcopy(report._translations.get(resolved_lang))

        raw_data = dict(data or {})
        raw_data.pop("_report", None)
        ctx: dict[str, Any] = {**raw_data, "data": raw_data, "format": None}
        if translations is not None:
            ctx["i18n"] = translations
        return ctx

    def _resolved_labels(
        self, report: Report, data: dict[str, Any], lang: str | None, *, doc: Document | None = None,
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        ctx = self._build_label_context(report, data, lang)

        ev = Evaluator(strict=False)
        meta = report.template.report
        resolved_title = self._eval_label_text(ev, meta.title, ctx) or meta.title
        ctx["report"] = {
            "id": meta.id,
            "title": resolved_title,
            "subtitle": self._eval_label_text(ev, meta.subtitle, ctx),
            "author": self._eval_label_text(ev, meta.author, ctx),
            "date": self._eval_label_text(ev, meta.date, ctx),
        }

        doc_titles: dict[str, str] = {}
        doc_subtitles: dict[str, str] = {}
        if doc is not None:
            for rp in doc.pages:
                if rp.source_id not in doc_titles and rp.title:
                    doc_titles[rp.source_id] = rp.title
                if rp.source_id not in doc_subtitles and rp.subtitle:
                    doc_subtitles[rp.source_id] = rp.subtitle

        page_titles: dict[str, str] = {}
        page_subtitles: dict[str, str] = {}
        for page in report.template.pages:
            pctx = dict(ctx)
            if page.repeat:
                try:
                    items = list(ev.expr(page.repeat.over, pctx) or [])
                except (ExpressionError, ValueError, TypeError):
                    items = []
                if items:
                    n = len(items)
                    pctx = {
                        **pctx,
                        page.repeat.as_: items[0],
                        "loop": {"index": 1, "index0": 0, "first": True, "last": n == 1, "length": n},
                    }
            for k, v in (page.with_ or {}).items():
                try:
                    pctx[k] = ev.value(v, pctx) if isinstance(v, str) else v
                except (ExpressionError, ValueError, TypeError):
                    pctx[k] = v

            if page.title is not None:
                title = doc_titles.get(page.id) or self._eval_label_text(ev, page.title, pctx)
                if title is not None:
                    page_titles[page.id] = title
            if page.subtitle is not None:
                subtitle = doc_subtitles.get(page.id) or self._eval_label_text(ev, page.subtitle, pctx)
                if subtitle is not None:
                    page_subtitles[page.id] = subtitle

        return resolved_title, page_titles, page_subtitles

    def _resolved_component_labels(
        self,
        report: Report,
        data: dict[str, Any],
        lang: str | None,
        *,
        records: list[tuple[dict[str, Any], Any]] | None = None,
    ) -> dict[str, str]:
        ctx = self._build_label_context(report, data, lang)
        ev = Evaluator(strict=True)
        meta = report.template.report
        ctx["report"] = {
            "id": meta.id,
            "title": self._eval_label_text(Evaluator(strict=False), meta.title, ctx) or meta.title,
            "subtitle": self._eval_label_text(Evaluator(strict=False), meta.subtitle, ctx),
            "author": self._eval_label_text(Evaluator(strict=False), meta.author, ctx),
            "date": self._eval_label_text(Evaluator(strict=False), meta.date, ctx),
        }
        i18n = ctx.get("i18n")
        i18n_components = i18n.get("components") if isinstance(i18n, dict) else None
        component_records = self._scan_components() if records is None else records
        resolved_labels: dict[str, str] = {}

        for comp, raw in component_records:
            path = comp["path"]
            stem = comp["name"]
            fallback = comp["label"]

            catalog_entry = i18n_components.get(stem) if isinstance(i18n_components, dict) else None
            if isinstance(catalog_entry, dict):
                catalog_raw = catalog_entry.get("label") or catalog_entry.get("title")
            elif isinstance(catalog_entry, str):
                catalog_raw = catalog_entry
            else:
                catalog_raw = None
            from_catalog = self._eval_strict_label(ev, catalog_raw, ctx)
            if from_catalog is not None:
                resolved_labels[path] = from_catalog
                continue

            resolved_expr: str | None = None
            if isinstance(raw, dict):
                cctx = dict(ctx)
                if isinstance(raw.get("repeat"), dict):
                    over = raw["repeat"].get("over")
                    as_name = raw["repeat"].get("as") or "item"
                    if isinstance(over, str) and isinstance(as_name, str):
                        try:
                            items = list(ev.expr(over, cctx) or [])
                        except (ExpressionError, ValueError, TypeError):
                            items = []
                        if items:
                            n = len(items)
                            cctx = {
                                **cctx,
                                as_name: items[0],
                                "loop": {"index": 1, "index0": 0, "first": True, "last": n == 1, "length": n},
                            }
                with_dict = raw.get("with")
                if isinstance(with_dict, dict):
                    for k, v in with_dict.items():
                        if isinstance(k, str):
                            try:
                                cctx[k] = ev.value(v, cctx) if isinstance(v, str) else v
                            except (ExpressionError, ValueError, TypeError):
                                cctx[k] = v
                with_title = with_dict.get("title") if isinstance(with_dict, dict) else None
                for candidate in (raw.get("title"), with_title):
                    if isinstance(candidate, str) and ("{{" in candidate or "{%" in candidate):
                        resolved_expr = self._eval_strict_label(ev, candidate, cctx)
                        if resolved_expr is not None:
                            break
            resolved_labels[path] = resolved_expr if resolved_expr is not None else fallback

        return resolved_labels

    def preview(self, request: dict) -> dict:
        report, data = self._report(request)
        fmt = request.get("format")
        if fmt is None:
            fmt = "html" if "html" in report.allowed_formats else report.allowed_formats[0]
        report.check_format(fmt)
        doc = report.build(
            data, lang=request.get("lang"), profile=request.get("profile"), fmt=fmt, editor_preview=True,
        )
        resolved_title, resolved_page_titles, resolved_page_subtitles = self._resolved_labels(
            report, data, request.get("lang"), doc=doc,
        )
        resolved_component_labels = self._resolved_component_labels(
            report, data, request.get("lang"),
        )
        return {
            "markup": self.renderer.to_string(doc, slide_preview=fmt == "pptx"),
            "pages": [{"id": p.id, "source": p.source_id, "title": p.title} for p in doc.pages],
            "warnings": doc.warnings,
            "resolvedTitle": resolved_title,
            "resolvedPageTitles": resolved_page_titles,
            "resolvedPageSubtitles": resolved_page_subtitles,
            "resolvedComponentLabels": resolved_component_labels,
        }

    def export(self, request: dict, *, warnings: list[str] | None = None) -> tuple[bytes, str]:
        fmt = request["format"]
        if fmt != "all" and fmt not in FORMATS:
            raise ValueError(f"지원하지 않는 출력 형식: {fmt}")
        report, data = self._report(request)
        stem = self.path.stem
        with TemporaryDirectory(prefix="reportkit-export-") as directory:
            paths = report.render(
                data, formats=report.allowed_formats if fmt == "all" else (fmt,),
                out_dir=directory, name=stem, lang=request.get("lang"), profile=request.get("profile"),
            )
            if warnings is not None:
                warnings.extend(report.last_warnings or [])
            if fmt != "all":
                return paths[fmt].read_bytes(), paths[fmt].name
            stream = BytesIO()
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                for path in paths.values():
                    archive.write(path, arcname=path.name)
            return stream.getvalue(), f"{stem}.zip"

    def save(self, request: dict) -> dict:
        raw, page_refs, block_refs = self._apply(request)
        validate_template(raw, self.path)
        pages = []
        for page, refs, page_origin in zip(raw["pages"], block_refs, page_refs, strict=True):
            unchanged_blocks = (
                page_origin is not None
                and page.get("blocks") == page_origin[0].items[page_origin[1]].get("blocks")
            )
            if "blocks" in page and not unchanged_blocks:
                page = {**page, "blocks": retain_includes(page["blocks"], refs)}
            pages.append(page)
        retained = retain_includes(pages, page_refs)
        if expand_template_source(retained, self.path) != raw["pages"]:
            raise ValueError("포함된 YAML이 달라졌습니다. 파일을 다시 열거나 다시 포함한 뒤 저장하세요.")
        creating = self.creating or request.get("new") is True
        settings = {
            key: self.source_settings[key] if not creating and key in self.source_settings and value == self.raw[key]
            else value
            for key, value in raw.items() if key != "pages"
        }
        if expand_template_source(settings, self.path) != {k: v for k, v in raw.items() if k != "pages"}:
            raise ValueError("포함된 YAML이 달라졌습니다. 파일을 다시 열거나 다시 포함한 뒤 저장하세요.")
        contents = yaml.safe_dump({**settings, "pages": retained}, allow_unicode=True, sort_keys=False, width=100)
        if creating:
            name = request.get("filename", "report.yaml").strip()
            if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.ya?ml', name, re.IGNORECASE):
                raise ValueError("폴더 경로 없이 .yaml 또는 .yml 파일 이름을 입력하세요.")
            base = self.path.with_name(name)
            if base.is_reserved():
                raise ValueError("사용할 수 없는 파일 이름입니다.")
        else:
            base = self.path
        index = 1
        while True:
            suffix = ("" if creating else ".edited") + (f"-{index}" if index > 1 else "")
            path = base.with_name(f"{base.stem}{suffix}{base.suffix}")
            try:
                stream = path.open("x", encoding="utf-8", newline="\n")
            except FileExistsError:
                index += 1
                continue
            try:
                with stream:
                    stream.write(contents)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            return {"path": str(path), "filename": path.name}


def editor_server(editor: Editor, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    assets = {route: ((ASSETS / name).read_bytes(), kind) for route, (name, kind) in ASSET_TYPES.items()}
    token = secrets.token_urlsafe(24)
    lock = Lock()
    proof_lock = Lock()
    current: Proof | None = None

    def create_proof(request: dict) -> dict:
        nonlocal current
        if request.get("format") not in FORMATS:
            raise ValueError("미리보기 형식을 하나 선택하세요.")
        if not proof_lock.acquire(blocking=False):
            raise ValueError("다른 출력 미리보기를 만드는 중입니다. 잠시 후 다시 시도하세요.")
        try:
            warnings = []
            with lock:
                proof = Proof(*editor.export(request, warnings=warnings))
            result = proof.prepare()
            result["warnings"] = warnings
            current = proof
            return result
        finally:
            proof_lock.release()

    def proof_page(request: dict) -> dict:
        proof = current
        if not proof or request.get("token") != proof.token or not proof.pdf:
            raise ValueError("미리보기가 만료되었습니다. 다시 열어 주세요.")
        return proof.page(int(request["page"]))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _route(self) -> str | None:
            if self.headers.get("Host") == host and self.path.startswith(f"/{token}/"):
                return self.path[len(token) + 2:]
            self.send_error(HTTPStatus.NOT_FOUND)
            return None

        def _send(
            self, body: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK, *, filename: str | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            if filename:
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename, safe=""))
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; frame-src 'self'; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, value: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
            self._send(json.dumps(value, ensure_ascii=False).encode(), "application/json", status)

        def do_GET(self) -> None:
            route = self._route()
            if route is None:
                return
            if route == "state":
                self._json(editor.state())
            elif route.startswith("original/"):
                proof = current
                if proof and route == "original/" + proof.token:
                    self._send(proof.original, "application/octet-stream", filename=proof.filename)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            elif route in assets:
                self._send(*assets[route])
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            route = self._route()
            if route is None:
                return
            if self.headers.get("Origin") != f"http://{host}":
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            action = {
                "preview": editor.preview,
                "proof": create_proof,
                "proof-page": proof_page,
                "save": editor.save,
                "include": editor.include,
                "export": editor.export,
                "create-component": editor.create_component,
            }.get(route)
            if action is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 16_000_000:
                    raise ValueError("편집 요청의 형식 또는 크기가 올바르지 않습니다.")
                request = json.loads(self.rfile.read(size))
                if route in ("proof", "proof-page"):
                    result = action(request)
                else:
                    with lock:
                        result = action(request)
            except (ValueError, OSError, KeyError, IndexError, TypeError, AttributeError, RuntimeError,
                    ZeroDivisionError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            if route == "export":
                body, filename = result
                self._send(body, "application/octet-stream", filename=filename)
            else:
                self._json(result)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    host = f"127.0.0.1:{server.server_port}"
    return server, f"http://{host}/{token}/"


def serve_editor(
    template: str | None = None, data: str | None = None, *, port: int = 0, open_browser: bool = True,
) -> None:
    editor = Editor(Path(template) if template else None, Path(data).resolve() if data else None)
    server, url = editor_server(editor, port)
    with server:
        print(f"편집기: {url}", flush=True)
        print("종료: Ctrl+C", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
