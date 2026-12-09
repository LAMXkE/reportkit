"""docs/ 의 YAML 예시가 실제 스키마와 맞는지 검사한다 (문서와 코드가 어긋나지 않도록)."""

import re
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter

from reportkit.schema import Band, Block, Page, Template
from reportkit.theme import Theme

DOCS = Path(__file__).resolve().parents[1] / "docs"
FENCE = re.compile(r"```yaml\n(.*?)```", re.S)
BLOCK = TypeAdapter(Block)


def snippets():
    out = []
    for md in sorted(DOCS.glob("*.md")):
        for i, m in enumerate(FENCE.finditer(md.read_text(encoding="utf-8"))):
            out.append(pytest.param(m.group(1), id=f"{md.stem}#{i + 1}"))
    return out


def _strip_includes(node):
    if isinstance(node, dict):
        return {k: _strip_includes(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_strip_includes(x) for x in node if not (isinstance(x, dict) and "include" in x)]
    return node


def _check(node):
    """스니펫 모양을 보고 맞는 모델로 검증. 판단할 수 없는 조각은 건너뛴다."""
    node = _strip_includes(node)
    if isinstance(node, dict) and all(v is None for v in node.values()):
        return  # 키 목록만 보여 주는 개요
    if isinstance(node, list):
        for item in node:
            if isinstance(item, dict) and "type" in item:
                BLOCK.validate_python(item)
            elif isinstance(item, dict) and "id" in item:
                Page.model_validate(item)
        return
    if not isinstance(node, dict):
        return
    if "pages" in node and "report" in node:
        if not any(isinstance(v, dict) and "include" in v for v in node.values()):
            Template.model_validate(node)
        return
    if "id" in node and ("blocks" in node or "layout" in node or "repeat" in node):
        Page.model_validate(node)
        return
    if "type" in node:
        BLOCK.validate_python(node)
        return
    if "extends" in node:
        Theme.model_validate({k: v for k, v in node.items() if k != "extends"})
        return
    for key in ("header", "footer"):
        if isinstance(node.get(key), dict) and "include" not in node[key]:  # 부품 include 는 파일 내용을 모름
            Band.model_validate(node[key])
    if isinstance(node.get("blocks"), list):
        _check(node["blocks"])
    if isinstance(node.get("pages"), list):
        _check([p for p in node["pages"] if "include" not in p])


@pytest.mark.parametrize("text", snippets())
def test_doc_yaml_snippets(text):
    if "..." in text:
        pytest.skip("생략(...)이 들어간 개요 스니펫")
    node = yaml.safe_load(text)
    _check(node)
