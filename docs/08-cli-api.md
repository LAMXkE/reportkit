# 08. CLI · Python API

## CLI

```
reportkit <명령> [옵션]
```

| 명령 | 하는 일 |
|---|---|
| `render` | 리포트 생성 |
| `pages` | 어떤 페이지가 출력될지 미리 보기 |
| `validate` | 템플릿 문법·스키마와 번역 파일 검사 |
| `init` | 새 리포트 폴더 만들기 |
| `schema` | 에디터 자동완성용 JSON Schema 만들기 |

`python -m reportkit ...`로 실행해도 같습니다.

### render

```bash
reportkit render report.yaml -d data.json -f pdf -f pptx -o out
```

`-f pdf,pptx`도 같은 결과를 냅니다. `-f pdf,pptx --format docx`처럼 두 방식을 섞어 써도 됩니다.

| 옵션 | 설명 |
|---|---|
| `-d, --data FILE` | 데이터 JSON. `-`이면 표준입력 |
| `-f, --format` | `html`, `pdf`, `docx`, `pptx`, `xlsx`, `hwpx`를 쉼표로 구분하거나 옵션을 반복해서 지정. `all`은 허용된 포맷 전체. 생략하면 템플릿의 `formats`를 사용하고, 이 설정도 없으면 `html` 사용 |
| `-o, --out DIR` | 출력 폴더 (기본 `out`) |
| `-n, --name NAME` | 출력 파일 이름 (기본 `report.id`) |
| `--lang CODE` | `translations`에 등록한 언어 선택 (기본 `report.lang`) |
| `--profile NAME` | 프로필의 페이지만 출력 |
| `--on ID` / `--off ID` | 페이지 켜기/끄기 (여러 번 사용 가능) |
| `--theme NAME_OR_PATH` | 템플릿의 테마 대신 사용 |
| `--strict` | 없는 데이터나 번역 키를 참조하면 오류 |
| `--pdf-engine` | `reportlab`(기본) 또는 `chrome` |

예시:

```bash
# 경영진 요약본 PDF
reportkit render report.yaml -d data.json -f pdf --profile executive -n summary

# 부록 포함, 제품 페이지 제외, 모든 포맷
reportkit render report.yaml -d data.json -f all --on appendix --off products

# 다른 프로그램이 만든 JSON 을 파이프로
python make_data.py | reportkit render report.yaml -d - -f pdf

# 다른 브랜드 테마로
reportkit render report.yaml -d data.json -f pdf --theme themes/partner.yaml
```

경고(빈 데이터, 이미지 없음, 글꼴 대체)는 표준오류로 출력됩니다. 오류가 나면 종료 코드 2입니다.

### pages

```bash
reportkit pages report.yaml -d data.json --profile executive --on appendix
```

`render`와 같은 페이지 옵션과 `--lang`을 받습니다. `-f pptx`를 주면 `formats` 제한을 반영해 그 포맷에서 나올 페이지를 보여 줍니다. [출력 예시](03-pages.md#미리-보기)

### validate / init / schema

```bash
reportkit validate report.yaml          # OK: 페이지 7개 (cover, toc, ...) / 출력 포맷: html, pdf, ...
reportkit init reports/weekly           # 시작 템플릿 + 샘플 데이터 + 스키마
reportkit schema -o schemas             # report/page/theme .schema.json
```

## Python API

```python
from reportkit import Report

report = Report.load("examples/monthly_sales/report.yaml")

# 파일로 만들기
paths = report.render(
    data,                              # dict, 또는 JSON 파일 경로
    formats=["pdf", "docx"],          # 생략하면 템플릿 formats 전부 (없으면 html)
    out_dir="out",
    name="monthly-2026-11",           # 생략 시 report.id
    profile=None,
    pages={"appendix": True},
    strict=False,
    options={"pdf_engine": "reportlab"},
)
paths["pdf"]                           # Path("out/monthly-2026-11.pdf")
report.last_warnings                   # 마지막 render 의 경고 목록

# bytes 로 받기 (웹 응답, 메일 첨부, 스토리지 업로드)
pdf_bytes = report.render_bytes(data, "pdf", profile="executive")

# 렌더링 없이 결과 구조만 (테스트, 검사)
doc = report.build(data, pages={"appendix": True}, fmt="pptx")   # fmt: 그 포맷에 나올 것만
report.allowed_formats                 # 등록된 출력 포맷 또는 템플릿의 formats
[p.id for p in doc.pages]              # ['cover', 'toc', 'summary', ...]
doc.warnings
```

| 메서드 | 설명 |
|---|---|
| `Report.load(path, *, theme=None)` | 템플릿과 번역 파일 로드·검증. `theme`을 주면 템플릿 테마 대신 사용 |
| `render(data, *, formats, out_dir, name, lang, profile, pages, strict, options)` | 파일 생성, `{포맷: Path}` 반환 |
| `render_bytes(data, fmt, *, lang, profile, pages, strict, options)` | 결과를 `bytes`로 반환 (임시 파일은 자동 삭제) |
| `build(data, *, lang, profile, pages, strict, fmt)` | 값이 채워진 문서 구조(`Document`) 반환. `fmt`로 출력 포맷을 지정할 수 있음 |
| `allowed_formats` | 이 리포트가 허용하는 포맷 (튜플) |
| `check_format(fmt)` | 허용되지 않는 포맷이면 `ValueError` |
| `page_ids()` | 템플릿의 페이지 id 목록 |

번역을 등록한 템플릿은 `lang="en"`처럼 언어를 고를 수 있습니다. 같은 폴더에 여러 언어로 출력할 때는 `name`으로 파일 이름을 지정합니다.

**예외**

| 예외 | 언제 |
|---|---|
| `reportkit.TemplateError` | YAML 문법 오류, 스키마 위반, include 또는 번역 파일 오류, 페이지 id 중복 |
| `reportkit.ResolveError` | 표현식 오류, 없는 페이지 id나 언어 지정, strict 모드에서 데이터나 번역 키 누락 |
| `ValueError` | 허용되지 않거나 없는 출력 포맷 |

`Report` 객체는 템플릿을 한 번 읽어 두고 여러 데이터로 반복해서 쓸 수 있습니다.

## 여러 건 한꺼번에 만들기

```python
from reportkit import Report

report = Report.load("reports/branch/report.yaml")
for branch in load_branches():                 # 지점별 데이터
    report.render(branch, formats=["pdf"], out_dir="out/branches", name=f"branch-{branch['code']}")
```

## 웹 서버에 붙이기

`examples/server/app.py`에 FastAPI 예시가 있습니다.

`fmt`에 `html`, `pdf`, `docx`, `pptx`, `xlsx`, `hwpx` 중 하나를 지정할 수 있습니다. 기본값은 `pdf`입니다.

```bash
pip install fastapi uvicorn
uvicorn examples.server.app:app
curl -X POST "http://localhost:8000/reports/monthly-sales?fmt=pdf&off=appendix" \
     -H "Content-Type: application/json" --data @examples/monthly_sales/data.json -o report.pdf
```

핵심은 세 줄입니다.

```python
report = Report.load("examples/monthly_sales/report.yaml")     # 서버 시작 시 한 번
body = report.render_bytes(request_json, "pdf")                # 요청마다
return Response(body, media_type="application/pdf")
```

- 렌더링은 CPU 작업입니다. 요청이 많으면 워커 프로세스를 여러 개 두거나 작업 큐(Celery, RQ)로 돌리세요.
- 사용자 입력을 템플릿에 넣는 것은 안전합니다(표현식은 샌드박스에서 실행되고, 데이터는 실행되지 않습니다). **템플릿 YAML 자체**는 신뢰할 수 있는 사람만 고치게 하세요.
