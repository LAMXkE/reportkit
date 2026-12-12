import json
import os
from io import BytesIO

import numpy as np
import pypdfium2 as pdfium
import pytest
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from reportkit import Report
from reportkit.charts import render_chart
from reportkit.ir import RChart, RSeries
from reportkit.proof import print_pdf
from reportkit.theme import Theme


def make_report(folder, blocks):
    path = folder / "report.yaml"
    path.write_text(json.dumps({"report": {"title": "Fit"}, "pages": [{"id": "test", "blocks": blocks}]}))
    return Report.load(path)


@pytest.mark.parametrize("kind", ["bar", "hbar", "donut"])
def test_dense_legend_has_clear_outer_margin(kind):
    theme = Theme()
    palette = theme.colors.palette
    chart = RChart(
        chart=kind,
        height=1.4,
        legend=True,
        transparent_background=True,
        categories=[f"Category {i} with a long label" for i in range(10)],
        series=[
            RSeries(f"A very long legend for comparison {i}", [10] * 10, palette[i % 4])
            for i in range(1 if kind == "donut" else 6)
        ],
        point_colors=palette * 4,
    )
    pic = Image.open(BytesIO(render_chart(chart, theme, 1.8, "png", 110)))
    left, top, right, bottom = pic.getbbox()
    assert min(left, top, pic.width - right, pic.height - bottom) >= 3


@pytest.mark.parametrize("fmt", ["pdf", "html", "docx", "hwpx", "pptx", "xlsx"])
def test_top_and_bottom_of_picture_print_together(tmp_path, fmt):
    if fmt != "pdf" and os.getenv("REPORTKIT_TEST_OFFICE") != "1":
        pytest.skip("Requires local Office and Hancom print engines")
    image = Image.new("RGB", (300, 600), "white")
    image.paste("red", (0, 0, 300, 36))
    image.paste("blue", (0, 564, 300, 600))
    image.save(tmp_path / "stripes.png")
    report = make_report(
        tmp_path,
        [
            {"type": "text", "text": "Before"},
            {"type": "spacer", "size": 7.9 if fmt != "pptx" else 4},
            {"type": "image", "height": 4, "src": "stripes.png", "caption": "After"},
        ],
    )
    raw = report.render_bytes({}, fmt)
    if fmt == "html":
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            tab = browser.new_page()
            tab.set_content(raw.decode())
            pdf = tab.pdf(prefer_css_page_size=True, print_background=True)
            browser.close()
    else:
        pdf = raw if fmt == "pdf" else print_pdf(fmt, raw)[1]
    red, blue = [], []
    with pdfium.PdfDocument(pdf) as doc:
        for index in range(len(doc)):
            page = doc[index]
            rgb = np.asarray(page.render(scale=1).to_pil().convert("RGB"))
            if ((rgb[:, :, 0] > 210) & (rgb[:, :, 1] < 45) & (rgb[:, :, 2] < 45)).sum() > 100:
                red.append(index)
            if ((rgb[:, :, 2] > 210) & (rgb[:, :, 0] < 45) & (rgb[:, :, 1] < 45)).sum() > 100:
                blue.append(index)
    assert len(red) == 1 and red == blue


def test_oversize_image_scaled_to_body(tmp_path):
    Image.new("RGB", (80, 1000), "red").save(tmp_path / "portrait.png")
    report = make_report(tmp_path, [{"type": "image", "height": 24, "src": "portrait.png", "caption": "End"}])
    with pdfium.PdfDocument(report.render_bytes({}, "pdf")) as doc:
        assert len(doc) == 1
        assert "End" in doc[0].get_textpage().get_text_bounded()


@pytest.mark.parametrize("show_values", [True, False])
def test_pptx_horizontal_values_have_room_outside_bars(tmp_path, show_values):
    from pptx.enum.chart import XL_LABEL_POSITION, XL_TICK_LABEL_POSITION

    report = make_report(
        tmp_path,
        [
            {
                "type": "chart",
                "chart": "hbar",
                "show_values": show_values,
                "data": [{"product": "S2", "sales": 2140000000}, {"product": "A9", "sales": 1870000000}],
                "x": "product",
                "series": [{"field": "sales"}],
                "value_format": "compact_ko",
            }
        ],
    )
    deck = Presentation(BytesIO(report.render_bytes({}, "pptx")))
    chart = next(s.chart for s in deck.slides[0].shapes if s.has_chart)
    axis = chart.value_axis
    assert chart.series[0].values == (21.4, 18.7)
    if show_values:
        assert axis.maximum_scale > 21.4
        assert axis.tick_label_position == XL_TICK_LABEL_POSITION.NONE
        labels = chart.plots[0].data_labels
        assert labels.position == XL_LABEL_POSITION.OUTSIDE_END
        assert labels.number_format == '#,##0.0"억"'
    else:
        assert axis.tick_label_position != XL_TICK_LABEL_POSITION.NONE
        assert axis.maximum_scale is None


def test_dense_native_chart_uses_full_legend_image(tmp_path):
    report = make_report(
        tmp_path,
        [
            {
                "type": "chart",
                "chart": "donut",
                "legend": True,
                "x": "label",
                "data": [{"label": "Long category " * 10 + str(i), "v": 1} for i in range(3)],
                "series": [{"field": "v"}],
            }
        ],
    )
    files = report.render({}, formats=["pptx", "xlsx"], out_dir=tmp_path)
    deck = Presentation(files["pptx"])
    assert any(hasattr(shape, "image") for shape in deck.slides[0].shapes)
    sheet = load_workbook(files["xlsx"]).worksheets[0]
    assert len(sheet._images) == 1
    assert len(report.last_warnings) == 2


def test_compact_flex_moves_to_next_pdf_page_intact(tmp_path):
    report = make_report(
        tmp_path,
        [
            {"type": "text", "text": "Before"},
            {"type": "spacer", "size": 8.6},
            {
                "type": "flex",
                "direction": "column",
                "items": [
                    {"type": "text", "text": "FirstMarker"},
                    {"type": "spacer", "size": 1.5},
                    {"type": "text", "text": "LastMarker"},
                ],
            },
        ],
    )
    with pdfium.PdfDocument(report.render_bytes({}, "pdf")) as doc:
        texts = [doc[i].get_textpage().get_text_bounded() for i in range(len(doc))]
    assert len(texts) == 2 and "Before" in texts[0]
    assert "FirstMarker" in texts[1] and "LastMarker" in texts[1]


def test_oversize_flex_is_split_between_children(tmp_path):
    blocks = [{"type": "text", "text": f"Marker{i}"} for i in range(32)]
    report = make_report(tmp_path, [{"type": "flex", "direction": "column", "items": blocks}])
    deck = Presentation(BytesIO(report.render_bytes({}, "pptx")))
    assert len(deck.slides) > 1
    shapes = [shape for slide in deck.slides for shape in slide.shapes if shape.has_text_frame]
    assert [s.text for s in shapes if s.text.startswith("Marker")] == [b["text"] for b in blocks]
    assert all(s.top + s.height <= deck.slide_height for s in shapes)
