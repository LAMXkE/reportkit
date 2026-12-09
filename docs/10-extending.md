# 10. 확장하기

## 구조

```
YAML 템플릿 ─┐
            ├─ loader.py   (include 펼치기) → schema.py (pydantic 검증)
JSON 데이터 ─┤
            └─ resolve.py  (페이지 선택, 표현식 평가, 숫자 포맷) → ir.py (값이 확정된 문서)
                                                                   │
                     ┌──────────────┬──────────────┬───────────────┼──────────────┐
                     html.py        pdf_reportlab.py docx.py        pptx.py        pdf_chrome.py
```

| 원칙 | 이유 |
|---|---|
| 값 계산과 포맷은 `resolve.py`에서만 한다 | 4개 포맷의 숫자가 항상 같음 |
| 렌더러는 IR(`ir.py`)만 보고 그린다 | 디자인을 고쳐도 데이터 로직에 영향 없음 |
| 색·크기는 테마에서 가져온다 | 브랜드 변경이 파일 하나로 끝남 |
| 배치 규칙(`layout.py`)은 모든 렌더러가 공유한다 | `width`가 어디서나 같은 의미 |

## 새 블록 추가하기

예: 진행률 막대 `progress` 블록

**1. 스키마** (`reportkit/schema.py`)

```python
class ProgressBlock(BlockBase):
    type: Literal["progress"]
    label: str
    value: Any                 # 0~1
    target: Any = None
```

`Block` 유니온에 `ProgressBlock`을 추가합니다.

**2. IR** (`reportkit/ir.py`)

```python
@dataclass
class RProgress(RBlock):
    kind: ClassVar[str] = "progress"
    label: str = ""
    ratio: float = 0.0
    text: str = ""
```

**3. 해석** (`reportkit/resolve.py`의 `Resolver`)

```python
def _progress(self, b: S.ProgressBlock, ctx: Ctx) -> RProgress:
    v = to_number(self.ev.value(b.value, ctx)) or 0
    return RProgress(label=self.ev.text(b.label, ctx) or "", ratio=max(0, min(v, 1)),
                     text=format_value(v, "percent:1"))
```

`__init__`의 `self._block_fns`에 `"progress": self._progress`를 등록합니다.

**4. 렌더러**: 메서드 이름 규칙이 `_block_<kind>`입니다. 없는 포맷에서는 "지원하지 않음" 오류가 납니다.

| 파일 | 추가할 것 |
|---|---|
| `renderers/templates/blocks/progress.html.j2` | HTML 조각 (`block` 변수 사용) |
| `renderers/pdf_reportlab.py` | `_block_progress(self, b, width, toc_targets) -> list[Flowable]` |
| `renderers/docx.py` | `_block_progress(self, b, container, width)` |
| `renderers/pptx.py` | `_block_progress(self, b, slide, box)` + `_measure`에 높이 규칙 |

**5. 테스트**: `tests/test_reportkit.py`의 `_image_template`처럼 모든 포맷으로 렌더링하는 테스트를 추가합니다.

**6. 스키마 다시 내보내기**: `reportkit schema -o schemas`

## 새 차트 종류 추가하기

1. `schema.py`의 `ChartKind`에 이름 추가
2. `charts.py`에 그리는 함수를 만들고 `_DRAWERS`에 등록 (HTML·PDF·DOCX)
3. `renderers/pptx.py`의 `CHART_TYPES`에 PowerPoint 차트 종류 매핑 (`XL_CHART_TYPE`)

## 새 출력 포맷 추가하기

```python
# reportkit/renderers/xlsx.py
from . import Renderer

class XlsxRenderer(Renderer):
    extension = "xlsx"

    def render(self, doc, out):
        for page in doc.pages:
            for block in page.blocks:
                self.dispatch(block, ...)      # _block_table 등 호출
        ...
        return out
```

`renderers/__init__.py`의 `_REGISTRY`에 `"xlsx": "reportkit.renderers.xlsx:XlsxRenderer"`를 등록하면 `-f xlsx`로 쓸 수 있습니다.

## 숫자 포맷 추가하기

`formatting.py`의 `format_value`에 분기를 추가하고 `NUMERIC_KINDS`에 등록합니다. PPTX 차트에서 쓰이려면 `excel_number_format` / `chart_scale`에도 추가합니다.

## 템플릿 필터 추가하기

`expr.py`의 `Evaluator.__init__`에서 `self.env.filters`에 등록합니다.

```python
self.env.filters.update(fmt=format_value, sum_by=_sum_by, pluck=_pluck, avg_by=_avg_by)
```

## 개발 명령

```bash
pip install -e ".[dev]"
pytest -q                        # 전체 테스트
ruff check reportkit tests       # 린트
ruff format reportkit tests      # 포맷
reportkit render examples/block_catalog/report.yaml -d examples/block_catalog/data.json -f all -o out --strict
```
