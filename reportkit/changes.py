"""Replace scalar source spans without reformatting the rest of a YAML or JSON file."""

import json
import re

import yaml


def _find(node, path):
    if not path.startswith("/") or re.search(r"~(?![01])", path):
        raise ValueError(f"Invalid pointer: {path}")
    for token in path[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        matches = []
        if isinstance(node, yaml.MappingNode):
            matches = [v for k, v in node.value if k.value == key]
        elif isinstance(node, yaml.SequenceNode):
            if key.startswith("@"):
                matches = [
                    item
                    for item in node.value
                    if isinstance(item, yaml.MappingNode)
                    and any(k.value == "id" and v.value == key[1:] for k, v in item.value)
                ]
            elif re.fullmatch("0|[1-9][0-9]*", key) and int(key) < len(node.value):
                matches = [node.value[int(key)]]
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous path: {path}")
        node = matches[0]
    return node


def replace_values(source: bytes, changes: dict) -> bytes:
    text = source.decode("utf-8")
    if not changes:
        raise ValueError("Empty change set")
    try:
        for token in yaml.scan(text, Loader=yaml.SafeLoader):
            if isinstance(token, (yaml.AnchorToken, yaml.AliasToken, yaml.TagToken)):
                raise ValueError("Use --candidate for anchors, aliases or explicit tags")
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise ValueError(str(exc)) from exc
    spans = {}
    for path, value in changes.items():
        node = _find(root, path)
        if not isinstance(node, yaml.ScalarNode) or isinstance(value, (list, dict)):
            raise ValueError(f"Expected scalar: {path}")
        start, end = node.start_mark.index, node.end_mark.index
        if start == end or start in spans or node.start_mark.line != node.end_mark.line:
            raise ValueError(f"Use a unique single-line value: {path}")
        spans[start] = end, json.dumps(value, ensure_ascii=False, allow_nan=False)
    for start in sorted(spans, reverse=True):
        end, replacement = spans[start]
        text = text[:start] + replacement + text[end:]
    return text.encode("utf-8")
