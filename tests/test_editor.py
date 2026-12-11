from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
import yaml
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

from reportkit import FORMATS, Report, TemplateError
from reportkit.editor import Editor


@pytest.fixture
def template(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text(
        """
report: {title: Editor, lang: en}
header: {left: Original, right: "{page}/{pages}", background: "#224466"}
pages:
  - include: repeat.yaml
  - id: hidden
    header: false
    blocks: [{type: text, text: Hidden header}]
  - id: inherited
    blocks: [{type: text, text: Inherited header}]
""".lstrip(),
        encoding="utf-8",
    )
    path.with_name("repeat.yaml").write_text(
        """
id: repeated
repeat: {over: regions, as: region}
blocks:
  - {type: text, text: "Before {{ region }}", when: false}
  - {type: text, text: "First {{ region }}"}
  - {type: text, text: "Second {{ region }}"}
""".lstrip(),
        encoding="utf-8",
    )
    path.with_name("data.json").write_text('{"regions":["North","South"]}', encoding="utf-8")
    return path


def test_editor_preview_and_copy(template):
    editor = Editor(template, None)
    original = template.read_bytes()
    changes = {"edits": {
        "repeated": {
            "fields": {"header": {"left": "Office {{ region }}"}},
            "blocks": {"1": {"min_height": 1.5}},
        },
    }}

    preview = editor.preview(changes)
    assert [page["id"] for page in preview["pages"]] == ["repeated-1", "repeated-2", "hidden", "inherited"]
    assert "Office North" in preview["markup"] and "Office South" in preview["markup"]
    assert 'min-height: 1.5in" data-block-index="1"' in preview["markup"]
    assert 'data-block-index="0"' not in preview["markup"].split('id="hidden"', 1)[0]

    first = Path(editor.save(changes)["path"])
    second = Path(editor.save(changes)["path"])
    assert first.name == "report.edited.yaml" and second.name == "report.edited-2.yaml"
    assert template.read_bytes() == original
    assert yaml.safe_load(first.read_text(encoding="utf-8"))["pages"][0]["include"] == "repeat.yaml"
    report = Report.load(first)
    doc = report.build(template.with_name("data.json"))
    assert doc.pages[0].blocks[0].min_height == 1.5
    assert doc.page_header(doc.pages[0]).background == "#224466"
    assert doc.page_header(doc.pages[1]).texts(2, 4) == ("Office South", "", "2/4")
    assert doc.page_header(doc.pages[2]) is None
    assert doc.page_header(doc.pages[3]).left == "Original"

    paths = report.render(template.with_name("data.json"), formats=FORMATS, out_dir=template.parent / "out")
    assert all(path.stat().st_size for path in paths.values())
    pdf = PdfReader(paths["pdf"])
    assert ["Office North" in page.extract_text() for page in pdf.pages] == [True, False, False, False]

    word = Document(paths["docx"])
    assert "Office North" in word.sections[0].header._element.xpath(".//w:t/text()")
    assert "Office South" in word.sections[1].header._element.xpath(".//w:t/text()")
    assert word.tables[0].rows[0].height.inches == pytest.approx(1.5)

    slides = Presentation(paths["pptx"])
    shapes = {shape.text: shape for shape in slides.slides[0].shapes if shape.has_text_frame}
    assert "Office North" in shapes
    assert (shapes["Second North"].top - shapes["First North"].top) / 914400 >= 1.5

    workbook = load_workbook(paths["xlsx"])
    sheet = workbook.worksheets[0]
    assert sheet.oddHeader.left.text == "Office North"
    positions = {row[0].value: row[0].row for row in sheet.iter_rows() if row[0].value}
    assert positions["Second North"] - positions["First North"] >= 7
    workbook.close()


@pytest.mark.parametrize("height", [0, -1, "NaN", "Infinity"])
def test_editor_rejects_invalid_minimum_height(template, height):
    editor = Editor(template, None)
    with pytest.raises(TemplateError, match="min_height"):
        editor.save({"edits": {"repeated": {"blocks": {"1": {"min_height": height}}}}})
    assert not list(template.parent.glob("*.edited*.yaml"))


def test_create_report_without_template(tmp_path):
    editor = Editor(None, None, directory=tmp_path)
    request = {
        "filename": "weekly.yaml",
        "title": "Weekly report",
        "structure": [
            {"id": "cover", "blocks": ["text"]},
            {"id": "results", "blocks": ["heading", "table", "chart", "divider"]},
        ],
        "edits": {
            "cover": {"fields": {"layout": "cover"}, "blocks": {"0": {"text": "Overview"}}},
            "results": {"fields": {"header": {"left": "Results"}}, "blocks": {"0": {"text": "Numbers"}}},
        },
    }
    preview = editor.preview(request)
    assert [page["id"] for page in preview["pages"]] == ["cover", "results"]
    assert all(text in preview["markup"] for text in ("Weekly report", "Overview", "Numbers", "Results"))
    saved = Path(editor.save(request)["path"])
    assert saved == tmp_path / "weekly.yaml"
    page = Report.load(saved).template.pages[1]
    assert [block.type for block in page.blocks] == ["heading", "table", "chart", "divider"]
    assert editor.save(request)["filename"] == "weekly-2.yaml"
    with pytest.raises(ValueError, match="파일 이름"):
        editor.save({**request, "filename": "../outside.yaml"})


def test_rearrange_pages_and_blocks_in_existing_template(template):
    editor = Editor(template, None)
    request = {
        "structure": [
            {"id": "inherited", "blocks": [0]},
            {"id": "repeated", "blocks": [2, "divider", 1]},
        ],
        "edits": {"repeated": {"blocks": {"0": {"min_height": 2}}}},
    }
    saved = Path(editor.save(request)["path"])
    pages = Report.load(saved).build(template.with_name("data.json")).pages
    assert [page.id for page in pages] == ["inherited", "repeated-1", "repeated-2"]
    assert [block.kind for block in pages[1].blocks] == ["text", "divider", "text"]
    assert pages[1].blocks[0].paragraphs[0].plain == "Second North"
    assert pages[1].blocks[0].min_height == 2


def test_save_detects_changes_to_a_preserved_include(template):
    editor = Editor(template, None)
    page = template.with_name("repeat.yaml")
    page.write_text(page.read_text(encoding="utf-8").replace("First", "Changed"), encoding="utf-8")
    with pytest.raises(ValueError, match="포함된 YAML"):
        editor.save({})
    assert not list(template.parent.glob("*.edited*.yaml"))


def test_nested_include_editor_tracks_paths_and_saves_edits(template):
    folder = template.parent / "shared"
    folder.mkdir()
    note = folder / "note.yaml"
    note.write_text("type: text\ntext: Nested content\n", encoding="utf-8")
    page = folder / "detail.yaml"
    page.write_text("id: detail\nblocks:\n  - include: note.yaml\n", encoding="utf-8")
    editor = Editor(template, None)
    [included_page] = editor.include({"kind": "page", "path": "shared/detail.yaml"})["items"]
    assert included_page["includePath"] == str(page.resolve())
    [included_block] = included_page["blocks"]
    assert included_block["includeName"] == "shared/note.yaml"
    assert included_block["includePath"] == str(note.resolve())

    template.write_text(
        "report: {title: Nested include}\npages:\n  - include: shared/detail.yaml\n",
        encoding="utf-8",
    )
    reloaded = Editor(template, None)
    [state_page] = reloaded.state()["pages"]
    assert state_page["blocks"][0]["includePath"] == str(note.resolve())
    assert "Nested content" in reloaded.preview({})["markup"]
    saved = Path(reloaded.save({})["path"])
    assert yaml.safe_load(saved.read_text(encoding="utf-8"))["pages"] == [{"include": "shared/detail.yaml"}]
    edited = Path(reloaded.save({"edits": {"detail": {"blocks": {"0": {"text": "Edited from the GUI"}}}}})["path"])
    assert "Edited from the GUI" in Editor(edited, None).preview({})["markup"]
    assert note.read_text(encoding="utf-8") == "type: text\ntext: Nested content\n"


def test_include_page_and_blocks_with_local_overrides(tmp_path):
    page = tmp_path / "summary.yaml"
    page.write_text("id: summary\ntitle: Summary\nblocks: []\n", encoding="utf-8")
    blocks = tmp_path / "details.yaml"
    blocks.write_text("- {type: heading, text: Details}\n- {type: text, text: Report body}\n", encoding="utf-8")
    editor = Editor(None, None, directory=tmp_path)
    assert editor.include({"kind": "page", "path": page.name})["items"][0]["includeName"] == page.name
    assert len(editor.include({"kind": "block", "path": blocks.name})["items"]) == 2

    group = {"path": blocks.name, "group": 2}
    request = {
        "structure": [
            {"id": "summary", "include": {"path": page.name, "index": 0, "group": 1},
             "blocks": [{**group, "index": 0}, {**group, "index": 1}]},
        ],
        "edits": {"summary": {"fields": {"title": "Updated"}}},
    }
    saved = Path(editor.save(request)["path"])
    saved_page = yaml.safe_load(saved.read_text(encoding="utf-8"))["pages"][0]
    assert saved_page == {"include": page.name, "title": "Updated", "blocks": [{"include": blocks.name}]}
    assert [block.kind for block in Report.load(saved).build({}).pages[0].blocks] == ["heading", "text"]

    request["structure"][0]["blocks"].reverse()
    split = Path(editor.save(request)["path"])
    split_blocks = yaml.safe_load(split.read_text(encoding="utf-8"))["pages"][0]["blocks"]
    assert [block["text"] for block in split_blocks] == ["Report body", "Details"]
    assert page.read_text(encoding="utf-8").startswith("id: summary\ntitle: Summary")


def test_watermark_toc_and_hyperlinks_in_exports(tmp_path):
    Image.new("RGBA", (20, 20), "#2455AA").save(tmp_path / "mark.png")
    template = tmp_path / "report.yaml"
    template.write_text(
        """
report: {title: Linked report, lang: en}
background: {image: mark.png, opacity: 0.2, include_cover: true}
pages:
  - id: contents
    layout: toc
    title: Contents
    toc_depth: 2
    background: {color: "#FFFFFF"}
    blocks:
      - {type: link, text: Back to cover, target: "#cover"}
      - {type: link, text: Website, target: "https://example.com/docs"}
  - id: cover
    layout: cover
  - id: details
    title: Details
    blocks:
      - {type: heading, text: Findings}
      - {type: link, text: Go to contents, target: "#contents"}
""".lstrip(), encoding="utf-8",
    )
    report = Report.load(template)
    doc = report.build({})
    assert doc.pages[1].background.image is not None
    assert [entry.title for entry in doc.pages[0].toc] == ["Details", "Findings"]
    paths = report.render({}, formats=FORMATS, out_dir=tmp_path / "out")
    html = paths["html"].read_text(encoding="utf-8")
    assert 'href="#cover"' in html
    assert 'href="https://example.com/docs"' in html
    assert "data:image/png;base64," in html

    pdf = PdfReader(paths["pdf"])
    links = [ref.get_object() for page in pdf.pages for ref in page.get("/Annots", [])]
    assert any(item.get("/Dest") for item in links)
    assert any(item.get("/A", {}).get("/URI") == "https://example.com/docs" for item in links)

    word = Document(paths["docx"])
    assert any(link.fragment.startswith("reportkit_") for p in word.paragraphs for link in p.hyperlinks)
    assert any(link.url == "https://example.com/docs" for p in word.paragraphs for link in p.hyperlinks)
    slides = Presentation(paths["pptx"])
    shape = next(shape for shape in slides.slides[0].shapes if shape.has_text_frame and shape.text == "Back to cover")
    assert shape.click_action.target_slide == slides.slides[1]
    workbook = load_workbook(paths["xlsx"])
    cells = {cell.value: cell for (cell,) in workbook.worksheets[0].iter_rows(max_col=1) if cell.value}
    assert cells["Back to cover"].hyperlink.location == "'Linked report'!A1"
    assert cells["Website"].hyperlink.target == "https://example.com/docs"
    workbook.close()
    with ZipFile(paths["hwpx"]) as package:
        contents = package.read("Contents/section0.xml").decode()
        assert "https://example.com/docs" in contents and "reportkit_" in contents


def test_transparent_chart_survives_preview_save_and_export(tmp_path):
    editor = Editor(None, None, directory=tmp_path)
    request = {"structure": [{"id": "chart", "blocks": ["chart"]}]}
    assert "fill: #ffffff" in editor.preview(request)["markup"].split('id="patch_1"', 1)[1].split("</g>", 1)[0]
    request["edits"] = {"chart": {"blocks": {"0": {"transparent_background": True}}}}
    preview = editor.preview(request)["markup"]
    for patch in ("patch_1", "patch_2"):
        assert "fill: none" in preview.split(f'id="{patch}"', 1)[1].split("</g>", 1)[0]

    report = Report.load(editor.save(request)["path"])
    assert report.template.pages[0].blocks[0].transparent_background
    formats = ["pdf", "docx", "hwpx", "pptx", "xlsx"]
    paths = report.render({}, formats=formats, out_dir=tmp_path / "out")
    pdf_page = PdfReader(paths["pdf"]).pages[0]
    assert any("/SMask" in img.get_object() for img in pdf_page["/Resources"]["/XObject"].values())
    for fmt, media in (("docx", "word/media/"), ("hwpx", "BinData/")):
        with ZipFile(paths[fmt]) as package:
            [chart_png] = [name for name in package.namelist() if name.startswith(media) and name.endswith(".png")]
            with Image.open(BytesIO(package.read(chart_png))) as chart:
                assert chart.convert("RGBA").getpixel((0, 0))[3] == 0

    ns = {
        "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    for fmt, chart_path in (("pptx", "ppt"), ("xlsx", "xl")):
        with ZipFile(paths[fmt]) as package:
            chart = ElementTree.fromstring(package.read(f"{chart_path}/charts/chart1.xml"))
            assert chart.find("c:spPr/a:noFill", ns) is not None
            assert chart.find("c:chart/c:plotArea/c:spPr/a:noFill", ns) is not None


def test_table_body_and_total_have_solid_fills(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text(
        """
report: {title: Opaque table, lang: en}
theme:
  colors: {background: "#FFF6EB"}
  table: {stripe: "#DEEAF4"}
background: {color: "#59997A"}
pages:
  - id: results
    blocks:
      - type: table
        data: [{value: 1}, {value: 2}, {value: 3}]
        total: {sum: [value]}
""".lstrip(), encoding="utf-8",
    )
    paths = Report.load(path).render({}, formats=["docx", "pptx", "xlsx"], out_dir=tmp_path / "out")
    body_colors = ["FFF6EB", "DEEAF4", "FFF6EB", "FFF6EB"]
    word = Document(paths["docx"])
    assert [row.cells[0]._tc.xpath("w:tcPr/w:shd/@w:fill")[0] for row in word.tables[0].rows[1:]] == body_colors
    slides = Presentation(paths["pptx"])
    table = next(shape.table for shape in slides.slides[0].shapes if shape.has_table)
    assert [str(table.cell(row, 0).fill.fore_color.rgb) for row in range(1, 5)] == body_colors
    with paths["xlsx"].open("rb") as stream:
        workbook = load_workbook(stream)
        assert [workbook.active.cell(row, 1).fill.fgColor.rgb[-6:] for row in range(2, 6)] == body_colors
        workbook.close()


def test_editor_exposes_and_persists_block_specific_options(tmp_path):
    editor = Editor(None, None, directory=tmp_path)
    schema = editor.state()["blockSchema"]
    assert "delta_format" in schema["$defs"]["Metric"]["properties"]
    assert schema["$defs"]["BlockRepeat"]["properties"]["as"]["default"] == "item"
    edits = {
        "0": {
            "columns": 2,
            "items": [{"label": "Revenue", "value": 1234, "format": "number:0", "delta": 0.08, "good": "up"}],
        },
        "1": {"columns": [{"field": "value", "label": "Amount", "align": "right", "width": 2}],
              "total": {"label": "Sum", "sum": ["value"]}, "striped": False, "sort_by": "-value", "max_rows": 1},
        "2": {"chart": "line", "series": [{"field": "value", "color": "#123456"}],
              "show_values": True, "legend": False, "value_format": "number:0"},
        "3": {"align": "center", "tone": "callout", "when": True, "repeat": {"over": "names", "as": "name"}},
        "4": {"fit": "cover", "border": True, "align": "right"},
    }
    request = {
        "structure": [{"id": "p", "blocks": ["metrics", "table", "chart", "text", "image"]}],
        "edits": {"p": {"blocks": edits}},
    }
    saved = Path(editor.save(request)["path"])
    [page] = Report.load(saved).template.pages
    metrics, table, chart, text, image = page.blocks
    assert metrics.columns == 2 and metrics.items[0]["delta"] == 0.08
    assert table.total.sum == ["value"] and table.columns[0].label == "Amount"
    assert not table.striped and table.max_rows == 1
    assert chart.series[0].color == "#123456" and chart.show_values and not chart.legend
    assert text.tone == "callout" and text.repeat.as_ == "name"
    assert image.fit == "cover" and image.border
    state = Editor(saved, None).state()
    assert state["pages"][0]["blocks"][3]["repeat"]["as"] == "name"


def test_editor_exports_unsaved_report_in_all_formats(tmp_path):
    editor = Editor(None, None, directory=tmp_path)
    request = {
        "title": "Exported report",
        "structure": [{"id": "overview", "blocks": ["text"]}],
        "edits": {"overview": {"blocks": {"0": {"text": "Unsaved text included"}}}},
    }
    pdf, filename = editor.export({**request, "format": "pdf"})
    assert filename == "report.pdf"
    assert "Unsaved text included" in PdfReader(BytesIO(pdf)).pages[0].extract_text()
    bundled, filename = editor.export({**request, "format": "all"})
    assert filename == "report.zip"
    with ZipFile(BytesIO(bundled)) as archive:
        assert set(archive.namelist()) == {f"report.{fmt}" for fmt in FORMATS}
        assert b"Unsaved text included" in archive.read("report.html")
    assert not list(tmp_path.iterdir())
