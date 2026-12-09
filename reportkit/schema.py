"""리포트 템플릿(YAML) 스키마.

YAML 을 읽으면 이 모델로 검증된다. 오타나 잘못된 키는 로드 시점에 바로 에러가 난다.
새 블록 종류를 추가하려면:
    1) 여기 Block 모델 추가 + `Block` 유니온에 등록
    2) resolve.py 에 해석 함수 추가 (IR 생성)
    3) 각 렌더러에 `_block_<kind>` 메서드 추가
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

Align = Literal["left", "center", "right"]
Format = Literal["html", "pdf", "docx", "pptx"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# ---------------------------------------------------------------- blocks
class BlockRepeat(_Model):
    over: str
    """반복할 리스트 표현식. 항목마다 이 블록이 하나씩 생긴다 (예: 이미지 갤러리)."""
    as_: str = Field("item", alias="as")


class BlockBase(_Model):
    id: str | None = None
    when: Any = None
    """조건식. 거짓이면 이 블록은 출력하지 않는다."""
    repeat: BlockRepeat | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    """이 블록 안에서 쓸 변수. include 한 컴포넌트에 값을 넘길 때 쓴다: {with: {r: "{{ region }}"}}"""
    formats: list[Format] | None = None
    """이 블록을 출력할 포맷. 생략하면 모든 포맷 (예: [pptx] 면 슬라이드에만)."""
    width: float | str = 1
    """한 줄에서 차지하는 비율. 1, 0.5, "1/2", "50%" 등. 합이 1이 될 때까지 같은 줄에 배치."""


class HeadingBlock(BlockBase):
    type: Literal["heading"]
    text: str
    level: int = Field(2, ge=1, le=3)


class TextBlock(BlockBase):
    type: Literal["text"]
    text: str
    """**굵게**, '- ' 글머리표, 빈 줄로 문단 구분을 지원."""
    align: Literal["left", "center", "right", "justify"] = "left"
    size: Literal["small", "normal", "large"] = "normal"
    tone: Literal["normal", "muted", "callout"] = "normal"


class Metric(_Model):
    label: str
    value: Any
    format: str | None = None
    delta: Any = None
    delta_format: str = "+percent:1"
    delta_label: str | None = None
    good: Literal["up", "down"] = "up"
    """delta 가 어느 방향일 때 좋은 것인지 (비용은 down)."""
    note: str | None = None


class MetricsBlock(BlockBase):
    type: Literal["metrics"]
    items: Any
    """Metric 목록, 또는 그런 dict 리스트를 돌려주는 표현식."""
    columns: int | None = None


class Column(_Model):
    field: str | None = None
    label: str | None = None
    value: str | None = None
    """계산 컬럼. `row` 로 현재 행에 접근: "{{ row.profit / row.revenue }}" """
    format: str | None = None
    align: Align | None = None
    width: float | None = None
    """상대 너비 (예: 2, 1, 1)."""


class TableTotal(_Model):
    label: str = "합계"
    sum: list[str] = []
    """합계를 낼 컬럼의 field 이름들."""


class TableBlock(BlockBase):
    type: Literal["table"]
    data: Any
    columns: list[Column] | None = None
    title: str | None = None
    total: TableTotal | None = None
    max_rows: int | None = None
    sort_by: str | None = None
    """정렬 필드. 앞에 '-' 를 붙이면 내림차순."""
    striped: bool = True


class Series(_Model):
    field: str
    label: str | None = None
    color: str | None = None


ChartKind = Literal["bar", "hbar", "stacked_bar", "line", "area", "pie", "donut"]


class ChartBlock(BlockBase):
    type: Literal["chart"]
    chart: ChartKind
    data: Any
    x: str
    series: list[Series]
    title: str | None = None
    height: float = 3.0
    """인치 단위 높이 (HTML/PDF/DOCX). PPTX 에서는 남는 공간에 맞춰 늘어난다."""
    value_format: str | None = None
    show_values: bool = False
    legend: bool | None = None
    """None 이면 시리즈가 2개 이상이거나 파이/도넛일 때 자동 표시."""


class ImageBlock(BlockBase):
    type: Literal["image"]
    src: str
    """파일 경로(템플릿 폴더 기준), data URI, base64 문자열. 표현식으로 데이터에서 받아도 된다."""
    caption: str | None = None
    height: float = 2.5
    """최대 높이(인치). 비율은 유지된다."""
    align: Align = "center"
    fit: Literal["contain", "cover"] = "contain"
    """cover 면 width × height 박스를 꽉 채우고 넘치는 부분을 잘라낸다 (썸네일 갤러리용)."""
    border: bool = False


class KVItem(_Model):
    label: str
    value: Any
    format: str | None = None


class KVBlock(BlockBase):
    type: Literal["kv"]
    items: Any
    columns: int = 2


class SpacerBlock(BlockBase):
    type: Literal["spacer"]
    size: float = 0.2


class DividerBlock(BlockBase):
    type: Literal["divider"]


Block = Annotated[
    Union[
        HeadingBlock,
        TextBlock,
        MetricsBlock,
        TableBlock,
        ChartBlock,
        ImageBlock,
        KVBlock,
        SpacerBlock,
        DividerBlock,
    ],
    Field(discriminator="type"),
]


# ------------------------------------------------- header / footer / background
class Band(_Model):
    """머리글/바닥글.

    텍스트 안의 {page}, {pages} 는 출력 시 페이지 번호/전체 페이지 수로 바뀐다.
    border / show_on_cover / *_fit / logo_position 을 뺀 모든 값에 "{{ }}" 표현식을 쓸 수 있다.
    """

    left: str | None = None
    center: str | None = None
    right: str | None = None
    logo: str | None = None
    """로고 이미지 (파일 경로 / data URI / base64)."""
    logo_position: Literal["left", "right"] = "left"
    logo_height_mm: float | str = 7
    height_mm: float | str = 12
    """띠 높이. 페이지 위/아래 여백이 이보다 작으면 자동으로 늘어난다."""
    background: str | None = None
    """배경색 (예: "#1F4E79")."""
    image: str | None = None
    """배경 이미지. 띠 전체(용지 폭 × height_mm)를 채운다."""
    image_fit: Literal["cover", "contain", "stretch"] = "cover"
    color: str | None = None
    """글자색. 기본은 배경이 있으면 흰색, 없으면 muted."""
    font_size: float | str | None = None
    border: bool = True
    """배경이 없을 때 본문과 구분선 표시."""
    show_on_cover: bool = False


class Background(_Model):
    image: str | None = None
    color: str | None = None
    fit: Literal["cover", "contain", "stretch"] = "cover"
    opacity: float | str = 1.0
    """0~1. 워터마크처럼 쓰려면 0.05~0.15."""
    include_cover: bool = False
    """문서 전체 배경을 표지에도 적용할지."""


# ----------------------------------------------------------------- pages
class Repeat(_Model):
    over: str
    """반복할 리스트 표현식 (예: regions)."""
    as_: str = Field("item", alias="as")


class Page(_Model):
    id: str
    title: str | None = None
    subtitle: str | None = None
    enabled: bool = True
    """기본 출력 여부. 실행 시 pages 옵션이나 데이터의 _report.pages 로 덮어쓸 수 있다."""
    when: Any = None
    """데이터 조건. 켜져 있어도 이 조건이 거짓이면 출력하지 않는다."""
    repeat: Repeat | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    """이 페이지 안에서 쓸 변수. 같은 페이지 파일을 다른 값으로 여러 번 include 할 때 쓴다."""
    formats: list[Format] | None = None
    """이 페이지를 출력할 포맷. 생략하면 모든 포맷."""
    layout: Literal["default", "cover", "toc"] = "default"
    """toc: 목차 페이지. 블록 대신 이 페이지 뒤의 페이지 제목들이 자동으로 나열된다."""
    toc_depth: int = Field(1, ge=1, le=2)
    """목차 깊이. 2 면 페이지 안의 heading(level 1~2) 도 포함."""
    header: bool = True
    footer: bool = True
    background: Background | str | bool | None = None
    """이 페이지만의 배경. 문자열이면 이미지, false 면 문서 배경도 끔."""
    blocks: list[Block] = []


class PageSetup(_Model):
    size: Literal["A4", "A3", "Letter"] = "A4"
    orientation: Literal["portrait", "landscape"] = "portrait"
    margin_mm: float = 18
    slide: Literal["16:9", "4:3", "paper"] = "16:9"
    """PPTX 슬라이드 크기. paper 면 size/orientation 과 같은 용지 크기(예: A4 세로) 슬라이드."""


class ReportMeta(_Model):
    id: str = "report"
    title: str
    subtitle: str | None = None
    author: str | None = None
    date: str | None = None
    lang: str = "ko"
    logo: str | None = None
    """표지 로고 (파일 경로 / data URI / base64). 없으면 머리글 로고를 쓴다."""


class Template(_Model):
    report: ReportMeta
    page_setup: PageSetup = PageSetup()
    theme: str | dict[str, Any] | None = None
    formats: list[Format] | None = None
    """이 리포트가 허용하는 출력 포맷. 생략하면 4개 전부. 목록에 없는 포맷을 요청하면 오류."""
    profiles: dict[str, list[str]] = {}
    """이름 붙인 페이지 묶음. 프로필을 고르면 목록에 있는 페이지만 출력된다."""
    header: Band | str | None = None
    """문자열이면 오른쪽 정렬 텍스트 하나."""
    footer: Band | str | None = None
    """문자열이면 왼쪽 텍스트 + 오른쪽 페이지 번호. 생략하면 페이지 번호만."""
    background: Background | str | None = None
    """문서 전체 배경. 문자열이면 이미지 경로."""
    pages: list[Page]
