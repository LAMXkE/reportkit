import json

import pytest

from reportkit.cli import main
from reportkit.expr import Evaluator, extract_spec_vars
from reportkit.inputs import parse_data


@pytest.mark.parametrize("bad", ['{"x":{"a":1,"a":2}}', '{"x":NaN}', '{"x":1e999}', 'null'])
def test_bad_json(bad):
    with pytest.raises(ValueError):
        parse_data(bad)


def test_input_discovery(tmp_path, capsys):
    path = tmp_path / "r.yaml"
    path.write_text("""report: {title: "{{ company }}"}
pages:
- id: details
  repeat: {over: regions, as: r}
  with: {rows: "{{ r.items }}", first: "{{ rows[0] }}"}
  when: first.active
  blocks:
  - {type: table, data: rows, columns: [{value: "{{ row.qty * factor }}"}]}
  - {type: kv, items: labels}
""")
    data = tmp_path / "data.json"
    data.write_text('{"regions":[{"items":[{"qty":1},{"qty":null},{}]}]}', encoding="utf-8-sig")
    assert main(["inspect", str(path), "-d", str(data)]) == 0
    view = json.loads(capsys.readouterr().out)
    assert set(view["references"]) == {"company", "regions", "factor", "labels"}
    assert view["data_fields"]['data["regions"][]["items"][]["qty"]'] == {"integer": 1, "null": 1}
    assert Evaluator(True).expr("data.regions[0].items[0].qty", {"data": parse_data(data.read_bytes())}) == 1
    assert extract_spec_vars({"type": "chart", "data": "sales.monthly"}, include_sources=True) == ["sales"]


def test_missing_dict_key():
    assert Evaluator(True).expr('data["items"] is defined', {"data": {}}) is False


def test_schema_nested_includes_and_items():
    import jsonschema
    from pydantic import ValidationError

    from reportkit.schema import Page
    from reportkit.schema_export import build_schemas

    schema = build_schemas()["page.schema.json"]
    page = {"id": "p", "blocks": [{"type": "flex", "items": [{"include": "cards.yaml"}]}]}
    jsonschema.validate(page, schema)
    for block in [
        {"type": "metrics", "items": [{"label": "ok", "vale": 1}]},
        {"type": "kv", "items": {"label": "ok"}},
        {"type": "chart", "chart": "bar", "x": "name", "data": "rows", "series": []},
        {"type": "table", "data": "rows", "max_rows": -1},
    ]:
        page["blocks"] = [block]
        with pytest.raises(ValidationError):
            Page.model_validate(page)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(page, schema)


def test_source_edits(tmp_path, capsys):
    root = tmp_path / "report.yaml"
    root.write_bytes(b'report: {title: Demo}\r\npages:\r\n- id: p\r\n  title: Before # keep\r\n')
    data = tmp_path / "data.json"
    data.write_bytes(b'{"a/b": [10, 20]}')
    changes = tmp_path / "changes.json"
    assert main(["inspect", str(root), "-d", str(data)]) == 0
    files = json.loads(capsys.readouterr().out)["files"]
    for target, pointer, value in [(root, "/pages/@p/title", "yes"), (data, "/a~1b/1", 30)]:
        changes.write_text(json.dumps({pointer: value}))
        args = ["patch", str(root), "-d", str(data), "--target", target.name,
                "--sha256", files[target.name], "--set-file", str(changes)]
        before = target.read_bytes()
        assert main(args) == 0 and target.read_bytes() == before
        assert main([*args, "--write"]) == 0
    assert b'title: "yes" # keep\r\n' in root.read_bytes()
    assert data.read_bytes() == b'{"a/b": [10, 30]}'


def test_ambiguous_edits():
    from reportkit.changes import replace_values

    for source, changes in [
        (b"[{id: a}, {id: a}]", {"/@a/id": "z"}),
        (b"[{id: a}]", {"/@a/id": "z", "/0/id": "x"}),
        (b"a: &v 1\nb: *v", {"/a": 2}),
        (b"a: 1", {"/b": 2}),
    ]:
        with pytest.raises(ValueError):
            replace_values(source, changes)
