# reportkit

YAML로 리포트를 설계하고 JSON으로 데이터를 넣어 **HTML · PDF · DOCX · PPTX · XLSX · HWPX**를 생성합니다.

- 페이지 단위 설계. 페이지 on/off(템플릿·프로필·실행 옵션·데이터), 조건부 페이지, 반복 페이지
- 같은 템플릿에서 언어별 번역 YAML을 선택해 출력
- 파일 단위 재사용: 페이지·블록 include, 변수를 넘기는 컴포넌트(`with`)
- 출력 포맷 제한: 리포트별 허용 포맷, 페이지·블록별 출력 포맷 지정
- 블록: 제목, 문단, 하이퍼링크, KPI 카드, 표(정렬·계산 컬럼·합계), 차트 7종, 이미지, 항목-값(`kv`), 여백, 구분선
- CSS flex 방식 배치: 본문 `flex` 블록(중첩 가능), 머리글/바닥글 `items`
- 목차(실제 쪽 번호·링크), 머리글/바닥글(로고·배경 이미지·쪽 번호), 배경 이미지·워터마크
- PPTX는 슬라이드 크기에 맞춰 자동 배치·분할하며, [범례나 범주가 잘릴 위험이 큰 경우](docs/07-output.md#페이지-경계와-차트-글자)를 제외하면 편집 가능한 차트를 사용합니다.
- PDF는 브라우저 없이 생성 (ReportLab). Linux 서버·컨테이너에 적합

## 시작하기

Windows에서는 릴리즈 ZIP의 **ReportKit.exe**를 실행해 템플릿을 편집하고 6개 형식으로 내보낼 수 있습니다. [Windows 실행 안내](docs/12-windows.md)

Python 3.12 이상이 필요합니다. 저장소 루트에서 아래 명령을 실행하면 기본 출력에 필요한 Python 라이브러리가 함께 설치됩니다.

```bash
python -m pip install -e .
reportkit init my-report
reportkit validate my-report/report.yaml -d my-report/data.json --strict
reportkit render my-report/report.yaml -d my-report/data.json -f all -o my-report/out
```

엑셀과 한글 파일만 만들 때는 `-f xlsx -f hwpx`(또는 `-f xlsx,hwpx`)를 사용합니다.
**페이지 설계·검토 도구**는 `reportkit tools --json`으로 조회합니다. `schema`로 설계 규칙을 얻고, [페이지 분석](docs/08-cli-api.md#페이지별-분석)의 `analyze`로 데이터와 배치를 검사하고, `proof`로 실제 인쇄 결과를 확인하세요.

AI 에이전트는 [설계 확인과 수정](docs/08-cli-api.md#에이전트로-설계하고-수정하기)에서 `inspect`로 원본 파일을 찾고 `patch`로 변경안과 형식별 검사 결과를 확인한 뒤 저장할 수 있습니다. 초기화부터 출력까지 `--json`을 지원합니다.

브라우저 편집기에서 워터마크, 목차, 링크와 블록을 배치하고 미리 볼 수 있습니다. [편집기 사용법](docs/08-cli-api.md#edit)
쪽 나눔과 슬라이드 배치는 [출력 미리보기](docs/08-cli-api.md#출력-미리보기)에서 확인하세요. Office와 한글 파일의 인쇄 미리보기에는 로컬 변환 앱이 필요합니다.

```bash
reportkit edit
reportkit edit examples/monthly_sales/report.yaml
```

Linux에서 PDF에 한글 글꼴을 넣으려면 나눔 고딕 설치를 권장합니다. Windows는 설치된 맑은 고딕을 자동으로 찾습니다.
Windows에서는 `scripts\windows_test.bat`를 더블클릭하면 설치·테스트·샘플 출력이 한 번에 실행됩니다.

[설치 가이드](docs/01-getting-started.md#설치)에서 운영체제별 명령과 기본·선택 라이브러리를 확인할 수 있습니다.

```yaml
# report.yaml
report:
  title: "{{ company }} 월간 리포트"
footer: { left: 대외비, right: "{page} / {pages}" }
pages:
  - { id: cover, layout: cover }
  - { id: toc, layout: toc, title: 목차 }
  - id: summary
    title: 요약
    blocks:
      - type: metrics
        items:
          - { label: 매출, value: "{{ revenue }}", format: compact_ko, delta: "{{ growth }}" }
      - type: chart
        chart: line
        data: monthly
        x: month
        series: [{ field: revenue, label: 매출 }]
```

```python
from reportkit import Report

report = Report.load("report.yaml")
report.render(data, formats=["pdf", "pptx"], out_dir="out", pages={"appendix": True})
pdf_bytes = report.render_bytes(data, "pdf")        # 웹 응답용
```

## 문서

**[docs/README.md](docs/README.md)**에서 시작하세요.

| | |
|---|---|
| [시작하기](docs/01-getting-started.md) | 설치, 첫 리포트, 에디터 자동완성 |
| [템플릿 구조](docs/02-template.md) | 최상위 키, 번역, include |
| [페이지](docs/03-pages.md) | on/off, 프로필, 반복, 표지, 목차 |
| [블록 레퍼런스](docs/04-blocks.md) | 모든 블록과 옵션 |
| [데이터 바인딩](docs/05-data.md) | 표현식, 필터, 숫자 포맷 |
| [디자인](docs/06-design.md) | 테마, 머리글/바닥글, 배경 |
| [출력 포맷](docs/07-output.md) | 포맷별 차이, PDF 엔진, 한글 글꼴 |
| [CLI · Python API](docs/08-cli-api.md) | 명령어, API, 서버 연동 |
| [예제 모음](docs/09-recipes.md) | 패턴, Jasper에서 옮겨 오기 |
| [확장하기](docs/10-extending.md) | 새 블록·차트·포맷 |
| [문제 해결](docs/11-troubleshooting.md) | 오류 메시지별 해결 |
| [Windows 배포판](docs/12-windows.md) | 실행 파일 사용법과 ZIP 빌드 |

## 예제

| | |
|---|---|
| `examples/monthly_sales` | 실제 리포트: 표지, 목차, KPI, 차트, 반복 페이지, 머리글 이미지, 워터마크, 이미지 갤러리 |
| `examples/block_catalog` | 모든 블록과 옵션 카탈로그 |
| `examples/server` | FastAPI 연동 |

```bash
reportkit render examples/monthly_sales/report.yaml -d examples/monthly_sales/data.json -f all -o out
```

## 구조

```
YAML 템플릿 + JSON 데이터
  → loader (include, 스키마 검증, 번역 파일)
  → resolve (페이지 선택, 표현식, 숫자 포맷)
  → IR (값이 확정된 문서)
  → html / pdf / docx / pptx / xlsx / hwpx 렌더러
```

`resolve.py`가 값을 계산하고 각 렌더러가 같은 결과를 사용합니다. XLSX는 표, KPI 카드, 키-값 블록의 숫자를 계산에 쓸 수 있는 셀로 저장합니다.

## 개발

```bash
python -m pip install -e ".[dev]"
pytest -q
ruff check reportkit tests
```
