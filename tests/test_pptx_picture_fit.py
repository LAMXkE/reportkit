"""Check both the PowerPoint geometry and the visible edges after printing."""

import json
import os
from io import BytesIO
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from reportkit import Report
from reportkit.proof import print_pdf


def picture_report(folder, slide):
    portrait = Image.new("RGB", (300, 900), "white")
    portrait.paste("red", (0, 0, 300, 70))
    portrait.paste("blue", (0, 830, 300, 900))
    portrait.paste("lime", (0, 70, 25, 830))
    portrait.paste("magenta", (275, 70, 300, 830))
    portrait.save(folder / "portrait.png")
    Image.new("RGB", (1800, 50), "black").save(folder / "logo.png")
    picture = {"type": "image", "height": 12, "src": "portrait.png", "caption": "Full picture"}
    report = {
        "report": {"title": "Test", "logo": "logo.png", "author": "ReportKit"},
        "page_setup": {"slide": slide},
        "pages": [
            {"id": "cover", "layout": "cover", "blocks": [picture]},
            {"id": "body", "blocks": [picture]},
            {
                "id": "nested",
                "blocks": [
                    {
                        "type": "flex",
                        "items": [
                            {"type": "text", "text": "Details"},
                            {**picture, "align": "right"},
                        ],
                    }
                ],
            },
        ],
    }
    path = folder / "report.yaml"
    path.write_text(json.dumps(report), encoding="utf-8")
    return Report.load(path).render_bytes({}, "pptx")


@pytest.mark.parametrize("size", ["16:9", "4:3", "paper"])
def test_pptx_pictures_stay_inside_slide(tmp_path, size):
    deck = Presentation(BytesIO(picture_report(tmp_path, size)))
    originals = []
    for slide in deck.slides:
        for shape in slide.shapes:
            if shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
                continue
            originals.append(shape.image.size)
            w, h = shape.image.size
            assert shape.width / shape.height == pytest.approx(w / h, rel=0.0001)
            assert 0 <= shape.left < shape.left + shape.width <= deck.slide_width + 1
            assert 0 <= shape.top < shape.top + shape.height <= deck.slide_height + 1
            assert not any((shape.crop_top, shape.crop_bottom, shape.crop_left, shape.crop_right))
            if w == 300:
                caption = next(s for s in slide.shapes if s.has_text_frame and s.text == "Full picture")
                assert shape.top + shape.height <= caption.top
                assert caption.top + caption.height <= deck.slide_height
    assert originals == [(1800, 50), (300, 900), (300, 900), (300, 900)]


def test_explicit_cover_crops_in_powerpoint_without_discarding_pixels(tmp_path):
    path = tmp_path / "wide.png"
    Image.new("RGB", (1000, 100), "red").save(path)
    template = tmp_path / "report.yaml"
    template.write_text(
        "report: {title: Crop}\npages:\n  - id: test\n    blocks:\n"
        "      - {type: image, src: wide.png, fit: cover, height: 3}\n",
        encoding="utf-8",
    )
    deck = Presentation(BytesIO(Report.load(template).render_bytes({}, "pptx")))
    pic = next(s for s in deck.slides[0].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
    assert pic.image.blob == path.read_bytes()
    assert 0 < pic.crop_left == pic.crop_right < 0.5
    assert pic.crop_top == pic.crop_bottom == 0


def test_gallery_keeps_original_images():
    folder = Path(__file__).resolve().parents[1] / "examples" / "monthly_sales"
    report = Report.load(folder / "report.yaml")
    data = folder / "data.json"
    pages = {pid: pid == "showcase" for pid in report.page_ids()}
    doc = report.build(data, fmt="pptx", pages=pages)
    originals = [block.image.data for block in doc.pages[0].blocks if block.kind == "image"]
    deck = Presentation(BytesIO(report.render_bytes(data, "pptx", pages=pages)))
    pictures = [
        s.image.blob for slide in deck.slides for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(originals) == 3
    assert all(blob in pictures for blob in originals)


@pytest.mark.skipif(os.getenv("REPORTKIT_TEST_OFFICE") != "1", reason="Requires local PowerPoint")
def test_powerpoint_print_preserves_all_four_edges(tmp_path):
    engine, pdf = print_pdf("pptx", picture_report(tmp_path, "16:9"))
    assert engine == "PowerPoint"
    with pdfium.PdfDocument(pdf) as doc:
        assert len(doc) == 3
        for index in range(len(doc)):
            page = doc[index]
            pixels = np.asarray(page.render(scale=2).to_pil().convert("RGB"), dtype=int)
            for color in ((255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 0, 255)):
                assert (np.abs(pixels - color).max(axis=2) < 45).sum() > 50, (index, color)
