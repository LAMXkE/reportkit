import base64
import json
import os
from io import BytesIO
from pathlib import Path
from threading import Thread

import pytest
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

from reportkit.editor import Editor, editor_server
from reportkit.proof import Proof

STARTER = Path(__file__).resolve().parents[1] / "reportkit" / "starter" / "report.yaml"


def test_pdf_proof_pages_match_export():
    proof = Proof(*Editor(STARTER, None).export({"format": "pdf"}))
    pages = PdfReader(BytesIO(proof.original)).pages
    result = proof.prepare()
    assert result["count"] == len(pages) > 1
    for i in (1, len(pages)):
        image = Image.open(BytesIO(base64.b64decode(proof.page(i)["image"].split(",")[1])))
        box = pages[i - 1].mediabox
        assert image.width / image.height == pytest.approx(float(box.width / box.height), abs=0.002)
    with pytest.raises(ValueError):
        proof.page(0)
    with pytest.raises(ValueError):
        proof.page(len(pages) + 1)


def test_html_proof_uses_exact_output():
    proof = Proof(*Editor(STARTER, None).export({"format": "html"}))
    assert proof.prepare()["markup"].encode() == proof.original


@pytest.mark.parametrize("fmt", ["docx", "xlsx", "pptx", "hwpx"])
def test_office_proof_converts_original_bytes(monkeypatch, fmt):
    editor = Editor(STARTER, None)
    proof = Proof(*editor.export({"format": fmt}))
    pdf, _ = editor.export({"format": "pdf"})

    def convert(kind, data):
        assert kind == fmt and data == proof.original
        return "Test", pdf

    monkeypatch.setattr("reportkit.proof.print_pdf", convert)
    assert proof.prepare()["engine"] == "Test"
    assert proof.pdf == pdf


def test_unavailable_converter_retains_download(monkeypatch):
    monkeypatch.setattr("reportkit.proof.sys.platform", "linux")
    proof = Proof(b"original", "report.hwpx")
    result = proof.prepare()
    assert "warning" in result and "count" not in result
    assert result["token"] == proof.token and proof.original == b"original"


@pytest.mark.skipif(os.getenv("REPORTKIT_TEST_OFFICE") != "1", reason="Requires Chrome, Office and Hancom")
def test_browser_proof_all_formats(tmp_path):
    from playwright.sync_api import sync_playwright

    # One logical page expands into several physical pages in each print engine.
    template = tmp_path / "report.yaml"
    template.write_text(
        "report: {title: Pagination}\npages:\n  - id: details\n    title: Details\n"
        "    blocks:\n      - type: table\n        data: rows\n"
        "        columns: [{field: name, label: Product}, {field: value, label: Amount}]\n",
        encoding="utf-8",
    )
    rows = [{"name": f"Product {i}", "value": i} for i in range(150)]
    (tmp_path / "data.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    editor = Editor(template, None)
    server, url = editor_server(editor)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 850})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            page.locator("#preview-format").select_option("html")
            page.locator("#open-proof").click()
            page.frame_locator("#proof-html").locator(".page").first.wait_for()
            for fmt in ("html", "pdf", "docx", "pptx", "xlsx", "hwpx"):
                if fmt != "html":
                    page.locator("#proof-format").select_option(fmt)
                    page.locator("#proof-download").wait_for(timeout=90000)
                    assert page.locator("#proof-nav").is_visible(), page.locator("#proof-status").inner_text()
                    image = page.locator("#proof-image")
                    image.wait_for()
                    count = int(page.locator("#proof-number").get_attribute("max"))
                    assert count > 1
                    page.locator("#proof-number").fill(str(count))
                    page.locator("#proof-number").press("Enter")
                    page.wait_for_function(
                        "n => document.querySelector('#proof-image').alt.endsWith(n+'쪽')", arg=count
                    )
                    assert page.locator("#proof-next").is_disabled()
                    print(fmt, count, page.locator("#proof-status").inner_text())
                with page.expect_download() as download:
                    page.locator("#proof-download").click()
                file = download.value
                assert file.suggested_filename.endswith("." + fmt)
                assert file.path().read_bytes() == page.request.get(file.url).body()
                if fmt == "pptx":
                    assert len(Presentation(file.path()).slides) == count
                elif fmt == "pdf":
                    assert len(PdfReader(file.path()).pages) == count
            page.locator("#proof-close").click()
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
