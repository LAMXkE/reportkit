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
| `--json` | 자동화용 JSON 결과 출력 ([출력 전 검사와 자동화](#출력-전-검사와-자동화)) |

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

옵션: `-d, --data FILE`(생략하면 템플릿 옆의 `data.json` 사용), `--port PORT`(로컬 포트 지정, 기본 자동 선택), `--no-browser`(브라우저 자동 열기 끄기).

**페이지·블록 편집**

- 왼쪽 패널에서 **+ 페이지 추가**, **+ 하위 페이지**, **+ 목차**로 페이지를 만들고, 오른쪽 **페이지** 탭에서 유형(본문·표지·목차), 제목, 머리글을 설정합니다.
- **블록** 탭이나 상단 팔레트에서 블록을 추가하고, 미리보기에서 블록을 클릭해 편집할 수 있습니다. 페이지와 블록은 **위로**, **아래로**, **삭제** 버튼으로 정리하고, 상단 **그리드**·**자석** 도구로 배치를 맞출 수 있습니다.
- 블록 속성에서 지표의 열 수·숫자 형식·증감 표시, 표의 열·계산식·합계·정렬, 차트의 계열·색·범례·값 라벨·투명 배경, 이미지 배치, 문단 스타일, 표시 조건(`when`)·반복(`repeat`)을 설정합니다.
- 지표와 항목 목록(`kv`)은 **데이터 연결**에서 표현식을 지정하거나 **직접 입력**에서 항목별 폼을 사용합니다. 표와 차트 원본 데이터는 JSON으로 입력하거나 표현식으로 연결하고, 이미지는 보고서 YAML 기준 상대 경로를 입력합니다.
- **문서** 탭 또는 **페이지** 탭의 **배경 · 워터마크**에서 이미지 경로를 입력하거나 파일을 선택합니다. 파일을 선택하면 이미지가 YAML 안에 data URI로 포함됩니다. 불투명도는 `0`(투명)부터 `1`(불투명)까지 설정하며, XLSX와 Chrome PDF는 문서 워터마크를 출력하지 않습니다.
- 원하는 위치에 **하이퍼링크** 블록을 넣고 보고서 안의 페이지나 웹 주소를 대상으로 지정할 수 있습니다.

**YAML 포함(`include`)과 컴포넌트**

- **YAML 포함…**으로 페이지 파일을, **블록 YAML 포함…**으로 블록 파일을 불러옵니다. 경로는 보고서 YAML 기준이며, 참조 중인 파일 이름이 편집 화면에 표시됩니다.
- `include`로 불러온 페이지나 블록을 목록 또는 미리보기에서 더블클릭하면 해당 항목만 따로 편집하는 화면으로 들어갑니다. 페이지 YAML에 직접 정의된 지표 블록도 개별 편집 화면에서 수정할 수 있습니다. 상단 경로를 누르면 이전 페이지나 **보고서 전체** 화면으로 돌아옵니다.
- **YAML 포함…**에서 이미 참조 중인 페이지 파일을 다시 선택해도 해당 페이지의 개별 편집 화면으로 이동하며, 수정한 내용은 같은 보고서 사본에 함께 저장됩니다.
- 자주 쓰는 페이지나 블록은 속성 패널의 **컴포넌트로 저장…**으로 빼 두어 컴포넌트 팔레트에서 재사용할 수 있습니다.

**미리보기·저장·내보내기**

- **미리보기 갱신**으로 `data.json`을 다시 읽습니다. **편집 화면**에서 형식을 고르면 그 형식에 포함되는 페이지와 블록만 표시됩니다(드래그 편집용 HTML 근사 배치).
- 새 보고서로 시작했을 때는 상단의 **YAML 저장**을 눌러 파일 이름을 정해 저장합니다. `reportkit edit`로 시작한 새 보고서는 명령을 실행한 폴더에, 기존 템플릿을 연 뒤 **새 보고서**를 누른 경우에는 해당 템플릿 폴더에 저장됩니다.
- 기존 템플릿을 열었을 때는 원본을 덮어쓰지 않도록 버튼이 **YAML 사본 저장**으로 바뀝니다. 원본과 같은 폴더에 `report.edited.yaml`(이미 있으면 번호 추가)을 만들며, 단일 항목 `include`는 가능하면 유지하고 변경점만 참조 아래에 기록합니다. 여러 항목을 한 번에 포함한 경우 전체가 원래 순서 그대로면 참조를 유지하고, 일부를 수정하거나 이동하면 사본에 직접 펼쳐 저장합니다. YAML 주석과 서식은 저장 시 생략됩니다.
- 저장한 사본은 `reportkit edit`로 다시 열거나 `reportkit render`로 출력할 수 있습니다.
- **내보내기**에서 형식을 고르면 현재 편집 내용을 반영해 다운로드합니다. **전체 형식 (ZIP)**은 6개 출력물을 한 파일에 담습니다.

편집기는 이 컴퓨터에서만 접속할 수 있습니다. `--no-browser`를 쓰면 터미널에 표시된 주소를 직접 열 수 있고, 터미널에서 Ctrl+C를 누르면 편집기가 종료됩니다.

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

`validate`는 기본적으로 템플릿만 검사합니다. 데이터(`-d`), 언어(`--lang`), 프로필(`--profile`), 페이지 선택(`--on`/`--off`), 포맷(`-f`) 또는 `--strict`를 지정하면 허용 형식별로 표현식을 평가하고 반복 페이지를 펼쳐 함께 검사합니다. `-f pdf`처럼 한 형식만 골라 검사할 수도 있습니다. 실제 렌더링과 글꼴·줄바꿈 확인은 별도입니다.

`--json`은 표준 출력에 JSON 객체 한 개를 씁니다. 성공 시 종료 코드 `0`과 `ok: true`를 반환하며, 명령별 주요 필드는 다음과 같습니다(경고가 있어도 성공할 수 있습니다).

- `validate`: `checks`에 형식별 페이지 ID와 경고 목록
- `pages`: `pages`에 생성된 페이지 ID(`id`)와 원본 페이지 ID(`source`)
- `render`: `files`에 형식별 출력 파일 경로

입력 오류가 나면 종료 코드 `2`와 함께 `ok: false`, `error.type`, `error.message`를 반환합니다.

### 페이지별 분석

저장소 루트에서 다음 명령을 실행하면 설계에 쓸 수 있는 도구와 샘플 요약 페이지의 배치를 확인할 수 있습니다.

```bash
reportkit tools --json
reportkit analyze reportkit/starter/report.yaml -d reportkit/starter/data.json -f pdf --page summary --strict --json
```

1. `tools`의 `workflow`와 `commands`에서 명령과 인자를 찾습니다. `page_fields`와 `blocks`에서 페이지 속성과 블록 종류를 고르고, `schema`가 생성한 `page.schema.json`에서 필수 필드와 허용 값을 확인합니다.
2. `analyze`에 대상 형식과 데이터를 지정합니다. `--page`를 생략하면 전체, 반복 원본 ID를 주면 해당 반복 묶음, 생성된 ID를 주면 해당 페이지를 조회합니다. `omitted`는 전체 설계에서 출력되지 않은 원본 ID 목록입니다.
3. `pages[].rows`는 본문 블록을 너비로 묶은 논리적 행입니다. 샘플은 첫 행에 KPI 두 개, 다음 행에 너비가 각각 절반인 차트와 표가 있습니다. `source_index`는 펼친 원본 블록 목록에서 0부터 시작하는 위치입니다. flex 내부는 `children`을 확인합니다.
4. 페이지와 블록의 `findings`에서 빈 본문·표·차트, 누락 값, 중복 범주 등을 검토합니다. 의도적인 공백도 표시할 수 있으며 발견 사항만으로 명령이 실패하지 않습니다. `--strict`로 잘못된 필드 참조를 별도로 검사하세요.
5. [수정안](#에이전트로-설계하고-수정하기)을 적용한 후 같은 조건으로 다시 분석합니다. 실제 줄바꿈과 페이지 분할은 [출력 페이지](#실제-출력-페이지-확인)에서 확인합니다.

### 에이전트로 설계하고 수정하기

외부 에이전트가 YAML을 작성하고 ReportKit CLI가 설계 정보와 검사 결과를 돌려줍니다. 아래 PowerShell 예시는 시작 템플릿의 막대 차트를 선 차트로 바꿉니다. 기존 프로젝트에서는 초기화를 생략하세요.

```powershell
reportkit init demo --json
Set-Location demo
$view = reportkit inspect report.yaml --json | ConvertFrom-Json
if (!$view.ok) { throw $view.error.message }
$file = 'pages/summary.yaml'
$text = [IO.File]::ReadAllText((Resolve-Path $file).Path)
[IO.File]::WriteAllText((Join-Path $PWD 'draft.yaml'), $text.Replace('chart: bar', 'chart: line'))
$opts = @('report.yaml', '--target', $file, '--sha256', $view.files.$file,
          '--candidate', 'draft.yaml', '-d', 'data.json', '--json')
$preview = reportkit patch @opts | ConvertFrom-Json
if (!$preview.ok) { throw $preview.error.message }
$preview.diff
$preview.checks
```

변경 범위와 경고를 검토하고 같은 후보를 저장합니다.

```powershell
reportkit patch @opts --write
if ($LASTEXITCODE -ne 0) { throw '저장 실패' }
reportkit render report.yaml -d data.json --strict -f all -o out --json
```

- `init --json`은 템플릿과 데이터 경로를, `schema --json`은 생성된 스키마 경로 목록을 반환합니다.
- `inspect`의 `template`은 include를 펼친 설계입니다. `outline`에서 페이지와 중첩 블록의 기본 파일을 찾고 호출부의 덮어쓰기도 확인하세요. 공유 파일을 바꾸면 여러 페이지가 바뀔 수 있습니다. 주석과 include를 보존하려면 실제 원본을 복사해 필요한 부분만 편집하세요.
- `patch`는 정상 로드되는 프로젝트의 `files`에 나온 내부 YAML 또는 `-d`로 지정한 프로젝트 내부 JSON 한 개를 대상으로 합니다. 후보는 전체 파일이며 상대 경로는 원본 위치 기준입니다. 원본 SHA-256이 달라졌으면 다시 조회하고 수정안을 갱신하세요. `--write`가 있어야 검증 후 파일을 교체합니다.
- 후보의 허용 형식 전체에 엄격 검사를 실행합니다. 표의 명시적 열·정렬 키, 차트 축·계열, `sum_by`와 `pluck`에서 필드 누락을 검사하며 명시적인 null은 허용합니다. 중복 YAML 키와 반복으로 생긴 페이지 ID 충돌도 오류입니다.
- 검사 범위는 선택한 데이터·언어·프로필에서 활성화된 내용입니다. 다른 조건은 `--lang`, `--profile`, `--on`이나 다른 데이터로 별도 검사하세요. 저장 후 실제 출력에서 글자 잘림과 페이지 나눔을 확인하세요.
- 스키마 오류의 `error.issues`에는 경로와 사유가, JSON 구문 오류에는 `error.line`과 `error.column`이 포함될 수 있습니다. 설계와 diff에는 원문이 포함되므로 로그 공유에 유의하세요.

### 원본의 특정 값만 변경하기

`inspect report.yaml -d data.json --json`의 `files`에서 대상 경로와 해시를 가져옵니다. `patch`에 `--candidate` 대신 `--set-file changes.json`을 넘기면 지정한 단일 행 값만 바꾸고 나머지 주석과 줄바꿈을 유지합니다. 경로는 **선택한 원본 파일** 기준입니다. 포함된 페이지라면 그 파일을 대상으로 선택하세요.

| 대상 | changes.json 예시 |
|---|---|
| report.yaml | `{"/pages/@cover/title":"분기 보고서","/page_setup/margin_mm":15}` |
| pages/summary.yaml | `{"/blocks/1/chart":"line"}` |
| data.json | `{"/items/0/amount":130000000}` |

```powershell
$view = reportkit inspect report.yaml -d data.json --json | ConvertFrom-Json
reportkit patch report.yaml -d data.json --target data.json --sha256 $view.files.'data.json' --set-file changes.json --json
```

배열에서 `@이름`은 해당 `id`가 유일한 항목, 숫자는 0부터 세는 인덱스입니다. 키의 `/`는 `~1`, `~`는 `~0`으로 씁니다. 위 명령은 변경안만 보여줍니다. 검토 후 같은 명령에 `--write`를 추가하세요. 키 추가·삭제, 순서 변경, 여러 줄 문자열, YAML 앵커나 별칭이 있는 파일은 전체 후보 파일을 사용합니다. 실제 데이터로 저장한 diff에도 민감한 값이 포함될 수 있습니다.

### 실제 출력 페이지 확인

`reportkit proof out/my-report.pdf --page 2 -o proof --json`은 실제 두 번째 쪽을 PNG로 저장합니다. `--page`를 여러 번 지정하거나 생략해 전체를 확인할 수 있습니다. 응답에서 `count`는 인쇄 쪽 수, `engine`은 변환 도구, `files`는 쪽 번호별 PNG 경로입니다. 같은 이름의 PNG는 덮어씁니다.

PDF는 바로 확인할 수 있습니다. DOCX·PPTX·XLSX·HWPX는 편집기의 출력 미리보기와 같은 로컬 변환 앱이 필요합니다. HTML은 브라우저에서 확인하세요.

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
