# 04. 블록 레퍼런스

블록은 페이지 안의 내용 단위입니다. `type`으로 종류를 정합니다. 모든 블록 옵션을 실제로 렌더링한 예제가 `examples/block_catalog`에 있습니다.

| type | 용도 |
|---|---|
| [`heading`](#heading) | 소제목 |
| [`text`](#text) | 문단, 글머리표, 강조 상자 |
| [`link`](#link) | 보고서 안의 페이지 또는 웹 주소로 이동 |
| [`metrics`](#metrics) | KPI 카드 |
| [`table`](#table) | 표 (정렬, 계산 컬럼, 합계) |
| [`chart`](#chart) | 차트 7종 |
| [`image`](#image) | 이미지 (파일 / base64) |
| [`kv`](#kv) | 항목-값 목록 |
| [`spacer`](#spacer) | 빈 공간 |
| [`divider`](#divider) | 구분선 |
| [`flex`](#flex) | 자식 블록을 가로·세로로 배치하는 컨테이너 (CSS flex) |

## 공통 옵션

모든 블록에 쓸 수 있습니다.

| 키 | 기본값 | 설명 |
|---|---|---|
| `width` | `1` | 비율 `1`, `0.5`, `"1/2"`, `"40%"` 또는 길이 `"60mm"`. 페이지에서는 한 줄 차지 비율, flex 안에서는 고정 크기 |
| `grow` | | flex 안에서 남는 공간을 나눠 갖는 비율 (CSS `flex-grow`). width가 없으면 기본 1 |
| `min_height` | 자동 | 블록의 최소 높이(인치). 내용이 더 크면 높이가 늘어남 |
| `when` | | 조건식. 거짓이면 이 블록을 출력하지 않음 |
| `repeat` | | `{ over: 리스트, as: 이름 }` 리스트 항목마다 블록을 하나씩 생성 |
| `with` | | 이 블록 안에서 쓸 변수 (`{ name: "{{ region.name }}" }`). include 컴포넌트에 값을 넘길 때 ([02](02-template.md#컴포넌트-include--with)) |
| `formats` | (전부) | 이 포맷으로 출력할 때만 표시: `[pdf, docx]`, `[pptx]` |
| `id` | | 식별용 (HTML `data-block` 속성) |

### 배치 규칙 (width)

블록은 위에서 아래로 쌓입니다. `width` 합이 1을 넘지 않는 동안에는 **같은 줄에 나란히** 놓입니다.

```yaml
blocks:
  - { type: chart, width: 3/5, ... }   # ┐ 한 줄
  - { type: chart, width: 2/5, ... }   # ┘
  - { type: table, ... }               # 다음 줄 (width 1)
  - { type: image, width: 1/3, ... }   # ┐
  - { type: image, width: 1/3, ... }   # │ 한 줄
  - { type: image, width: 1/3, ... }   # ┘
```

한 줄에 하나만 있고 width가 1보다 작으면 왼쪽에 붙습니다. HTML을 휴대폰 화면에서 보면 모든 블록이 한 열로 바뀝니다.

### 블록 높이

```yaml
blocks:
  - { type: text, text: 요약 내용, min_height: 1.25 }
  - { type: divider }
```

나란히 배치된 블록은 그 줄에서 필요한 가장 큰 높이를 사용합니다. XLSX는 블록 아래에 필요한 만큼 행을 확보합니다. 차트나 이미지 자체의 크기는 각 블록의 `height`로 설정합니다.

### 블록 반복 (repeat)

```yaml
- type: image
  repeat: { over: products, as: p }
  width: 1/4                    # 4개씩 한 줄 → 갤러리
  src: "{{ p.photo }}"
  caption: "{{ loop.index }}. {{ p.name }}"
```

`loop.index`, `loop.first`, `loop.last`, `loop.length`를 쓸 수 있습니다. `when`은 항목마다 따로 평가됩니다.

---

## heading

```yaml
- type: heading
  text: "{{ region.name }} 주요 지표"
  level: 2          # 1 | 2(기본) | 3
```

| 키 | 기본값 | 설명 |
|---|---|---|
| `text` | (필수) | |
| `level` | `2` | 1: 강조색 큰 제목, 2: 일반 소제목, 3: 작은 회색 제목 |

`toc_depth: 2`인 목차에는 level 1~2가 들어갑니다. DOCX에서는 Word 제목 스타일(제목 2~4)로 들어가 탐색 창에 나타납니다.

## text

```yaml
- type: text
  text: |
    **필터 정기구독** 매출이 늘었습니다. 다음 줄은 같은 문단으로 이어집니다.

    빈 줄을 넣으면 새 문단입니다.
    - 글머리표 항목
    - {{ highlight }}
  align: left        # left | center | right | justify
  size: normal       # small | normal | large
  tone: normal       # normal | muted(회색) | callout(강조 상자)
```

**지원하는 서식**

| 쓰는 법 | 결과 |
|---|---|
| `**굵게**` | 굵게 |
| 빈 줄 | 새 문단 |
| 줄바꿈 한 번 | 같은 문단으로 이어짐 (공백 하나) |
| `- `, `* `, `• `로 시작하는 줄 | 글머리표 |

텍스트 전체가 빈 문자열이 되면 블록이 생략됩니다. 데이터에 따라 문장을 만들 때는 Jinja 문법을 씁니다.

```yaml
- type: text
  tone: callout
  text: |
    {% for h in highlights %}- {{ h }}
    {% endfor %}
```

## link

보고서 안의 다른 페이지나 외부 웹 주소로 이동하는 링크입니다.

```yaml
- { type: link, text: 상세 결과로 이동, target: "#details" }
- { type: link, text: 원본 자료 열기, target: "https://example.com/report" }
```

- `#` 뒤에 페이지 ID를 쓰면 해당 페이지로 이동합니다.
- 반복 페이지의 원본 ID(예: `#region`)를 지정하면 첫 번째 반복 페이지로 이동합니다.
- 조건이나 프로필 때문에 대상 페이지가 출력에서 빠지면 링크 없이 문구만 표시하고 경고를 남깁니다.

## metrics

KPI 카드입니다. 항목을 YAML에 직접 적거나, 데이터 리스트를 통째로 넣을 수 있습니다.

```yaml
- type: metrics
  columns: 4                  # 생략하면 항목 수 (최대 4)
  items:
    - label: 매출
      value: "{{ kpi.revenue }}"
      format: compact_ko      # 91.6억
      delta: "{{ kpi.revenue_yoy }}"
      delta_label: 전년 대비
    - label: 판관비
      value: "{{ kpi.sga }}"
      format: compact_ko
      delta: 0.035
      good: down              # 증가하면 빨강
    - label: 이익률
      value: 0.3155
      format: percent:1
      note: 목표 30%
```

```yaml
- type: metrics
  items: kpis                 # data.json 의 kpis 리스트 (항목 키는 아래 표와 같음)
```

| 항목 키 | 기본값 | 설명 |
|---|---|---|
| `label` | (필수) | |
| `value` | (필수) | 값 (원 타입 그대로 → `format` 적용) |
| `format` | | [숫자 포맷](05-data.md#숫자-포맷) |
| `delta` | | 증감 (예: 0.081 = 8.1%) |
| `delta_format` | `+percent:1` | 증감 표시 포맷 |
| `delta_label` | | 증감 옆 설명 ("전년 대비") |
| `good` | `up` | 좋은 방향. `up`이면 증가가 초록, `down`이면 감소가 초록 |
| `note` | | 카드 아래 작은 메모 |

## table

```yaml
- type: table
  title: 제품 상세
  data: products               # 리스트 (dict 이면 key/value 두 컬럼)
  sort_by: -revenue            # 앞에 - 면 내림차순. 값 없는 행은 항상 뒤로
  max_rows: 20                 # 정렬 후 상위 N개
  striped: true                # 줄무늬
  columns:
    - { field: name, label: 제품, width: 3 }
    - { field: category, label: 구분, align: center }
    - { field: revenue, label: 매출, format: compact_ko }
    - { field: growth, label: 전년비, format: +percent:1 }
    - { label: 이익(추정), value: "{{ row.revenue * row.margin }}", format: compact_ko }
  total:
    label: 합계
    sum: [revenue]             # 합계를 낼 컬럼의 field
```

| 키 | 설명 |
|---|---|
| `data` | 행 리스트를 가리키는 표현식 (`products`, `region.top_products`) |
| `columns` | 생략하면 첫 행의 키를 순서대로 사용 |
| `title` | 표 위 제목 |
| `sort_by` | 정렬 필드 (`-`는 내림차순) |
| `max_rows` | 최대 행 수 |
| `total` | 합계 행. `sum`에 적은 컬럼만 합산하고, 첫 컬럼에 `label` |
| `striped` | 짝수 행 배경 (기본 true) |

**컬럼 옵션**

| 키 | 설명 |
|---|---|
| `field` | 행에서 꺼낼 키. `a.b`처럼 점 경로 가능 |
| `value` | 계산 컬럼. `row`로 현재 행에 접근 (`"{{ row.a / row.b }}"`) |
| `label` | 머리글 (생략 시 field) |
| `format` | 숫자 포맷 |
| `align` | `left`/`center`/`right`. 생략하면 숫자는 오른쪽, 나머지는 왼쪽 |
| `width` | 상대 너비. 모든 컬럼에 지정해야 적용됨 (예: 3, 1, 1.5) |

데이터가 비어 있으면 "데이터 없음" 행이 표시됩니다. 긴 표는 PDF·DOCX에서 쪽이 넘어갈 때 머리글이 반복되고, PPTX에서는 `(계속)` 슬라이드로 나뉩니다.

## chart

```yaml
- type: chart
  chart: line                  # bar | hbar | stacked_bar | line | area | pie | donut
  title: 월별 매출·이익 추이
  data: monthly
  x: month                     # 카테고리(가로축) 필드
  series:
    - { field: revenue, label: 매출 }
    - { field: profit, label: 영업이익, color: "#E07A1F" }
  value_format: compact_ko     # 축·라벨 숫자 포맷
  show_values: false           # 값 라벨 표시
  legend: null                 # null: 시리즈 2개 이상이거나 pie/donut 이면 자동 표시
  height: 3.0                  # 인치
  transparent_background: true # 차트 뒤의 페이지 배경이 비치도록 표시 (기본 false)
```

| chart | 설명 |
|---|---|
| `bar` | 세로 막대 (시리즈 여러 개면 묶음) |
| `stacked_bar` | 누적 세로 막대 |
| `hbar` | 가로 막대. 항목 이름이 길 때 |
| `line` | 선 (점 표시) |
| `area` | 영역 |
| `pie` | 원형. `series`는 1개만 |
| `donut` | 도넛. 가운데에 합계 표시 (`value_format`이 percent면 생략) |

- 색은 테마의 `palette` 순서대로 쓰이고, `series[].color`로 직접 지정할 수 있습니다.
- 막대·영역 차트의 값 축은 0부터 시작합니다.
- 값이 `null`이면 선·영역 차트에서는 그 점을 비우고(선이 끊김), 막대 차트에서는 0으로 그립니다.
- `transparent_background`의 기본값은 `false`입니다. `true`로 두면 차트 뒤의 페이지 배경이 비쳐 보이며, 편집기에서는 차트 속성의 **차트 배경 투명**으로 켜고 끌 수 있습니다.
- PPTX에서는 **PowerPoint 네이티브 차트**로 들어가서, PowerPoint에서 "데이터 편집"이 됩니다. PPTX에서는 `height`가 최소 크기이고, 남는 공간이 있으면 차트가 늘어납니다.
- XLSX는 **Excel 네이티브 차트**를 만들며, `Chart Data` 워크시트에서 값을 편집할 수 있습니다. HWPX에는 차트를 PNG로 넣습니다.
- 집계(합계, 월별 묶음)는 데이터를 만드는 쪽에서 하는 것을 권장합니다. 차트는 받은 값을 그대로 그립니다.

## image

```yaml
- type: image
  src: assets/map.png          # 경로 / data URI / base64 / "{{ item.photo }}"
  height: 2.5                  # 최대 높이(인치), 비율 유지
  width: 1/2
  align: center                # left | center | right
  fit: contain                 # contain: 전체가 보이게 / cover: width×height 박스를 꽉 채우고 잘라냄
  border: false
  caption: 그림 1. 지역 분포
```

- 지원 형식은 PNG와 JPEG입니다. WebP·GIF·BMP 등은 PNG로 변환되고, **SVG는 지원하지 않습니다**.
- 경로는 `report.yaml` 폴더 기준입니다.
- 이미지를 찾지 못하면 경고를 남기고 블록을 생략합니다. `--strict`에서는 오류가 납니다.
- 같은 크기의 썸네일 갤러리를 만들려면 `fit: cover` + `repeat`를 씁니다([위 예시](#블록-반복-repeat)).

데이터로 이미지를 넘기는 방법은 [05. 데이터](05-data.md#이미지를-데이터로-넘기기)에 있습니다.

## kv

항목-값 쌍을 표로 보여 줍니다. 기준 정보나 메타데이터에 씁니다.

```yaml
- type: kv
  columns: 2                   # 한 줄에 몇 쌍
  items:
    - { label: 데이터 출처, value: "{{ notes.source }}" }
    - { label: 기준일, value: "{{ period.date }}", format: "date:%Y년 %m월 %d일" }
    - { label: 매출, value: "{{ revenue }}", format: won }
```

`items`에 데이터 리스트 표현식(`items: meta_rows`)을 넣어도 됩니다. 이때 각 항목은 `label`, `value`, `format` 키를 가집니다.

## spacer

```yaml
- { type: spacer, size: 0.3 }    # 인치
```

## divider

```yaml
- { type: divider }
```

## flex

자식 블록을 CSS flex처럼 배치하는 컨테이너입니다. 페이지 기본 배치(`width` 합이 1이 될 때까지 한 줄)로는 어려운 구성에 씁니다: 고정 폭 + 나머지, 양 끝 정렬, 세로로 쌓은 묶음을 옆에 두기 등.

```yaml
- type: flex
  direction: row          # row(가로) | column(세로)
  justify: start          # start | center | end | between | around  (주축 배치)
  align: stretch          # start | center | end | stretch          (교차축 정렬)
  gap: 4                  # 자식 사이 간격 (mm)
  items:
    - type: flex          # 중첩 가능: 왼쪽 60mm 에 KPI 두 개를 세로로
      direction: column
      width: 60mm
      gap: 3
      items:
        - { type: metrics, items: [{ label: 매출, value: "{{ revenue }}", format: compact_ko }] }
        - { type: metrics, items: [{ label: 이익률, value: "{{ margin }}", format: percent:1 }] }
    - type: chart         # 나머지 폭 전부
      grow: 1
      chart: line
      data: monthly
      x: month
      series: [{ field: revenue }]
```

**자식 크기 규칙 (row)**

| 자식에 적은 것 | 크기 |
|---|---|
| `width: 60mm` / `width: 1/3` | 고정 (부모 폭 대비 비율 또는 mm) |
| `grow: 2` | 남는 폭을 grow 비율로 나눔 |
| 둘 다 없음 | `grow: 1` |

- 모든 자식이 고정 폭이고 공간이 남으면 `justify`로 배치합니다 (`between`: 양 끝, `center`: 가운데, `around`: 고르게).
- 넘치면 고정되지 않은 자식부터 비율대로 줄입니다.
- `align`은 row에서는 세로 정렬, column에서는 폭이 지정된 자식의 가로 위치입니다.
- column의 `justify`는 PPTX(슬라이드 높이가 정해져 있음)에서만 효과가 있습니다. 문서(PDF·DOCX·HTML)는 위에서 아래로 흐르므로 위부터 쌓습니다.
- 자식에도 `when`, `repeat`, `with`, `formats`, include를 쓸 수 있습니다.

| 포맷 | 구현 |
|---|---|
| HTML | CSS flex |
| PDF / DOCX / HWPX | 계산한 폭의 테두리 없는 표 (남는 공간은 빈 칸) |
| PPTX | 계산한 좌표에 직접 배치 |
| XLSX | 자식 블록을 위에서 아래로 펼쳐서 배치 |

PDF·DOCX·PPTX·HWPX는 같은 계산 함수(`layout.distribute`)를 쓰므로 폭이 같게 나옵니다. 예시는 `examples/block_catalog`의 "flex" 페이지에 있습니다.
