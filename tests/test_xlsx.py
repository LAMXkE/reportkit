from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from PIL import Image

from reportkit.renderers.xlsx import MAX_COLUMNS, MAX_ROWS, XlsxRenderer
from reportkit.resolve import Resolver
from reportkit.schema import Template
from reportkit.theme import Theme


def resolved(tmp_path, pages, data=None, **settings):
    template = Template.model_validate(
        {"report": {"title": "Example", "lang": "en"}, "pages": pages, **settings}
    )
    return Resolver(template, tmp_path, Theme()).resolve(data)


def render(tmp_path, pages, data=None, **settings):
    doc = resolved(tmp_path, pages, data, **settings)
    return XlsxRenderer().render(doc, tmp_path / "report.xlsx")


def test_xlsx_typed_values_and_literal_text(tmp_path):
    records = [
        {"id": "001", "n": 1234.5, "rate": "0.25", "day": "2026-12-05", "note": '=HYPERLINK("x")'},
        {"id": "+123", "n": "2,000.25", "rate": None, "day": "bad date", "note": "https://example.com"},
        {"id": "-123", "n": 0, "rate": 0, "day": "2026-10-01", "note": "internal:Sheet2!A1"},
        {"id": "@A1", "n": 2, "rate": 0.5, "day": None, "note": "{=1+1}"},
    ]
    table = {
        "type": "table",
        "data": "records",
        "sort_by": "-rate",
        "columns": [
            {"field": "id"},
            {"field": "n", "format": "currency:USD"},
            {"field": "rate", "format": "+percent:1"},
            {"field": "day", "format": "date:%Y년 %m월 %d일"},
            {"field": "note", "label": "=Header!A1"},
            {"label": "computed", "value": "{{ row.n }}"},
        ],
        "total": {"label": "Total", "sum": ["n", "rate"]},
    }
    path = render(
        tmp_path, [{"id": "data", "title": "https://example.org", "blocks": [table]}], {"records": records}
    )
    wb = load_workbook(path)
    ws = wb.active
    assert ws["A1"].value == "https://example.org"
    assert ws["E2"].value == "=Header!A1"
    assert [ws[f"A{r}"].value for r in range(3, 7)] == ["@A1", "001", "-123", "+123"]
    assert [ws[f"E{r}"].value for r in range(3, 7)] == [
        "{=1+1}",
        '=HYPERLINK("x")',
        "internal:Sheet2!A1",
        "https://example.com",
    ]
    assert ws["B4"].value == 1234.5
    assert ws["B4"].number_format == '"$"#,##0.00'
    assert ws["C4"].value == 0.25
    assert ws["C4"].number_format == '"+"0.0%;-0.0%;0.0%'
    assert ws["D4"].value == datetime(2026, 12, 5)
    assert ws["D4"].data_type == "d"
    assert ws["C5"].value == 0
    assert ws["C6"].value == "-"
    assert ws["D6"].value == "bad date"
    assert ws["F6"].value == "2,000.25"
    assert ws["B7"].value == 3236.75
    assert ws["C7"].value == 0.75
    assert all(cell.data_type != "f" and cell.hyperlink is None for row in ws for cell in row)
    with ZipFile(path) as archive:
        assert not any(name.startswith("xl/externalLinks/") for name in archive.namelist())
    wb.close()


def test_xlsx_all_blocks_and_editable_chart_ranges(tmp_path):
    image = tmp_path / "image.png"
    Image.new("RGB", (40, 20), "#F4F6F9").save(image, dpi=(144, 144))
    chart_kinds = ["bar", "hbar", "stacked_bar", "line", "area", "pie", "donut"]
    blocks = [
        {"type": "heading", "text": "Heading"},
        {"type": "text", "text": "- **Bold** body\n\nhttps://example.com"},
        {
            "type": "metrics",
            "items": [
                {
                    "label": "Rate",
                    "value": 0.5,
                    "format": "percent:0",
                    "delta": 0.03,
                    "delta_label": "Since yesterday",
                    "note": "Note",
                }
            ],
        },
        {"type": "kv", "items": [{"label": "Review date", "value": "2026-10-20", "format": "date"}]},
        {"type": "image", "src": "image.png", "caption": "Image caption", "fit": "cover"},
        {"type": "spacer", "size": 0.4},
        {"type": "divider"},
        *[
            {
                "type": "chart",
                "chart": kind,
                "title": "=External!A1" if i == 0 else kind,
                "data": "chart_rows",
                "x": "name",
                "series": [{"field": "value", "label": "=Series!A1"}],
                "value_format": "percent:0",
                "show_values": True,
            }
            for i, kind in enumerate(chart_kinds)
        ],
        {"type": "table", "data": []},
    ]
    path = render(
        tmp_path,
        [
            {"id": "cover", "layout": "cover"},
            {"id": "toc", "layout": "toc", "title": "Contents", "toc_depth": 2},
            {"id": "main", "title": "Chart Data", "blocks": blocks},
            {"id": "print", "title": "Manager's print", "header": False, "footer": False},
        ],
        {"chart_rows": [{"name": "=1+1", "value": 0.4}, {"name": "https://example.net", "value": None}]},
        report={"title": "Example", "lang": "en", "logo": "image.png"},
        page_setup={"size": "A3", "orientation": "landscape", "margin_mm": 10},
        header={"left": "A&B", "height_mm": 18},
        footer={"right": "{page} / {pages}"},
    )

    wb = load_workbook(path, rich_text=True)
    assert wb.sheetnames == ["Example", "Contents", "Chart Data", "Manager's print", "Chart Data (2)"]
    contents, report, chart_data = (wb[name] for name in ("Contents", "Chart Data", "Chart Data (2)"))
    assert contents["A2"].hyperlink.location == "'Chart Data'!A1"
    assert contents["A3"].hyperlink.location == "'Chart Data'!A2"
    assert contents["A4"].hyperlink.location == "'Manager''s print'!A1"
    assert len(wb["Example"]._images) == len(report._images) == 1
    assert [type(chart).__name__ for chart in report._charts] == [
        "BarChart",
        "BarChart",
        "BarChart",
        "LineChart",
        "AreaChart",
        "PieChart",
        "DoughnutChart",
    ]
    values = [cell.value for row in report for cell in row if cell.value is not None]
    assert 0.5 in values and 0.03 in values and datetime(2026, 10, 20) in values
    assert {"Image caption", "No data", "Since yesterday", "Note"}.issubset(
        value for value in values if isinstance(value, str)
    )
    assert "• Bold body" in map(str, values)
    assert report.page_setup.paperSize == int(report.PAPERSIZE_A3)
    assert report.page_setup.orientation == "landscape"
    assert report.sheet_properties.pageSetUpPr.fitToPage
    assert (report.page_setup.fitToWidth or 1) == 1
    assert report.page_setup.fitToHeight == 0
    assert report.page_margins.left == pytest.approx(10 / 25.4)
    assert report.page_margins.top == pytest.approx(23 / 25.4)
    assert report.oddHeader.left.text == "A&&B"
    assert report.oddFooter.right.text == "&P / &N"
    assert wb["Manager's print"].oddFooter.right.text is None
    assert report.print_area
    for i, chart in enumerate(report._charts):
        series = chart.series[0]
        first = 3 + i * 5
        assert series.cat.strRef.f == f"'Chart Data (2)'!$A${first}:$A${first + 1}"
        assert series.val.numRef.f == f"'Chart Data (2)'!$B${first}:$B${first + 1}"
        assert chart_data[f"B{first}"].value == 0.4
        assert chart_data[f"B{first + 1}"].value is None
    assert chart_data["A1"].value == "=External!A1"
    assert chart_data["B2"].value == "=Series!A1"
    assert chart_data["A3"].value == "=1+1"
    assert chart_data["A4"].value == "https://example.net"
    assert all(cell.data_type != "f" and cell.hyperlink is None for row in chart_data for cell in row)
    wb.close()


def test_xlsx_sheet_names_and_empty_document(tmp_path):
    names = ["'Bad[]:*?/\\Name'", "SAME", "same", "'", "History", "📊" * 23, "📊" * 22 + "A"]
    pages = [{"id": f"page-{i}", "title": name} for i, name in enumerate(names)]
    path = render(tmp_path, pages)
    wb = load_workbook(path)
    assert wb.sheetnames == [
        "Bad_______Name",
        "SAME",
        "same (2)",
        "Report",
        "History (2)",
        "📊" * 15,
        "📊" * 13 + " (2)",
    ]
    wb.close()
    wb = load_workbook(render(tmp_path, []))
    assert wb.sheetnames == ["Example"]
    wb.close()


@pytest.mark.parametrize(
    ("block", "error"),
    [
        ({"type": "heading", "text": "x" * 32_768}, "32,767-character"),
        ({"type": "spacer", "size": MAX_ROWS}, "row or column limit"),
        (
            {"type": "table", "data": [], "columns": [{"field": "x"}] * (MAX_COLUMNS + 1)},
            "row or column limit",
        ),
    ],
)
def test_xlsx_limits_keep_existing_output(tmp_path, block, error):
    path = render(tmp_path, [])
    original = path.read_bytes()
    with pytest.raises(ValueError, match=error):
        render(tmp_path, [{"id": "too-large", "blocks": [block]}])
    assert path.read_bytes() == original
    assert list(Path(tmp_path).iterdir()) == [path]
