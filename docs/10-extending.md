# 10. 확장하기

## 구조

```
YAML 템플릿 ─┐
            ├─ loader.py   (include 펼치기, 번역 파일) → schema.py (pydantic 검증)
JSON 데이터 ─┤
            └─ resolve.py  (페이지 선택, 표현식 평가, 숫자 포맷) → ir.py (값이 확정된 문서)
                                                                   │
                                      html / pdf / docx / pptx / xlsx / hwpx
```

| 원칙 | 이유 |
|---|---|
| 표현식과 합계는 `resolve.py`에서 계산한다 | 출력 포맷 간에 같은 값을 사용 |
| 렌더러는 IR(`ir.py`)만 보고 그린다 | 디자인을 고쳐도 데이터 로직에 영향 없음 |
| 색·크기는 테마에서 가져온다 | 브랜드 변경이 파일 하나로 끝남 |
| 배치 단위는 출력 포맷에 맞춘다 | XLSX는 워크시트의 열을 공유하고, 다른 포맷은 `layout.py`의 블록 너비를 사용 |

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
| `renderers/xlsx.py` | `_block_progress(self, b, sheet, row) -> int` |
| `renderers/hwpx.py` | `_block_progress(self, b, cell, width)` |

**5. 테스트**: `tests/test_reportkit.py`의 `_image_template`처럼 모든 포맷으로 렌더링하는 테스트를 추가합니다.

**6. 스키마 다시 내보내기**: `reportkit schema -o schemas`

## 새 차트 종류 추가하기

1. `schema.py`의 `ChartKind`에 이름 추가
2. `charts.py`에 그리는 함수를 만들고 `_DRAWERS`에 등록 (HTML·PDF·DOCX·HWPX)
3. PPTX와 XLSX 렌더러에 각 포맷의 네이티브 차트 종류를 매핑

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

위 코드는 XLSX 렌더러 구조를 단순화한 예시입니다. 각 포맷은 `renderers/__init__.py`의 `_REGISTRY`에 등록합니다. CLI와 Python API 모두 이 레지스트리에서 렌더러를 찾습니다.

## 숫자 포맷 추가하기

`formatting.py`의 `format_value`에 분기를 추가하고 `NUMERIC_KINDS`에 등록합니다. PPTX·XLSX 차트에서 쓰이려면 `excel_number_format` / `chart_scale`에도 추가합니다.

XLSX는 `RCell`에 담긴 원본 값과 서식으로 셀 타입을 정합니다. 새 서식을 셀에 적용하려면 `renderers/xlsx.py`의 `_typed_cell`과 `_number_format`을 확인합니다.

## 템플릿 필터 추가하기

`expr.py`의 `Evaluator.__init__`에서 `self.env.filters`에 등록합니다.

```python
self.env.filters.update(fmt=format_value, sum_by=_sum_by, pluck=_pluck, avg_by=_avg_by)
```

## 개발 명령

```bash
python -m pip install -e ".[dev]"
pytest -q                        # 전체 테스트
ruff check reportkit tests       # 린트
ruff format reportkit tests      # 포맷
reportkit render examples/block_catalog/report.yaml -d examples/block_catalog/data.json -f all -o out --strict
```
