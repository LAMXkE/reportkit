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


def _allow_include(schema: dict[str, Any]) -> dict[str, Any]:
    """pages / blocks 리스트에 {include: ...} 항목도 허용하도록 고친다."""
    defs = schema.get("$defs", {})
    targets = [schema] + list(defs.values())
    for node in targets:
        for key in ("pages", "blocks"):
            prop = node.get("properties", {}).get(key)
            if prop and prop.get("type") == "array" and "items" in prop:
                prop["items"] = {"anyOf": [prop["items"], _INCLUDE]}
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
