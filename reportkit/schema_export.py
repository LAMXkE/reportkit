"""에디터 자동완성용 JSON Schema 내보내기.

VS Code 의 YAML 확장(redhat.vscode-yaml)은 파일 첫 줄의
    # yaml-language-server: $schema=schemas/report.schema.json
주석을 보고 자동완성·오류 표시를 해 준다. `reportkit schema` 가 이 파일들을 만든다.

pydantic 모델에서 생성하므로 schema.py 를 고치면 다시 내보내기만 하면 된다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schema import Page, Template
from .theme import Theme

_INCLUDE = {
    "type": "object",
    "required": ["include"],
    "properties": {
        "include": {"type": "string", "description": "다른 YAML 파일 포함 (이 파일 기준 상대 경로)"}
    },
    "additionalProperties": True,
}


def _refers_model(prop: dict[str, Any]) -> bool:
    if "$ref" in prop:
        return True
    return any("$ref" in alt for alt in prop.get("anyOf", []))


def _allow_include(schema: dict[str, Any]) -> dict[str, Any]:
    """{include: ...} 를 허용하도록 고친다.

    - pages / blocks 리스트 항목
    - 객체 값 (header, footer, background, page_setup 등): {include: 파일, ...덮어쓸 키}
    """
    defs = schema.get("$defs", {})
    targets = [schema] + list(defs.values())
    for node in targets:
        for key, prop in list(node.get("properties", {}).items()):
            if key in ("pages", "blocks", "items", "columns", "series"):
                for option in prop.get("anyOf", [prop]):
                    if option.get("type") == "array":
                        option["items"] = {"anyOf": [option["items"], _INCLUDE]}
            if _refers_model(prop):
                node["properties"][key] = {
                    "anyOf": [prop, _INCLUDE],
                    **{k: prop[k] for k in ("description", "default") if k in prop},
                }
    return schema


def build_schemas() -> dict[str, dict[str, Any]]:
    out = {
        "report.schema.json": _allow_include(Template.model_json_schema(by_alias=True)),
        "page.schema.json": _allow_include(Page.model_json_schema(by_alias=True)),
        "theme.schema.json": Theme.model_json_schema(by_alias=True),
    }
    # theme 파일은 extends 키를 추가로 가질 수 있다
    out["theme.schema.json"].setdefault("properties", {})["extends"] = {"type": "string"}
    out["theme.schema.json"]["additionalProperties"] = False
    for name, s in out.items():
        s["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        s["title"] = f"reportkit {name.split('.')[0]}"
    return out


def write_schemas(out_dir: str | Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, s in build_schemas().items():
        p = out_dir / name
        p.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        paths.append(p)
    return paths
