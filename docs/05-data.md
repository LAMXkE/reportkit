# 05. 데이터 바인딩

## 데이터 JSON

값은 JSON 객체 하나로 한꺼번에 넣습니다. 최상위 키가 템플릿에서 바로 변수가 됩니다.

```json
{
  "company": { "name": "예시상사", "division": "리빙가전사업부" },
  "period": { "label": "2026년 11월 결산", "year": 2026, "month": 11 },
  "kpis": [
    { "label": "누적 매출", "value": 9160000000, "format": "compact_ko", "delta": 0.081 }
  ],
  "monthly": [
    { "month": "1월", "revenue": 807000000, "profit": 330000000 }
  ],
  "regions": [
    { "name": "수도권", "revenue": 5120000000, "top_products": [ { "name": "정수기", "revenue": 1080000000 } ] }
  ],
  "_report": { "pages": { "appendix": true } }
}
```

**데이터 설계 팁**

- **표·차트에 들어갈 데이터는 "행 리스트"** (`[{...}, {...}]`)로 만듭니다. 컬럼 이름은 키가 됩니다.
- **숫자는 숫자로** 넣습니다(`"1,234"`가 아니라 `1234`). 포맷은 템플릿이 정합니다.
- **비율은 소수로** 넣습니다(8.1% → `0.081`). `percent` 포맷이 100을 곱합니다.
- **집계는 데이터를 만드는 쪽에서** 끝냅니다. 템플릿에서는 간단한 합계(`sum_by`, 표 `total`) 정도만 씁니다.
- `_report`는 예약 키입니다(페이지 on/off, 프로필). 템플릿에서는 보이지 않습니다.

## 표현식

`{{ ... }}` 안은 [Jinja2](https://jinja.palletsprojects.com/) 표현식이며, 샌드박스에서 실행됩니다.

### 쓸 수 있는 이름

| 이름 | 내용 |
|---|---|
| 데이터 최상위 키 | `company`, `monthly`, ... |
| `data` | 데이터 전체 (키 이름이 겹칠 때 `data.company`) |
| `i18n` | `translations`를 등록했을 때 선택한 언어의 문구. 예를 들어 `i18n.summary.title` [번역 파일 설정](02-template.md#translations) |
| `report` | `report.title`, `report.subtitle`, `report.author`, `report.date`, `report.id` (평가된 값) |
| 반복 변수 | `repeat`의 `as` 이름 (예: `region`, `p`) |
| `with` 변수 | 페이지·블록·컴포넌트의 `with`에 적은 이름 |
| `format` | 지금 만드는 출력 포맷 (`html`, `pdf`, `docx`, `pptx`, `xlsx`, `hwpx`). `build()`에서 `fmt`를 생략하면 `null` |
| `loop` | 반복 안에서 `index`, `index0`, `first`, `last`, `length` |
| `row` | 표의 계산 컬럼(`columns[].value`) 안에서 현재 행 |

### 문자열 vs 원래 타입

| 템플릿 | 결과 |
|---|---|
| `value: "{{ kpi.revenue }}"` | 문자열 전체가 표현식 하나면 **원래 타입**(숫자 912000000)을 그대로 받음 → `format` 적용 가능 |
| `title: "{{ company.name }} 월간 리포트"` | 문자열로 합쳐짐 |
| `data: monthly` | `data`, `items`, `over`, `when`은 중괄호 없이 써도 표현식 |
| `data: "{{ monthly }}"` | 위와 같음 |

YAML에서 `{`로 시작하는 값은 따옴표로 감싸야 합니다: `value: "{{ x }}"`.

### 예시

```yaml
title: "{{ region.name | upper }} 실적"
value: "{{ region.revenue / region.target }}"           # 계산
text: "목표 대비 {{ (target - actual) | fmt('compact_ko') }} 부족"
when: "{{ region.revenue < region.target }}"
when: "{{ items | length > 0 }}"
data: "{{ products | selectattr('category', 'equalto', '가전') | list }}"   # 필터링
data: "{{ products | sort(attribute='revenue', reverse=true) }}"
text: "{% if alerts %}경고 {{ alerts | length }}건{% else %}이상 없음{% endif %}"
```

### 필터

Jinja2 기본 필터(`length`, `upper`, `round`, `join`, `selectattr`, `sort`, `sum`, `default`, ...)를 모두 쓸 수 있고, 아래가 추가로 있습니다.

| 필터 | 예 | 결과 |
|---|---|---|
| `fmt(spec)` | `{{ 912000000 \| fmt('compact_ko') }}` | `9.1억` |
| `sum_by(field)` | `{{ items \| sum_by('amount') }}` | 합계 (없는 값은 0) |
| `pluck(field)` | `{{ items \| pluck('name') \| join(', ') }}` | 필드 값 리스트 |

`fmt`는 함수로도 쓸 수 있습니다: `{{ fmt(value, 'percent:1') }}`.

## 숫자 포맷

`format:`, `value_format:`, `delta_format:`, `fmt()`에서 쓰는 형식입니다. 모든 출력 포맷에서 같은 결과가 나옵니다.

| 포맷 | 입력 | 결과 |
|---|---|---|
| (없음) | `1234567` / `0.5` | `1,234,567` / `0.5` |
| `number` | `1234.5` | `1,235` |
| `number:2` | `1234.5` | `1,234.50` |
| `percent` | `0.1234` | `12%` |
| `percent:1` | `0.1234` | `12.3%` |
| `+percent:1` | `0.05` / `-0.05` | `+5.0%` / `-5.0%` |
| `currency` | `1234` | `₩1,234` |
| `currency:USD` | `1234` | `$1,234.00` (KRW·USD·EUR·JPY·CNY) |
| `won` | `1234` | `1,234원` |
| `compact_ko` | `912000000` / `35000` | `9.1억` / `3.5만` (조·억·만) |
| `compact_ko:2` | `912345678` | `9.12억` |
| `compact` | `1200000` | `1.2M` (K·M·B·T) |
| `date` | `"2026-12-01"` | `2026-12-01` |
| `date:%Y년 %m월` | `"2026-12-01"` | `2026년 12월` |
| `"{:,.2f}"` | `1234.567` | `1,234.57` (Python format 문법) |

- 앞에 `+`를 붙이면 양수에 부호가 붙습니다 (`+number`, `+compact_ko`도 가능).
- 값이 `null`이면 `-`로 표시합니다.
- 숫자가 아닌 값에 숫자 포맷을 주면 원래 문자열을 그대로 보여 줍니다.
- 모르는 포맷 이름은 오류가 납니다 (오타 방지).

## 이미지를 데이터로 넘기기

DB나 API에서 받은 이미지는 base64로 JSON에 넣습니다.

```json
{ "products": [ { "name": "정수기", "photo": "data:image/png;base64,iVBORw0KGgo..." } ] }
```

```yaml
- type: image
  repeat: { over: products, as: p }
  width: 1/3
  src: "{{ p.photo }}"
```

`data:` 접두어 없이 순수 base64 문자열만 넣어도 됩니다. 서버에 있는 파일이라면 절대 경로를 넣어도 됩니다.

Python에서 만드는 예:

```python
import base64
photo = "data:image/png;base64," + base64.b64encode(open("p.png", "rb").read()).decode()
```

## strict 모드

기본(느슨한) 모드에서는 데이터에 없는 값을 참조하면 빈 값으로 처리합니다. 템플릿은 그대로 두고 일부 데이터만 빠진 경우에도 리포트가 나오게 하기 위해서입니다.

```bash
reportkit render report.yaml -d data.json --strict
```

`--strict`에서는 없는 값 참조, 이미지 누락이 바로 오류가 납니다. 오류 메시지에 위치가 표시됩니다.

```
오류: [page 'summary' block #2 (chart)] 'montly' 값이 데이터에 없습니다
```

있을 수도, 없을 수도 있는 데이터는 strict 모드에서도 오류가 나지 않게 `is defined`로 확인합니다.

```yaml
when: "{{ featured is defined and featured }}"
text: "{{ note if note is defined else '' }}"
```

개발과 CI에서는 `--strict`, 운영에서는 기본 모드를 권장합니다.

## 에이전트가 입력 구조 확인하기

`reportkit inspect report.yaml -d data.json --json`으로 두 목록을 비교합니다.

- `references`는 반복 변수와 `with` 지역 변수를 제외한 외부 변수 후보입니다. 조건과 기본값, `data` 자체도 포함될 수 있으므로 필수 키 목록으로 간주하지 마세요.
- `data_fields`는 값을 노출하지 않고 경로마다 자료형별 출현 횟수를 집계합니다. 예를 들어 `data["orders"][]`의 객체가 5개인데 `data["orders"][]["amount"]`가 숫자 3개와 null 1개라면 한 행에는 키가 없습니다. `[]`는 모든 원소를 뜻하며 실제 표현식에는 인덱스나 반복 변수를 사용합니다. 응답의 `template`에는 YAML 원문 값이 들어갑니다.

JSON 파일은 UTF-8(BOM 허용) 객체로 작성합니다. 중복 키와 NaN·Infinity는 오류입니다. `region.items`는 같은 이름의 JSON 키를 우선합니다. 키가 없을 때 사전 메서드와 혼동하기 쉬운 이름은 `region["items"]`로 적고, 공백이나 점이 들어간 키도 대괄호를 사용하세요.
