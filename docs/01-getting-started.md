# 01. 시작하기

## 설치

Python 3.12 이상이 필요합니다. 설치 명령은 `pyproject.toml`이 있는 저장소 루트에서 실행합니다. 기본 설치로 HTML, PDF(ReportLab), DOCX, PPTX, XLSX, HWPX를 생성할 수 있습니다.

### Windows

```powershell
cd reportkit                     # 저장소를 받은 폴더
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

`scripts\windows_test.bat`를 더블클릭하면 가상환경 생성, 설치, 테스트, 샘플 출력까지 한 번에 실행되고 결과가 `test_log.txt`에 남습니다.

Windows에서는 `맑은 고딕`(`C:\Windows\Fonts\malgun.ttf`)이 설치되어 있으면 ReportLab이 자동으로 찾습니다.

콘솔에서 한글이 깨지면 다음을 실행합니다.

```powershell
$env:PYTHONUTF8 = "1"
chcp 65001
```

### Linux (서버)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

한글 PDF에 글꼴을 포함하려면 나눔 고딕을 설치하세요. Debian/Ubuntu에서는 `sudo apt install fonts-nanum`, RHEL 계열에서는 `sudo dnf install google-nanum-fonts`를 사용합니다. `fontconfig`의 `fc-list`가 있으면 ReportLab에서 기본 경로 외에 설치된 한글 TTF도 검색합니다.

Docker로 배포할 때는 저장소의 `Dockerfile`을 참고하세요. 나눔 글꼴이 포함되어 있습니다.

### 기본 Python 라이브러리

아래는 `pyproject.toml`에 선언된 직접 의존성입니다. `python -m pip install -e .`로 모두 설치됩니다.

| 라이브러리 | 최소 버전 | 용도 |
|---|---|---|
| `PyYAML` | 6 | YAML 템플릿과 테마 읽기 |
| `Jinja2` | 3.1 | 템플릿 표현식 처리와 HTML 생성 |
| `Pydantic` | 2.5 | 템플릿 검증과 JSON Schema 생성 |
| `Matplotlib` | 3.7 | 차트 이미지 렌더링 |
| `Pillow` | 10 | 이미지 처리 |
| `python-docx` | 1.1 | DOCX 생성 |
| `python-pptx` | 1.0 | PPTX 생성 |
| `XlsxWriter` | 3.2.9 | XLSX 생성 |
| `python-hwpx` | 7.3.1 (7.x) | HWPX 생성 |
| `ReportLab` | 4.0 | 기본 PDF 생성 |

### 선택 설치

| 설치 | 용도 |
|---|---|
| `python -m pip install -e ".[chrome]"` | `Playwright`를 설치해 `--pdf-engine chrome`으로 PDF 생성 |
| `python -m pip install -e ".[dev]"` | 개발·테스트용 `pytest`, `pypdf`, `ruff`, `jsonschema`, `Playwright`, `openpyxl` 설치 |
| `python -m pip install fastapi uvicorn` | 기본 설치 후 [FastAPI 서버 예제](08-cli-api.md#웹-서버에-붙이기) 실행 |

Chrome PDF 엔진을 쓰려면 Playwright 설치 후 `python -m playwright install chromium`을 실행하세요. 지원되는 Linux 환경에서 브라우저에 필요한 시스템 패키지도 함께 설치하려면 `python -m playwright install --with-deps chromium`을 사용합니다. 기존 Chrome 또는 Chromium을 사용하려면 `REPORTKIT_CHROME`에 실행 파일 경로를 지정할 수 있습니다.

## 첫 리포트

```bash
reportkit init my-report
reportkit render my-report/report.yaml -d my-report/data.json -f all -o my-report/out
```

`my-report/out`에 HTML, PDF, DOCX, PPTX, XLSX, HWPX 파일이 생깁니다.

```
my-report/
├─ report.yaml          리포트 정의: 메타 정보, 용지, 테마, 머리글/바닥글, 페이지 순서
├─ pages/
│  └─ summary.yaml      페이지 하나 = 파일 하나 (include 로 불러옴)
├─ data.json            값 (JSON)
└─ schemas/             에디터 자동완성용 JSON Schema
```

### 수정해 보기

1. `data.json`의 `items`에 항목을 하나 추가하고 다시 실행 → 요약 표·차트에 반영되고, 항목 상세 페이지가 하나 늘어납니다.
2. `report.yaml`의 `theme: default`를 `theme: { extends: default, colors: { primary: "#B91C1C" } }`로 바꿔 보세요.
3. 특정 페이지 빼기: `reportkit render my-report/report.yaml -d my-report/data.json -f all -o my-report/out --off items`

## 에디터 설정 (자동완성 · 오류 표시)

VS Code에 **YAML** 확장(Red Hat)을 설치하면, `reportkit init`이 만든 `report.yaml` 첫 줄의 주석을 읽어 키 자동완성과 오타 표시를 해 줍니다.

```yaml
# yaml-language-server: $schema=schemas/report.schema.json
```

기존 프로젝트에서는 스키마 파일을 직접 만듭니다.

```bash
reportkit schema -o schemas
```

| 파일 | 붙일 곳 |
|---|---|
| `report.schema.json` | `report.yaml` |
| `page.schema.json` | `pages/*.yaml` (페이지 하나짜리 파일) |
| `theme.schema.json` | 테마 YAML |

`.vscode/settings.json`에 한 번만 적어 두면 파일마다 주석을 달지 않아도 됩니다.

```json
{
  "yaml.schemas": {
    "./schemas/report.schema.json": ["**/report.yaml"],
    "./schemas/page.schema.json": ["**/pages/*.yaml"]
  }
}
```

## 작업 순서 (권장)

1. **데이터 모양부터 정하기**: 리포트에 들어갈 값을 JSON 하나로 모읍니다. 집계는 가능하면 데이터를 만드는 쪽(SQL, 서비스)에서 끝냅니다.
2. **페이지 나누기**: 페이지마다 `pages/xxx.yaml`을 만들고 `report.yaml`에서 순서를 정합니다.
3. **블록 배치**: `width: 1/2`처럼 너비를 주면 한 줄에 나란히 놓입니다.
4. **확인**: `reportkit pages report.yaml -d data.json`으로 어떤 페이지가 나오는지 보고, `-f html`로 빠르게 확인한 뒤 마지막에 `-f all`을 실행합니다.
5. **검증**: `--strict`를 붙이면 데이터에 없는 값이나 선택한 언어에 없는 번역 키를 참조할 때 오류가 납니다.
