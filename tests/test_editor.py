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
from reportkit.editor import ASSET_TYPES, ASSETS, Editor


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


@pytest.mark.parametrize("slide", ["16:9", "4:3", "paper"])
def test_slide_preview_matches_export(tmp_path, slide):
    path = tmp_path / "report.yaml"
    path.write_text(
        f'report: {{title: Preview}}\npage_setup: {{slide: "{slide}"}}\npages: [{{id: cover, layout: cover}}]\n',
        encoding="utf-8",
    )
    editor = Editor(path, None)
    request = {"format": "pptx"}
    markup = editor.preview(request)["markup"]
    deck = Presentation(BytesIO(editor.export(request)[0]))
    for axis, length in (("w", deck.slide_width), ("h", deck.slide_height)):
        value = markup.split(f"--page-{axis}: ", 1)[1].split("mm", 1)[0]
        assert float(value) == pytest.approx(length.mm, abs=0.001)
    assert "--page-w: 210mm; --page-h: 297mm" in editor.preview({"format": "pdf"})["markup"]


def test_editor_preview_filters_pages_and_blocks_by_format(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text(
        """
report: {title: Editor, lang: en}
formats: [pdf, html]
pages:
  - id: shared
    blocks:
      - {type: text, text: "Output {{ format }}"}
      - {type: text, text: "PDF-only block", formats: [pdf]}
  - id: pdf-only
    formats: [pdf]
    blocks: [{type: text, text: "PDF-only page"}]
""".lstrip(),
        encoding="utf-8",
    )
    editor = Editor(path, None)

    html = editor.preview({})
    assert [page["id"] for page in html["pages"]] == ["shared"]
    assert "Output html" in html["markup"]
    assert "PDF-only block" not in html["markup"]

    pdf = editor.preview({"format": "pdf"})
    assert [page["id"] for page in pdf["pages"]] == ["shared", "pdf-only"]
    assert "Output pdf" in pdf["markup"]
    assert "PDF-only block" in pdf["markup"]

    with pytest.raises(ValueError, match="docx"):
        editor.preview({"format": "docx"})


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


def test_editor_registers_grid_dnd_assets():
    assert ASSET_TYPES["grid-dnd.js"] == ("grid-dnd.js", "text/javascript; charset=utf-8")
    for name, _ in ASSET_TYPES.values():
        assert (ASSETS / name).is_file()
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert 'src="grid-dnd.js"' in html
    assert 'id="block-palette"' in html
    assert 'id="grid-overlay"' in html
    assert 'id="toggle-grid"' in html
    assert 'id="toggle-snap"' in html
    assert 'id="grid-cols"' in html

    script = (ASSETS / "grid-dnd.js").read_text(encoding="utf-8")
    assert "window.ReportKitGrid" in script
    assert "computeDropTarget" in script
    assert "computeResizeTarget" in script


def test_editor_registers_subpage_and_component_assets():
    import re

    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for element_id in (
        "add-subpage",
        "component-palette",
        "component-dialog",
        "component-name",
        "component-link",
        "include-as-subpage",
        "include-components",
    ):
        assert f'id="{element_id}"' in html
    # Strict CSP: no inline <script> bodies or inline event handlers
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html, re.IGNORECASE)
    assert not re.search(r"\son[a-z]+\s*=", html, re.IGNORECASE)

    editor_js = (ASSETS / "editor.js").read_text(encoding="utf-8")
    for symbol in (
        "pageParent",
        "pageDepth",
        "pageDescendants",
        "subtreeEndIndex",
        "mountComponentBlock",
        "openComponentDialog",
        "saveAsComponent",
        "create-component",
        "component-banner",
        "상위 페이지",
        "페이지 Props (with)",
        "컴포넌트로 저장…",
        "새 컴포넌트로 저장…",
        "페이지 컴포넌트로 저장…",
    ):
        assert symbol in editor_js

    options_js = (ASSETS / "block-options.js").read_text(encoding="utf-8")
    for symbol in (
        "propsOption",
        "parsePropValue",
        "+ Prop 추가",
        "resolveDataExpression",
        "prefill-data-btn",
    ):
        assert symbol in options_js
    assert "innerHTML" not in editor_js
    assert "innerHTML" not in options_js

    grid_js = (ASSETS / "grid-dnd.js").read_text(encoding="utf-8")
    for symbol in ("renderComponentPalette", "startComponentDrag", "mountComponentBlock", "component-chip"):
        assert symbol in grid_js

    css = (ASSETS / "editor.css").read_text(encoding="utf-8")
    for selector in (
        ".page-tree-row",
        ".component-palette",
        ".component-banner",
        ".prefill-data-btn",
        ".props-editor",
        ".prop-row",
        ".prop-badge",
    ):
        assert selector in css


def test_editor_grid_snapped_row_layout_preview_and_save(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text(
        """
report: {title: Grid layout, lang: en}
pages:
  - id: board
    title: Dashboard
    blocks:
      - {type: text, text: Left block, width: "1/2"}
      - {type: text, text: Right block, width: "1/2"}
""".lstrip(),
        encoding="utf-8",
    )
    editor = Editor(path, None)
    # Simulate grid drag/resize: reorder into 1/3 + 2/3, plus drop a new full-width chart row below
    request = {
        "structure": [{"id": "board", "blocks": [1, 0, "chart"]}],
        "edits": {
            "board": {
                "blocks": {
                    "0": {"width": "1/3"},
                    "1": {"width": "2/3"},
                    "2": {"width": None},
                }
            }
        },
    }
    preview = editor.preview(request)["markup"]
    assert "33.3333%" in preview
    assert "66.6667%" in preview
    assert "100%" in preview

    saved = Path(editor.save(request)["path"])
    saved_blocks = yaml.safe_load(saved.read_text(encoding="utf-8"))["pages"][0]["blocks"]
    assert saved_blocks[0]["text"] == "Right block" and saved_blocks[0]["width"] == "1/3"
    assert saved_blocks[1]["text"] == "Left block" and saved_blocks[1]["width"] == "2/3"
    assert saved_blocks[2]["type"] == "chart" and "width" not in saved_blocks[2]

    # Resetting an existing block's width to None restores full width in YAML
    reset = Path(editor.save({"edits": {"board": {"blocks": {"0": {"width": None}}}}})["path"])
    reset_blocks = yaml.safe_load(reset.read_text(encoding="utf-8"))["pages"][0]["blocks"]
    assert "width" not in reset_blocks[0]
    assert reset_blocks[1]["width"] == "1/2"


def test_editor_subpage_parent_and_with_fields(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text(
        """
report: {title: Subpage Editor, lang: en}
pages:
  - id: overview
    title: Overview
    blocks: [{type: text, text: Top}]
  - id: detail
    parent: overview
    with: {region: North}
    title: "Detail: {{ region }}"
    blocks: [{type: text, text: "Region={{ region }}"}]
""".lstrip(),
        encoding="utf-8",
    )
    editor = Editor(path, None)
    state = editor.state()
    assert state["revision"] == 8
    detail_state = state["pages"][1]
    assert detail_state["parent"] == "overview"
    assert detail_state["with"] == {"region": "North"}

    edited = Path(
        editor.save(
            {
                "edits": {
                    "detail": {
                        "fields": {"parent": "overview", "with": {"region": "South"}},
                    }
                }
            }
        )["path"]
    )
    saved_detail = yaml.safe_load(edited.read_text(encoding="utf-8"))["pages"][1]
    assert saved_detail["parent"] == "overview"
    assert saved_detail["with"] == {"region": "South"}
    assert "Region=South" in Editor(edited, None).preview({})["markup"]

    cleared = Path(
        editor.save({"edits": {"detail": {"fields": {"parent": "", "with": {}}}}})["path"]
    )
    cleared_detail = yaml.safe_load(cleared.read_text(encoding="utf-8"))["pages"][1]
    assert "parent" not in cleared_detail
    assert "with" not in cleared_detail


def test_editor_discovers_components_and_extracts_props(tmp_path):
    (tmp_path / "report.yaml").write_text(
        "report: {title: Components}\npages:\n  - id: p1\n    blocks: []\n",
        encoding="utf-8",
    )
    comp_dir = tmp_path / "components"
    nested_dir = comp_dir / "nested"
    pages_dir = tmp_path / "pages"
    nested_dir.mkdir(parents=True)
    pages_dir.mkdir()

    (comp_dir / "kpi_card.yaml").write_text(
        """
type: text
with:
  label: Revenue
text: "{{ label }}: {{ value }} ({{ loop.index }}/{{ page }}/{{ pages }}/{{ item }})"
""".lstrip(),
        encoding="utf-8",
    )
    (nested_dir / "section_group.yaml").write_text(
        """
- type: heading
  text: "{{ heading_title }}"
- type: text
  text: "{{ body_text }}"
""".lstrip(),
        encoding="utf-8",
    )
    (pages_dir / "sub_page.yaml").write_text(
        """
id: sub
title: "{{ section_title }}"
blocks:
  - {type: text, text: Body}
""".lstrip(),
        encoding="utf-8",
    )
    (comp_dir / "unrelated.yaml").write_text("foo: bar\nbaz: 123\n", encoding="utf-8")

    state = Editor(tmp_path / "report.yaml", None).state()
    components = state["components"]
    assert [c["path"] for c in components] == [
        "components/kpi_card.yaml",
        "components/nested/section_group.yaml",
        "pages/sub_page.yaml",
    ]
    kpi = components[0]
    assert kpi["name"] == "kpi_card"
    assert kpi["kind"] == "block"
    assert kpi["blockType"] == "text"
    assert kpi["props"] == ["label", "value"]
    assert kpi["defaults"] == {"label": "Revenue"}

    group = components[1]
    assert group["kind"] == "block"
    assert group["blockType"] == "group"
    assert group["props"] == ["heading_title", "body_text"]
    assert group["defaults"] == {}

    page_comp = components[2]
    assert page_comp["kind"] == "page"
    assert page_comp["blockType"] is None
    assert page_comp["props"] == ["section_title"]


def test_editor_create_component_and_mount_via_include(tmp_path):
    import json

    from reportkit.editor import editor_server

    report_path = tmp_path / "report.yaml"
    report_path.write_text(
        "report: {title: Create Component}\npages:\n  - id: main\n    blocks: []\n",
        encoding="utf-8",
    )
    editor = Editor(report_path, None)

    res = editor.create_component(
        {
            "name": "callout_card",
            "block": {
                "type": "text",
                "tone": "callout",
                "with": {"headline": "Notice"},
                "text": "{{ headline }} - {{ detail }}",
                "includeName": "old.yaml",
                "includePath": "/tmp/old.yaml",
                "source": "editor",
                "edits": {"a": 1},
            },
        }
    )
    created_file = tmp_path / "components" / "callout_card.yaml"
    assert created_file.is_file()
    raw_yaml = yaml.safe_load(created_file.read_text(encoding="utf-8"))
    for stripped_key in ("includeName", "includePath", "source", "edits"):
        assert stripped_key not in raw_yaml
    assert res["component"]["path"] == "components/callout_card.yaml"
    assert res["component"]["props"] == ["headline", "detail"]
    assert res["component"]["defaults"] == {"headline": "Notice"}

    page_res = editor.create_component(
        {
            "name": "reusable_page",
            "kind": "page",
            "page": {
                "id": "reusable",
                "title": "{{ page_name }}",
                "blocks": [{"type": "text", "text": "Hello", "includeName": "x.yaml"}],
                "source": "editor",
            },
        }
    )
    assert (tmp_path / "pages" / "reusable_page.yaml").is_file()
    assert page_res["component"]["kind"] == "page"

    with pytest.raises(ValueError, match="이미 같은 이름"):
        editor.create_component({"name": "callout_card", "block": {"type": "divider"}})

    for bad_name in ("../escape", "sub/name", "a\\b", "dot.name", ""):
        with pytest.raises(ValueError):
            editor.create_component({"name": bad_name, "block": {"type": "divider"}})

    with pytest.raises(ValueError):
        editor.create_component({"name": "bad_block", "block": {"type": "nonexistent"}})

    # Mount created component via include with prop override
    included = editor.include({"kind": "block", "path": res["component"]["path"]})
    assert included["items"][0]["includeName"] == "components/callout_card.yaml"
    save_req = {
        "structure": [
            {
                "id": "main",
                "blocks": [{"path": "components/callout_card.yaml", "group": 1, "index": 0}],
            }
        ],
        "edits": {
            "main": {
                "blocks": {
                    "0": {"with": {"headline": "Alert", "detail": "Disk 90%"}},
                }
            }
        },
    }
    preview = editor.preview(save_req)
    assert "Alert - Disk 90%" in preview["markup"]
    saved = Path(editor.save(save_req)["path"])
    saved_doc = yaml.safe_load(saved.read_text(encoding="utf-8"))
    assert saved_doc["pages"][0]["blocks"][0] == {
        "include": "components/callout_card.yaml",
        "with": {"headline": "Alert", "detail": "Disk 90%"},
    }

    # Verify HTTP POST /create-component route via RequestHandlerClass in-memory
    server, base_url = editor_server(editor)
    try:
        from urllib.parse import urlsplit

        parsed = urlsplit(base_url)
        host = parsed.netloc
        origin = f"{parsed.scheme}://{host}"

        def call_post(route: str, body: dict) -> tuple[int, dict]:
            payload = json.dumps(body).encode("utf-8")
            raw_req = (
                f"POST {parsed.path}{route} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                f"Origin: {origin}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(payload)}\r\n\r\n"
            ).encode("ascii") + payload
            out_buf = BytesIO()

            class FakeSocket:
                def makefile(self, mode, *_args, **_kwargs):
                    return BytesIO(raw_req) if "r" in mode else out_buf

                def sendall(self, data):
                    out_buf.write(data)

            server.RequestHandlerClass(FakeSocket(), ("127.0.0.1", 0), server)
            raw_resp = out_buf.getvalue()
            head, _, resp_body = raw_resp.partition(b"\r\n\r\n")
            status = int(head.split(b" ", 2)[1])
            return status, json.loads(resp_body.decode("utf-8"))

        status, payload = call_post("create-component", {"name": "http_divider", "block": {"type": "divider"}})
        assert status == 200
        assert payload["component"]["path"] == "components/http_divider.yaml"

        bad_status, bad_payload = call_post("create-component", {"name": "../bad", "block": {"type": "divider"}})
        assert bad_status == 400
        assert "error" in bad_payload
    finally:
        server.server_close()


def test_editor_discovers_expression_props_and_previews_missing_props_gracefully(tmp_path):
    from reportkit import ResolveError

    monthly_sales = Path("examples/monthly_sales/report.yaml")
    editor = Editor(monthly_sales, None)
    state = editor.state()
    target_alert = next(c for c in state["components"] if c["path"] == "components/target_alert.yaml")
    assert target_alert["kind"] == "block"
    assert target_alert["blockType"] == "text"
    assert target_alert["props"] == ["unit", "actual", "target", "name"]
    assert target_alert["defaults"] == {"unit": "compact_ko"}

    # Mount target_alert onto summary page without filling in required props (actual, target, name)
    summary_page = next(p for p in state["pages"] if p["id"] == "summary")
    summary_blocks = list(range(len(summary_page["blocks"])))
    mounted_index = len(summary_blocks)
    mount_req = {
        "structure": [
            {
                "id": p["id"],
                "include": (
                    {"path": p["includeName"], "index": 0, "group": 1}
                    if p.get("includeName")
                    else None
                ),
                "blocks": (
                    [*summary_blocks, {"path": "components/target_alert.yaml", "group": 2, "index": 0}]
                    if p["id"] == "summary"
                    else list(range(len(p["blocks"])))
                ),
            }
            for p in state["pages"]
        ],
    }
    # Clean None include keys to match frontend payload
    for entry in mount_req["structure"]:
        if entry["include"] is None:
            del entry["include"]

    preview = editor.preview(mount_req)
    summary_html = preview["markup"].split('id="summary"', 1)[1].split("</section>", 1)[0]
    assert f'data-block-index="{mounted_index}"' in summary_html
    assert "컴포넌트 Props 필요" in summary_html
    assert any("actual" in w and "target" in w for w in preview["warnings"])

    # Filling in actual < target renders the real callout without warnings
    filled_req = {
        **mount_req,
        "edits": {
            "summary": {
                "blocks": {
                    str(mounted_index): {
                        "with": {"name": "서울", "actual": 80_000_000, "target": 100_000_000},
                    },
                }
            }
        },
    }
    filled_preview = editor.preview(filled_req)
    assert filled_preview["warnings"] == []
    assert "서울 목표 미달" in filled_preview["markup"]
    assert "2,000만" in filled_preview["markup"]

    # Filling in actual >= target evaluates `when` cleanly to False (block omitted, no warnings)
    ok_req = {
        **mount_req,
        "edits": {
            "summary": {
                "blocks": {
                    str(mounted_index): {
                        "with": {"name": "서울", "actual": 120_000_000, "target": 100_000_000},
                    },
                }
            }
        },
    }
    ok_preview = editor.preview(ok_req)
    assert ok_preview["warnings"] == []
    ok_summary_html = ok_preview["markup"].split('id="summary"', 1)[1].split("</section>", 1)[0]
    assert f'data-block-index="{mounted_index}"' not in ok_summary_html

    # Verify bare expressions (`when` without {{ }}, Jinja `for` loop scoping, table `row` scoping)
    # and confirm normal Report.build() (non-preview) still raises ResolveError on undefined `when`
    (tmp_path / "report.yaml").write_text(
        "report: {title: Expr Props}\npages:\n  - id: p\n    blocks: []\n",
        encoding="utf-8",
    )
    comp_dir = tmp_path / "components"
    comp_dir.mkdir()
    (comp_dir / "expr_alert.yaml").write_text(
        """
type: text
when: "score < threshold"
text: "{% for item_row in notes %}{{ item_row }}{% endfor %}{{ summary }}"
""".lstrip(),
        encoding="utf-8",
    )
    expr_comp = next(
        c for c in Editor(tmp_path / "report.yaml", None).state()["components"]
        if c["path"] == "components/expr_alert.yaml"
    )
    assert expr_comp["props"] == ["score", "threshold", "notes", "summary"]

    (tmp_path / "broken.yaml").write_text(
        "report: {title: Broken}\npages:\n  - id: p\n"
        "    blocks:\n      - include: components/expr_alert.yaml\n",
        encoding="utf-8",
    )
    with pytest.raises(ResolveError, match="score"):
        Report.load(tmp_path / "broken.yaml").build({})

    # Verify save() preserves include + component default `with` keys when partial `with` is edited
    (comp_dir / "alert.yaml").write_text(
        Path("examples/monthly_sales/components/target_alert.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    tmp_editor = Editor(tmp_path / "report.yaml", None)
    tmp_save_req = {
        "structure": [{"id": "p", "blocks": [{"path": "components/alert.yaml", "group": 1, "index": 0}]}],
        "edits": {
            "p": {"blocks": {"0": {"with": {"name": "부산", "actual": 50_000_000, "target": 80_000_000}}}}
        },
    }
    saved_path = Path(tmp_editor.save(tmp_save_req)["path"])
    saved_block = yaml.safe_load(saved_path.read_text(encoding="utf-8"))["pages"][0]["blocks"][0]
    assert saved_block["include"] == "components/alert.yaml"
    assert saved_block["with"]["unit"] == "compact_ko"
    assert saved_block["with"]["name"] == "부산"
    assert "3,000만" in Editor(saved_path, None).preview({})["markup"]


def test_monthly_sales_discovers_all_components_and_data_snapshot(tmp_path):
    monthly_sales = Path("examples/monthly_sales/report.yaml")
    state = Editor(monthly_sales, None).state()

    by_path = {c["path"]: c for c in state["components"]}
    assert {
        "components/kpi_cards.yaml",
        "components/highlights_callout.yaml",
        "components/trend_chart.yaml",
        "components/share_donut.yaml",
        "components/target_alert.yaml",
    } <= by_path.keys()

    assert by_path["components/kpi_cards.yaml"]["blockType"] == "metrics"
    assert by_path["components/kpi_cards.yaml"]["props"] == []
    assert by_path["components/kpi_cards.yaml"]["defaults"] == {}

    assert by_path["components/highlights_callout.yaml"]["blockType"] == "text"
    assert by_path["components/highlights_callout.yaml"]["props"] == ["items"]
    assert by_path["components/highlights_callout.yaml"]["defaults"] == {"items": "{{ highlights }}"}

    assert by_path["components/trend_chart.yaml"]["blockType"] == "chart"
    assert by_path["components/trend_chart.yaml"]["props"] == ["title"]
    assert by_path["components/trend_chart.yaml"]["defaults"] == {"title": "월별 매출·이익 추이"}

    assert by_path["components/share_donut.yaml"]["blockType"] == "chart"
    assert by_path["components/share_donut.yaml"]["props"] == ["title"]
    assert by_path["components/share_donut.yaml"]["defaults"] == {"title": "판매 채널 비중"}

    assert by_path["components/target_alert.yaml"]["props"] == ["unit", "actual", "target", "name"]
    assert by_path["components/target_alert.yaml"]["defaults"] == {"unit": "compact_ko"}

    import json

    raw_data = json.loads(Path("examples/monthly_sales/data.json").read_text(encoding="utf-8-sig"))
    snapshot = state["dataSnapshot"]
    assert snapshot == raw_data
    assert len(snapshot["kpis"]) == 4

    assert Editor(None, None, directory=tmp_path).state()["dataSnapshot"] == {}


def test_monthly_sales_editor_languages_and_english_preview():
    import re

    monthly_sales = Path("examples/monthly_sales/report.yaml")
    editor = Editor(monthly_sales, None)
    state = editor.state()
    assert state["languages"] == ["ko", "en"]
    assert state["defaultLanguage"] == "ko"

    preview = editor.preview({"lang": "en"})
    assert preview["warnings"] == []
    assert [p["title"] for p in preview["pages"]] == [
        "Hanbit Corp. Monthly Sales Report",
        "Table of Contents",
        "Executive Summary",
        "Product Performance",
        "Featured Products",
        "Seoul Metro Performance",
        "Chungcheong Performance",
        "Yeongnam Performance",
    ]
    assert '<html lang="en">' in preview["markup"]
    assert re.findall(r"[가-힣]+", preview["markup"].split("<body", 1)[1]) == []


def test_editor_preserves_nested_component_includes_and_customizes_fields(tmp_path):
    import shutil

    copy_dir = tmp_path / "monthly_sales"
    shutil.copytree("examples/monthly_sales", copy_dir)
    editor = Editor(copy_dir / "report.yaml", None)

    # Saving without edits preserves top-level page includes verbatim
    unchanged = Path(editor.save({})["path"])
    unchanged_pages = yaml.safe_load(unchanged.read_text(encoding="utf-8"))["pages"]
    assert [p["include"] for p in unchanged_pages] == [
        "pages/cover.yaml",
        "pages/toc.yaml",
        "pages/summary.yaml",
        "pages/products.yaml",
        "pages/showcase.yaml",
        "pages/region.yaml",
        "pages/appendix.yaml",
    ]
    assert all("blocks" not in p for p in unchanged_pages)

    # Customizing component blocks inside included pages preserves component includes + overrides
    edit_req = {
        "edits": {
            "summary": {
                "blocks": {
                    "0": {"columns": 2, "width": None},
                    "1": {"tone": "normal", "with": {"items": ["맞춤 항목 1", "맞춤 항목 2"]}},
                    "2": {"with": {"title": "수정된 매출 추이"}},
                }
            },
            "region": {
                "blocks": {
                    "1": {"tone": "normal", "with": {"unit": "number"}},
                }
            },
        }
    }
    preview = editor.preview(edit_req)
    assert preview["warnings"] == []
    assert "맞춤 항목 1" in preview["markup"]
    assert "수정된 매출 추이" in preview["markup"]

    saved_path = Path(editor.save(edit_req)["path"])
    saved_pages = yaml.safe_load(saved_path.read_text(encoding="utf-8"))["pages"]
    summary_entry = next(p for p in saved_pages if p.get("include") == "pages/summary.yaml")
    assert summary_entry["blocks"] == [
        {"include": "components/kpi_cards.yaml", "columns": 2},
        {
            "include": "components/highlights_callout.yaml",
            "tone": "normal",
            "with": {"items": ["맞춤 항목 1", "맞춤 항목 2"]},
        },
        {"include": "components/trend_chart.yaml", "width": "3/5", "with": {"title": "수정된 매출 추이"}},
        {"include": "components/share_donut.yaml", "width": "2/5"},
    ]
    region_entry = next(p for p in saved_pages if p.get("include") == "pages/region.yaml")
    assert region_entry["blocks"][1]["include"] == "components/target_alert.yaml"
    assert region_entry["blocks"][1]["tone"] == "normal"
    assert region_entry["blocks"][1]["with"]["unit"] == "number"

    doc = Report.load(saved_path).build(copy_dir / "data.json", strict=True)
    summary_doc = next(p for p in doc.pages if p.id == "summary")
    assert summary_doc.blocks[0].columns == 2
    assert summary_doc.blocks[1].tone == "normal"
    assert summary_doc.blocks[2].title == "수정된 매출 추이"

    # Clearing when/width on included component blocks previews, saves, and loads cleanly
    clear_req = {
        "edits": {
            "summary": {"blocks": {"2": {"width": None, "title": "전체 너비 추이"}}},
            "region": {"blocks": {"1": {"when": None, "text": "항상 표시 경고"}}},
        }
    }
    clear_preview = editor.preview(clear_req)
    assert clear_preview["warnings"] == []
    assert "항상 표시 경고" in clear_preview["markup"]
    cleared_path = Path(editor.save(clear_req)["path"])
    cleared_doc = Report.load(cleared_path).build(copy_dir / "data.json", strict=True)
    cleared_summary = next(p for p in cleared_doc.pages if p.id == "summary")
    assert cleared_summary.blocks[2].width == 1.0
    assert cleared_summary.blocks[2].title == "전체 너비 추이"

    # Re-mounting an included page via structure also preserves nested block includes
    struct_req = {
        "structure": [
            {
                "id": "summary",
                "include": {"path": "pages/summary.yaml", "index": 0, "group": 1},
                "blocks": [0, 1, 2, 3],
            }
        ],
        "edits": {"summary": {"blocks": {"0": {"columns": 3}}}},
    }
    struct_path = Path(editor.save(struct_req)["path"])
    struct_page = yaml.safe_load(struct_path.read_text(encoding="utf-8"))["pages"][0]
    assert struct_page["include"] == "pages/summary.yaml"
    assert struct_page["blocks"][0] == {"include": "components/kpi_cards.yaml", "columns": 3}
    assert struct_page["blocks"][1] == {"include": "components/highlights_callout.yaml"}


def test_editor_removes_persistent_drag_prompts():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert "블록 드래그" not in html
    assert "grid-empty-hint" not in html
    assert "위 팔레트에서 블록을" not in html

    grid_js = (ASSETS / "grid-dnd.js").read_text(encoding="utf-8")
    assert "grid-empty-hint" not in grid_js

    css = (ASSETS / "editor.css").read_text(encoding="utf-8")
    assert ".grid-empty-hint" not in css
    assert ".resolved-preview-hint" in css

    editor_js = (ASSETS / "editor.js").read_text(encoding="utf-8")
    assert "위 팔레트에서 그리드로 드래그해" not in editor_js
    assert "이 페이지에 블록이 없습니다." in editor_js
    assert "displayPageTitle" in editor_js
    assert "rawReportTitle" in editor_js


def test_editor_resolves_titles_by_language_and_preserves_template(tmp_path):
    import re
    import shutil

    monthly_sales = Path("examples/monthly_sales/report.yaml")
    editor = Editor(monthly_sales, None)
    state = editor.state()

    # Raw template expression is preserved in state["title"]
    assert "{{" in state["title"]
    assert state["resolvedTitle"] == "한빛상사 월간 매출 리포트"
    assert "{{" not in state["resolvedTitle"]

    expected_ko_titles = {
        "cover": "한빛상사 월간 매출 리포트",
        "toc": "목차",
        "summary": "핵심 요약",
        "products": "제품별 실적",
        "showcase": "주력 제품",
        "region": "수도권 실적",
        "appendix": "부록",
    }
    assert state["resolvedPageTitles"] == expected_ko_titles
    assert state["resolvedPageSubtitles"]["summary"] == "2026년 11월 결산 기준 누적 실적"

    # Switching to English resolves all 7 pages (including disabled appendix and profile-excluded pages)
    preview_en = editor.preview({"lang": "en", "profile": "executive"})
    assert preview_en["resolvedTitle"] == "Hanbit Corp. Monthly Sales Report"
    assert "{{" not in preview_en["resolvedTitle"]
    expected_en_titles = {
        "cover": "Hanbit Corp. Monthly Sales Report",
        "toc": "Table of Contents",
        "summary": "Executive Summary",
        "products": "Product Performance",
        "showcase": "Featured Products",
        "region": "Seoul Metro Performance",
        "appendix": "Appendix",
    }
    assert preview_en["resolvedPageTitles"] == expected_en_titles
    for resolved_val in (
        preview_en["resolvedTitle"],
        *preview_en["resolvedPageTitles"].values(),
        *preview_en["resolvedPageSubtitles"].values(),
    ):
        assert "{{" not in resolved_val
        assert re.findall(r"[가-힣]+", resolved_val) == []

    # Saving with raw template title preserves the {{ i18n... }} expression cleanly
    copy_dir = tmp_path / "monthly_sales"
    shutil.copytree("examples/monthly_sales", copy_dir)
    copy_editor = Editor(copy_dir / "report.yaml", None)
    saved_path = Path(copy_editor.save({"title": state["title"], "lang": "en"})["path"])
    saved_yaml = yaml.safe_load(saved_path.read_text(encoding="utf-8"))
    assert saved_yaml["report"]["title"] == state["title"]


def test_editor_component_labels_and_clean_ui_formatting(tmp_path):
    import re

    grid_js = (ASSETS / "grid-dnd.js").read_text(encoding="utf-8")
    editor_js = (ASSETS / "editor.js").read_text(encoding="utf-8")
    assert not re.search(r"<[^>\n]*/>", grid_js)
    assert not re.search(r"<[^>\n]*/>", editor_js)
    assert '"<>"' not in grid_js
    assert "displayComponentLabel" in editor_js
    assert "displayComponentLabel" in grid_js

    monthly_sales = Path("examples/monthly_sales/report.yaml")
    editor = Editor(monthly_sales, None)
    state = editor.state()

    expected_ko = {
        "components/kpi_cards.yaml": "KPI 카드",
        "components/highlights_callout.yaml": "핵심 하이라이트",
        "components/trend_chart.yaml": "월별 매출·이익 추이",
        "components/share_donut.yaml": "판매 채널 비중",
        "components/target_alert.yaml": "목표 미달 경고",
    }
    for path, label in expected_ko.items():
        assert state["resolvedComponentLabels"][path] == label

    preview_en = editor.preview({"lang": "en"})
    expected_en = {
        "components/kpi_cards.yaml": "KPI Cards",
        "components/highlights_callout.yaml": "Key Highlights",
        "components/trend_chart.yaml": "Monthly Revenue & Profit Trend",
        "components/share_donut.yaml": "Sales Channel Share",
        "components/target_alert.yaml": "Target Shortfall Alert",
    }
    for path, label in expected_en.items():
        assert preview_en["resolvedComponentLabels"][path] == label

    # Fallback labels and expression-based component titles without i18n.components entries
    (tmp_path / "ko.yaml").write_text("custom:\n  title: 동적 차트\n", encoding="utf-8")
    (tmp_path / "en.yaml").write_text("custom:\n  title: Dynamic Chart\n", encoding="utf-8")
    (tmp_path / "report.yaml").write_text(
        "report:\n  title: Label Test\n  lang: ko\n"
        "translations:\n  ko: ko.yaml\n  en: en.yaml\npages: []\n",
        encoding="utf-8",
    )
    comp_dir = tmp_path / "components"
    comp_dir.mkdir()
    (comp_dir / "my_card.yaml").write_text("type: divider\n", encoding="utf-8")
    (comp_dir / "static_card.yaml").write_text("type: text\ntext: hi\nwith:\n  title: Static Card\n", encoding="utf-8")
    (comp_dir / "expr_chart.yaml").write_text(
        'type: chart\nchart: bar\ndata: rows\nx: name\nseries:\n  - field: value\ntitle: "{{ i18n.custom.title }}"\n',
        encoding="utf-8",
    )

    tmp_editor = Editor(tmp_path / "report.yaml", None)
    tmp_state = tmp_editor.state()
    by_path = {c["path"]: c for c in tmp_state["components"]}
    assert by_path["components/my_card.yaml"]["label"] == "my card"
    assert by_path["components/static_card.yaml"]["label"] == "Static Card"
    assert "{{" not in by_path["components/expr_chart.yaml"]["label"]
    assert tmp_state["resolvedComponentLabels"]["components/my_card.yaml"] == "my card"
    assert tmp_state["resolvedComponentLabels"]["components/static_card.yaml"] == "Static Card"
    assert tmp_state["resolvedComponentLabels"]["components/expr_chart.yaml"] == "동적 차트"

    tmp_en = tmp_editor.preview({"lang": "en"})
    assert tmp_en["resolvedComponentLabels"]["components/expr_chart.yaml"] == "Dynamic Chart"
