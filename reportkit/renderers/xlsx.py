"""Excel worksheets and native charts from the resolved report."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import east_asian_width

from PIL import Image
from xlsxwriter import Workbook
from xlsxwriter.utility import quote_sheetname
from xlsxwriter.worksheet import Worksheet

from ..band_layout import PText, layout_band
from ..charts import office_chart_image
from ..formatting import CURRENCIES, NUMERIC_KINDS, excel_number_format, to_number
from ..images import ImageData, fit_image, limit_height
from ..ir import (
    RKV,
    Document,
    RBand,
    RCell,
    RChart,
    RDivider,
    RFlex,
    RHeading,
    RImage,
    RLink,
    RMetrics,
    RPage,
    RSpacer,
    RTable,
    RText,
    walk_blocks,
)
from . import Renderer

PAPER = {"Letter": 1, "A3": 8, "A4": 9}
CHART_TYPES = {
    "bar": {"type": "column"},
    "hbar": {"type": "bar"},
    "stacked_bar": {"type": "column", "subtype": "stacked"},
    "line": {"type": "line"},
    "area": {"type": "area"},
    "pie": {"type": "pie"},
    "donut": {"type": "doughnut"},
}
DATE_TOKENS = {
    "%Y": "yyyy",
    "%y": "yy",
    "%m": "mm",
    "%d": "dd",
    "%b": "mmm",
    "%B": "mmmm",
    "%a": "ddd",
    "%A": "dddd",
    "%H": "hh",
    "%I": "hh",
    "%M": "mm",
    "%S": "ss",
    "%p": "AM/PM",
}
ROW_PIXELS = 20
# Excel rounds drawing anchors and print boundaries separately.
DRAWING_PAD = 6
MAX_ROWS = 1_048_576
MAX_COLUMNS = 16_384
MAX_TEXT = 32_767
MAX_CHART_SERIES = 255
INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\\x00-\x1f\x7f\ud800-\udfff]")


def _sheet_name(title: str, used: set[str]) -> str:
    base = INVALID_SHEET_CHARS.sub("_", title).strip(" '\t") or "Report"
    index = 1
    while True:
        suffix = "" if index == 1 else f" ({index})"
        prefix = base.encode("utf-16-le")[: 2 * (31 - len(suffix))].decode("utf-16-le", "ignore")
        name = prefix.rstrip("'") + suffix
        if name.casefold() not in used:
            used.add(name.casefold())
            return name
        index += 1


def _literal(text: str) -> str:
    return '"' + text.replace('"', '"\\""') + '"' if text else ""


def _date_format(pattern: str) -> str:
    parts = re.findall(r"%.|[^%]+|%", pattern or "%Y-%m-%d")
    if any(part.startswith("%") and part not in DATE_TOKENS and part != "%%" for part in parts):
        return "yyyy-mm-dd"
    return "".join(DATE_TOKENS.get(part, _literal("%" if part == "%%" else part)) for part in parts)


def _number_format(spec: str | None, default: str = "General") -> str:
    kind, _, arg = (spec or "").lstrip("+").partition(":")
    if kind == "currency":
        symbol, decimals = CURRENCIES.get((arg or "KRW").upper(), ((arg or "KRW").upper() + " ", 2))
        fmt = _literal(symbol) + "#,##0" + ("." + "0" * decimals if decimals else "")
    elif kind in {"number", "percent", "won"}:
        fmt = excel_number_format(spec)
    else:
        fmt = default
    return f'"+"{fmt};-{fmt};{fmt}' if (spec or "").startswith("+") else fmt


def _typed_cell(cell: RCell) -> tuple[float | int | date | datetime, str] | None:
    value = cell.value
    kind, _, arg = (cell.format or "").lstrip("+").partition(":")
    if kind == "date" and isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, date):
        if value.year < 1900:
            return None
        if isinstance(value, datetime):
            value = value.replace(tzinfo=None)
        fmt = _date_format(arg) if kind == "date" else "yyyy-mm-dd"
        if kind != "date" and isinstance(value, datetime):
            fmt += " hh:mm:ss"
        return value, fmt
    if kind in NUMERIC_KINDS:
        value = to_number(value)
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 10**308:
        return value, _number_format(cell.format, "#,##0")
    if isinstance(value, float) and math.isfinite(value):
        default = "#,##0" if value.is_integer() else "General"
        return value, _number_format(cell.format, default)
    return None


def _print_band(band: RBand, page_width_mm: float, margin_mm: float) -> str:
    texts = [band.left, band.center, band.right]
    if band.uses_items:
        groups: dict[str, list[str]] = {"left": [], "center": [], "right": []}
        for item in layout_band(band, page_width_mm, margin_mm, "{page}", "{pages}"):
            if isinstance(item, PText) and item.text:
                groups[item.align].append(item.text)
        texts = ["\n".join(group) for group in groups.values()]
    fields = []
    for position, text in zip("LCR", texts):
        if text:
            text = text.replace("&", "&&").replace("{pages}", "&N").replace("{page}", "&P")
            fields.append(f"&{position}&{max(1, int(band.font_size))}{text}")
    output = "".join(fields)
    if len(output.encode("utf-16-le")) // 2 > 255:
        raise ValueError("Excel print headers and footers are limited to 255 characters")
    return output


def _check_range(sheet: Worksheet, row: int, col: int) -> None:
    if not (0 <= row < MAX_ROWS and 0 <= col < MAX_COLUMNS):
        raise ValueError(
            f"Worksheet {sheet.name!r} exceeds Excel's row or column limit at ({row + 1}, {col + 1})"
        )


class XlsxRenderer(Renderer):
    extension = "xlsx"

    def render(self, doc: Document, out: Path) -> Path:
        self.doc = doc
        self.theme = doc.theme
        self.formats = {}
        self.chart_sheet: Worksheet | None = None
        self.chart_row = 0
        self.used_names = {"history"}  # Reserved by Excel.
        self.targets: dict[str, tuple[str, int]] = {}
        self.toc_links: list[tuple[Worksheet, int, str, str]] = []
        out.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=out.parent, suffix=".xlsx", delete=False) as temp:
            path = Path(temp.name)
        try:
            self._write_workbook(doc, path)
            path.replace(out)
        finally:
            path.unlink(missing_ok=True)
        return out

    def _write_workbook(self, doc: Document, path: Path) -> None:
        options = {"strings_to_formulas": False, "strings_to_urls": False}
        with Workbook(str(path), options) as self.workbook:
            self.workbook.set_properties({"title": doc.title, "author": doc.author or ""})
            pages = doc.pages or [RPage(doc.id, doc.id, doc.title, doc.subtitle, "default", [])]
            sheets = [self.workbook.add_worksheet(self._page_name(page)) for page in pages]
            for page, sheet in zip(pages, sheets):
                self._page(page, sheet)
            for sheet, row, target, label in self.toc_links:
                destination = self.targets.get(target)
                if destination:
                    name, target_row = destination
                    link = f"internal:{quote_sheetname(name)}!A{target_row + 1}"
                    if sheet.write_url(
                        row,
                        0,
                        link,
                        self._format(font_color=self.theme.colors.primary, underline=1),
                        string=label,
                    ):
                        raise ValueError(f"Could not write internal link in worksheet {sheet.name!r}")
            if self.chart_sheet is not None:
                self._print_setup(self.chart_sheet)

    def _page_name(self, page: RPage) -> str:
        title = page.title or (self.doc.title if page.layout == "cover" else page.id)
        return _sheet_name(title or page.id, self.used_names)

    def _format(self, **props):
        key = tuple(sorted(props.items()))
        if key not in self.formats:
            self.formats[key] = self.workbook.add_format(
                {
                    "font_name": self.theme.fonts.office,
                    "font_size": self.theme.sizes.body,
                    "font_color": self.theme.colors.text,
                    "valign": "vcenter",
                    "text_wrap": True,
                    **props,
                }
            )
        return self.formats[key]

    def _cell(self, sheet, row, col, text, cell=None, *, last=None, **props):
        _check_range(sheet, row, col if last is None else last)
        typed = _typed_cell(cell) if cell is not None else None
        if typed:
            value, props["num_format"] = typed
        fmt = self._format(**props)
        if last is not None and last > col:
            sheet.merge_range(row, col, row, last, "", fmt)
        if typed is None:
            if len(text.encode("utf-16-le", "surrogatepass")) // 2 > MAX_TEXT:
                raise ValueError(
                    f"Cell ({row + 1}, {col + 1}) in worksheet {sheet.name!r} exceeds "
                    f"Excel's {MAX_TEXT:,}-character limit"
                )
            sheet.write_string(row, col, text, fmt)
        elif isinstance(value, date):
            sheet.write_datetime(row, col, value, fmt)
        else:
            sheet.write_number(row, col, value, fmt)

    def _line(self, sheet, row, text, **props):
        self._cell(sheet, row, 0, text, last=self.columns - 1, **props)
        self._wrap_row(sheet, row, [(text, self.columns)], props.get("font_size", self.theme.sizes.body))
        return row + 1

    def _wrap_row(self, sheet, row, cells, size):
        lines = 1
        for text, columns in cells:
            capacity = max(1, int((self.column_pixels * columns - 8) / (size * 0.75)))
            length = sum(
                max(1, math.ceil(sum(2 if east_asian_width(c) in "WF" else 1 for c in line) / capacity))
                for line in text.split("\n")
            )
            lines = max(lines, length)
        sheet.set_row(row, min(409, max(15, lines * (size + 4))))

    def _print_setup(self, sheet, page=None):
        doc = self.doc
        sheet.hide_gridlines(2)
        sheet.set_paper(PAPER[doc.setup.size])
        if doc.setup.orientation == "landscape":
            sheet.set_landscape()
        else:
            sheet.set_portrait()
        margin = doc.setup.margin_mm / 25.4
        page_width = doc.paper_mm[0]
        band_options = {"margin": min(0.3, margin / 2)}
        top = bottom = margin
        if page is not None and (header := doc.page_header(page)):
            sheet.set_header(_print_band(header, page_width, doc.setup.margin_mm), band_options)
            top = doc.page_margin_top_mm(page) / 25.4
        if page is not None and doc.page_has_footer(page):
            sheet.set_footer(_print_band(doc.footer, page_width, doc.setup.margin_mm), band_options)
            bottom = doc.margin_bottom_mm / 25.4
        sheet.set_margins(margin, margin, top, bottom)
        sheet.fit_to_pages(1, 0)

    def _page(self, page, sheet):
        # A drawing inside a single row moves intact across Excel print breaks.
        # Excel limits row height to 409 points.
        self.graphic_px = max(1, min(544, int(self.doc.content_height_in(page) * 96) - 12) - 2 * DRAWING_PAD)
        blocks = [block for block in walk_blocks(page.blocks) if not isinstance(block, RFlex)]
        self.columns = max(4, max((len(b.header) for b in blocks if isinstance(b, RTable)), default=0))
        _check_range(sheet, 0, self.columns - 1)
        self.column_pixels = max(120, 640 // self.columns)
        sheet.set_column_pixels(0, self.columns - 1, self.column_pixels)
        self._print_setup(sheet, page)
        self.targets[page.id] = (sheet.name, 0)
        row = 0
        if page.layout == "cover" and self.doc.logo:
            row = self._block_image(RImage(image=self.doc.logo, align="left", height=0.55), sheet, row)
        title = page.title or (self.doc.title if page.layout == "cover" else None)
        if title:
            row = self._line(
                sheet,
                row,
                title,
                bold=True,
                font_size=self.theme.sizes.h1,
                font_color=self.theme.colors.primary,
                bottom=1,
                bottom_color=self.theme.colors.border,
            )
        subtitle = page.subtitle or (self.doc.subtitle if page.layout == "cover" else None)
        if subtitle:
            row = self._line(sheet, row, subtitle, font_color=self.theme.colors.muted)
        if page.layout == "cover":
            for meta in (self.doc.author, self.doc.date):
                if meta:
                    row = self._line(sheet, row, meta, font_color=self.theme.colors.muted)
        for entry in page.toc:
            label = ("    " * (entry.level - 1)) + entry.title
            self.toc_links.append((sheet, row, entry.target, label))
            row = self._line(sheet, row, label)
        for block in blocks:
            end = self.dispatch(block, sheet, row)
            if block.min_height:
                height = sum(
                    sheet.row_sizes.get(i, (sheet.default_row_height,))[0] for i in range(row, end)
                )
                end += math.ceil(max(0, block.min_height * 96 - height) / ROW_PIXELS)
            row = end + 1
        last_row = max(0, row - (2 if blocks else 1))
        _check_range(sheet, last_row, self.columns - 1)
        sheet.print_area(0, 0, last_row, self.columns - 1)

    def _block_link(self, block: RLink, sheet, row):
        end = self._line(sheet, row, block.text)
        if block.page_id:
            self.toc_links.append((sheet, row, block.page_id, block.text))
        elif block.url and sheet.write_url(
            row, 0, block.url, self._format(font_color=self.theme.colors.primary, underline=1), string=block.text,
        ):
            raise ValueError(f"Could not write URL in worksheet {sheet.name!r}")
        return end

    def _block_heading(self, block: RHeading, sheet, row):
        if block.anchor:
            self.targets[block.anchor] = (sheet.name, row)
        return self._line(
            sheet,
            row,
            block.text,
            bold=True,
            font_color=self.theme.colors.primary,
            font_size=getattr(self.theme.sizes, f"h{block.level}"),
        )

    def _block_text(self, block: RText, sheet, row):
        size = getattr(self.theme.sizes, block.size if block.size != "normal" else "body")
        props = {"align": block.align, "font_size": size}
        if block.tone == "muted":
            props["font_color"] = self.theme.colors.muted
        if block.tone == "callout":
            props["bg_color"] = self.theme.colors.surface
        for paragraph in block.paragraphs:
            bullet = "• " if paragraph.bullet else ""
            text = bullet + paragraph.plain
            if len(paragraph.runs) == 1 and paragraph.runs[0].bold and not bullet:
                row = self._line(sheet, row, text, bold=True, **props)
                continue
            start = row
            row = self._line(sheet, row, text, **props)
            if any(run.bold for run in paragraph.runs):
                fragments = [bullet] if bullet else []
                for run in paragraph.runs:
                    if run.bold:
                        fragments.append(self._format(bold=True, **props))
                    fragments.append(run.text)
                sheet.write_rich_string(start, 0, *fragments, self._format(**props))
        return row

    def _block_metrics(self, block: RMetrics, sheet, row):
        columns = min(self.columns, max(1, block.columns))
        span = self.columns // columns
        for i in range(0, len(block.items), columns):
            group = block.items[i : i + columns]
            lines = [[], [], [], [], []]
            for j, metric in enumerate(group):
                col = j * span
                last = col + span - 1
                sentiment = self.theme.colors.positive if metric.sentiment > 0 else self.theme.colors.negative
                fields = [
                    (metric.label, None, {"bold": True}),
                    (metric.value, metric.value_cell, {"bold": True, "font_size": self.theme.sizes.metric}),
                    (metric.delta, metric.delta_cell, {"font_color": sentiment} if metric.sentiment else {}),
                    (metric.delta_label, None, {"font_color": self.theme.colors.muted}),
                    (metric.note, None, {"font_color": self.theme.colors.muted}),
                ]
                for k, (text, cell, props) in enumerate(fields):
                    if text is not None:
                        lines[k].append((col, last, text, cell, props))
            for line in lines:
                if not line:
                    continue
                for col, last, text, cell, props in line:
                    self._cell(sheet, row, col, text, cell, last=last, **props)
                self._wrap_row(
                    sheet,
                    row,
                    [(text, span) for _, _, text, _, _ in line],
                    line[0][4].get("font_size", self.theme.sizes.body),
                )
                row += 1
        return row

    def _block_table(self, block: RTable, sheet, row):
        background = self.theme.colors.background
        if block.title:
            row = self._line(sheet, row, block.title, bold=True)
        for col, text in enumerate(block.header):
            self._cell(
                sheet,
                row,
                col,
                text,
                bold=True,
                bg_color=self.theme.header_bg,
                font_color=self.theme.table.header_text,
            )
        self._wrap_row(sheet, row, [(text, 1) for text in block.header], self.theme.sizes.body)
        row += 1
        for i, values in enumerate(block.rows):
            color = self.theme.stripe if block.striped and i % 2 else background
            cells = block.cells[i] if i < len(block.cells) else []
            self._table_row(block, sheet, row, values, cells, bg_color=color)
            row += 1
        if not block.rows:
            row = self._line(
                sheet, row, self._localized("데이터 없음", "No data"),
                font_color=self.theme.colors.muted, bg_color=background,
            )
        if block.total is not None:
            self._table_row(
                block,
                sheet,
                row,
                block.total,
                block.total_cells or [],
                bold=True,
                bg_color=background,
                top=1,
                top_color=self.theme.colors.border,
            )
            row += 1
        return row

    def _table_row(self, block, sheet, row, values, cells, **props):
        for col, text in enumerate(values):
            self._cell(
                sheet,
                row,
                col,
                text,
                cells[col] if col < len(cells) else None,
                align=block.aligns[col] if col < len(block.aligns) else "left",
                **props,
            )
        self._wrap_row(sheet, row, [(text, 1) for text in values], self.theme.sizes.body)

    def _block_kv(self, block: RKV, sheet, row):
        columns = min(self.columns // 2, max(1, block.columns))
        span = self.columns // columns
        for i in range(0, len(block.items), columns):
            texts = []
            for j, (label, text) in enumerate(block.items[i : i + columns]):
                col = j * span
                cell = block.value_cells[i + j] if i + j < len(block.value_cells) else None
                self._cell(sheet, row, col, label, bold=True, bg_color=self.theme.colors.surface)
                self._cell(sheet, row, col + 1, text, cell, last=col + span - 1)
                texts.extend([(label, 1), (text, span - 1)])
            self._wrap_row(sheet, row, texts, self.theme.sizes.body)
            row += 1
        return row

    def _localized(self, korean, english):
        return korean if self.doc.lang.lower().split("-", 1)[0] == "ko" else english

    def _block_chart(self, block: RChart, sheet, row):
        if not block.categories or not block.series:
            if block.title:
                row = self._line(sheet, row, block.title, bold=True)
            return self._line(
                sheet, row, self._localized("데이터 없음", "No data"), font_color=self.theme.colors.muted
            )
        if len(block.series) > MAX_CHART_SERIES:
            raise ValueError(f"Excel charts are limited to {MAX_CHART_SERIES} series")
        if any(len(series.values) != len(block.categories) for series in block.series):
            raise ValueError("Chart series must have one value per category")
        if self.chart_sheet is None:
            self.chart_sheet = self.workbook.add_worksheet(_sheet_name("Chart Data", self.used_names))
        data = self.chart_sheet
        start = self.chart_row
        end = start + len(block.categories) + 1
        _check_range(data, end, len(block.series))
        data.set_column_pixels(0, len(block.series), 160)
        self._cell(
            data, start, 0, block.title or f"{sheet.name} · {block.chart}", last=len(block.series), bold=True
        )
        self._cell(data, start + 1, 0, self._localized("범주", "Category"), bold=True)
        for i, category in enumerate(block.categories, start + 2):
            self._cell(data, i, 0, category)
        fmt = _number_format(block.value_format)
        for col, series in enumerate(block.series, 1):
            self._cell(data, start + 1, col, series.label, bold=True)
            for i, value in enumerate(series.values, start + 2):
                if value is not None and math.isfinite(value):
                    data.write_number(i, col, value, self._format(num_format=fmt))
        height = min(self.graphic_px, max(ROW_PIXELS, round(block.height * 96)))
        width = self.columns * self.column_pixels
        self.chart_row = end + 2
        if image := office_chart_image(self.doc, block, width / 96, height / 96, "xlsx"):
            return self._block_image(RImage(image=image, height=self.graphic_px / 96), sheet, row)
        chart = self.workbook.add_chart(CHART_TYPES[block.chart])
        if block.transparent_background:
            chart.set_chartarea({"fill": {"none": True}})
            chart.set_plotarea({"fill": {"none": True}})
        if block.title:
            chart.set_title({"name": [data.name, start, 0]})
        pie = block.chart in {"pie", "donut"}
        for col, series in enumerate(block.series, 1):
            options = {
                "name": [data.name, start + 1, col],
                "categories": [data.name, start + 2, 0, end, 0],
                "values": [data.name, start + 2, col, end, col],
            }
            if pie:
                options["points"] = [{"fill": {"color": color}} for color in block.point_colors]
                options["data_labels"] = {"percentage": True, "num_format": "0%"}
            else:
                color = {"color": series.color}
                options["line" if block.chart == "line" else "fill"] = color
                if block.chart == "line":
                    options["marker"] = {"type": "circle", "size": 5, "fill": color, "border": color}
                if block.show_values:
                    options["data_labels"] = {"value": True, "num_format": fmt}
            chart.add_series(options)
        if not pie:
            if block.chart == "hbar":
                chart.set_x_axis({"num_format": fmt})
                chart.set_y_axis({"reverse": True, "crossing": "max"})
            else:
                chart.set_y_axis({"num_format": fmt})
        if not block.legend:
            chart.set_legend({"none": True})
        sheet.set_row_pixels(row, height + 2 * DRAWING_PAD)
        chart.set_size({"width": width, "height": height})
        sheet.insert_chart(row, 0, chart, {"y_offset": DRAWING_PAD})
        return row + 1

    def _block_image(self, block: RImage, sheet, row):
        caption_px = 0
        if block.caption:
            self._line(sheet, row, block.caption, align=block.align, valign="bottom",
                       font_color=self.theme.colors.muted)
            caption_px = math.ceil(sheet.row_sizes[row][0] * 96 / 72) + 4
        if block.image is not None:
            width = self.columns * self.column_pixels / 96
            w, h = block.size_in(width)
            w, h = limit_height(w, h, (self.graphic_px - caption_px) / 96)
            image = block.image
            if block.fit == "cover":
                image = fit_image(image, w, h, "cover").image
            x = {"left": 0, "right": width - w}.get(block.align, (width - w) / 2)
            _check_range(sheet, row, 0)
            sheet.set_row_pixels(row, math.ceil(h * 96) + 2 * DRAWING_PAD + caption_px)
            self._insert_image(sheet, row, image, x, w, h, block.caption or "")
        return row + int(bool(block.image or block.caption))

    @staticmethod
    def _insert_image(sheet, row, source: ImageData, x, w, h, description):
        with Image.open(source.stream()) as image:
            x_dpi, y_dpi = image.info.get("dpi", (96, 96))
        sheet.insert_image(
            row,
            0,
            "image",
            {
                "image_data": source.stream(),
                "description": description,
                "x_offset": round(x * 96),
                "y_offset": DRAWING_PAD,
                "x_scale": w * (x_dpi or 96) / source.width,
                "y_scale": h * (y_dpi or 96) / source.height,
            },
        )

    def _block_spacer(self, block: RSpacer, sheet, row):
        return row + max(0, math.ceil(block.size * 96 / ROW_PIXELS))

    def _block_divider(self, block: RDivider, sheet, row):
        return self._line(sheet, row, "", bottom=1, bottom_color=self.theme.colors.border)
