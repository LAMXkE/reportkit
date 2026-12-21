"""템플릿 표현식 평가.

템플릿 문자열 안의 `{{ ... }}` 는 Jinja2 샌드박스로 평가한다.

- 문자열 전체가 `{{ expr }}` 하나뿐이면 *원래 타입*(리스트, 숫자 등)을 그대로 돌려준다.
  -> `data: "{{ sales.monthly }}"` 가 리스트를 받을 수 있는 이유.
- 그 외에는 문자열로 렌더링한다. ("{{ company.name }} 월간 리포트")
- `data:`, `over:`, `when:` 같은 표현식 전용 필드는 중괄호 없이 `sales.monthly` 처럼 써도 된다.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from jinja2 import ChainableUndefined, StrictUndefined, TemplateError, Undefined, meta, nodes
from jinja2.sandbox import SandboxedEnvironment

from .formatting import format_value, to_number

_SINGLE_EXPR = re.compile(r"^\s*\{\{(?P<code>.*?)\}\}\s*$", re.S)


class ExpressionError(ValueError):
    pass


def _values(rows: Any, field: str, strict: bool):
    for index, row in enumerate(rows or [], 1):
        if strict and (not isinstance(row, dict) or field not in row):
            raise ExpressionError(f"Missing field: {field} (row {index})")
        yield (row or {}).get(field)


class _Environment(SandboxedEnvironment):
    def getitem(self, obj, argument):
        if isinstance(obj, dict) and isinstance(argument, str) and argument not in obj:
            return self.undefined(obj=obj, name=argument)
        return super().getitem(obj, argument)

    def getattr(self, obj, attribute):
        # JSON object keys take precedence over dict methods such as items.
        if isinstance(obj, dict) and attribute in obj:
            return obj[attribute]
        return super().getattr(obj, attribute)


def _make_env(*, strict: bool = False) -> SandboxedEnvironment:
    env = _Environment(
        undefined=StrictUndefined if strict else ChainableUndefined,
        autoescape=False,
    )
    env.filters.update(
        fmt=format_value,
        sum_by=lambda rows, field: sum(to_number(v) or 0 for v in _values(rows, field, strict)),
        pluck=lambda rows, field: list(_values(rows, field, strict)),
    )
    env.globals.update(fmt=format_value)
    return env


_PARSE_ENV = _make_env(strict=False)


def extract_template_vars(source: str, *, is_expr: bool = False) -> list[str]:
    """템플릿/표현식 문자열에서 선언되지 않은 외부 변수 이름을 등장 순서대로 추출한다."""
    if not isinstance(source, str):
        return []
    if "{{" not in source and "{%" not in source:
        if not is_expr:
            return []
        code = source.strip()
        if not code:
            return []
        template_src = f"{{{{ {code} }}}}"
    else:
        template_src = source
    try:
        ast = _PARSE_ENV.parse(template_src)
    except TemplateError:
        return []
    try:
        undeclared = meta.find_undeclared_variables(ast)
    except TemplateError:
        return []
    if not undeclared:
        return []
    ordered: list[str] = []
    seen: set[str] = set()
    for node in ast.find_all(nodes.Name):
        if node.name in undeclared and node.name not in seen:
            seen.add(node.name)
            ordered.append(node.name)
    ordered.extend(sorted(undeclared - seen))
    return ordered


def extract_spec_vars(
    spec: Any,
    *,
    reserved: Collection[str] = ("loop", "item", "page", "pages", "i18n", "report", "data", "format", "fmt"),
    skip_flex_items: bool = False,
    include_sources: bool = False,
) -> list[str]:
    """블록/페이지 스펙(dict/list)에서 참조하는 외부 변수 이름을 등장 순서대로 추출한다."""
    reserved_set = frozenset(reserved)
    found: list[str] = []
    seen: set[str] = set()

    def walk(node: Any, *, expr_key: bool = False, bound: frozenset[str] = frozenset()) -> None:
        if isinstance(node, str):
            for name in extract_template_vars(node, is_expr=expr_key):
                if name not in reserved_set and name not in bound and name not in seen:
                    seen.add(name)
                    found.append(name)
        elif isinstance(node, list):
            for item in node:
                walk(item, bound=bound)
        elif isinstance(node, dict):
            local = set(bound)
            if isinstance(node.get("repeat"), dict):
                as_name = node["repeat"].get("as") or "item"
                if isinstance(as_name, str):
                    local.add(as_name)
            bindings = node.get("with")
            if isinstance(bindings, dict):
                for key, value in bindings.items():
                    walk(value, bound=frozenset(local))
                    local.add(key)
            for k, v in node.items():
                if k == "with":
                    continue
                if skip_flex_items and k == "items" and node.get("type") == "flex":
                    continue
                source = (k == "data" and node.get("type") in ("table", "chart")) or (
                    k == "items" and node.get("type") in ("metrics", "kv")
                )
                if k == "when" or (include_sources and source):
                    if isinstance(v, str) or k != "data":
                        walk(v, expr_key=True, bound=frozenset(local))
                elif k == "repeat" and isinstance(v, dict):
                    for rk, rv in v.items():
                        walk(rv, expr_key=(rk == "over"), bound=bound)
                elif k == "columns" and node.get("type") == "table":
                    walk(v, bound=frozenset(local | {"row"}))
                else:
                    walk(v, bound=frozenset(local))

    walk(spec)
    return found


class Evaluator:
    def __init__(self, strict: bool = False):
        self.strict = strict
        self.env = _make_env(strict=strict)
        self._expr_cache: dict[str, Any] = {}
        self._tpl_cache: dict[str, Any] = {}

    # -- 공개 API -------------------------------------------------------
    def expr(self, source: Any, ctx: dict[str, Any]) -> Any:
        """표현식 전용 필드 평가. 중괄호는 있어도 없어도 된다."""
        if not isinstance(source, str):
            return source
        m = _SINGLE_EXPR.match(source)
        code = m.group("code") if m else source
        return self._eval(code, ctx)

    def value(self, source: Any, ctx: dict[str, Any]) -> Any:
        """일반 필드 평가. 단일 표현식이면 원 타입, 아니면 문자열."""
        if not isinstance(source, str) or ("{{" not in source and "{%" not in source):
            return source
        m = _SINGLE_EXPR.match(source)
        if m and "{{" not in m.group("code") and "}}" not in m.group("code"):
            return self._eval(m.group("code"), ctx)
        return self._render(source, ctx)

    def text(self, source: Any, ctx: dict[str, Any]) -> str | None:
        v = self.value(source, ctx)
        if v is None:
            return None
        return v if isinstance(v, str) else format_value(v)

    def truthy(self, source: Any, ctx: dict[str, Any]) -> bool:
        if source is None:
            return True
        if isinstance(source, bool):
            return source
        return bool(self.expr(source, ctx))

    # -- 내부 -----------------------------------------------------------
    def _eval(self, code: str, ctx: dict[str, Any]) -> Any:
        fn = self._expr_cache.get(code)
        try:
            if fn is None:
                fn = self.env.compile_expression(code.strip(), undefined_to_none=False)
                self._expr_cache[code] = fn
            result = fn(**ctx)
        except Exception as e:  # noqa: BLE001 - 사용자에게 위치와 함께 보여주기 위해 감싼다
            raise ExpressionError(f"표현식 오류 '{code.strip()}': {e}") from e
        if isinstance(result, Undefined):
            if self.strict:
                raise ExpressionError(f"'{code.strip()}' 값이 데이터에 없습니다")
            return None
        return result

    def _render(self, source: str, ctx: dict[str, Any]) -> str:
        tpl = self._tpl_cache.get(source)
        try:
            if tpl is None:
                tpl = self.env.from_string(source)
                self._tpl_cache[source] = tpl
            return tpl.render(**ctx)
        except Exception as e:  # noqa: BLE001
            raise ExpressionError(f"템플릿 오류 '{source}': {e}") from e
