"""Shared JSON input rules and value-free field discovery."""

import json
import math


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"중복 JSON 키: {key}")
        result[key] = value
    return result


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"유한한 수가 아닙니다: {text}")
    return value


def parse_data(source: bytes | str) -> dict:
    if isinstance(source, bytes):
        source = source.decode("utf-8-sig")
    data = json.loads(
        source.removeprefix("\ufeff"), object_pairs_hook=_unique, parse_float=_number, parse_constant=_number
    )
    if not isinstance(data, dict):
        raise ValueError("데이터 최상위 값은 JSON 객체여야 합니다.")
    return data


def describe_data(data):
    fields = {}
    names = {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
        dict: "object",
        list: "array",
        type(None): "null",
    }

    def visit(value, expression):
        counts = fields.setdefault(expression, {})
        kind = names[type(value)]
        counts[kind] = counts.get(kind, 0) + 1
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{expression}[{json.dumps(key, ensure_ascii=False)}]")
        elif isinstance(value, list):
            for child in value:
                visit(child, expression + "[]")

    visit(data, "data")
    return fields
