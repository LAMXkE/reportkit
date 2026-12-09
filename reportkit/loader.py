"""YAML 템플릿 로더.

`include` 로 페이지·블록을 파일 단위로 쪼갤 수 있다.

    pages:
      - include: pages/cover.yaml                 # 페이지 하나 또는 페이지 리스트
      - include: pages/appendix.yaml
        enabled: false                            # include 한 페이지의 키 덮어쓰기
    blocks:
      - include: blocks/disclaimer.yaml           # 블록도 동일
      - include: components/kpi_row.yaml          # 여러 블록 묶음(컴포넌트) + 변수 전달
        with: { src: "{{ region }}" }

include 경로는 그 include 를 적은 파일 기준 상대 경로다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .schema import Template


class TemplateError(ValueError):
    pass


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise TemplateError(f"파일 없음: {path}") from e
    except yaml.YAMLError as e:
        raise TemplateError(f"YAML 문법 오류 ({path}): {e}") from e


def _merge_override(item: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """include 덮어쓰기. with 는 통째로 바꾸지 않고 키 단위로 합친다 (컴포넌트 기본값 + 넘긴 값)."""
    merged = {**item, **overrides}
    if isinstance(item.get("with"), dict) and isinstance(overrides.get("with"), dict):
        merged["with"] = {**item["with"], **overrides["with"]}
    return merged


def _expand(node: Any, base_dir: Path, stack: tuple[Path, ...]) -> Any:
    """리스트 안의 {include: ...} 항목을 재귀적으로 펼친다."""
    if isinstance(node, dict):
        return {k: _expand(v, base_dir, stack) for k, v in node.items()}
    if not isinstance(node, list):
        return node

    out: list[Any] = []
    for item in node:
        if isinstance(item, dict) and "include" in item:
            path = (base_dir / item["include"]).resolve()
            if path in stack:
                raise TemplateError(f"include 순환 참조: {' -> '.join(map(str, stack + (path,)))}")
            loaded = _expand(_read_yaml(path), path.parent, stack + (path,))
            overrides = {k: v for k, v in item.items() if k != "include"}
            items = loaded if isinstance(loaded, list) else [loaded]
            for it in items:
                out.append(_merge_override(it, overrides) if isinstance(it, dict) else it)
        else:
            out.append(_expand(item, base_dir, stack))
    return out


def load_template(path: str | Path) -> tuple[Template, Path]:
    path = Path(path).resolve()
    raw = _expand(_read_yaml(path), path.parent, (path,))
    try:
        tpl = Template.model_validate(raw)
    except Exception as e:
        raise TemplateError(f"템플릿 검증 실패 ({path}):\n{e}") from e

    ids = [p.id for p in tpl.pages]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise TemplateError(f"페이지 id 중복: {sorted(dup)}")
    for name, members in tpl.profiles.items():
        unknown = [m for m in members if m != "*" and m not in ids]
        if unknown:
            raise TemplateError(f"프로필 '{name}' 에 없는 페이지 id: {unknown}")
    return tpl, path.parent
