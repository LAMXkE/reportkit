# 02. 템플릿 구조

`report.yaml` 하나가 리포트 하나입니다. 최상위 키는 아래가 전부이며, 모르는 키를 쓰면 로드할 때 오류가 납니다.

```yaml
report:          # 필수. 리포트 메타 정보
formats:         # 허용하는 출력 포맷
page_setup:      # 용지·여백·슬라이드 크기
theme:           # 색·글꼴·크기
translations:    # 언어 코드별 번역 YAML 파일
header:          # 머리글
footer:          # 바닥글
background:      # 문서 전체 배경
profiles:        # 이름 붙인 페이지 묶음
pages:           # 필수. 페이지 목록 (순서대로 출력)
```

## report

| 키 | 기본값 | 설명 |
|---|---|---|
| `id` | `report` | 출력 파일 이름의 기본값 (`<id>.pdf`) |
| `title` | (필수) | 문서 제목. 표지와 파일 속성에 쓰임 |
| `subtitle` | | 표지에서 제목 아래 |
| `author` | | 표지 하단, 파일 속성 |
| `date` | | 표지 하단 |
| `lang` | `ko` | 기본 언어. HTML `lang` 속성에도 사용 |
| `logo` | | 표지 로고 (경로 / data URI / base64). 없으면 머리글 로고를 씀 |

제목, 부제, 작성자, 날짜, 로고에 `{{ }}` 표현식을 쓸 수 있습니다. 페이지 안에서는 `report.title`처럼 평가된 값을 참조할 수 있습니다.

```yaml
report:
  id: monthly-sales
  title: "{{ company.name }} 월간 매출 리포트"
  date: "{{ period.generated }}"
  logo: assets/logo.png
```

## formats

이 리포트에서 만들 수 있는 출력 포맷입니다. 생략하면 지원하는 6개 포맷(`html`, `pdf`, `docx`, `pptx`, `xlsx`, `hwpx`)을 모두 허용합니다.

```yaml
formats: [pdf, docx]      # 이 리포트는 PDF·Word 로만 낸다
```

- 목록에 없는 포맷을 요청하면 오류가 나고, **아무 파일도 만들지 않습니다** (`-f pdf,pptx` 중 하나라도 막히면 전부 중단).
- `formats`를 지정한 경우 `-f all`과 포맷을 생략한 `render`는 모두 여기 적힌 포맷 전부를 만듭니다. `formats`를 생략한 경우에는 `-f all`은 6개 포맷 전부를 만들고, 포맷을 생략한 `render`는 `html`만 만듭니다.
- 페이지·블록 단위로 "이 포맷에서만 출력"을 정하는 방법은 [03. 페이지](03-pages.md#포맷별-페이지블록)에 있습니다.

## page_setup

| 키 | 기본값 | 값 |
|---|---|---|
| `size` | `A4` | `A4`, `A3`, `Letter` |
| `orientation` | `portrait` | `portrait`, `landscape` |
| `margin_mm` | `18` | 상하좌우 여백(mm). 머리글/바닥글 띠가 더 높으면 위·아래 여백이 자동으로 늘어남 |
| `slide` | `16:9` | PPTX 슬라이드 크기: `16:9`, `4:3`, `paper`(용지와 같은 크기, 예: A4 세로) |

HTML·PDF·DOCX·HWPX는 용지 크기를 따릅니다. XLSX는 인쇄 설정에 용지 크기를 적용하고, PPTX는 `slide`에 맞춰 페이지 내용을 다시 배치합니다. 자세한 내용은 [07. 출력 포맷](07-output.md)에 있습니다.

## theme

```yaml
theme: default                                   # 내장 테마
theme: dark-green                                # 내장 테마 (reportkit/themes/)
theme: themes/brand.yaml                         # 템플릿 폴더 기준 파일
theme: { extends: default, colors: { primary: "#0B5394" } }   # 일부만 바꾸기
```

전체 키는 [06. 디자인](06-design.md#테마)에 있습니다.

## translations

같은 리포트를 여러 언어로 만들 때 `translations`에 언어 코드별 YAML 경로를 등록합니다. 경로는 `report.yaml`이 있는 폴더를 기준으로 합니다. 기본 언어인 `report.lang`도 목록에 등록합니다.

```yaml
# report.yaml
report:
  title: "{{ i18n.summary.title }}"
  lang: ko
translations:
  ko: locales/ko.yaml
  en: locales/en.yaml
pages:
  - id: summary
    title: "{{ i18n.summary.title }}"
```

```yaml
# locales/ko.yaml
summary:
  title: 월간 요약
```

```yaml
# locales/en.yaml
summary:
  title: Monthly Summary
```

```bash
reportkit render report.yaml --lang en --strict
```

번역 파일은 키와 문구를 연결한 매핑이며, 위 예시처럼 키를 중첩할 수 있습니다. `yes`나 `123`처럼 YAML이 문자열 외의 타입으로 읽는 문구는 따옴표로 감쌉니다. 리포트 제목, 머리글, 본문, 표의 열 이름 등 표현식을 지원하는 필드에서 `i18n`으로 참조합니다. 문구에 데이터가 필요하면 템플릿에서 `"{{ i18n.summary.title }} · {{ period.label }}"`처럼 조합합니다.

`--lang`을 생략하면 `report.lang`을 사용합니다. `validate`는 등록한 번역 파일을 모두 읽어 경로와 값의 타입을 검사합니다. 선택한 언어에서 누락된 키는 `validate --strict`, `render --strict`, `pages --strict`로 확인할 수 있습니다. 데이터 JSON에도 `i18n`이라는 최상위 키가 있다면 `data.i18n`으로 참조할 수 있습니다.

## header / footer / background

```yaml
header:
  left: "{{ company.name }}"
  right: "{{ period.label }}"
  logo: assets/logo_white.png
  image: assets/header_band.jpg
footer:
  left: 대외비
  right: "{page} / {pages}"
background:
  image: assets/watermark.png
  opacity: 0.05
```

간단히 문자열 하나만 써도 됩니다.

| 쓰는 법 | 결과 |
|---|---|
| `header: "텍스트"` | 오른쪽에 텍스트 |
| `footer: "텍스트"` | 왼쪽에 텍스트, 오른쪽에 `{page} / {pages}` |
| `footer` 생략 | 오른쪽에 쪽 번호만 |
| `header` 생략 | 머리글 없음 |

전체 옵션은 [06. 디자인](06-design.md#머리글--바닥글)에 있습니다.

## profiles

이름 붙인 페이지 묶음입니다. 실행할 때 `--profile executive`를 주면 목록에 있는 페이지만 출력됩니다.

```yaml
profiles:
  executive: [cover, summary]
  full: ["*"]                 # enabled 가 true 인 페이지 전부 (기본 동작과 같음)
```

자세한 규칙은 [03. 페이지](03-pages.md#페이지-onoff)에 있습니다.

## pages

페이지 정의 목록입니다. 직접 적거나 `include`로 파일을 불러옵니다.

```yaml
pages:
  - include: pages/cover.yaml
  - include: pages/summary.yaml
  - id: notes                 # 직접 적어도 됨
    title: 메모
    blocks:
      - { type: text, text: "..." }
```

## include: 파일 나누기

`include`는 두 군데에 쓸 수 있습니다.

| 위치 | 예 | 동작 |
|---|---|---|
| `pages`·`blocks` 목록 항목 | `- include: pages/summary.yaml` | 파일 안의 페이지(블록) 하나 또는 리스트가 그 자리에 들어감 |
| 설정 값(매핑) | `header: { include: parts/header.yaml }` | 파일 내용이 그 값이 됨. `header`, `footer`, `background`, `page_setup`, 페이지 `background` 등 |

두 경우 모두 include와 같이 적은 키가 파일 내용을 덮어씁니다.

```yaml
header:
  include: parts/header.yaml
  right: "{{ period.label }}"     # 부품은 그대로 쓰고 오른쪽 텍스트만 바꿈
```

목록 항목 include의 자세한 규칙은 아래와 같습니다.

```yaml
pages:
  - include: pages/appendix.yaml
    enabled: false            # include 한 내용의 키를 덮어씀
    title: 부록 (내부용)
```

- 경로는 **include를 적은 파일 기준** 상대 경로입니다.
- 불러온 파일에는 페이지(블록) 하나를 적거나, 리스트로 여러 개를 적을 수 있습니다.
- include 안에서 또 include를 할 수 있고, 순환 참조는 오류로 막힙니다.

### 컴포넌트: include + with

블록 묶음을 파일로 빼 두고, include할 때 `with`로 값을 넘기면 재사용 가능한 컴포넌트가 됩니다.

```yaml
# components/target_alert.yaml (블록 하나 또는 블록 리스트)
type: text
tone: callout
with:
  unit: compact_ko                  # 기본값
when: "{{ actual < target }}"
text: "**{{ name }} 목표 미달** — {{ (target - actual) | fmt(unit) }} 부족"
```

```yaml
# pages/region.yaml
id: region
repeat: { over: regions, as: region }
blocks:
  - include: ../components/target_alert.yaml
    with: { name: "{{ region.name }}", actual: "{{ region.revenue }}", target: "{{ region.target }}" }
```

- `with`의 값은 include한 곳의 데이터(위 예에서는 `region`)로 평가되고, 컴포넌트 안에서 그 이름으로 쓸 수 있습니다.
- 컴포넌트 파일의 `with`는 기본값입니다. include 쪽 `with`와 **키 단위로 합쳐지고**, 같은 키는 include 쪽이 이깁니다.
- 컴포넌트 파일이 블록 리스트면 모든 블록에 같은 `with`가 적용됩니다.
- `with`의 값은 문자열 표현식 또는 일반 값(숫자, 리스트 등)입니다. 앞에 적은 변수를 뒤의 변수에서 참조할 수 있습니다.

**같은 페이지 파일을 다른 값으로 여러 번** include할 때도 `with`를 씁니다. 이때 `id`는 겹치지 않게 덮어씁니다.

```yaml
pages:
  - include: pages/section.yaml
    id: east
    with: { name: 동부, rows: "{{ east_rows }}" }
  - include: pages/section.yaml
    id: west
    with: { name: 서부, rows: "{{ west_rows }}" }
```

```yaml
# pages/section.yaml
id: section
title: "{{ name }} 현황"
blocks:
  - { type: table, data: rows }
```

같은 모양 페이지를 **데이터 개수만큼** 만들 때는 include 여러 번보다 [반복 페이지(repeat)](03-pages.md#반복-페이지-repeat)가 간단합니다.

### 공통 블록 재사용

면책 문구처럼 값이 필요 없는 블록은 `with` 없이 include합니다.

```yaml
# blocks/disclaimer.yaml
type: text
size: small
tone: muted
text: 본 자료는 내부 검토용이며 외부 공개를 금합니다.
```

```yaml
# pages/summary.yaml
id: summary
title: 요약
blocks:
  - type: metrics
    items: kpis
  - include: ../blocks/disclaimer.yaml
```

> 이미지 경로(`src`, `logo`, `image`)는 include한 파일이 아니라 **`report.yaml`이 있는 폴더 기준**입니다.

## 권장 폴더 구조

```
reports/monthly_sales/
├─ report.yaml
├─ pages/          페이지별 파일
├─ blocks/         재사용 블록
├─ themes/         브랜드 테마
├─ assets/         로고, 배경 이미지
└─ data.sample.json   개발용 샘플 데이터
```
