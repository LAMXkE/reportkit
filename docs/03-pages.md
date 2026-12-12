# 03. 페이지

```yaml
id: summary                 # 필수. 문서 안에서 고유해야 함
parent: overview            # 상위 페이지 ID (지정하면 하위 페이지로 계층·목차에 표시)
title: 핵심 요약             # 페이지 제목 (목차·PDF 책갈피에 쓰임)
subtitle: 2026년 11월 기준
enabled: true               # 기본 출력 여부
when: "{{ kpis }}"          # 데이터 조건
repeat: { over: regions, as: region }   # 리스트 항목마다 한 페이지
with: { unit: compact_ko }  # 이 페이지 안에서 쓸 변수 (02 문서의 컴포넌트 참고)
formats: [pdf, docx]        # 이 포맷에서만 출력 (생략하면 전부)
layout: default             # default | cover | toc
toc_depth: 1                # layout: toc 일 때 1 또는 2
header: true                # 이 페이지에 머리글 표시
footer: true                # 이 페이지에 바닥글 표시
background: assets/bg.png   # 이 페이지만의 배경 (false 면 배경 없음)
blocks: []                  # 블록 목록 (04 문서)
```

## 페이지 on/off

출력 여부는 아래 순서로 정해집니다. **뒤에 오는 설정이 앞의 설정을 이깁니다.**

| 순서 | 어디서 | 예 |
|---|---|---|
| 1 | 템플릿의 `enabled` | `enabled: false` |
| 2 | 프로필 | `--profile executive` → 프로필 목록에 있는 페이지만 |
| 3 | 데이터 JSON의 `_report.pages` | `{"_report": {"pages": {"appendix": true}}}` |
| 4 | 실행 옵션 | `--on appendix --off products`, `render(pages={"products": False})` |

여기까지 켜진 페이지라도 **`when` 조건이 거짓이면 빠지고**, 페이지의 `formats`에 지금 만드는 포맷이 없으면 빠집니다. 데이터가 없는 페이지가 빈 채로 나오지 않게 할 때 씁니다.

```yaml
id: appendix
when: "{{ notes }}"          # notes 가 없거나 비어 있으면 출력 안 함
```

- 켜고 끄는 값으로 `true/false` 외에 `"on"/"off"`, `"yes"/"no"`, `1/0`도 받습니다.
- **없는 페이지 id를 지정하면 오류가 납니다.** 오타로 페이지가 조용히 사라지는 일을 막기 위해서입니다.
- 반복 페이지는 원래 id(`region`)로 켜고 끕니다. `region-1`처럼 개별 페이지 단위로는 못 합니다. 개별 제어가 필요하면 데이터에서 리스트를 걸러서 넘기세요.

### 데이터 JSON으로 제어하기

호출하는 쪽이 JSON 하나만 넘기는 구조라면, 페이지 설정도 JSON에 넣을 수 있습니다.

```json
{
  "_report": {
    "profile": "executive",
    "pages": { "appendix": "on" }
  },
  "company": { "name": "예시상사" }
}
```

`_report`는 데이터에서 빠지므로 템플릿에서는 보이지 않습니다.

### 미리 보기

```bash
reportkit pages report.yaml -d data.json --profile executive --on appendix
```

```
  ● cover
  ○ toc
  ● summary
  ○ products
  ● region  x3
  ● appendix
```

`●`는 출력, `○`는 제외, `x3`은 반복으로 3페이지가 나온다는 뜻입니다.

## 포맷별 페이지·블록

페이지와 블록에 `formats`를 적으면 그 포맷으로 출력할 때만 나옵니다.

```yaml
pages:
  - include: pages/summary.yaml               # 모든 포맷
  - include: pages/summary_slide.yaml         # 발표용 요약
    formats: [pptx]
  - include: pages/appendix.yaml              # 원자료 표는 문서에만
    formats: [pdf, docx, html]
```

```yaml
blocks:
  - type: text
    formats: [pdf, docx]                      # 각주는 문서에만
    tone: muted
    text: "출처: ERP 마감 데이터"
```

- 목차도 포맷별로 만들어집니다. PPTX 목차에는 PPTX에 나오는 페이지만 들어갑니다.
- 표현식에서 `format` 변수로 지금 만드는 포맷을 알 수 있습니다: `when: "{{ format != 'pptx' }}"`, `"{{ '슬라이드' if format == 'pptx' else '문서' }}"`
- 리포트 전체에서 허용하는 포맷은 최상위 [`formats`](02-template.md#formats)로 정합니다.
- 미리 보기: `reportkit pages report.yaml -d data.json -f pptx`

## 반복 페이지 (repeat)

리스트 항목마다 같은 모양의 페이지를 만듭니다. 지역별·부서별처럼 그룹마다 페이지를 나눌 때 씁니다.

```yaml
id: region
repeat: { over: regions, as: region }
title: "{{ region.name }} 실적"
blocks:
  - type: metrics
    items:
      - { label: 매출, value: "{{ region.revenue }}", format: compact_ko }
  - type: table
    data: region.top_products      # 항목 안의 리스트도 그대로 사용
```

- 블록 안에서 `region`(= `as`로 지정한 이름)으로 현재 항목에 접근합니다.
- `loop.index`(1부터), `loop.index0`, `loop.first`, `loop.last`, `loop.length`를 쓸 수 있습니다.
- 생성되는 페이지 id는 `region-1`, `region-2`, ...이고, HTML 앵커와 목차 링크에 쓰입니다.
- `as`를 생략하면 `item`입니다.

## 표지 (layout: cover)

```yaml
id: cover
layout: cover
title: "{{ report.title }}"     # 생략하면 report.title
subtitle: "{{ period.label }}"  # 제목 위 작은 강조 문구
background:                     # 표지 전용 배경
  image: assets/cover_bg.jpg
blocks:                         # 제목 아래에 들어감 (짧은 설명 등)
  - { type: text, tone: muted, text: "..." }
```

표지에는 다음이 자동으로 배치됩니다.

- 왼쪽 위: `report.logo`(없으면 머리글 로고). 로고도 배경도 없으면 색 막대
- 가운데: subtitle(강조색) → title → `report.subtitle` → blocks
- 아래: `report.author · report.date`

머리글·바닥글은 표지에 기본으로 나오지 않습니다(`show_on_cover: true`로 변경). 문서 전체 배경도 표지에는 적용되지 않습니다(`background.include_cover: true`로 변경).

## 목차 (layout: toc)

```yaml
id: toc
layout: toc
title: 목차
toc_depth: 2      # 1: 페이지 제목만, 2: 페이지 안 heading(level 1~2)까지
```

- 실제로 **출력되는 페이지만** 목차에 들어갑니다. 꺼진 페이지는 목차에서도 빠집니다.
- 제목(`title`)이 없는 페이지, 표지, 목차 자신은 들어가지 않습니다.
- 반복 페이지는 항목마다 한 줄씩 들어갑니다.

| 포맷 | 쪽 번호 | 링크 |
|---|---|---|
| PDF (기본 엔진) | 실제 쪽 번호 | 클릭하면 이동, PDF 책갈피도 생성 |
| PPTX | 실제 슬라이드 번호 (`(계속)` 슬라이드 반영) | 클릭하면 해당 슬라이드로 이동 |
| HTML | 페이지 순번 | 앵커 링크 |
| DOCX | Word가 파일을 열 때 필드를 갱신해 채움 | Word 목차(TOC) 필드 |
| XLSX | — | 해당 워크시트의 셀로 이동 |
| HWPX | — | 문서 안의 책갈피로 이동 |

## 페이지별 머리글·바닥글·배경

페이지의 `header`에 객체를 지정하면 해당 필드만 문서의 머리글 설정을 덮어씁니다. 예를 들어 문서에 정의한 로고, 배경색, 오른쪽 쪽 번호를 상속하면서 왼쪽과 가운데 문구만 바꿀 수 있습니다.

```yaml
id: region
repeat: { over: regions, as: region }
header:
  left: "{{ region.name }} 실적"
  center: null
```

- `header: true` 또는 생략은 문서 설정을 상속합니다. `header: false`는 이 페이지의 머리글을 숨깁니다.
- `header: 분기 실적`처럼 문자열을 쓰면 오른쪽 문구를 바꿉니다. 상속된 문구를 비울 때는 해당 필드에 `null`이나 빈 문자열을 씁니다.
- 문구에 데이터 표현식과 `{page}`, `{pages}`를 쓸 수 있습니다. 반복 페이지에서는 현재 반복 항목도 참조할 수 있습니다.
- 표지에도 머리글을 표시하려면 문서 또는 페이지의 `header`에 `show_on_cover: true`를 설정합니다. Chrome PDF에서 페이지별 머리글을 쓰려면 Chromium 131 이상이 필요합니다.
- 바닥글은 페이지별로 문구를 덮어쓸 수 없고 `footer: false`로 숨기는 것만 지원합니다.

특정 페이지에서 머리글·바닥글·배경을 모두 숨기려면 각각 `false`를 지정합니다.

```yaml
id: full_bleed_chart
title: 전체 화면 차트
header: false
footer: false
background: false
```
