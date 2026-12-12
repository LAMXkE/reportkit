# 06. 디자인

디자인 값은 세 곳에 나뉘어 있습니다.

| 무엇을 | 어디서 |
|---|---|
| 색·글꼴·크기 | **테마** (모든 포맷 공통) |
| 머리글·바닥글·배경 | `report.yaml`의 `header` / `footer` / `background` |
| 배치 | 페이지의 블록 순서와 `width` |

포맷별 세부 모양(카드 모서리, 표 여백 등)은 렌더러 코드에 있고, HTML은 `reportkit/renderers/templates/report.css`에 있습니다.

## 테마

```yaml
# themes/brand.yaml
extends: default            # 바꿀 값만 적는다
name: brand
colors:
  primary: "#0B5394"        # 제목, 표 머리글, 카드 윗선, 첫 번째 차트 색
  accent: "#E69138"         # 강조 문구, 강조 상자 왼쪽 선, 슬라이드 제목 밑줄
  palette: ["#0B5394", "#E69138", "#3A9D8F", "#8E6BBF", "#D4A72C", "#6B7280"]
fonts:
  office: "맑은 고딕"
```

```yaml
# report.yaml
theme: themes/brand.yaml
```

### 전체 키

| 키 | 기본값 | 쓰이는 곳 |
|---|---|---|
| `colors.primary` | `#1F4E79` | 페이지 제목, 표 머리글, KPI 카드 윗선, 표지 |
| `colors.accent` | `#E07A1F` | 표지 강조 문구, callout 선, 슬라이드 제목 밑줄 |
| `colors.text` | `#1F2933` | 본문 |
| `colors.muted` | `#6B7280` | 보조 텍스트, 축 라벨, 바닥글 |
| `colors.border` | `#D9DEE5` | 선, 격자 |
| `colors.surface` | `#F4F6F9` | 카드·callout·kv 라벨 배경 |
| `colors.background` | `#FFFFFF` | 페이지 배경 |
| `colors.positive` | `#1A7F4B` | 좋은 증감 |
| `colors.negative` | `#C0392B` | 나쁜 증감 |
| `colors.palette` | 6색 | 차트 시리즈/파이 조각 색 (순서대로, 모자라면 반복) |
| `fonts.body` | Pretendard, Malgun Gothic, Apple SD Gothic Neo, Noto Sans CJK KR | HTML·차트 글꼴 우선순위 |
| `fonts.office` | `맑은 고딕` | DOCX·PPTX·XLSX·HWPX에 지정하는 글꼴 이름 |
| `fonts.pdf_regular` / `pdf_bold` | (자동) | PDF에 넣을 TTF 파일 경로 ([07](07-output.md#한글-글꼴)) |
| `sizes.small/body/large` | 8.5 / 10 / 12 | pt |
| `sizes.h1/h2/h3` | 18 / 13.5 / 11.5 | 페이지 제목 / heading |
| `sizes.title` | 32 | 표지 제목 |
| `sizes.metric` | 20 | KPI 값 |
| `table.header_bg` | (primary) | 표 머리글 배경 |
| `table.header_text` | `#FFFFFF` | 표 머리글 글자 |
| `table.stripe` | (surface) | 줄무늬 |

실행할 때 테마를 바꿀 수도 있습니다: `reportkit render ... --theme dark-green`

## 머리글 · 바닥글

```yaml
header:
  height_mm: 13              # 띠 높이
  left: "{{ company.name }}"
  center: ""
  right: "{{ period.label }}"
  logo: assets/logo_white.png
  logo_position: left        # left | right
  logo_height_mm: 6.5
  image: assets/header_band.jpg   # 띠 배경 이미지 (용지 폭 전체 × height_mm)
  image_fit: cover           # cover | contain | stretch
  background: "#1F4E79"      # 띠 배경색 (이미지와 함께 쓰면 색 위에 이미지)
  color: "#FFFFFF"           # 글자색. 생략 시 배경이 있으면 흰색, 없으면 muted
  font_size: 8               # pt. 생략 시 sizes.small - 0.5
  border: true               # 배경이 없을 때 본문과의 구분선
  show_on_cover: false

footer:
  left: "대외비 · {{ company.division }}"
  center: "{{ company.name }}"
  right: "{page} / {pages}"
```

### 크기 조절

| 키 | 기본값 | 단위 |
|---|---|---|
| `height_mm` | 12 | 띠 높이 (mm). 본문 여백이 자동으로 `높이 + 5mm`까지 늘어남 |
| `logo_height_mm` | 7 | 로고 높이 (mm). 가로는 비율대로 |
| `font_size` | `sizes.small - 0.5` | 글자 크기 (pt) |

### 부품 파일로 나누기 (include)

머리글·바닥글을 파일로 빼 두면 여러 리포트에서 같이 쓰고, 리포트마다 필요한 값만 바꿀 수 있습니다.

```yaml
# parts/header.yaml
height_mm: 13
image: assets/header_band.jpg
logo: assets/logo_white.png
right: "{{ period.label }}"
```

```yaml
# report.yaml
header:
  include: parts/header.yaml
  height_mm: 16                   # 이 리포트만 더 높게
footer:
  include: parts/footer.yaml
```

부품 파일 안의 경로(`image`, `logo`)는 `report.yaml` 폴더 기준입니다.

### 데이터(JSON)로 값 넣기

머리글·바닥글의 거의 모든 값에 `{{ }}` 표현식을 쓸 수 있습니다. 그래서 텍스트뿐 아니라 크기·색·로고·배경 이미지도 데이터 JSON으로 바꿀 수 있습니다.

```yaml
header:
  height_mm: "{{ brand.header_height }}"
  background: "{{ brand.color }}"
  color: "{{ brand.text_color }}"
  logo: "{{ brand.logo }}"              # 경로 또는 base64
  left: "{{ company.name }}"
  right: "{{ period.label }}"
background:
  image: "{{ brand.watermark }}"
  opacity: "{{ brand.watermark_opacity }}"
```

```json
{
  "brand": {
    "header_height": 15,
    "color": "#0B5394",
    "text_color": "#FFFFFF",
    "logo": "data:image/png;base64,iVBORw0...",
    "watermark": "/srv/brand/acme/watermark.png",
    "watermark_opacity": 0.08
  },
  "company": { "name": "예시상사" },
  "period": { "label": "2026년 11월" }
}
```

| 표현식 가능 | 표현식 불가 (고정값) |
|---|---|
| `left` `center` `right` `logo` `image` `background` `color` `height_mm` `logo_height_mm` `font_size` `padding_mm`, items의 `text` `src` `size` `color` `height_mm` `when`, 배경의 `image` `color` `opacity` | `logo_position` `image_fit` `border` `show_on_cover` `justify` `align` `gap`, items의 `grow` `width`, 배경의 `fit` `include_cover` |

숫자 값에 숫자가 아닌 것이 오거나 범위를 벗어나면(`opacity`는 0~1) 위치와 함께 오류가 납니다.

### flex로 자유롭게 배치 (items)

`left/center/right` 대신 `items`에 항목을 나열하면 CSS flex처럼 배치됩니다.

```yaml
header:
  height_mm: 14
  image: assets/header_band.jpg
  color: "#FFFFFF"            # 항목 기본 글자색
  justify: between            # start | center | end | between | around
  align: center               # start | center | end (세로 정렬)
  gap: 3                      # mm
  padding_mm: 16              # 좌우 안쪽 여백 (생략하면 페이지 여백)
  items:
    - { type: image, src: assets/logo_white.png, height_mm: 6.5 }
    - type: flex              # 두 줄 제목 묶음
      direction: column
      align: end
      gap: 0
      items:
        - { type: text, text: "{{ company.name }} 월간 리포트", bold: true, size: 8.5 }
        - { type: text, text: "{{ period.label }}", size: 7, color: "#D6E4F0" }
```

```yaml
footer:
  items:
    - { type: text, text: "{{ company.name }}" }
    - { type: spacer }                          # 남는 공간을 차지 → 뒤 항목이 오른쪽 끝으로
    - { type: text, text: "{page}", bold: true, color: "#1F4E79" }
    - { type: text, text: "/ {pages}" }
```

**두 줄 머리글**: 세로(`column`) flex 안에 가로(`row`) flex를 두 개 넣습니다. 세로 묶음의 기본 `align: stretch` 덕분에 각 줄이 전체 폭을 가지므로 `justify: between`으로 양 끝에 붙습니다.

```yaml
header:
  height_mm: 22                 # 두 줄이 들어가게 높이를 키운다 (본문 여백은 자동으로 늘어남)
  background: "#1F4E79"
  color: "#FFFFFF"
  items:
    - type: flex
      direction: column
      grow: 1                   # 띠 폭 전체
      gap: 1.5
      items:
        - type: flex            # 1줄: 로고 + 제목 ……… 대외비
          justify: between
          items:
            - type: flex
              gap: 3
              items:
                - { type: image, src: assets/logo_white.png, height_mm: 7 }
                - { type: text, text: "{{ report.title }}", bold: true, size: 11 }
            - { type: text, text: 대외비, color: "#F2C94C", bold: true }
        - type: flex            # 2줄: 기준일 ……… 쪽 번호
          justify: between
          items:
            - { type: text, text: "{{ period.label }}", size: 7, color: "#C9D2DE" }
            - { type: text, text: "{page} / {pages}", size: 7, color: "#C9D2DE" }
```

| 항목 | 키 |
|---|---|
| `text` | `text`(쪽 번호 `{page}` `{pages}` 가능), `size`(pt), `bold`, `color`, `align`(칸 안 정렬) |
| `image` | `src`, `height_mm` |
| `spacer` | 남는 공간 차지 (기본 `grow: 1`) |
| `flex` | `direction`, `justify`, `align`(`start`·`center`·`end`·`stretch`, 기본 `stretch`), `gap`, `items` (중첩) |
| 공통 | `grow`, `width`(`"40mm"`, `"30%"`, `0.3`), `when`(조건) |

- 항목 크기는 기본으로 내용 크기입니다. 칸을 넓히려면 `grow`나 `width`를 주고 `align`으로 글자를 정렬합니다.
- 위치 계산은 모든 포맷에서 같습니다. HTML·PDF·PPTX는 계산한 좌표에 그대로 그리고, DOCX는 Word 머리글 안에 같은 폭의 표로 그립니다.
- 글자 폭은 글꼴 없이 추정합니다(한글 1em, 영문 약 0.55em). 정확히 맞춰야 하는 곳은 `width`를 지정하세요.
- `left/center/right/logo` 방식도 그대로 쓸 수 있습니다. 내부에서는 `[왼쪽 묶음 | 가운데 | 오른쪽 묶음]` 3등분 flex로 바뀝니다.

머리글·바닥글에 표나 차트 같은 본문 블록은 넣을 수 없습니다. 그런 내용은 페이지 첫 블록(필요하면 `flex`)으로 넣으세요.

### 쪽 번호

- `{page}`는 현재 쪽, `{pages}`는 전체 쪽수입니다. DOCX에서는 Word 필드(PAGE, NUMPAGES)로 들어가서 편집해도 맞게 바뀝니다.
- 띠 높이가 `margin_mm`보다 크면 위·아래 여백이 자동으로 `띠 높이 + 5mm`까지 늘어납니다. 본문이 머리글 밑으로 들어가지 않습니다.
- **배경 있는 띠**(image/background)는 용지 가로 끝까지 채웁니다. 배경이 없으면 본문 폭에 맞춰 구분선만 그립니다.
- 어두운 띠에는 흰색 로고를, 표지에는 `report.logo`로 색 로고를 따로 지정하면 좋습니다.

**자주 쓰는 구성**

```yaml
# 1) 가장 단순: 바닥글에 쪽 번호만
footer: "{{ company.name }}"

# 2) 색 띠 머리글
header: { background: "#1F4E79", left: "{{ report.title }}", right: "{{ period.label }}" }

# 3) 이미지 띠 + 로고
header: { image: assets/band.jpg, logo: assets/logo_white.png, right: "{{ period.label }}" }
```

페이지 하나에서만 숨기려면 페이지에 `header: false` / `footer: false`를 적습니다.

## 배경 이미지

```yaml
# report.yaml: 문서 전체 (기본은 표지 제외)
background:
  image: assets/watermark.png
  color: "#FFFFFF"           # 이미지 아래 깔리는 색 (선택)
  opacity: 0.05              # 0~1. 워터마크는 0.05~0.15
  fit: cover                 # cover: 꽉 채우고 잘라냄 / contain: 전체가 보이게 / stretch: 늘림
  include_cover: false
```

```yaml
# 페이지별 (pages/*.yaml)
background: assets/section_bg.jpg       # 이 페이지만 다른 배경
background: { image: assets/a.png, opacity: 0.2 }
background: false                       # 이 페이지는 배경 없음
```

- 투명도와 잘라내기는 이미지 자체에 미리 적용하므로 모든 포맷에서 같은 결과가 나옵니다.
- 배경은 용지(슬라이드) 전체 크기 기준입니다. PPTX는 슬라이드 비율이 다르므로 `cover`가 다르게 잘릴 수 있습니다. 비율에 민감한 배경은 `fit: contain`을 쓰거나 `slide: paper`를 쓰세요.
- `fit: cover`로 잘라낼 때 이미지가 너무 크면 출력 해상도(200dpi)에 맞춰 줄입니다. 원본은 아래 권장 크기로 준비하면 파일이 가볍습니다.
- DOCX에서는 페이지마다 Word 구역(section)을 나누고, 배경 이미지를 머리글 안의 '텍스트 뒤' 그림으로 넣습니다. Word에서 페이지 배경 이미지를 넣는 표준 방식이라, Word에서 머리글을 열면 이미지를 옮기거나 바꿀 수 있습니다.

## 이미지 자산 만들기

| 용도 | 권장 크기 | 형식 |
|---|---|---|
| 머리글 띠 | 2400 × 140px (A4 폭 × 13mm 비율) | JPEG |
| 문서 배경/워터마크 | 1240 × 1754px (A4 150dpi) | 투명 PNG |
| 표지 배경 | 1240 × 1754px | JPEG |
| 로고 | 높이 200px 이상, 투명 배경 | PNG |

## 레이아웃 팁

- 페이지 기본 배치(`width`로 한 줄 채우기)로 안 되는 구성은 [`flex` 블록](04-blocks.md#flex)을 쓰세요.
- 한 줄에 **차트 2개**(`1/2` + `1/2`, 또는 `3/5` + `2/5`)가 A4에서 읽기 좋은 최대치입니다.
- 이미지 갤러리는 `1/3` 또는 `1/4`에 `fit: cover`를 씁니다.
- 긴 표는 `width: 1`로 두세요. 반폭 표는 10행 이하를 권장합니다.
- 페이지가 꽉 차면 PDF/DOCX는 다음 쪽으로 넘어가고, PPTX는 `(계속)` 슬라이드를 만듭니다. 의도한 위치에서 나누고 싶으면 페이지를 나누세요.
- HTML은 화면 폭이 860px 이하이면 한 열로 바뀝니다(휴대폰).

## 더 깊은 수정

| 바꾸고 싶은 것 | 파일 |
|---|---|
| HTML/화면 모양 | `reportkit/renderers/templates/report.css`, `templates/blocks/*.html.j2` |
| PDF 모양 | `reportkit/renderers/pdf_reportlab.py` (`_styles`, `_block_*`) |
| Word 모양 | `reportkit/renderers/docx.py` |
| PPT 모양·배치 | `reportkit/renderers/pptx.py` (`_measure`, `_place`, `_block_*`) |
| Excel 모양 | `reportkit/renderers/xlsx.py` |
| 한글 모양 | `reportkit/renderers/hwpx.py` |
| 차트 모양 (HTML/PDF/DOCX/HWPX) | `reportkit/charts.py` |

색·크기는 테마에서 오므로 위 파일들에는 색 값을 직접 적지 않는 것이 원칙입니다.
