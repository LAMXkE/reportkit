# reportkit

YAML로 리포트를 설계하고, JSON으로 값을 한꺼번에 넣으면 **HTML · PDF · DOCX · PPTX**가 나옵니다.

- 페이지 단위 설계. 페이지 on/off(템플릿·프로필·실행 옵션·데이터), 조건부 페이지, 반복 페이지
- 파일 단위 재사용: 페이지·블록 include, 변수를 넘기는 컴포넌트(`with`)
- 출력 포맷 제한: 리포트별 허용 포맷, 페이지·블록별 출력 포맷 지정
- 블록: 제목, 문단, KPI 카드, 표(정렬·계산 컬럼·합계), 차트 7종, 이미지, kv, 여백, 구분선
- CSS flex 방식 배치: 본문 `flex` 블록(중첩 가능), 머리글/바닥글 `items`
- 목차(실제 쪽 번호·링크), 머리글/바닥글(로고·배경 이미지·쪽 번호), 배경 이미지·워터마크
- PPTX는 네이티브 차트(편집 가능), 슬라이드 크기에 맞춰 자동 배치·분할
- PDF는 브라우저 없이 생성 (ReportLab). Linux 서버·컨테이너에 적합

## 시작하기

```bash
pip install -e ".[dev]"            # Python 3.12+
reportkit init my-report
reportkit render my-report/report.yaml -d my-report/data.json -f all -o my-report/out
```

Linux에서 PDF 한글을 쓰려면 `sudo apt install fonts-nanum`이 필요합니다. Windows는 맑은 고딕을 자동으로 사용합니다.
Windows에서는 `scripts\windows_test.bat`를 더블클릭하면 설치·테스트·샘플 출력이 한 번에 실행됩니다.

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
| [템플릿 구조](docs/02-template.md) | 최상위 키, include |
| [페이지](docs/03-pages.md) | on/off, 프로필, 반복, 표지, 목차 |
| [블록 레퍼런스](docs/04-blocks.md) | 모든 블록과 옵션 |
| [데이터 바인딩](docs/05-data.md) | 표현식, 필터, 숫자 포맷 |
| [디자인](docs/06-design.md) | 테마, 머리글/바닥글, 배경 |
| [출력 포맷](docs/07-output.md) | 포맷별 차이, PDF 엔진, 한글 글꼴 |
| [CLI · Python API](docs/08-cli-api.md) | 명령어, API, 서버 연동 |
| [예제 모음](docs/09-recipes.md) | 패턴, Jasper에서 옮겨 오기 |
| [확장하기](docs/10-extending.md) | 새 블록·차트·포맷 |
| [문제 해결](docs/11-troubleshooting.md) | 오류 메시지별 해결 |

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
  → loader (include, 스키마 검증)
  → resolve (페이지 선택, 표현식, 숫자 포맷)
  → IR (값이 확정된 문서)
  → html / pdf / docx / pptx 렌더러
```

값 계산과 포맷은 한 곳(`resolve.py`)에서만 하고, 렌더러는 그리기만 합니다. 그래서 디자인을 고쳐도 데이터 로직은 바뀌지 않고, 4개 포맷의 숫자가 항상 같습니다.

## 개발

```bash
pytest -q
ruff check reportkit tests
```
