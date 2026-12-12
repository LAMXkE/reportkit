"""중간 표현(IR): 값이 모두 채워지고 포맷까지 끝난 문서.

렌더러는 이 구조만 보고 그린다. 표현식 평가나 숫자 포맷은 렌더러에서 하지 않는다.
표시 문자열과 셀의 원본 값은 resolve.py에서 준비한다.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, ClassVar

from .images import ImageData
from .layout import Size
from .schema import PageSetup
from .theme import Theme

PAPER_MM = {"A4": (210, 297), "A3": (297, 420), "Letter": (215.9, 279.4)}
SLIDE_IN = {"16:9": (13.333, 7.5), "4:3": (10.0, 7.5)}


@dataclass
class RBlock:
    kind: ClassVar[str] = ""
    width: float = 1.0
    """페이지 줄 배치용 비율 (layout.group_rows)."""
    id: str | None = None
    basis: Size | None = None
    """flex 안에서의 지정 너비 (width 를 적었을 때만). CSS flex-basis."""
    grow: float | None = None
    min_height: float | None = field(default=None, kw_only=True)
    source_index: int | None = field(default=None, kw_only=True, repr=False, compare=False)


@dataclass
class RFlex(RBlock):
    kind: ClassVar[str] = "flex"
    direction: str = "row"
    justify: str = "start"
    align: str = "stretch"
    gap: float = 4.0
    """mm"""
    items: list[RBlock] = field(default_factory=list)

    def child_grow(self, child: RBlock) -> float:
        """자식의 grow: 지정값, 없으면 width 가 없을 때 1."""
        if child.grow is not None:
            return child.grow
        return 0.0 if child.basis is not None else 1.0


def walk_blocks(blocks: list[RBlock]) -> Iterator[RBlock]:
    """flex 안까지 포함해 블록을 문서 순서대로 순회한다."""
    for block in blocks:
        yield block
        if isinstance(block, RFlex):
            yield from walk_blocks(block.items)


@dataclass
class RHeading(RBlock):
    kind: ClassVar[str] = "heading"
    text: str = ""
    level: int = 2
    anchor: str | None = None
    """목차 링크 대상 (toc_depth: 2 일 때만)."""


@dataclass
class Run:
    text: str
    bold: bool = False


@dataclass
class Paragraph:
    runs: list[Run]
    bullet: bool = False

    @property
    def plain(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass
class RText(RBlock):
    kind: ClassVar[str] = "text"
    paragraphs: list[Paragraph] = field(default_factory=list)
    align: str = "left"
    size: str = "normal"
    tone: str = "normal"


@dataclass
class RLink(RBlock):
    kind: ClassVar[str] = "link"
    text: str = ""
    target: str = ""
    page_id: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class RCell:
    """Source value and display format for renderers that support typed cells."""

    value: Any
    format: str | None = None


@dataclass
class RMetric:
    label: str
    value: str
    delta: str | None = None
    delta_label: str | None = None
    sentiment: int = 0
    """+1 좋음, -1 나쁨, 0 중립 (색상 결정용)."""
    note: str | None = None
    value_cell: RCell | None = None
    delta_cell: RCell | None = None


@dataclass
class RMetrics(RBlock):
    kind: ClassVar[str] = "metrics"
    items: list[RMetric] = field(default_factory=list)
    columns: int = 4


@dataclass
class RTable(RBlock):
    kind: ClassVar[str] = "table"
    title: str | None = None
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    aligns: list[str] = field(default_factory=list)
    col_widths: list[float] | None = None
    total: list[str] | None = None
    striped: bool = True
    cells: list[list[RCell]] = field(default_factory=list)
    total_cells: list[RCell | None] | None = None


@dataclass
class RSeries:
    label: str
    values: list[float | None]
    color: str


@dataclass
class RChart(RBlock):
    kind: ClassVar[str] = "chart"
    chart: str = "bar"
    title: str | None = None
    categories: list[str] = field(default_factory=list)
    series: list[RSeries] = field(default_factory=list)
    point_colors: list[str] = field(default_factory=list)
    """파이/도넛용 카테고리별 색."""
    height: float = 3.0
    value_format: str | None = None
    show_values: bool = False
    legend: bool = False
    transparent_background: bool = False


@dataclass
class RImage(RBlock):
    kind: ClassVar[str] = "image"
    image: ImageData | None = None
    caption: str | None = None
    height: float = 2.5
    align: str = "center"
    fit: str = "contain"
    border: bool = False

    def size_in(self, box_w: float) -> tuple[float, float]:
        """박스 폭에 맞춘 실제 그리기 크기(인치). cover 면 box_w × height 고정."""
        assert self.image is not None
        if self.fit == "cover":
            return box_w, self.height
        h = self.height
        w = h * self.image.aspect
        if w > box_w:
            w, h = box_w, box_w / self.image.aspect
        return w, h


@dataclass
class RKV(RBlock):
    kind: ClassVar[str] = "kv"
    items: list[tuple[str, str]] = field(default_factory=list)
    columns: int = 2
    value_cells: list[RCell] = field(default_factory=list)


@dataclass
class RSpacer(RBlock):
    kind: ClassVar[str] = "spacer"
    size: float = 0.2


@dataclass
class RDivider(RBlock):
    kind: ClassVar[str] = "divider"


@dataclass
class TocEntry:
    level: int
    title: str
    target: str
    """대상 페이지 id 또는 heading anchor."""
    page_id: str
    """항목이 속한 페이지 id (페이지 번호 계산용)."""


@dataclass
class RBackground:
    image: ImageData | None = None
    """opacity 가 이미 적용된 이미지."""
    color: str | None = None
    fit: str = "cover"


# ---- 머리글/바닥글 flex 항목
@dataclass
class RBandItem:
    grow: float = 0.0
    size: Size | None = None


@dataclass
class RBandText(RBandItem):
    text: str = ""
    size_pt: float = 8.0
    bold: bool = False
    color: str = "#6B7280"
    align: str = "left"


@dataclass
class RBandImage(RBandItem):
    image: ImageData | None = None
    height_mm: float = 7.0


@dataclass
class RBandSpacer(RBandItem):
    pass


@dataclass
class RBandFlex(RBandItem):
    direction: str = "row"
    justify: str = "start"
    align: str = "center"
    gap: float = 2.0
    items: list[RBandItem] = field(default_factory=list)


@dataclass
class RBand:
    items: list[RBandItem] = field(default_factory=list)
    justify: str = "start"
    align: str = "center"
    gap: float = 3.0
    padding_mm: float | None = None
    left: str | None = None
    center: str | None = None
    right: str | None = None
    logo: ImageData | None = None
    logo_position: str = "left"
    logo_height_mm: float = 7
    height_mm: float = 12
    background: str | None = None
    image: ImageData | None = None
    image_fit: str = "cover"
    color: str = "#6B7280"
    font_size: float = 8
    border: bool = True
    show_on_cover: bool = False
    uses_items: bool = False

    @property
    def filled(self) -> bool:
        """배경(색 또는 이미지)이 있는 띠인지."""
        return bool(self.background or self.image)

    def texts(self, page: int | str, pages: int | str) -> tuple[str, str, str]:
        """{page}/{pages} 를 치환한 (왼쪽, 가운데, 오른쪽)."""
        return tuple(  # type: ignore[return-value]
            expand_tokens(t or "", page, pages) for t in (self.left, self.center, self.right)
        )


def expand_tokens(text: str, page: int | str, pages: int | str) -> str:
    return text.replace("{page}", str(page)).replace("{pages}", str(pages))


@dataclass
class RPage:
    id: str
    source_id: str
    title: str | None
    subtitle: str | None
    layout: str
    blocks: list[RBlock]
    show_header: bool = True
    show_footer: bool = True
    background: RBackground | None = None
    toc: list[TocEntry] = field(default_factory=list)
    header: RBand | None = None
    parent_id: str | None = None
    depth: int = 0
    breadcrumb: list[str] = field(default_factory=list)


@dataclass
class Document:
    id: str
    title: str
    subtitle: str | None
    author: str | None
    date: str | None
    lang: str
    header: RBand | None
    footer: RBand | None
    setup: PageSetup
    theme: Theme
    pages: list[RPage]
    logo: ImageData | None = None
    """표지 로고."""
    warnings: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def linked_pages(self) -> set[str]:
        return {b.page_id for page in self.pages for b in walk_blocks(page.blocks) if isinstance(b, RLink) and b.page_id}

    @property
    def slide_inches(self) -> tuple[float, float]:
        if self.setup.slide == "paper":
            w, h = self.paper_mm
            return w / 25.4, h / 25.4
        return SLIDE_IN[self.setup.slide]

    # 종이 크기 (portrait/landscape 반영), mm
    @property
    def paper_mm(self) -> tuple[float, float]:
        w, h = PAPER_MM[self.setup.size]
        return (h, w) if self.setup.orientation == "landscape" else (w, h)

    @property
    def content_width_in(self) -> float:
        return (self.paper_mm[0] - 2 * self.setup.margin_mm) / 25.4

    def content_height_in(self, page: RPage) -> float:
        return (self.paper_mm[1] - self.page_margin_top_mm(page) - self.margin_bottom_mm) / 25.4

    # 머리글/바닥글 띠가 여백보다 크면 여백을 늘린다 (본문과 겹치지 않게)
    @property
    def margin_top_mm(self) -> float:
        m = self.setup.margin_mm
        return max(m, self.header.height_mm + 5) if self.header else m

    @property
    def margin_bottom_mm(self) -> float:
        m = self.setup.margin_mm
        return max(m, self.footer.height_mm + 5) if self.footer else m

    def page_has_header(self, page: RPage) -> bool:
        return self.page_header(page) is not None

    def page_header(self, page: RPage) -> RBand | None:
        band = page.header if page.header is not None else self.header
        if page.show_header and band and (page.layout != "cover" or band.show_on_cover):
            return band
        return None

    def page_margin_top_mm(self, page: RPage) -> float:
        if page.header is None:
            return self.margin_top_mm
        band = self.page_header(page)
        margin = self.setup.margin_mm
        return max(margin, band.height_mm + 5) if band else margin

    def page_has_footer(self, page: RPage) -> bool:
        if not self.footer or not page.show_footer:
            return False
        return page.layout != "cover" or self.footer.show_on_cover
