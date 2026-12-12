import json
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
