# 08. CLI · Python API

## CLI

```
reportkit <명령> [옵션]
```

| 명령 | 하는 일 |
|---|---|
| `render` | 리포트 생성 |
| `pages` | 어떤 페이지가 출력될지 미리 보기 |
| `edit` | 브라우저에서 보고서 만들기, 템플릿 편집, HTML 미리보기 |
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

### edit

```bash
reportkit edit                          # 빈 보고서에서 시작
reportkit edit report.yaml -d data.json
```

- 왼쪽에서 **페이지 추가**를 클릭한 뒤 **페이지** 탭에서 본문·표지·목차 유형, 제목과 상단바를 설정합니다.
- **블록** 탭에서 종류를 골라 블록을 추가합니다. 미리보기에서 블록을 클릭해 편집할 수도 있습니다. 페이지와 블록은 **위로**, **아래로**, **삭제** 버튼으로 정리합니다.
- **문서** 탭 또는 **페이지** 탭의 **배경 · 워터마크**에서 이미지 경로를 입력하거나 파일을 선택합니다. 파일 선택 시 YAML 안에 이미지가 포함됩니다. 불투명도는 `0`(투명)부터 `1`(불투명)까지 설정합니다. XLSX와 Chrome PDF는 문서 워터마크를 출력하지 않습니다.
- **+ 목차**로 목차 페이지를 삽입하고 **목차 깊이**를 설정합니다. 원하는 위치에 **하이퍼링크** 블록을 넣고 보고서 페이지나 웹 주소를 대상으로 선택할 수 있습니다.
- **YAML 포함…**은 페이지 파일을, **블록 YAML 포함…**은 블록 파일을 추가합니다. 경로는 보고서 YAML 기준이며, 기존 참조의 파일 이름도 편집 화면에 표시됩니다.
- 포함 페이지나 블록을 목록 또는 미리보기에서 더블클릭하면 해당 항목의 편집 화면으로 들어갑니다. 페이지 YAML에 직접 정의된 지표 블록도 독립된 화면에서 편집할 수 있습니다. 상단의 경로를 눌러 페이지나 **보고서 전체** 화면으로 돌아옵니다.
- **YAML 포함…**에서 이미 참조하는 페이지 파일을 다시 선택해도 해당 페이지의 편집 화면으로 들어갑니다. 들어간 화면에서 수정한 값도 같은 보고서 사본에 저장합니다.
- **YAML 저장**을 누르고 파일 이름을 정합니다. `reportkit edit`로 시작한 새 보고서는 명령을 실행한 폴더에 저장됩니다. 기존 템플릿을 연 후 **새 보고서**를 선택하면 해당 템플릿 폴더에 저장됩니다.
- 블록 속성에서 지표의 열 수·숫자 형식·증감 표시, 표의 열·계산식·합계·정렬, 차트의 계열·색·범례·값 라벨, 이미지 배치, 문단 스타일과 표시 조건·반복을 설정합니다.
- 지표와 항목 목록은 **데이터 연결**에서 표현식을 설정하거나 **직접 입력**에서 항목별 폼을 사용합니다. 표와 차트 원본 데이터는 JSON으로 입력하거나 표현식으로 연결합니다. 이미지에는 YAML 기준 상대 경로를 입력합니다.
- `-d`를 생략하면 템플릿 옆의 `data.json`을 사용합니다. **미리보기 갱신**으로 JSON을 다시 읽습니다.
- **편집 화면**에서 형식을 고르면 해당 형식에 포함되는 페이지와 블록만 표시합니다. 이 화면은 드래그를 위한 HTML 근사 배치입니다.
- **YAML 사본 저장**은 원본과 같은 폴더에 `report.edited.yaml`을 만듭니다. 같은 이름이 있으면 번호를 붙입니다. 단일 항목 `include`는 가능하면 유지하고 변경점은 사본의 참조 아래에 적습니다. 여러 항목을 한 번에 포함한 경우 전체가 기존 순서 그대로 있으면 참조를 유지하며, 일부를 편집하거나 이동하면 그 항목들이 사본에 직접 들어갑니다. YAML 주석과 서식은 생략됩니다.
- 사본을 `reportkit edit`로 다시 열거나 `reportkit render`로 출력합니다.
- **내보내기**에서 형식을 고르면 현재 편집 내용을 반영해 다운로드합니다. **전체 형식 (ZIP)**은 6개 출력물을 한 파일에 담습니다.

편집기는 이 컴퓨터에서만 접속할 수 있습니다. `--no-browser`로 자동 열기를 끄고 터미널에 표시된 주소를 직접 열 수 있습니다. 터미널에서 Ctrl+C를 누르면 편집기가 종료됩니다.

#### 출력 미리보기

**출력 미리보기**를 누르면 현재 편집 내용과 선택한 언어·프로필로 실제 파일을 만듭니다. 창 안에서 형식을 바꾸거나 쪽 번호, 좌우 방향키, 배율을 사용하세요. **원본 다운로드**는 미리보기에 사용한 파일을 다시 생성하지 않고 그대로 저장합니다.

| 형식 | 표시 기준 |
|---|---|
| HTML | 내보낸 HTML 전체를 브라우저에서 표시합니다. 창 너비에 따라 줄바꿈이 달라집니다. |
| PDF | 내보낸 PDF의 각 쪽을 이미지로 표시합니다. |
| DOCX · PPTX · XLSX | Windows에서 Word · PowerPoint · Excel의 PDF 변환 결과를 표시합니다. Excel은 인쇄 영역과 배율이 적용됩니다. |
| HWPX | Windows용 한글에서 변환한 PDF를 표시합니다. 한글에서 임시 파일 접근 확인을 요청할 수 있습니다. |

Office 변환을 사용할 수 없으면 PATH의 LibreOffice를 시도합니다(HWPX 제외). 사용한 앱 이름은 화면에 표시됩니다. 앱 버전과 글꼴에 따라 결과가 달라질 수 있습니다. 변환하지 못하면 원본 다운로드를 제공합니다. 변환은 로컬에서만 수행하며, 편집기 서버는 마지막 미리보기 한 건을 메모리에 유지합니다.

### validate / init / schema

```bash
reportkit validate report.yaml          # OK: 페이지 7개 (cover, toc, ...) / 출력 포맷: html, pdf, ...
reportkit init reports/weekly           # 시작 템플릿 + 샘플 데이터 + 스키마
reportkit schema -o schemas             # report/page/theme .schema.json
```

### 출력 전 검사와 자동화

```bash
reportkit validate report.yaml -d data.json --strict --json
reportkit pages report.yaml -d data.json -f pptx --json
reportkit render report.yaml -d data.json -f pdf --strict --json
```

`validate`는 기본적으로 템플릿만 검사합니다. 데이터, 언어, 프로필, 페이지 선택, 포맷 또는
`--strict`를 지정하면 허용 형식별로 표현식을 평가하고 반복 페이지를 펼칩니다.
`-f pdf`처럼 한 형식만 검사할 수도 있습니다. 실제 렌더링과 글꼴·줄바꿈 확인은 별도입니다.

`--json`은 표준 출력에 JSON 객체 한 개를 씁니다. 성공 시 종료 코드 0과 `ok=true`를 반환합니다.
`validate`의 `checks`는 형식별 페이지 ID와 경고, `pages`의 `pages`는 생성 ID와 원본 ID,
`render`의 `files`는 형식별 파일 경로를 담습니다. 경고가 있어도 성공할 수 있습니다.
입력 오류는 종료 코드 2와 `ok=false`, `error.type`, `error.message`로 전달합니다.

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
