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
from .layout import parse_size
from .loader import IncludeTrace, expand_template_source, read_yaml, validate_template
from .renderers.html import HtmlRenderer
from .schema import Block, KVItem, Metric, Page
from .theme import load_theme

ASSETS = Path(__file__).with_name("editor_assets")
PAGE_FIELDS = {"title", "subtitle", "header", "layout", "background", "toc_depth"}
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
    "block-options.js": ("block-options.js", "text/javascript; charset=utf-8"),
    "editor.css": ("editor.css", "text/css; charset=utf-8"),
}
EDITOR_REVISION = 6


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
        self.block_origins = {
            item["id"]: expand_list(item.get("blocks", []), self.path)[1]
            for item in source["pages"] if "include" not in item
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
        return {
            "revision": EDITOR_REVISION,
            "filename": self.path.name,
            "creating": self.creating,
            "title": self.template.report.title,
            "blocks": BLOCK_DEFAULTS,
            "blockSchema": BLOCK_SCHEMA,
            "data": self.data_path.name if self.data_path else None,
            **report_settings,
            "pages": pages,
            "languages": list(self.template.translations) or [self.template.report.lang],
            "defaultLanguage": self.template.report.lang,
            "profiles": list(self.template.profiles),
            "formats": self.template.formats or FORMATS,
            "availableFormats": FORMATS,
        }

    def _page_state(self, page: Page, raw: dict, origin: Origin, trace: IncludeTrace) -> dict:
        source = page.model_dump(mode="json", exclude_unset=True, include=PAGE_FIELDS | {"id"})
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
        pages = {page["id"]: page for page in raw["pages"]}
        for page_id, page_edit in request.get("edits", {}).items():
            page = pages[page_id]
            for field, value in page_edit.get("fields", {}).items():
                if field not in PAGE_FIELDS:
                    raise ValueError(f"수정할 수 없는 페이지 설정: {field}")
                page[field] = value
            for index, block_edit in page_edit.get("blocks", {}).items():
                block_index = int(index)
                if block_index < 0:
                    raise ValueError("잘못된 블록 번호입니다.")
                block = page["blocks"][block_index]
                for field, value in block_edit.items():
                    if field not in BLOCK_FIELDS[block["type"]]:
                        raise ValueError(f"수정할 수 없는 블록 설정: {field}")
                    if field == "width":
                        parse_size(value)
                    if value is None:
                        block.pop(field, None)
                    else:
                        block[field] = value
        return raw, page_refs, block_refs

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

    def preview(self, request: dict) -> dict:
        report, data = self._report(request)
        fmt = "html" if "html" in report.allowed_formats else report.allowed_formats[0]
        doc = report.build(data, lang=request.get("lang"), profile=request.get("profile"), fmt=fmt)
        return {
            "markup": self.renderer.to_string(doc),
            "pages": [{"id": p.id, "source": p.source_id, "title": p.title} for p in doc.pages],
            "warnings": doc.warnings,
        }

    def export(self, request: dict) -> tuple[bytes, str]:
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
        for page, refs in zip(raw["pages"], block_refs):
            if "blocks" in page:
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
                "preview": editor.preview, "save": editor.save, "include": editor.include, "export": editor.export,
            }.get(route)
            if action is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 16_000_000:
                    raise ValueError("편집 요청의 형식 또는 크기가 올바르지 않습니다.")
                request = json.loads(self.rfile.read(size))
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
