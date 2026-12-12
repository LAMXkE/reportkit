# 09. 예제 모음

## JasperReports에서 옮겨 오기

| JasperReports | reportkit |
|---|---|
| `.jrxml` 리포트 | `report.yaml` + `pages/*.yaml` |
| Title band | 표지 페이지 (`layout: cover`) |
| Page Header / Page Footer band | `header` / `footer` |
| Column Header + Detail band | `table` 블록 |
| Summary band | 마지막 페이지 또는 `total` 행 |
| Parameters (`$P{}`) | 데이터 JSON 최상위 키 (`{{ company }}`) |
| Fields + DataSource (`$F{}`) | 데이터 JSON의 리스트 (`data: products`, 행 안에서 `row.xxx`) |
| Variables (합계 등, `$V{}`) | 표 `total`, `sum_by` 필터, 또는 데이터에서 미리 계산 |
| Print When Expression | `when` |
| Group (그룹별 머리/꼬리) | 반복 페이지 (`repeat`) 또는 그룹별 리스트로 데이터 구성 |
| Subreport | `include` + `with` (값을 넘기는 컴포넌트), `repeat` (데이터별 반복) |
| Chart | `chart` 블록 |
| Image | `image` 블록 (경로/base64) |
| Styles / Templates (`.jrtx`) | 테마 (`themes/*.yaml`, `extends`) |
| Book / Part | 프로필 (`profiles`) |
| `$V{PAGE_NUMBER}` | `{page}` / `{pages}` |
| Exporters | `-f all`로 HTML, PDF, DOCX, PPTX, XLSX, HWPX 출력 |
| SQL 쿼리 (`queryString`) | **없음** → 데이터는 호출하는 쪽에서 JSON으로 만들어 넘김 |

**옮기는 순서**

1. jrxml의 쿼리 결과와 파라미터를 JSON 하나로 만드는 코드(또는 SQL)를 먼저 작성합니다. Detail 밴드 데이터는 리스트로, 그룹은 리스트 안의 리스트로 만듭니다.
2. 밴드 구성을 페이지와 블록으로 옮깁니다. 위치를 좌표로 지정하지 않고 위에서 아래로 쌓습니다.
3. 스타일은 테마 하나로 모읍니다.

**지원하지 않는 것**: 크로스탭(→ 데이터에서 피벗한 뒤 `table`), 바코드/QR(→ 이미지로 만들어 base64로 전달), 좌표 기반 자유 배치, 셀 단위 조건부 서식, 데이터베이스 직접 조회.

## 데이터에 따라 페이지·문구 바꾸기

```yaml
# 목표 미달 지역에만 경고 상자
- type: text
  when: "{{ region.revenue < region.target }}"
  tone: callout
  text: "**목표 미달** — {{ (region.target - region.revenue) | fmt('compact_ko') }} 부족"

# 값에 따라 문장 고르기
- type: text
  text: >-
    {% if growth > 0.1 %}큰 폭으로 성장했습니다.
    {% elif growth > 0 %}소폭 성장했습니다.
    {% else %}감소했습니다.{% endif %}
```

```yaml
# 데이터가 있을 때만 페이지 출력
id: incidents
title: 장애 내역
when: "{{ incidents | length > 0 }}"
blocks:
  - { type: table, data: incidents }
```

## 그룹별 표 (그룹 머리글)

데이터를 그룹 리스트로 만들고 블록 `repeat`를 씁니다.

```json
{ "groups": [
    { "name": "가전", "rows": [ { "item": "정수기", "amount": 2140000000 } ] },
    { "name": "서비스", "rows": [ { "item": "필터 구독", "amount": 1310000000 } ] } ] }
```

```yaml
- type: table
  repeat: { over: groups, as: g }
  title: "{{ g.name }} ({{ g.rows | length }}건, {{ g.rows | sum_by('amount') | fmt('compact_ko') }})"
  data: g.rows
  columns:
    - { field: item, label: 품목 }
    - { field: amount, label: 금액, format: compact_ko }
  total: { sum: [amount] }
```

그룹마다 페이지를 나누려면 페이지에 `repeat: { over: groups, as: g }`를 씁니다.

## 상위 N개 + 나머지

```yaml
- type: table
  data: products
  sort_by: -revenue
  max_rows: 5
```

"기타" 합계 행이 필요하면 데이터를 만드는 쪽에서 추가합니다.

## 같은 템플릿, 여러 버전

```yaml
profiles:
  executive: [cover, summary]
  sales: [cover, toc, products, region]
  full: ["*"]
```

```bash
reportkit render report.yaml -d data.json -f pdf --profile executive -n exec
reportkit render report.yaml -d data.json -f pptx --profile sales -n sales
```

호출하는 시스템이 JSON만 넘길 수 있다면 `"_report": {"profile": "executive"}`를 넣습니다.

## 고객사별 브랜딩

```yaml
# themes/client-a.yaml
extends: default
colors: { primary: "#14532D", accent: "#B45309" }
```

```bash
reportkit render report.yaml -d a.json -f pdf --theme themes/client-a.yaml
```

로고와 머리글 이미지도 데이터로 넘기면 템플릿 하나로 여러 고객사를 처리할 수 있습니다.

```yaml
report:
  logo: "{{ brand.logo }}"         # base64 또는 서버 경로
header:
  logo: "{{ brand.logo_white }}"
  image: "{{ brand.header_band }}"
```

> 머리글·바닥글·배경의 색과 크기는 데이터로 바꿀 수 있습니다(`background: "{{ brand.color }}"`, [06](06-design.md#데이터json로-값-넣기)). **테마 색(`colors`)은 표현식을 지원하지 않으므로** 고객사별 차트·제목 색은 테마 파일로 나누세요.

## 슬라이드용 페이지 따로 두기

문서용 페이지는 정보가 많고, 발표용은 간결해야 합니다. 같은 데이터로 페이지만 따로 만들고 `formats`로 나눕니다.

```yaml
pages:
  - include: pages/summary.yaml           # 문서용
    formats: [pdf, docx, html]
  - include: slides/summary_slide.yaml    # 발표용: KPI 3개 + 차트 1개
    formats: [pptx]
```

`reportkit render ... -f all` 한 번으로 PDF·Word에는 문서용, PPT에는 발표용 페이지가 들어갑니다.

## 반복되는 블록 묶음을 컴포넌트로

여러 페이지에 같은 모양(예: "KPI 카드 + 추이 차트")이 반복되면 컴포넌트로 뺍니다.

```yaml
# components/kpi_trend.yaml
- type: metrics
  items:
    - { label: "{{ label }}", value: "{{ series[-1].value }}", format: "{{ unit }}" }
- type: chart
  chart: line
  data: series
  x: month
  series: [{ field: value, label: "{{ label }}" }]
  value_format: "{{ unit }}"
```

```yaml
blocks:
  - include: ../components/kpi_trend.yaml
    with: { label: 매출, series: "{{ revenue_monthly }}", unit: compact_ko }
  - include: ../components/kpi_trend.yaml
    with: { label: 고객 수, series: "{{ customers_monthly }}", unit: number }
```

## 차트 색을 의미에 맞추기

```yaml
series:
  - { field: actual, label: 실적 }                    # palette[0]
  - { field: target, label: 목표, color: "#C9D2DE" }  # 회색: 기준선 느낌
```

## 숫자 단위 맞추기

| 상황 | 포맷 |
|---|---|
| 억 단위 금액 (경영 보고) | `compact_ko` |
| 정확한 원 단위 (원장, 부록) | `won` 또는 `currency` |
| 증감률 | `+percent:1` |
| 비중 | `percent` |
| 수량 | `number` |
| 해외 보고 | `compact`, `currency:USD` |
