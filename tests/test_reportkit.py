import json
import shutil
from pathlib import Path

import pytest
import yaml
from docx import Document as Docx
from pptx import Presentation
from pypdf import PdfReader

from reportkit import Report, ResolveError, TemplateError
from reportkit.formatting import format_value
from reportkit.layout import group_rows, parse_width

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "monthly_sales" / "report.yaml"
DATA = json.loads((EXAMPLE.parent / "data.json").read_text(encoding="utf-8"))


def page_ids(doc):
    return [p.source_id for p in doc.pages]


# ------------------------------------------------------------ 포맷
@pytest.mark.parametrize(
    "value, spec, expected",
    [
        (1234.5, "number", "1,234"),
        (1234.5, "number:1", "1,234.5"),
        (0.1234, "percent:1", "12.3%"),
        (0.05, "+percent:1", "+5.0%"),
        (-0.05, "+percent:1", "-5.0%"),
        (1234, "currency", "₩1,234"),
        (1234, "currency:USD", "$1,234.00"),
        (1234, "won", "1,234원"),
        (912_000_000, "compact_ko", "9.1억"),
        (35_000, "compact_ko", "3.5만"),
        (1_200_000, "compact", "1.2M"),
        ("2026-12-01", "date:%Y년 %m월", "2026년 12월"),
        (3.14159, "{:.2f}", "3.14"),
        (None, "number", "-"),
    ],
)
def test_format_value(value, spec, expected):
    assert format_value(value, spec) == expected


def test_unknown_format():
    with pytest.raises(ValueError):
        format_value(1, "bogus")


def test_layout_rows():
    assert parse_width("1/2") == 0.5 and parse_width("25%") == 0.25

    class B:
        def __init__(self, w):
            self.width = w

    rows = group_rows([B(0.5), B(0.5), B(1), B(0.6), B(0.6)])
    assert [len(r) for r in rows] == [2, 1, 1, 1]


# ------------------------------------------------------------ 페이지 on/off
def test_default_pages_and_repeat():
    doc = Report.load(EXAMPLE).build(DATA)
    assert page_ids(doc) == ["cover", "toc", "summary", "products", "showcase", "region", "region", "region"]
    assert [p.id for p in doc.pages if p.source_id == "region"] == ["region-1", "region-2", "region-3"]
    assert doc.pages[5].title == "수도권 실적"


def test_toggle_by_argument():
    doc = Report.load(EXAMPLE).build(DATA, pages={"products": False, "appendix": "on"})
    assert "products" not in page_ids(doc) and page_ids(doc)[-1] == "appendix"


def test_toggle_in_data_json():
    data = {**DATA, "_report": {"pages": {"region": False}}}
    assert "region" not in page_ids(Report.load(EXAMPLE).build(data))


def test_argument_beats_data():
    data = {**DATA, "_report": {"pages": {"region": False}}}
    assert "region" in page_ids(Report.load(EXAMPLE).build(data, pages={"region": True}))


def test_profile():
    rep = Report.load(EXAMPLE)
    assert page_ids(rep.build(DATA, profile="executive")) == ["cover", "summary"]
    assert page_ids(rep.build(DATA, profile="sales"))[:3] == ["cover", "toc", "products"]
    assert page_ids(rep.build(DATA, profile="executive", pages={"appendix": True})) == [
        "cover",
        "summary",
        "appendix",
    ]


def test_page_when_condition():
    data = {k: v for k, v in DATA.items() if k != "notes"}
    assert "appendix" not in page_ids(Report.load(EXAMPLE).build(data, pages={"appendix": True}))


def test_unknown_page_id_is_error():
    with pytest.raises(ResolveError):
        Report.load(EXAMPLE).build(DATA, pages={"nope": False})


def test_block_when():
    doc = Report.load(EXAMPLE).build(DATA)
    regions = [p for p in doc.pages if p.source_id == "region"]
    kinds = [[b.kind for b in p.blocks] for p in regions]
    # 충청권(2번째)만 목표 미달 → 안내 문구(text) 있음
    assert "text" not in kinds[0] and "text" in kinds[1] and "text" not in kinds[2]


# ------------------------------------------------------------ 값 바인딩
def test_table_values():
    doc = Report.load(EXAMPLE).build(DATA)
    table = next(b for b in doc.pages[3].blocks if b.kind == "table")
    assert table.rows[0][0] == "스마트 정수기 S2"  # 매출 내림차순
    assert table.rows[0][-1] == "6.6억"  # 계산 컬럼 21.4억 × 31%
    assert table.total[0] == "합계" and table.total[2] == "91.6억"
    assert table.aligns[2] == "right" and table.aligns[1] == "center"


def test_metrics_sentiment():
    doc = Report.load(EXAMPLE).build(DATA)
    m = doc.pages[2].blocks[0].items
    assert m[0].value == "91.6억" and m[0].delta == "+8.1%" and m[0].sentiment == 1
    assert m[3].sentiment == -1  # 판관비 증가는 나쁨 (good: down)


def test_strict_mode_catches_typo(tmp_path):
    tpl = {
        "report": {"title": "t"},
        "pages": [{"id": "p", "blocks": [{"type": "text", "text": "{{ nothing.here }}"}]}],
    }
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    assert Report.load(path).build({}).pages[0].blocks == []  # 느슨한 모드: 빈 텍스트는 생략
    with pytest.raises(ResolveError):
        Report.load(path).build({}, strict=True)


# ------------------------------------------------------------ 템플릿 검증
def test_schema_rejects_unknown_key(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        "report: {title: t}\npages:\n  - id: a\n    blocks:\n      - {type: text, txt: oops}\n",
        encoding="utf-8",
    )
    with pytest.raises(TemplateError):
        Report.load(path)


def test_include_override_and_theme_extends(tmp_path):
    (tmp_path / "p.yaml").write_text("id: a\nblocks: [{type: text, text: hi}]\n", encoding="utf-8")
    (tmp_path / "r.yaml").write_text(
        "report: {title: t}\n"
        "theme: {extends: default, colors: {primary: '#112233'}}\n"
        "pages:\n  - include: p.yaml\n    enabled: false\n",
        encoding="utf-8",
    )
    rep = Report.load(tmp_path / "r.yaml")
    assert rep.template.pages[0].enabled is False
    assert rep.theme.colors.primary == "#112233" and rep.theme.colors.accent == "#E07A1F"


# ------------------------------------------------------------ 렌더러
def _image_template(tmp_path):
    from PIL import Image

    Image.new("RGB", (200, 100), "#1F4E79").save(tmp_path / "logo.png")
    tpl = {
        "report": {"title": "이미지 테스트"},
        "pages": [
            {
                "id": "p",
                "title": "그림",
                "blocks": [
                    {"type": "image", "src": "logo.png", "caption": "로고", "width": "1/2"},
                    {"type": "kv", "width": "1/2", "items": [{"label": "a", "value": 1}]},
                    {"type": "spacer"},
                    {"type": "divider"},
                    {
                        "type": "chart",
                        "chart": "stacked_bar",
                        "data": "rows",
                        "x": "k",
                        "series": [{"field": "a"}, {"field": "b"}],
                        "show_values": True,
                    },
                    {"type": "chart", "chart": "area", "data": "rows", "x": "k", "series": [{"field": "a"}]},
                    {"type": "chart", "chart": "pie", "data": "rows", "x": "k", "series": [{"field": "a"}]},
                    {"type": "table", "data": "empty"},
                ],
            }
        ],
    }
    (tmp_path / "r.yaml").write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    return tmp_path / "r.yaml", {
        "rows": [{"k": "x", "a": 1, "b": 2}, {"k": "y", "a": 3, "b": None}],
        "empty": [],
    }


@pytest.mark.parametrize("fmt", ["html", "docx", "pptx", "xlsx", "hwpx"])
def test_all_block_types_render(tmp_path, fmt):
    path, data = _image_template(tmp_path)
    out = Report.load(path).render(data, formats=[fmt], out_dir=tmp_path / "out")[fmt]
    assert out.stat().st_size > 1000


def test_render_example_office(tmp_path):
    res = Report.load(EXAMPLE).render(DATA, formats=["html", "docx", "pptx"], out_dir=tmp_path)
    html = res["html"].read_text(encoding="utf-8")
    assert html.count('<section class="page') == 8 and "<svg" in html
    assert "&#34;" not in html.split("</style>")[0]
    assert 'href="#summary"' in html and "band--head" in html and "1 / 8" not in html  # 표지엔 바닥글 없음

    d = Docx(res["docx"])
    assert [p.text for p in d.paragraphs if p.style.name == "Heading 1"][:2] == ["핵심 요약", "제품별 실적"]

    prs = Presentation(res["pptx"])
    charts = [s for slide in prs.slides for s in slide.shapes if s.has_chart]
    assert len(prs.slides) >= 8 and len(charts) == 6  # 요약 2 + 제품 1 + 지역 3
    toc_slide = prs.slides[1]
    linked = [sh for sh in toc_slide.shapes if sh.click_action.target_slide is not None]
    assert len(linked) == 6 and linked[0].text_frame.text.endswith("3")


def test_render_pdf_reportlab(tmp_path):
    res = Report.load(EXAMPLE).render(DATA, formats=["pdf"], out_dir=tmp_path)
    reader = PdfReader(res["pdf"])
    assert len(reader.pages) == 8
    toc_text = reader.pages[1].extract_text()
    assert "핵심 요약" in toc_text and "3" in toc_text  # 목차에 실제 쪽 번호
    assert "2 / 8" in toc_text  # 바닥글 {page} / {pages}
    assert [o.title for o in reader.outline][:2] == ["핵심 요약", "제품별 실적"]  # PDF 책갈피


@pytest.mark.skipif(
    not any(shutil.which(c) for c in ("google-chrome", "chromium", "chromium-browser")),
    reason="Chrome 없음",
)
def test_render_pdf_chrome(tmp_path):
    res = Report.load(EXAMPLE).render(
        DATA, formats=["pdf"], out_dir=tmp_path, profile="executive", options={"pdf_engine": "chrome"}
    )
    assert len(PdfReader(res["pdf"]).pages) == 2


# ------------------------------------------------------------ 이미지/머리글/배경/목차
def _png_bytes(color="#1F4E79", size=(40, 20)):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_image_sources(tmp_path):
    import base64

    from reportkit.images import ImageError, fit_image, load_image, with_opacity

    raw = _png_bytes()
    (tmp_path / "a.png").write_bytes(raw)
    b64 = base64.b64encode(raw).decode()
    for src in ("a.png", str(tmp_path / "a.png"), f"data:image/png;base64,{b64}", b64, raw):
        img = load_image(src, tmp_path)
        assert (img.width, img.height) == (40, 20)
    with pytest.raises(ImageError):
        load_image("missing.png", tmp_path)
    with pytest.raises(ImageError):
        load_image(b"<svg xmlns='x'></svg>", tmp_path)

    img = load_image(raw, tmp_path)
    assert fit_image(img, 1, 1, "cover").image.width == 20  # 정사각형으로 잘림
    pl = fit_image(img, 4, 4, "contain")
    assert pl.w == 4 and pl.h == 2 and pl.y == 1
    assert with_opacity(img, 0.5).mime == "image/png"


def _band_template(tmp_path, extra: dict):
    (tmp_path / "logo.png").write_bytes(_png_bytes())
    tpl = {
        "report": {"title": "머리글 테스트"},
        "header": {"left": "왼쪽", "right": "{page}/{pages}", "logo": "logo.png", "background": "#123456"},
        "footer": "바닥",
        "background": {"image": "logo.png", "opacity": 0.1},
        "pages": [
            {"id": "c", "layout": "cover", "title": "표지"},
            {"id": "t", "layout": "toc", "title": "목차", "toc_depth": 2},
            {"id": "a", "title": "가", "blocks": [{"type": "heading", "text": "가-1", "level": 1}]},
            {"id": "b", "title": "나", "header": False, "background": False},
        ],
        **extra,
    }
    (tmp_path / "r.yaml").write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    return Report.load(tmp_path / "r.yaml")


def test_bands_backgrounds_toc_resolved(tmp_path):
    doc = _band_template(tmp_path, {}).build({})
    assert doc.header.logo is not None and doc.header.color == "#FFFFFF" and not doc.header.border
    assert doc.footer.texts(2, 5) == ("바닥", "", "2 / 5")
    cover, toc, a, b = doc.pages
    assert not doc.page_has_header(cover) and doc.page_has_header(a) and not doc.page_has_header(b)
    assert cover.background is None and a.background is not None and b.background is None
    assert [(e.level, e.title) for e in toc.toc] == [(1, "가"), (2, "가-1"), (1, "나")]
    assert doc.margin_top_mm >= doc.header.height_mm


@pytest.mark.parametrize("fmt", ["html", "docx", "pptx", "pdf"])
def test_bands_render(tmp_path, fmt):
    rep = _band_template(tmp_path, {})
    out = rep.render({}, formats=[fmt], out_dir=tmp_path / "out")[fmt]
    assert out.stat().st_size > 1000
    if fmt == "pdf":
        r = PdfReader(out)
        assert "3/4" in r.pages[2].extract_text()  # 머리글 쪽 번호
        assert "가-1" in r.pages[1].extract_text()  # 목차 2단계
    if fmt == "docx":
        d = Docx(out)
        assert len(d.sections) == 4
        xml = d.sections[2].header._element.xml
        assert 'behindDoc="1"' in xml and "PAGE" in xml


def test_block_repeat_gallery(tmp_path):
    raw = _png_bytes()
    import base64

    uri = "data:image/png;base64," + base64.b64encode(raw).decode()
    tpl = {
        "report": {"title": "t"},
        "pages": [
            {
                "id": "p",
                "blocks": [
                    {
                        "type": "image",
                        "repeat": {"over": "items", "as": "it"},
                        "width": "1/3",
                        "src": "{{ it.img }}",
                        "caption": "{{ it.name }} ({{ loop.index }})",
                        "fit": "cover",
                        "height": 1,
                    }
                ],
            }
        ],
    }
    (tmp_path / "r.yaml").write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    doc = Report.load(tmp_path / "r.yaml").build({"items": [{"name": n, "img": uri} for n in "가나다"]})
    imgs = doc.pages[0].blocks
    assert [b.caption for b in imgs] == ["가 (1)", "나 (2)", "다 (3)"] and imgs[0].width == pytest.approx(
        1 / 3
    )
    assert len(group_rows(imgs)) == 1


def test_pdf_font_fallback_warns(tmp_path, monkeypatch):
    """한글 TTF 를 못 찾아도 PDF 는 만들어지고 경고가 남는다."""
    from reportkit.renderers import pdf_fonts

    monkeypatch.delenv("REPORTKIT_PDF_FONT", raising=False)
    monkeypatch.delenv("REPORTKIT_PDF_FONT_BOLD", raising=False)
    monkeypatch.setattr(pdf_fonts, "KNOWN", [])
    monkeypatch.setattr(pdf_fonts, "_fc_list_pair", lambda: (None, None))
    monkeypatch.setattr(pdf_fonts, "_package_pair", lambda: (None, None))
    pdf_fonts.register_fonts.cache_clear()
    try:
        rep = Report.load(EXAMPLE)
        res = rep.render(DATA, formats=["pdf"], out_dir=tmp_path, profile="executive")
        assert res["pdf"].stat().st_size > 1000
        assert any("fonts-nanum" in w for w in rep.last_warnings)
    finally:
        pdf_fonts.register_fonts.cache_clear()


def test_strict_catches_data_typo(tmp_path):
    tpl = {
        "report": {"title": "t"},
        "pages": [
            {
                "id": "p",
                "blocks": [
                    {"type": "chart", "chart": "bar", "data": "montly", "x": "m", "series": [{"field": "v"}]},
                    {"type": "text", "when": "{{ optional is defined }}", "text": "선택 데이터"},
                ],
            }
        ],
    }
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    rep = Report.load(path)
    with pytest.raises(ResolveError, match="montly"):
        rep.build({"monthly": []}, strict=True)
    doc = rep.build({"montly": [{"m": "1", "v": 1}]}, strict=True)  # 'is defined' 는 strict 에서도 안전
    assert [b.kind for b in doc.pages[0].blocks] == ["chart"]


def test_render_bytes():
    rep = Report.load(EXAMPLE)
    pdf = rep.render_bytes(DATA, "pdf", profile="executive")
    assert pdf[:5] == b"%PDF-"
    assert rep.render_bytes(DATA, "pptx", profile="executive")[:2] == b"PK"


def test_data_values_are_not_evaluated(tmp_path):
    """데이터 안의 {{ }} 는 템플릿으로 실행되지 않는다."""
    tpl = {
        "report": {"title": "t"},
        "pages": [
            {
                "id": "p",
                "blocks": [
                    {"type": "metrics", "items": "kpis"},
                    {"type": "text", "text": "{{ note }}"},
                ],
            }
        ],
    }
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump(tpl, allow_unicode=True), encoding="utf-8")
    data = {"secret": "S3CRET", "note": "{{ secret }}", "kpis": [{"label": "{{ secret }}", "value": 1}]}
    doc = Report.load(path).build(data)
    metric, text = doc.pages[0].blocks
    assert metric.items[0].label == "{{ secret }}"
    assert text.paragraphs[0].plain == "{{ secret }}"


def test_import_translations(tmp_path):
    locales = tmp_path / "locales"
    locales.mkdir()
    (locales / "ko.yaml").write_text('summary: { title: "요약", note: "{{ secret }}" }', encoding="utf-8")
    (locales / "en.yaml").write_text('summary: { title: "Summary" }', encoding="utf-8")
    (tmp_path / "page.yaml").write_text(
        'id: summary\ntitle: "{{ i18n.summary.title }}"\nblocks:\n'
        '  - { type: text, text: "{{ i18n.summary.note | default(data.i18n.note) }}" }\n',
        encoding="utf-8",
    )
    path = tmp_path / "report.yaml"
    path.write_text(
        'report: { lang: ko, title: "{{ i18n.summary.title }}" }\n'
        'translations: { ko: locales/ko.yaml, en: locales/en.yaml }\n'
        'pages:\n  - include: page.yaml\n',
        encoding="utf-8",
    )

    report = Report.load(path)
    data = {"secret": "private", "i18n": {"note": "Data note"}}
    english = report.render_bytes(data, "html", lang="en", strict=True).decode("utf-8")
    assert '<html lang="en">' in english
    assert "Summary" in english
    assert "Data note" in english

    korean = report.build(data, strict=True)
    assert korean.lang == "ko"
    assert korean.title == korean.pages[0].title == "요약"
    assert korean.pages[0].blocks[0].paragraphs[0].plain == "{{ secret }}"
    with pytest.raises(ResolveError, match="fr.*en, ko"):
        report.build(data, lang="fr")

    (locales / "en.yaml").write_text("summary: {}", encoding="utf-8")
    with pytest.raises(ResolveError, match=r"i18n\.summary\.title"):
        Report.load(path).build(data, lang="en", strict=True)


@pytest.mark.parametrize("catalog", [None, "summary: [bad]", "summary: 123"])
def test_invalid_translation_file(tmp_path, catalog):
    path = tmp_path / "report.yaml"
    path.write_text("report: { title: title }\ntranslations: { ko: ko.yaml }\npages: []\n", encoding="utf-8")
    if catalog is not None:
        (tmp_path / "ko.yaml").write_text(catalog, encoding="utf-8")

    with pytest.raises(TemplateError, match=r"ko\.yaml"):
        Report.load(path)


# ------------------------------------------------------------ 예제 / init / schema
@pytest.mark.parametrize("name", ["monthly_sales", "block_catalog"])
def test_examples_render_strict(tmp_path, name):
    folder = ROOT / "examples" / name
    res = Report.load(folder / "report.yaml").render(
        folder / "data.json", formats=["html", "pptx", "docx", "pdf"], out_dir=tmp_path, strict=True
    )
    assert all(p.stat().st_size > 5000 for p in res.values())


@pytest.mark.parametrize(
    "args, expected",
    [
        ([], ["html"]),
        (["-f", "pdf,pptx"], ["pdf", "pptx"]),
        (["-f", "pdf", "-f", "pptx"], ["pdf", "pptx"]),
        (["-f", "pdf,pptx", "--format", "docx,pdf"], ["pdf", "pptx", "docx"]),
        (["-f", "xlsx", "-f", "hwpx"], ["xlsx", "hwpx"]),
        (["-f", "all"], ["html", "pdf", "docx", "pptx", "xlsx", "hwpx"]),
    ],
)
def test_cli_render_formats(tmp_path, capsys, args, expected):
    from reportkit.cli import main

    template = tmp_path / "report.yaml"
    template.write_text("report: { title: Test }\npages: [{ id: summary }]\n", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["render", str(template), "-o", str(out), *args]) == 0
    assert {path.suffix for path in out.iterdir()} == {f".{fmt}" for fmt in expected}
    assert [line.split()[0] for line in capsys.readouterr().out.splitlines()] == expected


def test_init_and_schema(tmp_path):
    from reportkit.cli import main

    target = tmp_path / "new"
    assert main(["init", str(target)]) == 0
    assert main(["init", str(target)]) == 2  # 비어 있지 않은 폴더
    res = Report.load(target / "report.yaml").render(
        target / "data.json", formats=["html"], out_dir=tmp_path, strict=True
    )
    assert res["html"].exists()

    jsonschema = pytest.importorskip("jsonschema")
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (target / "schemas").glob("*.json")}
    for yml in [target / "report.yaml", EXAMPLE, ROOT / "examples" / "block_catalog" / "report.yaml"]:
        jsonschema.validate(yaml.safe_load(yml.read_text(encoding="utf-8")), schemas["report.schema.json"])
    for yml in list((target / "pages").glob("*.yaml")) + list((EXAMPLE.parent / "pages").glob("*.yaml")):
        jsonschema.validate(yaml.safe_load(yml.read_text(encoding="utf-8")), schemas["page.schema.json"])
    jsonschema.validate(
        yaml.safe_load((ROOT / "reportkit/themes/dark-green.yaml").read_text(encoding="utf-8")),
        schemas["theme.schema.json"],
    )


def test_committed_schemas_up_to_date():
    """schema.py 를 고쳤으면 `reportkit schema -o schemas` 로 다시 내보내야 한다."""
    from reportkit.schema_export import build_schemas

    for name, schema in build_schemas().items():
        committed = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
        assert committed == schema, f"schemas/{name} 이 오래됨: reportkit schema -o schemas 실행"


# ------------------------------------------------------------ 컴포넌트(include + with) / 출력 포맷 제한
def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def test_component_include_with_vars(tmp_path):
    # 블록 두 개짜리 컴포넌트, 기본값 with 를 가진다
    _write(
        tmp_path / "components" / "kpi.yaml",
        [
            {"type": "heading", "text": "{{ title }}", "with": {"title": "기본 제목", "unit": "won"}},
            {
                "type": "kv",
                "with": {"unit": "won"},
                "items": [{"label": "값", "value": "{{ v }}", "format": "number"}],
            },
        ],
    )
    _write(
        tmp_path / "pages" / "p.yaml",
        {
            "id": "p",
            "blocks": [
                {"include": "../components/kpi.yaml", "with": {"v": "{{ a }}"}},
                {"include": "../components/kpi.yaml", "with": {"title": "두 번째", "v": "{{ b * 2 }}"}},
            ],
        },
    )
    _write(tmp_path / "r.yaml", {"report": {"title": "t"}, "pages": [{"include": "pages/p.yaml"}]})
    rep = Report.load(tmp_path / "r.yaml")
    # include 쪽 with 와 컴포넌트 기본 with 가 키 단위로 합쳐짐
    assert rep.template.pages[0].blocks[0].with_ == {"title": "기본 제목", "unit": "won", "v": "{{ a }}"}
    blocks = rep.build({"a": 1000, "b": 21}, strict=True).pages[0].blocks
    assert [b.text for b in blocks if b.kind == "heading"] == ["기본 제목", "두 번째"]
    assert [b.items[0][1] for b in blocks if b.kind == "kv"] == ["1,000", "42"]


def test_page_include_with_vars(tmp_path):
    """같은 페이지 파일을 다른 값으로 두 번 include."""
    _write(
        tmp_path / "pages" / "sec.yaml",
        {"id": "sec", "title": "{{ name }} 현황", "blocks": [{"type": "table", "data": "{{ rows }}"}]},
    )
    _write(
        tmp_path / "r.yaml",
        {
            "report": {"title": "t"},
            "pages": [
                {"include": "pages/sec.yaml", "id": "east", "with": {"name": "동부", "rows": "{{ east }}"}},
                {"include": "pages/sec.yaml", "id": "west", "with": {"name": "서부", "rows": "{{ west }}"}},
            ],
        },
    )
    doc = Report.load(tmp_path / "r.yaml").build(
        {"east": [{"a": 1}], "west": [{"a": 2}, {"a": 3}]}, strict=True
    )
    assert [(p.id, p.title, len(p.blocks[0].rows)) for p in doc.pages] == [
        ("east", "동부 현황", 1),
        ("west", "서부 현황", 2),
    ]


def _format_template(tmp_path, formats=None):
    tpl = {
        "report": {"title": "t"},
        "pages": [
            {"id": "toc", "layout": "toc", "title": "목차"},
            {
                "id": "doc_only",
                "title": "문서 전용",
                "formats": ["pdf", "docx", "html"],
                "blocks": [{"type": "text", "text": "x"}],
            },
            {
                "id": "slide_only",
                "title": "슬라이드 전용",
                "formats": ["pptx"],
                "blocks": [{"type": "text", "text": "y"}],
            },
            {
                "id": "both",
                "title": "공통",
                "blocks": [
                    {"type": "text", "text": "공통 문단"},
                    {"type": "text", "text": "PDF 각주", "formats": ["pdf"]},
                    {"type": "text", "text": "{{ format }} 로 출력 중"},
                ],
            },
        ],
    }
    if formats:
        tpl["formats"] = formats
    _write(tmp_path / "r.yaml", tpl)
    return Report.load(tmp_path / "r.yaml")


def test_page_and_block_formats(tmp_path):
    rep = _format_template(tmp_path)
    pdf, pptx = rep.build({}, fmt="pdf"), rep.build({}, fmt="pptx")
    assert [p.id for p in pdf.pages] == ["toc", "doc_only", "both"]
    assert [p.id for p in pptx.pages] == ["toc", "slide_only", "both"]
    assert [e.title for e in pptx.pages[0].toc] == ["슬라이드 전용", "공통"]  # 목차도 포맷별
    texts = lambda d: [b.paragraphs[0].plain for b in d.pages[-1].blocks]  # noqa: E731
    assert texts(pdf) == ["공통 문단", "PDF 각주", "pdf 로 출력 중"]
    assert texts(pptx) == ["공통 문단", "pptx 로 출력 중"]
    # fmt 없이 build 하면 제한 없이 전부 (검사용)
    assert len(rep.build({}).pages) == 4

    res = rep.render({}, formats=["pdf", "pptx"], out_dir=tmp_path / "o")
    assert len(PdfReader(res["pdf"]).pages) == 3  # 목차, 문서 전용, 공통
    assert len(Presentation(res["pptx"]).slides) == 3


def test_allowed_formats(tmp_path):
    from reportkit.cli import main

    rep = _format_template(tmp_path, formats=["pdf", "docx"])
    assert rep.allowed_formats == ("pdf", "docx")
    with pytest.raises(ValueError, match="허용하지 않습니다"):
        rep.render({}, formats=["pdf", "pptx"], out_dir=tmp_path / "o")
    assert not (tmp_path / "o" / "report.pdf").exists()  # 하나라도 막히면 아무것도 만들지 않음
    with pytest.raises(ValueError):
        rep.render_bytes({}, "html")

    res = rep.render({}, out_dir=tmp_path / "o2")  # formats 생략 → 템플릿의 허용 포맷 전부
    assert sorted(res) == ["docx", "pdf"]

    out = tmp_path / "cli"
    assert main(["render", str(tmp_path / "r.yaml"), "-f", "all", "-o", str(out)]) == 0
    assert sorted(p.suffix for p in out.iterdir()) == [".docx", ".pdf"]
    assert main(["render", str(tmp_path / "r.yaml"), "-f", "pptx", "-o", str(out)]) == 2


# ------------------------------------------------------------ 머리글/바닥글: include + JSON 값
def test_band_include_and_json_values(tmp_path):
    (tmp_path / "logo.png").write_bytes(_png_bytes())
    _write(
        tmp_path / "parts" / "header.yaml",
        {
            "height_mm": "{{ brand.header_height }}",
            "background": "{{ brand.color }}",
            "left": "{{ company }}",
            "logo": "{{ brand.logo }}",
            "font_size": 9,
        },
    )
    _write(
        tmp_path / "r.yaml",
        {
            "report": {"title": "t"},
            "header": {"include": "parts/header.yaml", "right": "{{ period }}"},  # 부품 + 덮어쓰기
            "footer": {"left": "{{ company }}", "right": "{page}/{pages}", "height_mm": 9},
            "background": {"image": "logo.png", "opacity": "{{ brand.watermark }}"},
            "pages": [{"id": "a", "title": "가", "blocks": [{"type": "text", "text": "x"}]}],
        },
    )
    data = {
        "company": "예시상사",
        "period": "2026-12",
        "brand": {"header_height": 20, "color": "#0B5394", "logo": "logo.png", "watermark": 0.1},
    }
    rep = Report.load(tmp_path / "r.yaml")
    doc = rep.build(data, strict=True)
    h = doc.header
    assert (h.height_mm, h.background, h.left, h.right, h.font_size) == (
        20,
        "#0B5394",
        "예시상사",
        "2026-12",
        9,
    )
    assert h.logo is not None and h.color == "#FFFFFF"
    assert doc.margin_top_mm == 25  # 띠 20mm + 5mm
    assert doc.footer.height_mm == 9
    assert doc.pages[0].background is not None
    for fmt in ("html", "pdf", "docx", "pptx"):
        assert rep.render(data, formats=[fmt], out_dir=tmp_path / "o")[fmt].stat().st_size > 1000

    with pytest.raises(ResolveError, match="height_mm"):
        rep.build({**data, "brand": {**data["brand"], "header_height": "크게"}})
    with pytest.raises(ResolveError, match="opacity"):
        rep.build({**data, "brand": {**data["brand"], "watermark": 3}})


def test_mapping_include_must_be_mapping(tmp_path):
    _write(tmp_path / "parts" / "h.yaml", ["not", "a", "mapping"])
    _write(
        tmp_path / "r.yaml",
        {"report": {"title": "t"}, "header": {"include": "parts/h.yaml"}, "pages": [{"id": "a"}]},
    )
    with pytest.raises(TemplateError, match="매핑"):
        Report.load(tmp_path / "r.yaml")


# ------------------------------------------------------------ flex
def test_flex_distribute():
    from reportkit.layout import FlexItem as F
    from reportkit.layout import cross, distribute

    assert distribute(100, 4, [F(30, 0), F(None, 1), F(None, 1)]) == [(0, 30), (34, 31), (69, 31)]
    assert distribute(100, 0, [F(20, 0), F(20, 0)], "between") == [(0, 20), (80, 20)]
    assert distribute(100, 0, [F(20, 0), F(20, 0)], "center") == [(30, 20), (50, 20)]
    assert distribute(100, 0, [F(20, 0), F(20, 0)], "end") == [(60, 20), (80, 20)]
    assert distribute(100, 0, [F(20, 0), F(20, 0)], "around") == [(15, 20), (65, 20)]
    shrunk = distribute(100, 0, [F(80, 0), F(None, 0, 40)])  # 넘치면 고정 아닌 것부터 줄임
    assert shrunk[1] == (80, 20)
    assert cross(10, 4, "center") == (3, 4) and cross(10, 4, "stretch") == (0, 10)


def _flex_template(tmp_path):
    (tmp_path / "logo.png").write_bytes(_png_bytes())
    _write(
        tmp_path / "r.yaml",
        {
            "report": {"title": "t"},
            "header": {
                "height_mm": 15,
                "background": "#123456",
                "justify": "between",
                "items": [
                    {"type": "image", "src": "logo.png", "height_mm": 6},
                    {
                        "type": "flex",
                        "direction": "column",
                        "align": "end",
                        "gap": 0,
                        "items": [
                            {"type": "text", "text": "제목", "bold": True},
                            {"type": "text", "text": "{{ sub }}", "size": 6, "when": "{{ sub }}"},
                        ],
                    },
                ],
            },
            "footer": {
                "items": [
                    {"type": "text", "text": "왼쪽"},
                    {"type": "spacer"},
                    {"type": "text", "text": "{page} / {pages}"},
                ]
            },
            "pages": [
                {
                    "id": "a",
                    "title": "가",
                    "blocks": [
                        {
                            "type": "flex",
                            "gap": 5,
                            "items": [
                                {
                                    "type": "flex",
                                    "direction": "column",
                                    "width": "60mm",
                                    "items": [
                                        {"type": "heading", "text": "안쪽 제목", "level": 1},
                                        {"type": "spacer", "size": 0.5},
                                        {"type": "text", "text": "왼쪽"},
                                    ],
                                },
                                {
                                    "type": "chart",
                                    "grow": 2,
                                    "chart": "bar",
                                    "data": "rows",
                                    "x": "k",
                                    "series": [{"field": "v"}],
                                },
                                {"type": "text", "grow": 1, "text": "오른쪽"},
                            ],
                        },
                        {"type": "image", "src": "logo.png", "width": "40mm", "height": 0.4},
                    ],
                }
            ],
        },
    )
    return Report.load(tmp_path / "r.yaml"), {"sub": "부제", "rows": [{"k": "a", "v": 1}, {"k": "b", "v": 2}]}


def test_flex_resolve_and_band_layout(tmp_path):
    from reportkit.band_layout import PImage, PText, layout_band

    rep, data = _flex_template(tmp_path)
    doc = rep.build(data, strict=True)
    flex = doc.pages[0].blocks[0]
    assert flex.kind == "flex" and [c.kind for c in flex.items] == ["flex", "chart", "text"]
    assert flex.items[0].basis.mm == 60 and flex.child_grow(flex.items[1]) == 2
    assert flex.items[0].items[1].size == 0.5  # spacer 높이(size)가 flex 너비(basis)와 섞이지 않음
    assert doc.pages[0].blocks[1].width == pytest.approx(40 / 174)  # mm → 본문 폭(210 - 2×18) 비율

    prims = layout_band(doc.header, 210, 16, 1, 3)
    img = next(p for p in prims if isinstance(p, PImage))
    texts = [p for p in prims if isinstance(p, PText)]
    assert img.x == pytest.approx(16)  # justify between: 왼쪽 끝
    assert texts[0].x + texts[0].w == pytest.approx(210 - 16, abs=0.01)  # 오른쪽 끝
    assert texts[1].y > texts[0].y  # 세로 배치
    foot = layout_band(doc.footer, 210, 16, 2, 3)
    assert [p.text for p in foot] == ["왼쪽", "2 / 3"] and foot[1].x + foot[1].w == pytest.approx(
        194, abs=0.01
    )

    doc2 = rep.build({**data, "sub": ""}, strict=True)  # when 으로 항목 제외
    assert len([p for p in layout_band(doc2.header, 210, 16, 1, 1) if isinstance(p, PText)]) == 1


@pytest.mark.parametrize("fmt", ["html", "pdf", "docx", "pptx"])
def test_flex_render(tmp_path, fmt):
    rep, data = _flex_template(tmp_path)
    out = rep.render(data, formats=[fmt], out_dir=tmp_path / "o")[fmt]
    assert out.stat().st_size > 1000
    if fmt == "pdf":
        text = PdfReader(out).pages[0].extract_text()
        assert "제목" in text and "1 / 1" in text and "안쪽 제목" in text
    if fmt == "html":
        html = out.read_text(encoding="utf-8")
        assert "flex-direction: row" in html and "flex: 2 1 0" in html and "flex: 0 1 60mm" in html
    if fmt == "pptx":
        prs = Presentation(out)
        assert sum(1 for s in prs.slides[0].shapes if s.has_chart) == 1


def test_legacy_band_still_works(tmp_path):
    from reportkit.band_layout import PText, layout_band

    _write(
        tmp_path / "r.yaml",
        {
            "report": {"title": "t"},
            "header": {"left": "L", "center": "C", "right": "R"},
            "pages": [{"id": "a"}],
        },
    )
    doc = Report.load(tmp_path / "r.yaml").build({})
    t = {p.text: p for p in layout_band(doc.header, 210, 20, 1, 1) if isinstance(p, PText)}
    assert t["L"].align == "left" and t["C"].align == "center" and t["R"].align == "right"
    assert t["C"].x + t["C"].w / 2 == pytest.approx(105, abs=0.01)  # 가운데는 정확히 용지 가운데


def test_two_line_header(tmp_path):
    """column 안의 row 가 전체 폭을 갖고(stretch), justify: between 으로 양 끝에 붙는다."""
    from reportkit.band_layout import layout_band

    def row(a, b):
        return {
            "type": "flex",
            "justify": "between",
            "items": [{"type": "text", "text": a}, {"type": "text", "text": b}],
        }

    _write(
        tmp_path / "r.yaml",
        {
            "report": {"title": "t"},
            "header": {
                "height_mm": 20,
                "items": [
                    {
                        "type": "flex",
                        "direction": "column",
                        "grow": 1,
                        "items": [row("왼1", "오1"), row("왼2", "{page}")],
                    }
                ],
            },
            "pages": [{"id": "a"}],
        },
    )
    rep = Report.load(tmp_path / "r.yaml")
    doc = rep.build({})
    assert doc.margin_top_mm == 25
    p = {x.text: x for x in layout_band(doc.header, 210, 18, 7, 9)}
    assert p["왼1"].x == pytest.approx(18) and p["왼2"].x == pytest.approx(18)
    assert p["오1"].x + p["오1"].w == pytest.approx(192) and p["7"].x + p["7"].w == pytest.approx(192)
    assert p["왼2"].y > p["왼1"].y
    for fmt in ("html", "pdf", "docx", "pptx"):
        rep.render({}, formats=[fmt], out_dir=tmp_path / "o")
