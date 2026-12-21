"""Review resolved logical pages before inspecting physical output with proof."""

from .ir import Document, RChart, RFlex, RHeading, RKV, RLink, RMetrics, RTable, RText
from .layout import group_rows


def _describe(block):
    result = dict(type=block.kind, id=block.id, source_index=block.source_index, width=block.width)
    findings = []
    if isinstance(block, RFlex):
        result.update(direction=block.direction, children=[_describe(b) for b in block.items])
    elif isinstance(block, RTable):
        missing = sum(cell.value is None for row in block.cells for cell in row)
        result.update(title=block.title, rows=len(block.rows), columns=block.header, null_cells=missing)
        if not block.rows:
            findings.append("empty_table")
        if missing:
            findings.append("null_cells")
    elif isinstance(block, RChart):
        missing = sum(v is None for series in block.series for v in series.values)
        result.update(
            title=block.title,
            chart=block.chart,
            categories=len(block.categories),
            series=[s.label for s in block.series],
            missing_values=missing,
        )
        if not block.categories:
            findings.append("empty_chart")
        if missing:
            findings.append("missing_chart_values")
        if len(set(block.categories)) < len(block.categories):
            findings.append("duplicate_categories")
        if any(not label.strip() for label in block.categories):
            findings.append("empty_category")
    elif isinstance(block, (RMetrics, RKV)):
        result.update(items=len(block.items), columns=block.columns)
        if not block.items:
            findings.append("empty_items")
    elif isinstance(block, RHeading):
        result.update(text=block.text, level=block.level)
    elif isinstance(block, RText):
        result.update(characters=sum(len(p.plain) for p in block.paragraphs))
    elif isinstance(block, RLink):
        result.update(target=block.target)
    return {**result, "findings": findings}


def analyze_pages(doc: Document, ids: list[str], selected: str | None) -> dict:
    produced = {p.source_id for p in doc.pages}
    if selected is not None and selected not in ids and not any(p.id == selected for p in doc.pages):
        raise ValueError(f"Unknown page: {selected}")
    pages = []
    for page in doc.pages:
        if selected is not None and selected not in (page.source_id, page.id):
            continue
        pages.append(
            dict(
                id=page.id,
                source=page.source_id,
                title=page.title,
                parent=page.parent_id,
                layout=page.layout,
                toc_entries=len(page.toc),
                rows=[[_describe(b) for b in row] for row in group_rows(page.blocks)],
                findings=["empty_body"] if page.layout == "default" and not page.blocks else [],
            )
        )
    return dict(pages=pages, omitted=[pid for pid in ids if pid not in produced], warnings=doc.warnings)
