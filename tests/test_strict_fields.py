import pytest

from reportkit import Report, ResolveError


@pytest.mark.parametrize("block", [
    "{type: table, data: rows, columns: [{field: typo}]}",
    "{type: chart, data: rows, chart: bar, x: name, series: [{field: typo}]}",
    """{type: text, text: "{{ rows | sum_by('typo') }}"}""",
    """{type: text, text: "{{ rows | pluck('typo') }}"}""",
])
def test_missing_fields(tmp_path, block):
    path = tmp_path / "report.yaml"
    path.write_text("report: {title: Example}\npages:\n- id: p\n  blocks:\n  - " + block)
    rep = Report.load(path)
    rep.build({"rows": [{"name": "a"}]})
    with pytest.raises(ResolveError, match="typo"):
        rep.build({"rows": [{"name": "a"}]}, strict=True)
    rep.build({"rows": [{"name": "a", "typo": None}]}, strict=True)


def test_repeat_errors(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text("report: {title: Example}\npages:\n- id: p\n  repeat: {over: rows, as: r}\n- id: p-1")
    rep = Report.load(path)
    for value in (1, "abc", {"a": 1}, [1]):
        with pytest.raises(ResolveError, match="p"):
            rep.build({"rows": value})
