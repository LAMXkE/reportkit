from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from hwpx import HwpxDocument
from hwpx.tools.package_validator import validate_package
from PIL import Image

from reportkit.images import load_image
from reportkit.ir import (
    RKV,
    Document,
    Paragraph,
    RBackground,
    RBand,
    RChart,
    RDivider,
    RHeading,
    RImage,
    RMetric,
    RMetrics,
    RPage,
    RSeries,
    RSpacer,
    RTable,
    RText,
    Run,
    TocEntry,
)
from reportkit.renderers.hwpx import HwpxRenderer
from reportkit.schema import PageSetup
from reportkit.theme import Theme


@pytest.fixture
def report(tmp_path):
    with BytesIO() as image:
        Image.new("RGB", (8, 6), "royalblue").save(image, format="JPEG")
        logo = load_image(image.getvalue(), tmp_path)
    cover = RPage(
        id="cover", source_id="cover", title="Editable Report", subtitle="Cover label", layout="cover",
        blocks=[RText(paragraphs=[Paragraph([Run("Cover body")])])],
        background=RBackground(color="#EFF6FF"),
    )
    toc = RPage(
        id="toc", source_id="toc", title="Contents", subtitle=None, layout="toc", blocks=[],
        toc=[TocEntry(1, "Results", "results", "results"), TocEntry(2, "Highlights", "highlights", "results")],
        show_footer=False,
    )
    results = RPage(
        id="results", source_id="results", title="Results", subtitle="Summary", layout="default",
        blocks=[
            RHeading(text="Highlights", anchor="highlights"),
            RText(align="center", paragraphs=[Paragraph([Run("성과 "), Run("굵게", bold=True)], bullet=True)]),
            RMetrics(items=[RMetric("Revenue", "125", "+15", "increase", 1, "estimate")]),
            RTable(
                header=["Region", "Sales"], rows=[["North", "125"]], total=["Total", "125"],
                aligns=["left", "right"], col_widths=[2, 1],
            ),
            RKV(items=[("Status", "Ready")]),
            RChart(width=0.5, height=1.5, categories=["Q1", "Q2"], series=[RSeries("Sales", [1, 2], "#004466")]),
            RImage(width=0.5, height=0.8, image=logo, caption="Source image", border=True),
            RSpacer(size=0.25),
            RDivider(),
        ],
    )
    return Document(
        id="report", title="Editable Report", subtitle="First quarter", author="Report author", date="2026-01-01",
        lang="en", header=RBand(left="Running header", logo=logo, background="#F0F9FF"),
        footer=RBand(left="Total: {pages}", right="{page} / {pages}"),
        setup=PageSetup(size="A3", orientation="landscape", margin_mm=19), theme=Theme(),
        pages=[cover, toc, results], logo=logo,
    )


def test_hwpx_editable_body_and_assets(report, tmp_path):
    out = tmp_path / "report.hwpx"
    assert HwpxRenderer().render(report, out) == out
    package = validate_package(out)
    assert package.ok, package
    with HwpxDocument.open(out) as doc:
        assert doc.validate().ok
        assert len(doc.sections) == 3
        assert "Cover body" in [paragraph.text for paragraph in doc.sections[0].paragraphs]
        assert "Report author · 2026-01-01" in [paragraph.text for paragraph in doc.sections[0].paragraphs]
        assert len(doc.media.images) == 2  # Reused JPEG and rendered chart PNG.
        results = doc.sections[2]
        bullet = next(paragraph for paragraph in results.paragraphs if paragraph.text == "성과 굵게")
        assert bullet.alignment == "CENTER"
        assert next(run for run in bullet.runs if run.text == "굵게").bold
        assert {link.url[1:] for link in doc.refs.hyperlinks} == {mark.name for mark in doc.refs.bookmarks}
        table = next(table for table in doc.tables if table.cell(0, 0).text == "Region")
        assert table.repeat_header
        assert table.cell(1, 1).paragraphs[0].alignment == "RIGHT"
        assert table.cell(2, 0).text == "Total"
        table.cell(1, 1).text = "126"
        bullet.runs[-1].text = "수정"
        edited = tmp_path / "edited.hwpx"
        doc.save(edited)
    with HwpxDocument.open(edited) as doc:
        assert any(p.text == "성과 수정" for p in doc.sections[2].paragraphs)
        assert any(table.cell(0, 0).text == "Region" and table.cell(1, 1).text == "126" for table in doc.tables)
    with ZipFile(out) as archive:
        png = next(name for name in archive.namelist() if name.startswith("BinData/") and name.endswith(".png"))
        assert archive.read(png).startswith(b"\x89PNG\r\n\x1a\n")


def test_hwpx_page_geometry_and_native_band_numbers(report, tmp_path):
    out = HwpxRenderer().render(report, tmp_path / "report.hwpx")
    with HwpxDocument.open(out) as doc:
        for section in doc.sections:
            size = doc.page.size(section=section)
            assert size.drawn_width == round(420 / 25.4 * 7200)
            assert size.drawn_height == round(297 / 25.4 * 7200)
            assert doc.page.margins(section=section).left == round(19 / 25.4 * 7200)
        assert doc.page.footer(section=0).text == ""
        assert doc.page.footer(section=1).text == ""
        assert doc.page.header(section=0).text == ""
        header = doc.page.header(section=2)
        assert header.text.strip() == "Running header"
        assert len(header.paragraphs[0].pictures) == 1
        picture = header.paragraphs[0].pictures[0]
        clip = picture.element.find("{*}imgClip")
        assert (int(clip.get("right")), int(clip.get("bottom"))) == (8 * 75, 6 * 75)
        assert picture.box_width != int(clip.get("right"))
        assert doc.page.page_border(section=0).fill_area == "PAPER"

        paragraph = doc.page.footer(section=2).paragraphs[0]
        fields = []
        for run in paragraph.runs:
            counter = run.element.find(".//{*}autoNum")
            if counter is not None:
                fields.append(counter.get("numType"))
            elif run.text:
                fields.append(run.text)
        assert fields == ["Total: ", "TOTAL_PAGE", "\t", "\t", "PAGE", " / ", "TOTAL_PAGE"]


@pytest.mark.parametrize(("language", "label"), [("en-GB", "No data"), ("ko", "데이터 없음")])
def test_hwpx_empty_table_label(report, tmp_path, language, label):
    page = replace(report.pages[2], blocks=[RTable(header=["Heading", "Second column"])])
    doc = replace(report, lang=language, header=None, footer=None, pages=[page])
    out = HwpxRenderer().render(doc, tmp_path / "empty-table.hwpx")
    with HwpxDocument.open(out) as result:
        table = result.tables[0]
        assert table.cell(1, 0).text == label
        assert table.cell(1, 0).span == (1, 2)
