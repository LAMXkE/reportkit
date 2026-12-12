"""Editable HWPX output using python-hwpx."""

from __future__ import annotations

import io
import math
import re
from pathlib import Path

from hwpx import HwpxDocument
from hwpx.model import Paragraph, Table, TableCell
from hwpx.objects import BinaryItem, CellMargins, LineSpacing
from PIL import Image, ImageOps

from ..band_layout import PImage, layout_band
from ..charts import render_chart
from ..images import ImageData, fit_image, limit_height
from ..ir import (
    RKV,
    Document,
    RBackground,
    RBand,
    RBlock,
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
)
from ..layout import FlexItem, distribute, group_rows
from . import Renderer

_UNITS_PER_INCH = 7200
_PAGE_TOKENS = re.compile(r"(\{pages?\})")


def _units(inches: float) -> int:
    return round(inches * _UNITS_PER_INCH)


def _mm(mm: float) -> int:
    return _units(mm / 25.4)


class HwpxRenderer(Renderer):
    extension = "hwpx"

    def render(self, doc: Document, out: Path) -> Path:
        self.doc = doc
        self.theme = doc.theme
        self.width = doc.content_width_in
        targets = dict.fromkeys(entry.target for page in doc.pages for entry in page.toc)
        targets.update(dict.fromkeys(sorted(doc.linked_pages)))
        self.bookmarks = {
            target: f"reportkit_{index}"
            for index, target in enumerate(targets, start=1)
        }
        self.images: dict[tuple[bytes, str], BinaryItem] = {}
        with HwpxDocument.new(inherit_style=False) as self.hwpx:
            self.hwpx.parts.set_document_metadata(title=doc.title, creator=doc.author, subject=doc.subtitle)
            self._setup()
            # Create all sections before adding any page-specific backgrounds and bands.
            for _ in doc.pages[1:]:
                self.hwpx.add_section()
            for section, page in zip(self.hwpx.sections, doc.pages):
                self.section = section
                self.first_paragraph = section.paragraphs[0]
                self._page(page)
            self.hwpx.save(out)
        return out

    def _setup(self) -> None:
        margin = self.doc.setup.margin_mm
        # HWPX measures the header and footer areas separately from the body margins.
        header_margin = self.doc.header.height_mm if self.doc.header else 0
        footer_margin = self.doc.footer.height_mm if self.doc.footer else 0
        self.hwpx.page.setup(
            paper_size=self.doc.setup.size,
            orientation=self.doc.setup.orientation,
            margin_left_mm=margin,
            margin_right_mm=margin,
            margin_top_mm=self.doc.margin_top_mm - header_margin,
            margin_bottom_mm=self.doc.margin_bottom_mm - footer_margin,
            header_margin_mm=header_margin,
            footer_margin_mm=footer_margin,
            gutter_mm=0,
        )

    def _page(self, page: RPage) -> None:
        self.content_h = self.doc.content_height_in(page) - 0.25
        if page.background:
            width, height = (side / 25.4 for side in self.doc.paper_mm)
            fill = self._fill(page.background, width, height)
            self.hwpx.page.set_page_border(
                section=self.section, border_fill_id_ref=fill, text_border="PAPER", fill_area="PAPER",
            )
        header = self.doc.page_header(page)
        if page.header is not None:
            height = header.height_mm if header else 0
            self.hwpx.page.setup(
                section=self.section, header_margin_mm=height,
                margin_top_mm=self.doc.page_margin_top_mm(page) - height,
            )
        if band := header or self.doc.header:
            self._band(band, header is not None, header=True)
        if self.doc.footer:
            self._band(self.doc.footer, self.doc.page_has_footer(page), header=False)

        if page.layout == "cover" or not page.title:
            self._bookmark(self.first_paragraph, page.id)
        if page.layout == "cover":
            self._cover(page)
        else:
            if page.title:
                title = self._heading(page.title, min(page.depth + 1, 3), None)
                self._bookmark(title, page.id)
            if page.subtitle:
                self._text(page.subtitle, color=self.theme.colors.muted)
            if page.layout == "toc":
                self._toc(page)
            self._blocks(page)

    def _fill(
        self, background: RBackground, width: float, height: float, sides: tuple[str, ...] = (),
    ) -> str:
        image = background.image
        if image:
            if background.fit == "contain" or background.color:
                pixels = max(1, round(width * 150)), max(1, round(height * 150))
                base = Image.new("RGBA", pixels, background.color or (0, 0, 0, 0))
                source = Image.open(image.stream()).convert("RGBA")
                if background.fit == "contain":
                    source = ImageOps.contain(source, pixels, Image.Resampling.LANCZOS)
                elif background.fit == "cover":
                    source = ImageOps.fit(source, pixels, Image.Resampling.LANCZOS)
                else:
                    source = source.resize(pixels, Image.Resampling.LANCZOS)
                base.alpha_composite(source, tuple((a - b) // 2 for a, b in zip(pixels, source.size)))
                buffer = io.BytesIO()
                base.save(buffer, format="PNG")
                image = ImageData(buffer.getvalue(), "image/png", *pixels)
            else:
                image = fit_image(image, width, height, "cover").image if background.fit == "cover" else image
        return self.hwpx.styles.ensure_border_fill(
            active_borders=sides,
            border_color=self.theme.colors.border,
            fill_image=self._image_item(image.data, image.mime.split("/")[1]) if image else None,
            fill_color=None if image else background.color,
        )

    def _band(self, band: RBand, show: bool, *, header: bool) -> None:
        set_band = self.hwpx.page.set_header if header else self.hwpx.page.set_footer
        if not show:
            # An empty story also overrides the preceding section's running band.
            set_band(text="", section=self.section)
            return

        story = set_band(text="", section=self.section)
        paragraph = story.paragraphs[0]
        char_id = self._char(band.font_size, band.color)
        logo_height = min(band.height_mm, band.logo_height_mm) if band.logo and not band.uses_items else 0

        def add_text(text: str, style: str) -> None:
            for part in filter(None, _PAGE_TOKENS.split(text)):
                if part in ("{page}", "{pages}"):
                    counter = story.add_page_number_field(paragraph=paragraph, control=False)
                    if part == "{pages}":
                        # The public helper emits PAGE. Hancom uses the same control for TOTAL_PAGE.
                        counter.element.set("numType", "TOTAL_PAGE")
                    paragraph.runs[-1].char_pr_id_ref = style
                else:
                    paragraph.add_run(part, char_pr_id_ref=style)

        def add_logo() -> None:
            assert band.logo is not None
            height = min(logo_height / 25.4, self.width / (3 * band.logo.aspect))
            self._add_picture(paragraph, band.logo.data, band.logo.mime.split("/")[1],
                              height * band.logo.aspect, height, char_pr_id_ref=char_id)

        if logo_height > 0 and band.logo_position == "left":
            add_logo()
            if band.left:
                paragraph.add_run(" ", char_pr_id_ref=char_id)
        show_right_logo = logo_height > 0 and band.logo_position == "right"
        texts = () if band.uses_items else (band.left, band.center, band.right)
        for index, value in enumerate(texts):
            if index == 1 and (band.center or band.right or show_right_logo):
                paragraph.add_run("\t", char_pr_id_ref=char_id)
            if index == 2 and (band.right or show_right_logo):
                paragraph.add_run("\t", char_pr_id_ref=char_id)
            add_text(value or "", char_id)
        if show_right_logo:
            if band.right:
                paragraph.add_run(" ", char_pr_id_ref=char_id)
            add_logo()

        if band.uses_items:
            items = layout_band(band, self.doc.paper_mm[0], self.doc.setup.margin_mm, "{page}", "{pages}")
            for index, item in enumerate(items):
                if index:
                    paragraph.add_run("  ", char_pr_id_ref=char_id)
                if isinstance(item, PImage):
                    self._add_picture(
                        paragraph, item.image.data, item.image.mime.split("/")[1],
                        item.w / 25.4, item.h / 25.4, char_pr_id_ref=char_id,
                    )
                    logo_height = max(logo_height, item.h)
                else:
                    add_text(item.text, self._char(item.size_pt, item.color, item.bold))

        tab = self.hwpx.styles.ensure_tab_definition(tab_stops=[
            {"pos": _units(self.width / 2), "type": "CENTER"},
            {"pos": max(1, _units(self.width) - 1), "type": "RIGHT"},
        ])
        border = None
        if band.filled or band.border:
            side = ("bottom" if header else "top",) if band.border else ()
            fill = self._fill(
                RBackground(band.image, band.background, band.image_fit), self.width, band.height_mm / 25.4, side
            )
            line_height = max(logo_height, band.font_size * 25.4 / 72)
            pad = _mm(max(0, band.height_mm - line_height) / 2) if band.filled else _mm(1)
            border = {"borderFillIDRef": fill, "offsetTop": pad, "offsetBottom": pad}
        paragraph.para_pr_id_ref = self.hwpx.styles.ensure_paragraph_format(
            base_para_pr_id_ref=paragraph.para_pr_id_ref, alignment="LEFT", tab_pr_id_ref=tab,
            border=border, line_spacing=110,
        )
        paragraph.clear_layout_cache()

    def _paragraph(self, cell: TableCell | None, **fmt) -> Paragraph:
        style = self.hwpx.styles.ensure_paragraph_format(alignment="LEFT", **fmt)
        if cell is not None:
            return cell.add_paragraph(para_pr_id_ref=style)
        if self.first_paragraph is not None:
            paragraph = self.first_paragraph
            self.first_paragraph = None
            paragraph.para_pr_id_ref = style
            return paragraph
        return self.hwpx.add_paragraph(section=self.section, para_pr_id_ref=style, include_run=False)

    def _char(self, size: float | None = None, color: str | None = None, bold: bool = False) -> str:
        return self.hwpx.styles.ensure_run(
            font=self.theme.fonts.office, size=size or self.theme.sizes.body,
            color=color or self.theme.colors.text, bold=bold,
        )

    def _text(
        self, text: str, cell: TableCell | None = None, *,
        size: float | None = None, color: str | None = None, bold: bool = False,
    ) -> Paragraph:
        paragraph = self._paragraph(cell, margins={"next": 320})
        paragraph.add_run(text, char_pr_id_ref=self._char(size, color, bold))
        return paragraph

    def _heading(self, text: str, level: int, cell: TableCell | None) -> Paragraph:
        sizes = self.theme.sizes
        paragraph = self._paragraph(
            cell, margins={"next": 450}, break_setting={"keep_with_next": True},
        )
        color = self.theme.colors.primary if level == 1 else self.theme.colors.text
        paragraph.add_run(text, char_pr_id_ref=self._char((sizes.h1, sizes.h2, sizes.h3)[level - 1], color, True))
        return paragraph

    def _bookmark(self, paragraph: Paragraph, target: str | None) -> None:
        if target in self.bookmarks:
            paragraph.add_bookmark(self.bookmarks[target])

    def _cover(self, page: RPage) -> None:
        if logo := self.doc.logo:
            width, height = min(self.width, 0.55 * logo.aspect), min(0.55, self.width / logo.aspect)
            self._picture(logo.data, logo.mime.split("/")[1], width, height, None, "left")
        if page.subtitle:
            self._text(page.subtitle, color=self.theme.colors.accent, bold=True)
        title = self._text(page.title or self.doc.title, size=self.theme.sizes.title,
                           color=self.theme.colors.primary, bold=True)
        title.spacing_before_pt = 32 if page.subtitle or self.doc.logo else 48
        if self.doc.subtitle:
            self._text(self.doc.subtitle, size=self.theme.sizes.large, color=self.theme.colors.muted)
        self._blocks(page)
        metadata = " · ".join(part for part in (self.doc.author, self.doc.date) if part)
        if metadata:
            self._text(metadata, color=self.theme.colors.muted).spacing_before_pt = 24

    def _toc(self, page: RPage) -> None:
        for entry in page.toc:
            paragraph = self._paragraph(None, margins={"left": _mm(5 * (entry.level - 1)), "next": 400})
            char_id = self._char(color=self.theme.colors.primary, bold=entry.level == 1)
            paragraph.add_hyperlink(f"#{self.bookmarks[entry.target]}", entry.title, char_pr_id_ref=char_id)

    def _table(
        self, cell: TableCell | None, rows: int, cols: int, width: float, *,
        padding: int = 0, border: str | None = None, flow: bool = False,
    ) -> Table:
        fill = border or self.hwpx.styles.ensure_border_fill(active_borders=())
        table = self._paragraph(cell).add_table(
            rows, cols, width=max(1, _units(width)), height=rows * (1500 if padding else 100),
            border_fill_id_ref=fill, in_margins=CellMargins(padding, padding, padding, padding),
            treat_as_char=not flow,
        )
        table.set_out_margins(left=0, right=0, top=0, bottom=0)
        return table

    def _blocks(self, page: RPage) -> None:
        for row in group_rows(page.blocks):
            minimum = max(block.min_height or 0 for block in row)
            if len(row) == 1 and row[0].width == 1 and not minimum:
                self.dispatch(row[0], None, self.width)
                continue
            weights = [block.width for block in row]
            if sum(weights) < 0.9999:
                weights.append(1 - sum(weights))
            table = self._table(None, 1, len(weights), self.width, flow=bool(minimum and len(weights) == 1))
            if minimum:
                table.set_row_heights([_units(minimum)])
            table.set_column_widths(weights)
            for index, block in enumerate(row):
                cell = table.cell(0, index)
                cell.vertical_alignment = "TOP"
                cell.set_margins(right=min(220, cell.width // 10) if index < len(row) - 1 else 0)
                placeholder = cell.paragraphs[0]
                self.dispatch(block, cell, (cell.width - cell.margins.right) / _UNITS_PER_INCH)
                if len(cell.paragraphs) > 1:
                    placeholder.remove()

    def _block_link(self, block: RLink, cell: TableCell | None, width: float) -> None:
        destination = f"#{self.bookmarks[block.page_id]}" if block.page_id else block.url
        if destination:
            paragraph = self._paragraph(cell, margins={"next": 320})
            paragraph.add_hyperlink(destination, block.text, char_pr_id_ref=self._char(color=self.theme.colors.primary))
        else:
            self._text(block.text, cell)

    def _block_heading(self, block: RHeading, cell: TableCell | None, width: float) -> None:
        paragraph = self._heading(block.text, min(block.level + 1, 3), cell)
        self._bookmark(paragraph, block.anchor)

    def _block_flex(self, block: RFlex, cell: TableCell | None, width: float) -> None:
        gap = block.gap / 25.4
        if block.direction == "column":
            parent = cell if cell is not None else self.section
            start = len(parent.paragraphs) - int(cell is None and self.first_paragraph is not None)
            for index, child in enumerate(block.items):
                if index and gap:
                    self._block_spacer(RSpacer(size=gap), cell, width)
                self.dispatch(child, cell, width)
            for paragraph in parent.paragraphs[start:-1]:
                paragraph.keep_with_next = True
            return

        items = [
            FlexItem(fixed=child.basis.resolve(width * 25.4) / 25.4 if child.basis else None,
                     grow=block.child_grow(child))
            for child in block.items
        ]
        spans = distribute(width, gap, items, block.justify)
        columns: list[tuple[float, RBlock | None]] = []
        position = 0.0
        for child, (start, size) in zip(block.items, spans, strict=True):
            if _units(start - position) > 0:
                columns.append((start - position, None))
            columns.append((max(1 / _UNITS_PER_INCH, size), child))
            position = start + size
        if _units(width - position) > 0:
            columns.append((width - position, None))
        if not columns:
            return
        table = self._table(cell, 1, len(columns), width)
        table.set_column_widths([size for size, _ in columns])
        alignment = {"center": "CENTER", "end": "BOTTOM"}.get(block.align, "TOP")
        for index, (_, child) in enumerate(columns):
            if child is not None:
                child_cell = table.cell(0, index)
                child_cell.vertical_alignment = alignment
                placeholder = child_cell.paragraphs[0]
                self.dispatch(child, child_cell, child_cell.width / _UNITS_PER_INCH)
                if len(child_cell.paragraphs) > 1:
                    placeholder.remove()

    def _block_text(self, block: RText, cell: TableCell | None, width: float) -> None:
        sizes, colors = self.theme.sizes, self.theme.colors
        size = {"small": sizes.small, "normal": sizes.body, "large": sizes.large}[block.size]
        color = colors.muted if block.tone == "muted" else colors.text
        fmt = {"margins": {"next": 320}}
        if block.tone == "callout":
            fill = self.hwpx.styles.ensure_border_fill(
                fill_color=colors.surface, border_color=colors.accent, active_borders=("left",),
                border_width_mm=0.4,
            )
            fmt["border"] = {"borderFillIDRef": fill, "offsetLeft": 300, "offsetRight": 300}
            fmt["margins"] = {"left": 450, "right": 450, "prev": 200, "next": 350}
        for i, text in enumerate(block.paragraphs):
            paragraph = self._paragraph(cell, **fmt)
            paragraph.keep_lines = True
            if i + 1 < len(block.paragraphs):
                paragraph.keep_with_next = True
            paragraph.alignment = block.align.upper()
            if text.bullet:
                paragraph.set_bullet(self.hwpx.styles.ensure_bullet("•"))
            for run in text.runs:
                paragraph.add_run(run.text, char_pr_id_ref=self._char(size, color, run.bold))

    def _cell_text(
        self, cell: TableCell, text: str, *, align: str = "left", bold: bool = False, color: str | None = None,
    ) -> None:
        cell.text = text
        cell.vertical_alignment = "CENTER"
        style = self._char(self.theme.sizes.small, color, bold)
        for paragraph in cell.paragraphs:
            paragraph.alignment = align.upper()
            for run in paragraph.runs:
                run.char_pr_id_ref = style

    def _block_table(self, block: RTable, cell: TableCell | None, width: float) -> None:
        if block.title:
            self._text(block.title, cell, bold=True).keep_with_next = True
        cols = max(1, len(block.header))
        korean = self.doc.lang.lower().partition("-")[0] == "ko"
        empty_label = "데이터 없음" if korean else "No data"
        rows = [block.header, *(block.rows or [[empty_label]])]
        if block.total:
            rows.append(block.total)
        colors = self.theme.colors
        fills = {
            name: self.hwpx.styles.ensure_border_fill(border_color=colors.border, fill_color=color)
            for name, color in (
                ("plain", colors.background), ("head", self.theme.header_bg), ("stripe", self.theme.stripe),
            )
        }
        table = self._table(cell, len(rows), cols, width, padding=150, border=fills["plain"], flow=cell is None)
        if block.col_widths and all(weight > 0 for weight in block.col_widths):
            table.set_column_widths(block.col_widths)
        if not block.rows and cols > 1:
            table.merge_cells(1, 0, 1, cols - 1)
        table.set_header_rows(1)
        for i, (row, table_row) in enumerate(zip(rows, table.rows, strict=True)):
            fill = "head" if i == 0 else "stripe" if block.striped and i % 2 == 0 else "plain"
            is_total = bool(block.total) and i == len(rows) - 1
            for j, entry in enumerate(table_row.cells):
                entry.border_fill_id_ref = fills[fill]
                self._cell_text(
                    entry, row[j] if j < len(row) else "",
                    align="center" if i == 1 and not block.rows else (
                        block.aligns[j] if j < len(block.aligns) else "left"
                    ),
                    bold=i == 0 or is_total, color=self.theme.table.header_text if i == 0 else None,
                )

    def _block_metrics(self, block: RMetrics, cell: TableCell | None, width: float) -> None:
        if not block.items:
            return
        cols = min(len(block.items), max(1, block.columns))
        colors, sizes = self.theme.colors, self.theme.sizes
        surface = self.hwpx.styles.ensure_border_fill(fill_color=colors.surface, border_color=colors.border)
        table = self._table(cell, math.ceil(len(block.items) / cols), cols, width, padding=250)
        for index, metric in enumerate(block.items):
            entry = table.cell(*divmod(index, cols))
            entry.border_fill_id_ref = surface
            self._cell_text(entry, metric.label, color=colors.muted)
            value = entry.add_paragraph()
            value.add_run(metric.value, char_pr_id_ref=self._char(sizes.metric, bold=True))
            if metric.delta or metric.delta_label:
                color = colors.positive if metric.sentiment > 0 else (
                    colors.negative if metric.sentiment < 0 else colors.muted
                )
                delta = entry.add_paragraph()
                delta.add_run(" ".join(filter(None, (metric.delta, metric.delta_label))),
                              char_pr_id_ref=self._char(sizes.small, color, True))
            if metric.note:
                entry.add_paragraph().add_run(metric.note, char_pr_id_ref=self._char(sizes.small, colors.muted))

    def _block_kv(self, block: RKV, cell: TableCell | None, width: float) -> None:
        if not block.items:
            return
        cols = min(len(block.items), max(1, block.columns))
        colors = self.theme.colors
        plain = self.hwpx.styles.ensure_border_fill(border_color=colors.border)
        label_fill = self.hwpx.styles.ensure_border_fill(border_color=colors.border, fill_color=colors.surface)
        table = self._table(cell, math.ceil(len(block.items) / cols), cols * 2, width, padding=150, border=plain)
        table.set_column_widths([1, 2] * cols)
        for index, (label, value) in enumerate(block.items):
            i, j = divmod(index, cols)
            label_cell = table.cell(i, j * 2)
            label_cell.border_fill_id_ref = label_fill
            self._cell_text(label_cell, label, bold=True, color=colors.muted)
            self._cell_text(table.cell(i, j * 2 + 1), value)

    def _image_item(self, data: bytes, fmt: str) -> BinaryItem:
        key = data, fmt
        if key not in self.images:
            self.images[key] = self.hwpx.media.add_image(data, fmt)
        return self.images[key]

    def _add_picture(
        self, paragraph: Paragraph, data: bytes, fmt: str, width: float, height: float, **options,
    ) -> None:
        # Hancom 2018 reads the clipping rectangle in source coordinates (96 px/in).
        # Resize the shape separately so the full bitmap fits the requested box.
        with Image.open(io.BytesIO(data)) as source:
            source_width, source_height = source.size
        picture = paragraph.add_picture(self._image_item(data, fmt), width=_units(source_width / 96),
                                        height=_units(source_height / 96), **options)
        picture.resize(max(1, _units(width)), max(1, _units(height)))

    def _picture(
        self, data: bytes, fmt: str, width: float, height: float, cell: TableCell | None,
        align: str, border: str | None = None,
    ) -> None:
        paragraph = self._paragraph(cell)
        paragraph.alignment = align.upper()
        self._add_picture(paragraph, data, fmt, width, height, line_color=border)

    def _block_chart(self, block: RChart, cell: TableCell | None, width: float) -> None:
        png = render_chart(block, self.theme, width_in=width, fmt="png")
        with Image.open(io.BytesIO(png)) as source:
            source_width, source_height = source.size
        height = width * source_height / max(source_width, 1)
        width, height = limit_height(width, height, self.content_h)
        self._picture(png, "png", width, height, cell, "left")

    def _block_image(self, block: RImage, cell: TableCell | None, width: float) -> None:
        if block.image is None:
            return
        w, h = block.size_in(width)
        w, h = limit_height(w, h, self.content_h - (0.35 if block.caption else 0))
        image = fit_image(block.image, w, h, "cover").image if block.fit == "cover" else block.image
        paragraph = self._paragraph(cell)
        paragraph.alignment = block.align.upper()
        if block.caption:
            paragraph.keep_with_next = True
        self._add_picture(paragraph, image.data, image.mime.split("/")[1], w, h,
                          line_color=self.theme.colors.border if block.border else None)
        if block.caption:
            caption = self._text(block.caption, cell, size=self.theme.sizes.small, color=self.theme.colors.muted)
            caption.alignment = block.align.upper()

    def _block_spacer(self, block: RSpacer, cell: TableCell | None, width: float) -> None:
        if block.size > 0:
            paragraph = self._paragraph(cell, line_spacing=LineSpacing("FIXED", max(1, _units(block.size))))
            paragraph.add_run("", char_pr_id_ref=self._char())

    def _block_divider(self, block: RDivider, cell: TableCell | None, width: float) -> None:
        self._paragraph(cell).add_line(end_x=max(1, _units(width)), line_color=self.theme.colors.border)
