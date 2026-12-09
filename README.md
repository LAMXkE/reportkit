# reportkit

YAML로 리포트를 설계하고 JSON으로 값을 한꺼번에 넣으면 **HTML · PDF · DOCX · PPTX**가 나옵니다.
JasperReports를 대체하려고 만들었습니다.

```bash
pip install -e ".[dev]"
sudo apt install fonts-nanum       # PDF 한글 글꼴 (Linux). 아래 'PDF' 참고

reportkit render examples/monthly_sales/report.yaml -d examples/monthly_sales/data.json -f all -o out/
```

```python
from reportkit import Report

report = Report.load("examples/monthly_sales/report.yaml")
report.render(data, formats=["pdf", "pptx"], out_dir="out", pages={"appendix": True})
```

---

## 구조

```
YAML 템플릿 ─┐
            ├─ loader (include 펼치기, 스키마 검증)
JSON 데이터 ─┤
            └─ resolve ──▶ 문서 IR (값·포맷 확정) ──▶ html / pdf / docx / pptx 렌더러
```

| 파일 | 역할 |
|---|---|
| `schema.py` | 템플릿 스키마(pydantic). 키 오타나 잘못된 값은 로드할 때 바로 오류가 납니다 |
| `loader.py` | YAML 읽기, `include` 처리 |
| `resolve.py` | 페이지 on/off, 반복 페이지, 표현식 평가, 숫자 포맷 → IR |
| `ir.py` | 렌더러가 보는 중간 문서. 값이 모두 확정된 상태입니다 |
| `formatting.py` | `format:` 해석. 어느 포맷으로 출력해도 같은 숫자가 나옵니다 |
| `theme.py`, `themes/*.yaml` | 색·글꼴·크기 |
| `layout.py` | `width`로 블록을 한 줄에 배치하는 규칙 (모든 렌더러 공통) |
| `images.py` | 이미지 입력(경로·data URI·base64)과 맞춤(cover/contain), 투명도 처리 |
| `charts.py` | matplotlib 차트 (HTML은 SVG, PDF·DOCX는 PNG, PPTX는 네이티브 차트) |
| `renderers/` | 포맷별 렌더러. HTML 디자인은 `templates/*.j2`와 `report.css`에 있습니다 |
| `renderers/pdf_reportlab.py` | 기본 PDF 엔진 (브라우저 불필요) |

값 계산과 포맷은 `resolve.py` 한 곳에서만 하고, 렌더러는 그리기만 합니다.
그래서 디자인을 고칠 때 데이터 로직은 건드리지 않아도 됩니다.

---

## 템플릿

```yaml
report:
  id: monthly-sales
  title: "{{ company.name }} 월간 매출 리포트"
page_setup: { size: A4, orientation: portrait, margin_mm: 16, slide: "16:9" }
theme: default
header: "{{ company.name }}"
footer: "대외비"
profiles:
  executive: [cover, summary]
pages:
  - include: pages/cover.yaml
  - include: pages/summary.yaml
  - include: pages/appendix.yaml
    enabled: false              # include한 페이지의 값 덮어쓰기
```

페이지마다 파일을 하나씩 두는 방식을 권장합니다. 순서는 `report.yaml`에서만 정합니다.
블록도 `- include: blocks/xxx.yaml`처럼 따로 빼서 재사용할 수 있습니다.

### 페이지 on/off

뒤에 있는 설정이 앞의 설정을 덮어씁니다.

1. `enabled: false`: 템플릿에 적어 두는 기본값
2. `--profile executive`: 프로필에 있는 페이지만 출력
3. 데이터 JSON의 `_report`: `{"_report": {"pages": {"appendix": true}, "profile": "executive"}}`
4. 실행 옵션: `--on appendix --off products`, 또는 `render(pages={...})`

이렇게 켠 페이지라도 `when:` 조건이 거짓이면 빠집니다. 예를 들어 데이터가 없으면 페이지도 나오지 않습니다.
없는 페이지 id를 지정하면 오류가 납니다. 오타로 페이지가 조용히 사라지는 일을 막기 위해서입니다.

`reportkit pages report.yaml -d data.json --off products`를 실행하면 어떤 페이지가 나올지 미리 볼 수 있습니다.

### 목차

```yaml
- id: toc
  layout: toc          # 출력되는 페이지의 제목이 자동으로 들어감
  title: 목차
  toc_depth: 2         # 2면 페이지 안의 heading(level 1~2)도 포함
```

| 포맷 | 쪽 번호 | 링크 |
|---|---|---|
| PDF (reportlab) | 실제 쪽 번호 | 클릭하면 이동, PDF 책갈피도 생성 |
| PPTX | 실제 슬라이드 번호 | 클릭하면 해당 슬라이드로 이동 |
| HTML | 페이지 순번 | 앵커 링크 |
| DOCX | Word가 파일을 열 때 채움(필드 업데이트) | Word 목차 필드 |

### 머리글 · 바닥글

```yaml
header:
  height_mm: 13
  left: "{{ company.name }}"
  center: ""
  right: "{{ period.label }}"
  logo: assets/logo_white.png      # 경로 / data URI / base64
  logo_position: left              # left | right
  image: assets/header_band.jpg    # 띠 배경 이미지 (용지 폭 전체)
  image_fit: cover                 # cover | contain | stretch
  background: "#1F4E79"            # 배경색 (이미지 대신 또는 함께)
  color: "#FFFFFF"                 # 글자색 (배경 있으면 기본 흰색)
  show_on_cover: false
footer:
  left: "대외비"
  right: "{page} / {pages}"        # 쪽 번호 / 전체 쪽수
```

- 문자열만 쓰면 `header: "텍스트"`는 오른쪽 텍스트가 되고, `footer: "텍스트"`는 왼쪽 텍스트와 오른쪽 쪽 번호가 됩니다.
- 띠 높이가 여백보다 크면 본문 여백이 자동으로 늘어나서 본문과 겹치지 않습니다.
- 특정 페이지에서 숨기려면 페이지에 `header: false` / `footer: false`를 적습니다.

### 배경 이미지

```yaml
background:                        # 문서 전체 (표지 제외가 기본)
  image: assets/watermark.png
  opacity: 0.05                    # 0~1, 워터마크는 0.05~0.15
  fit: cover                       # cover | contain | stretch
  include_cover: false

# 페이지별 (pages/cover.yaml 등)
background: assets/cover_bg.jpg    # 이 페이지만 다른 배경
background: false                  # 이 페이지는 배경 없음
```

포맷마다 같은 결과가 나오도록 투명도와 잘라내기는 미리 이미지로 처리합니다.
DOCX는 페이지마다 Word 구역(section)을 나누고, 배경 이미지를 머리글 안의 '텍스트 뒤' 그림으로 넣습니다. Word에서 페이지 배경을 넣는 표준 방식입니다.

### 이미지

`src`에는 파일 경로, `data:image/png;base64,...`, 순수 base64 문자열을 쓸 수 있습니다.
데이터 JSON으로 이미지를 받으려면 `src: "{{ item.photo }}"`처럼 쓰면 됩니다. PNG·JPEG를 쓰고, 그 밖의 형식은 PNG로 변환됩니다. SVG는 지원하지 않습니다.

```yaml
- type: image
  repeat: { over: featured, as: p }  # 블록 반복 → 이미지 갤러리
  width: 1/3
  src: "{{ p.image }}"
  fit: cover                          # 같은 크기 썸네일로 잘라 맞춤 (contain: 비율 유지)
  height: 1.6
  caption: "{{ p.name }}"
  border: true
```

`repeat`는 모든 블록에 쓸 수 있습니다. 블록 안에서 `loop.index`도 쓸 수 있습니다.

### 반복 페이지

```yaml
id: region
repeat: { over: regions, as: region }     # 지역마다 한 페이지
title: "{{ region.name }} 실적"
```

### 블록

모든 블록에 `width`(`1/2`, `0.4`, `"60%"`), `when`(조건), `repeat`(반복)를 쓸 수 있습니다. width를 더해 1이 될 때까지 같은 줄에 배치됩니다.

| type | 주요 키 |
|---|---|
| `heading` | `text`, `level`(1~3) |
| `text` | `text`(`**굵게**`, `- ` 글머리표), `size`, `tone`(normal/muted/callout), `align` |
| `metrics` | `items`: `label, value, format, delta, delta_format, delta_label, good(up/down), note`. 표현식 하나로 리스트를 통째로 넣을 수도 있습니다 |
| `table` | `data`, `columns`(`field`/`value` 계산식, `label`, `format`, `align`, `width`), `sort_by`(`-revenue`), `total`, `max_rows` |
| `chart` | `chart`(bar/hbar/stacked_bar/line/area/pie/donut), `data`, `x`, `series`, `value_format`, `show_values`, `legend`, `height` |
| `image` | `src`, `caption`, `height`, `fit`, `align`, `border` |
| `kv` | `items`(`label, value, format`), `columns` |
| `spacer`, `divider` | |

### 값 바인딩

- 문자열 전체가 `"{{ expr }}"`이면 원래 타입(리스트·숫자)을 그대로 받습니다.
- `data:`, `over:`, `when:`은 중괄호 없이 `sales.monthly`처럼 써도 됩니다.
- 필터: `fmt('compact_ko')`, `sum_by('revenue')`, `pluck('name')`. 그 외 Jinja2 문법을 모두 쓸 수 있습니다 (샌드박스).
- 기본 모드에서는 데이터에 없는 값을 빈 값으로 처리합니다. `--strict`를 주면 오류를 냅니다.

### format

`number[:n]` `percent[:n]` `currency[:KRW|USD…]` `won` `compact_ko`(9.1억) `compact`(1.2M) `date[:%Y-%m-%d]` `"{:,.2f}"`
앞에 `+`를 붙이면 양수에도 부호가 붙습니다.

### 테마

```yaml
theme: { extends: default, colors: { primary: "#0B5394" } }   # 일부만 바꾸기
theme: themes/brand.yaml                                        # 파일로 관리
```
`fonts.body`는 HTML·PDF·차트용 글꼴 목록이고, `fonts.office`는 DOCX·PPTX에 넣을 글꼴 이름입니다.

---

## 포맷별 특징

- **HTML**: 차트와 이미지까지 들어간 단일 파일입니다. 화면에서는 페이지 카드 형태로 보이고, 모바일에서는 한 열로 바뀝니다.
- **PDF**: 엔진을 두 가지 중에서 고릅니다 (아래).
- **DOCX**: 페이지 제목에 '제목 1' 스타일을 써서 Word 탐색 창과 목차에 잡힙니다. 표지에는 머리글·바닥글이 없습니다.
- **PPTX**: 페이지 하나가 슬라이드 하나입니다. 내용이 넘치면 `(계속)` 슬라이드로 나뉘고, 긴 표는 행 단위로 쪼개집니다. 차트는 PowerPoint **네이티브 차트**라 데이터를 직접 고칠 수 있습니다.

## PDF 엔진

| | `reportlab` (기본) | `chrome` |
|---|---|---|
| 필요한 것 | pip 패키지만 + 한글 TTF 글꼴 | Chrome/Chromium |
| Linux 서버/컨테이너 | 적합 (가볍고 빠름) | 무거움 (브라우저 프로세스) |
| 목차 쪽 번호·책갈피 | O | X |
| 머리글/바닥글 배경 이미지, 페이지 배경 | O | 텍스트·로고·배경색만 |
| 디자인 | 테마 기반 별도 구현 | HTML과 똑같음 |

```bash
reportkit render ... -f pdf --pdf-engine chrome     # 또는 REPORTKIT_PDF_ENGINE=chrome
```

**한글 글꼴 (reportlab)**: ReportLab은 TrueType(.ttf)만 PDF에 넣을 수 있습니다. Noto CJK 같은 .otf는 쓸 수 없으므로 나눔 글꼴을 권장합니다.
글꼴은 아래 순서로 찾습니다. 하나도 없으면 내장 CID 글꼴로 만들고 경고를 출력합니다. 이 경우 글꼴이 임베드되지 않아 뷰어에 따라 깨질 수 있습니다.

1. 테마 `fonts.pdf_regular` / `fonts.pdf_bold`
2. 환경변수 `REPORTKIT_PDF_FONT` / `REPORTKIT_PDF_FONT_BOLD`
3. `reportkit/fonts/*.ttf` (배포 이미지에 글꼴을 같이 넣을 때)
4. 시스템 경로 (`/usr/share/fonts/truetype/nanum/...` 등)와 `fc-list`

Docker 예시는 `Dockerfile`에 있습니다.

## 확장

- **새 블록**: `schema.py`에 모델 추가 → `resolve.py`에 IR 변환 추가 → 렌더러마다 `_block_<kind>` 메서드와 `templates/blocks/<kind>.html.j2` 추가
- **새 차트 종류**: `charts.py`의 `_DRAWERS`와 `renderers/pptx.py`의 `CHART_TYPES`에 하나씩 추가
- **새 출력 포맷**: `Renderer`를 상속하고 `renderers/__init__.py`의 `_REGISTRY`에 등록

## 테스트

```bash
pytest -q
```
