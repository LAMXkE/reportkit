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
