# reportkit 문서

YAML로 리포트를 설계하고 JSON 데이터를 넣어 **HTML · PDF · DOCX · PPTX · XLSX · HWPX**를 만듭니다.

| 문서 | 내용 |
|---|---|
| [01. 시작하기](01-getting-started.md) | 설치, 첫 리포트, 폴더 구조, 개발 환경 (Windows / Linux) |
| [02. 템플릿 구조](02-template.md) | `report.yaml`의 최상위 키, 번역 파일, include로 파일 나누기 |
| [03. 페이지](03-pages.md) | 페이지 on/off, 프로필, 조건, 반복 페이지, 표지, 목차 |
| [04. 블록 레퍼런스](04-blocks.md) | 모든 블록(flex 포함)의 옵션과 예시 |
| [05. 데이터 바인딩](05-data.md) | JSON 구조, 표현식, 필터, 숫자 포맷, strict 모드 |
| [06. 디자인](06-design.md) | 테마, 머리글/바닥글, 배경 이미지, 이미지, 레이아웃 |
| [07. 출력 포맷](07-output.md) | 포맷별 특징과 차이, PDF 엔진, 한글 글꼴 |
| [08. CLI · Python API](08-cli-api.md) | 명령어와 옵션 전체, Python에서 호출하기, 서버 연동 |
| [09. 예제 모음](09-recipes.md) | 자주 쓰는 패턴, JasperReports에서 옮겨 오기 |
| [10. 확장하기](10-extending.md) | 새 블록·차트·출력 포맷 추가 |
| [11. 문제 해결](11-troubleshooting.md) | 오류 메시지별 원인과 해결 |
| [12. Windows 배포판](12-windows.md) | 실행 파일 사용법과 ZIP 빌드 |

## 30초 요약

```bash
python -m pip install -e .
reportkit init my-report                     # 시작 템플릿 만들기
reportkit render my-report/report.yaml -d my-report/data.json -f all -o my-report/out
```

```yaml
# report.yaml
report:
  title: "{{ company }} 월간 리포트"
pages:
  - id: summary
    title: 요약
    blocks:
      - type: metrics
        items:
          - { label: 매출, value: "{{ revenue }}", format: compact_ko }
      - type: chart
        chart: line
        data: monthly          # data.json 의 monthly 리스트
        x: month
        series: [{ field: revenue, label: 매출 }]
```

```json
{ "company": "예시상사", "revenue": 912000000,
  "monthly": [{ "month": "1월", "revenue": 80000000 }, { "month": "2월", "revenue": 95000000 }] }
```

## 예제

| 폴더 | 보여 주는 것 |
|---|---|
| `examples/monthly_sales` | 실제 리포트 형태: 표지, 목차, KPI, 차트, 반복 페이지, 머리글 배경 이미지, 워터마크, 이미지 갤러리 |
| `examples/block_catalog` | 모든 블록 종류와 옵션을 한 페이지씩 정리한 카탈로그 |
| `examples/server` | FastAPI 웹 서버 연동 예시 |
| `reportkit init`으로 만드는 시작 템플릿 | 가장 작은 실행 가능한 구성 |
