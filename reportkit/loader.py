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

from contextvars import ContextVar
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError

from .schema import Template


class TemplateError(ValueError):
    pass


type TranslationCatalog = dict[str, str | TranslationCatalog]
type IncludeTrace = dict[int, tuple[dict, Path]]

_TRANSLATION_CATALOG = TypeAdapter(TranslationCatalog)


# Scope candidate files and the dependency snapshot to a single load.
_yaml_sources: ContextVar[dict[Path, bytes] | None] = ContextVar("yaml_sources", default=None)


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.tag == "tag:yaml.org,2002:merge":
                continue
            name = self.construct_object(key)
            if isinstance(name, (str, int, float, type(None))):
                if name in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"Duplicate key: {name}", key.start_mark
                    )
                seen.add(name)
        return super().construct_mapping(node, deep=deep)


def read_yaml(path: Path) -> Any:
    try:
        sources = _yaml_sources.get()
        path = path.resolve()
        if sources is None:
            content = path.read_bytes()
        else:
            if path not in sources:
                sources[path] = path.read_bytes()
            content = sources[path]
        return yaml.load(content.decode("utf-8"), Loader=_UniqueLoader)
    except FileNotFoundError as e:
        raise TemplateError(f"파일 없음: {path}") from e
    except yaml.YAMLError as e:
        raise TemplateError(f"YAML 문법 오류 ({path}): {e}") from e


def merge_include_override(item: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """include 덮어쓰기. with 는 통째로 바꾸지 않고 키 단위로 합친다 (컴포넌트 기본값 + 넘긴 값)."""
    merged = {**item, **overrides}
    if isinstance(item.get("with"), dict) and isinstance(overrides.get("with"), dict):
        merged["with"] = {**item["with"], **overrides["with"]}
    return merged


def _load_include(
    ref: str, base_dir: Path, stack: tuple[Path, ...], trace: IncludeTrace | None,
) -> tuple[Any, Path]:
    path = (base_dir / ref).resolve()
    if path in stack:
        raise TemplateError(f"include 순환 참조: {' -> '.join(map(str, stack + (path,)))}")
    return _expand(read_yaml(path), path.parent, stack + (path,), trace), path


def load_translations(tpl: Template, base_dir: Path) -> dict[str, TranslationCatalog]:
    if not tpl.translations:
        return {}
    if tpl.report.lang not in tpl.translations:
        raise TemplateError(f"기본 언어 '{tpl.report.lang}'가 translations에 없습니다")

    catalogs = {}
    for lang, filename in tpl.translations.items():
        path = (base_dir / filename).resolve()
        try:
            catalogs[lang] = _TRANSLATION_CATALOG.validate_python(read_yaml(path), strict=True)
        except (TemplateError, ValidationError, OSError, UnicodeError) as e:
            raise TemplateError(f"번역 파일 오류 ({lang}, {path}): {e}") from e
    return catalogs


def _expand(node: Any, base_dir: Path, stack: tuple[Path, ...], trace: IncludeTrace | None) -> Any:
    """{include: ...} 를 재귀적으로 펼친다.

    - 리스트 항목: 불러온 파일이 리스트면 그 항목들이 그 자리에 들어간다 (페이지·블록).
    - 일반 값(매핑): header: {include: parts/header.yaml, right: "..."} 처럼 파일 내용 + 덮어쓰기.
    """
    if isinstance(node, dict):
        if isinstance(node.get("include"), str):
            loaded, path = _load_include(node["include"], base_dir, stack, trace)
            if not isinstance(loaded, dict):
                raise TemplateError(f"include 한 파일이 매핑(키: 값)이 아님: {path}")
            overrides = {k: _expand(v, base_dir, stack, trace) for k, v in node.items() if k != "include"}
            return merge_include_override(loaded, overrides)
        return {k: _expand(v, base_dir, stack, trace) for k, v in node.items()}
    if not isinstance(node, list):
        return node

    out: list[Any] = []
    for item in node:
        if isinstance(item, dict) and isinstance(item.get("include"), str):
            loaded, path = _load_include(item["include"], base_dir, stack, trace)
            overrides = {k: _expand(v, base_dir, stack, trace) for k, v in item.items() if k != "include"}
            items = loaded if isinstance(loaded, list) else [loaded]
            for it in items:
                if not isinstance(it, dict):
                    out.append(it)
                    continue
                expanded = merge_include_override(it, overrides)
                if trace is not None:
                    origin = trace[id(it)][1] if id(it) in trace else path
                    trace[id(expanded)] = (expanded, origin)
                out.append(expanded)
        else:
            out.append(_expand(item, base_dir, stack, trace))
    return out


def read_template_source(path: Path) -> Any:
    return expand_template_source(read_yaml(path), path)


def expand_template_source(raw: Any, path: Path, *, trace: IncludeTrace | None = None) -> Any:
    return _expand(raw, path.parent, (path,), trace)


def validate_template(raw: Any, path: Path) -> Template:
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

    parent_map = {p.id: p.parent for p in tpl.pages}
    for p in tpl.pages:
        if p.parent is None:
            continue
        if p.parent == p.id:
            raise TemplateError(f"페이지 '{p.id}' 의 parent가 자기 자신입니다.")
        if p.parent not in parent_map:
            raise TemplateError(f"페이지 '{p.id}' 에 없는 parent 페이지 id: '{p.parent}'")
        seen = {p.id}
        cur: str | None = p.parent
        while cur is not None:
            if cur in seen:
                raise TemplateError(f"페이지 parent 순환 참조: '{p.id}'")
            seen.add(cur)
            cur = parent_map.get(cur)
    return tpl


def load_template(path: str | Path) -> tuple[Template, Path]:
    path = Path(path).resolve()
    return validate_template(read_template_source(path), path), path.parent
