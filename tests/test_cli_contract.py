import json
import sys
from pathlib import Path

import pytest

from reportkit import Report
from reportkit.cli import main

ROOT = Path(__file__).resolve().parents[1] / "reportkit" / "starter"
TEMPLATE = str(ROOT / "report.yaml")
DATA = str(ROOT / "data.json")


def test_json_preflight_and_render(capsys, tmp_path):
    for command in ("validate", "pages", "render"):
        args = [command, TEMPLATE, "-d", DATA, "--strict", "--json", "-f", "html"]
        if command == "render":
            args.extend(["-o", str(tmp_path)])
        assert main(args) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["ok"]
        if command == "validate":
            expected = result["checks"][0]["pages"]
        elif command == "pages":
            assert [page["id"] for page in result["pages"]] == expected
        else:
            assert Path(result["files"]["html"]).is_file()


@pytest.mark.parametrize("args", [["-f", ","], ["--on", "cover", "--off", "cover"], ["-f"]])
def test_bad_arguments(capsys, args):
    assert main(["render", TEMPLATE, "--json", *args]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["message"]


def test_invalid_control_data(capsys, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"_report":"oops"}', encoding="utf-8")
    assert main(["validate", TEMPLATE, "-d", str(path), "--json"]) == 2
    assert "_report" in json.loads(capsys.readouterr().out)["error"]["message"]


def test_single_format(tmp_path):
    assert Report.load(TEMPLATE).render(DATA, formats="html", out_dir=tmp_path)["html"].exists()


def test_agent_roundtrip(tmp_path, capsys):
    def run(*args, code=0):
        assert main([*map(str, args), "--json"]) == code
        result = json.loads(capsys.readouterr().out)
        assert result["ok"] == (code == 0)
        return result

    folder = tmp_path / "new"
    init = run("init", folder)
    run("init", folder, code=2)
    assert len(run("schema", "-o", folder / "schemas")["files"]) == 3
    root = init["template"]
    view = run("inspect", root)
    name = "pages/summary.yaml"
    assert view["outline"][1]["file"] == name
    assert view["outline"][1]["children"][1]["type"] == "chart"
    original = (folder / name).read_bytes()
    candidate = tmp_path / "draft.yaml"
    args = ["patch", root, "--target", name, "--sha256", view["files"][name],
            "--candidate", candidate, "-d", init["data"], "--strict"]
    candidate.write_bytes(original.replace(b"x: name", b"x: typo"))
    assert "typo" in run(*args, "--write", code=2)["error"]["message"]
    candidate.write_bytes(original.replace(b"chart: bar", b"chart: line"))
    preview = run(*args)
    assert not preview["written"] and len(preview["checks"]) == 6
    assert "+    chart: line" in preview["diff"]
    assert (folder / name).read_bytes() == original
    assert run(*args, "--write")["written"]
    assert (folder / name).read_bytes() == candidate.read_bytes()
    assert "include:" in Path(root).read_text(encoding="utf8")
    rendered = run("render", root, "-d", init["data"], "--strict", "-f", "all", "-o", folder / "out")
    assert len(rendered["files"]) == 6
    assert all(Path(file).stat().st_size for file in rendered["files"].values())
    proof = ["proof", rendered["files"]["pdf"], "-o", folder / "proof"]
    run(*proof, "--page", "0", code=2)
    assert not (folder / "proof").exists()
    preview = run(*proof, "--page", "2")
    assert preview["count"] >= 2 and list(preview["files"]) == ["2"]
    assert Path(preview["files"]["2"]).read_bytes().startswith(b"\x89PNG")
    run(*args, "--write", code=2)
    run(*args, "--target", "../draft.yaml", "--write", code=2)


def test_invalid_sources(tmp_path, capsys):
    root = tmp_path / "report.yaml"
    root.write_text("report: {title: a, title: b}\npages: []")
    assert main(["inspect", str(root), "--json"]) == 2
    assert "Duplicate key" in json.loads(capsys.readouterr().out)["error"]["message"]
    root.write_text("report: {title: a}\npages: []\ntheme: a.yaml")
    (tmp_path / "a.yaml").write_text("extends: a.yaml")
    assert main(["inspect", str(root), "--json"]) == 2
    assert "Circular" in json.loads(capsys.readouterr().out)["error"]["message"]


def test_page_tools(capsys, tmp_path):
    assert main(["tools", "--json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert len(catalog["blocks"]) == 11 and "proof" in catalog["commands"]
    assert main(["analyze", TEMPLATE, "-d", DATA, "-f", "pdf", "--page", "items", "--strict"]) == 0
    pages = json.loads(capsys.readouterr().out)["pages"]
    assert len(pages) > 1 and all(p["source"] == "items" for p in pages)

    root = tmp_path / "report.yaml"
    root.write_text("""report: {title: Example}
pages:
- id: detail
  blocks:
  - type: flex
    items:
    - {type: table, data: [], columns: [{field: name}]}
    - type: chart
      chart: bar
      data: [{name: A, value: null}, {name: A, value: 1}]
      x: name
      series: [{field: value}]
- {id: slides, formats: [pptx]}
""")
    args = ["analyze", str(root), "-f", "pdf", "--json"]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["omitted"] == ["slides"]
    table, chart = result["pages"][0]["rows"][0][0]["children"]
    assert "empty_table" in table["findings"]
    assert chart["missing_values"] == 1 and "duplicate_categories" in chart["findings"]
    assert main([*args, "--page", "unknown"]) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="Windows redirected streams")
def test_windows_cli_redirect(tmp_path):
    import os
    import subprocess

    command = [sys.executable, "-m", "reportkit", "init", str(tmp_path / "sample")]
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    result = subprocess.run(command, capture_output=True, env=env, check=True)
    assert "만들었습니다" in result.stdout.decode("utf-8")
    result = subprocess.run(command, capture_output=True, env=env)
    assert result.returncode == 2 and "오류" in result.stderr.decode("utf-8")
