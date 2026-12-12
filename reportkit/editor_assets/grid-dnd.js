"use strict";

const gridDnd = (() => {
  const blockIcons = {
    heading: "H",
    text: "¶",
    metrics: "#",
    table: "⊞",
    chart: "◔",
    image: "▣",
    kv: "≡",
    flex: "◫",
    link: "↗",
    spacer: "↕",
    divider: "―",
  };
  const anchorCols12 = [3, 4, 6, 8, 9, 12];
  const DRAG_THRESHOLD = 5;
  const MAX_ROW_BLOCKS = 6;

  let gridVisible = true;
  let snapEnabled = true;
  let gridCols = 12;
  let layout = null;
  let hoveredBlock = null;
  let active = null;
  let pendingIframeDrag = null;
  let suppressClickUntil = 0;
  let scrollFrame = 0;

  let overlay;
  let ghost;
  let palette;
  let componentPalette;
  let lastComponentSig = "";

  function componentLabel(comp) {
    if (typeof displayComponentLabel === "function") return displayComponentLabel(comp);
    if (!comp) return "";
    if (typeof comp === "string") {
      const cleaned = comp.split(/[\\/]/).pop().replace(/\.(?:ya?ml)$/i, "").replace(/[_-]+/g, " ").trim();
      return cleaned || comp;
    }
    return comp.label || comp.name || "";
  }

  function gcd(a, b) {
    let x = Math.abs(a);
    let y = Math.abs(b);
    while (y) {
      const t = x % y;
      x = y;
      y = t;
    }
    return x || 1;
  }

  function spanToWidth(span, cols = gridCols) {
    const clamped = Math.max(1, Math.min(cols, Math.round(span)));
    if (clamped >= cols) return null;
    const d = gcd(clamped, cols);
    return (clamped / d) + "/" + (cols / d);
  }

  function parseWidthFraction(raw, bodyWidthPx = 640) {
    if (raw == null || raw === "") return 1;
    if (typeof raw === "number") return Math.min(1, Math.max(0.05, raw));
    const text = String(raw).trim();
    if (!text) return 1;
    if (text.endsWith("%")) {
      const pct = parseFloat(text.slice(0, -1));
      return Number.isFinite(pct) && pct > 0 ? Math.min(1, pct / 100) : 1;
    }
    if (text.endsWith("mm")) {
      const mm = parseFloat(text.slice(0, -2));
      const px = (mm * 96) / 25.4;
      return Number.isFinite(px) && px > 0 && bodyWidthPx > 0 ? Math.min(1, px / bodyWidthPx) : 1;
    }
    if (text.includes("/")) {
      const [num, den] = text.split("/").map(Number);
      if (Number.isFinite(num) && Number.isFinite(den) && num > 0 && den > 0) {
        return Math.min(1, num / den);
      }
      return 1;
    }
    const num = Number(text);
    return Number.isFinite(num) && num > 0 ? Math.min(1, num) : 1;
  }

  function widthToSpan(raw, cols = gridCols, bodyWidthPx = 640) {
    const frac = parseWidthFraction(raw, bodyWidthPx);
    return Math.max(1, Math.min(cols, Math.round(frac * cols)));
  }

  function snapColumn(normX, cols = gridCols, minCol = 1, maxCol = cols) {
    const clamped = Math.min(1, Math.max(0, normX));
    const exact = clamped * cols;
    let col = Math.round(exact);
    if (cols === 12) {
      for (const anchor of anchorCols12) {
        if (anchor >= minCol && anchor <= maxCol && Math.abs(exact - anchor) <= 0.32) {
          col = anchor;
          break;
        }
      }
    }
    return Math.max(minCol, Math.min(maxCol, col));
  }

  function distributeRowSpans(count, cols = gridCols) {
    if (count <= 0) return [];
    const safeCount = Math.min(count, cols);
    const base = Math.floor(cols / safeCount);
    const rem = cols % safeCount;
    return Array.from({ length: safeCount }, (_, i) => base + (i < rem ? 1 : 0));
  }

  function formatSpanLabel(span, cols = gridCols) {
    const width = spanToWidth(span, cols);
    return width ? `${width} (${span}/${cols}칸)` : `전체 (${cols}/${cols}칸)`;
  }

  function formatWidthValue(raw) {
    if (raw == null || raw === "") return "전체";
    return String(raw);
  }

  function canEditLayout() {
    return Boolean(selected) && includeTrail.at(-1)?.kind !== "block" && !paper.hidden;
  }

  function effectiveWidth(block) {
    return Object.hasOwn(block.edits, "width") ? block.edits.width : block.width;
  }

  function currentScale() {
    const rendered = frame.contentDocument?.getElementById(instance.value);
    if (!rendered || !rendered.offsetWidth || !paper.offsetWidth) return 1;
    return paper.offsetWidth / rendered.offsetWidth;
  }

  function colRangeRect(colStart, colSpan, bodyWidth, gapPx = 16) {
    const startFrac = colStart / gridCols;
    const spanFrac = colSpan / gridCols;
    const endFrac = (colStart + colSpan) / gridCols;
    const left = startFrac * bodyWidth + (colStart > 0 ? gapPx * 0.5 : 0);
    const right = endFrac * bodyWidth - (colStart + colSpan < gridCols ? gapPx * 0.5 : 0);
    return { left, width: Math.max(12, right - left), spanFrac };
  }

  function measurePageLayout() {
    const doc = frame.contentDocument;
    const rendered = doc?.getElementById(instance.value);
    if (!rendered || paper.hidden || !selected) {
      layout = null;
      return null;
    }
    const isCover = rendered.classList.contains("page--cover");
    const bodyEl = isCover ? rendered.querySelector(".cover__main") : rendered.querySelector(".page__body");
    if (!bodyEl) {
      layout = null;
      return null;
    }

    const pageRect = rendered.getBoundingClientRect();
    const bodyRect = bodyEl.getBoundingClientRect();
    const style = doc.defaultView.getComputedStyle(rendered);
    const padBottom = parseFloat(style.paddingBottom) || 0;
    const gapPx = parseFloat(doc.defaultView.getComputedStyle(doc.documentElement).getPropertyValue("--gap")) || 16;

    const bodyLeft = bodyRect.left - pageRect.left;
    const bodyTop = bodyRect.top - pageRect.top;
    const bodyWidth = bodyRect.width;
    const bodyHeight = Math.max(bodyRect.height, rendered.offsetHeight - bodyTop - padBottom, 120);

    const indexCounts = new Map();
    const allCells = bodyEl.querySelectorAll("[data-block-index]");
    for (const node of allCells) {
      const idx = Number(node.dataset.blockIndex);
      indexCounts.set(idx, (indexCounts.get(idx) || 0) + 1);
    }

    const rows = [];
    if (isCover) {
      const blocks = Array.from(bodyEl.querySelectorAll(":scope > .cover__block[data-block-index]"));
      for (const [rowIndex, node] of blocks.entries()) {
        const rect = node.getBoundingClientRect();
        const bIdx = Number(node.dataset.blockIndex);
        const cell = {
          blockIndex: bIdx,
          rowIndex,
          cellIndex: 0,
          left: rect.left - bodyRect.left,
          right: rect.right - bodyRect.left,
          top: rect.top - bodyRect.top,
          bottom: rect.bottom - bodyRect.top,
          width: rect.width,
          height: rect.height,
          colStart: 0,
          colSpan: gridCols,
          widthFrac: 1,
          repeated: (indexCounts.get(bIdx) || 0) > 1,
        };
        rows.push({
          rowIndex,
          left: cell.left,
          right: cell.right,
          top: cell.top,
          bottom: cell.bottom,
          width: cell.width,
          height: cell.height,
          cells: [cell],
          usedCols: gridCols,
          remainingCols: 0,
        });
      }
    } else {
      const rowNodes = Array.from(bodyEl.querySelectorAll(":scope > .row"));
      for (const [rowIndex, rowNode] of rowNodes.entries()) {
        const rowRect = rowNode.getBoundingClientRect();
        const cellNodes = Array.from(rowNode.querySelectorAll(":scope > [data-block-index]"));
        if (!cellNodes.length) continue;
        let colCursor = 0;
        const cells = cellNodes.map((node, cellIndex) => {
          const rect = node.getBoundingClientRect();
          const bIdx = Number(node.dataset.blockIndex);
          const block = selected.blocks[bIdx];
          const rawWidth = block ? effectiveWidth(block) : null;
          const widthFrac = parseWidthFraction(rawWidth, bodyWidth);
          const span = Math.max(1, Math.min(gridCols - colCursor, widthToSpan(rawWidth, gridCols, bodyWidth)));
          const cell = {
            blockIndex: bIdx,
            rowIndex,
            cellIndex,
            left: rect.left - bodyRect.left,
            right: rect.right - bodyRect.left,
            top: rect.top - bodyRect.top,
            bottom: rect.bottom - bodyRect.top,
            width: rect.width,
            height: rect.height,
            colStart: colCursor,
            colSpan: span,
            widthFrac,
            repeated: (indexCounts.get(bIdx) || 0) > 1,
          };
          colCursor += span;
          return cell;
        });
        rows.push({
          rowIndex,
          left: rowRect.left - bodyRect.left,
          right: rowRect.right - bodyRect.left,
          top: rowRect.top - bodyRect.top,
          bottom: rowRect.bottom - bodyRect.top,
          width: rowRect.width,
          height: rowRect.height,
          cells,
          usedCols: Math.min(gridCols, colCursor),
          remainingCols: Math.max(0, gridCols - colCursor),
        });
      }
    }

    layout = {
      isCover,
      scale: currentScale(),
      gapPx,
      bodyLeft,
      bodyTop,
      bodyWidth,
      bodyHeight,
      rows,
    };
    return layout;
  }

  function pointerToGrid(clientX, clientY) {
    if (!overlay || !layout) return null;
    const rect = overlay.getBoundingClientRect();
    const scale = layout.scale || 1;
    return {
      x: (clientX - rect.left) / scale,
      y: (clientY - rect.top) / scale,
      inside:
        clientX >= rect.left - 36 &&
        clientX <= rect.right + 36 &&
        clientY >= rect.top - 36 &&
        clientY <= rect.bottom + 48,
    };
  }

  function computeDropTarget(relX, relY, dragState) {
    if (!layout || !selected) return null;
    const { isCover, rows, bodyWidth, gapPx } = layout;
    const blocks = selected.blocks;
    const dragLabel = dragState.mode === "new"
      ? blockLabels[dragState.blockType]
      : dragState.mode === "component"
        ? componentLabel(dragState.component)
        : blockLabels[blocks[dragState.fromIndex]?.type] || "블록";

    if (!rows.length) {
      return {
        kind: "new-row",
        insertIndex: blocks.length,
        rect: { left: 0, top: 4, width: bodyWidth, height: 68 },
        guides: [0, gridCols],
        label: `${dragLabel} · 새 줄 (${formatSpanLabel(gridCols)})`,
      };
    }

    if (isCover) {
      for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        const mid = (row.top + row.bottom) / 2;
        if (relY < mid) {
          const targetIdx = row.cells[0].blockIndex;
          if (dragState.mode === "move" && (targetIdx === dragState.fromIndex || targetIdx === dragState.fromIndex + 1)) {
            return { kind: "noop" };
          }
          return {
            kind: "cover-insert",
            insertIndex: targetIdx,
            lineY: Math.max(0, row.top - 4),
            label: `${dragLabel} · 여기에 배치`,
          };
        }
      }
      const lastRow = rows[rows.length - 1];
      const afterLast = lastRow.cells[lastRow.cells.length - 1].blockIndex + 1;
      if (dragState.mode === "move" && dragState.fromIndex === lastRow.cells[lastRow.cells.length - 1].blockIndex) {
        return { kind: "noop" };
      }
      return {
        kind: "cover-insert",
        insertIndex: Math.min(blocks.length, afterLast),
        lineY: lastRow.bottom + 8,
        label: `${dragLabel} · 맨 아래 배치`,
      };
    }

    const firstRow = rows[0];
    const firstBand = Math.min(16, Math.max(8, firstRow.height * 0.22));
    if (relY < firstRow.top + firstBand) {
      const insertIndex = firstRow.cells[0].blockIndex;
      if (dragState.mode === "move" && dragState.fromIndex === insertIndex && firstRow.cells.length === 1) {
        return { kind: "noop" };
      }
      return {
        kind: "new-row",
        insertIndex,
        lineY: Math.max(0, firstRow.top - 6),
        guides: [0, gridCols],
        label: `${dragLabel} · 맨 위 새 줄 (${formatSpanLabel(gridCols)})`,
      };
    }

    for (let r = 0; r < rows.length; r++) {
      const row = rows[r];
      const nextRow = rows[r + 1];
      const edgeBand = Math.min(16, Math.max(8, row.height * 0.22));

      if (relY >= row.top + edgeBand && relY <= row.bottom - edgeBand) {
        const sameRowMove = dragState.mode === "move" && row.cells.some((c) => c.blockIndex === dragState.fromIndex);
        const otherCells = row.cells.filter((c) => dragState.mode !== "move" || c.blockIndex !== dragState.fromIndex);

        if (sameRowMove && otherCells.length === 0) {
          return { kind: "noop" };
        }

        const lastCell = row.cells[row.cells.length - 1];
        const hasOpenRight = !sameRowMove && row.remainingCols > 0 && relX >= lastCell.right - 6;

        if (hasOpenRight && row.cells.length < Math.min(MAX_ROW_BLOCKS, gridCols)) {
          const openStart = row.usedCols;
          const openSpan = row.remainingCols;
          const snapWidth = spanToWidth(openSpan, gridCols);
          const box = colRangeRect(openStart, openSpan, bodyWidth, gapPx);
          return {
            kind: "row-append",
            insertIndex: lastCell.blockIndex + 1,
            width: snapWidth,
            rect: { left: box.left, top: row.top, width: box.width, height: row.height },
            guides: [openStart, openStart + openSpan],
            label: `${dragLabel} · 빈 칸에 자석 붙이기 · ${formatSpanLabel(openSpan)}`,
          };
        }

        // Dropping left or right of an existing cell in this row
        let targetCell = row.cells[row.cells.length - 1];
        for (const cell of row.cells) {
          if (relX <= cell.right + gapPx * 0.5) {
            targetCell = cell;
            break;
          }
        }
        const side = relX < (targetCell.left + targetCell.right) / 2 ? "left" : "right";
        const cellPosInRow = row.cells.indexOf(targetCell);

        if (sameRowMove) {
          const fromPos = row.cells.findIndex((c) => c.blockIndex === dragState.fromIndex);
          const insertPos = side === "left" ? cellPosInRow : cellPosInRow + 1;
          if (insertPos === fromPos || insertPos === fromPos + 1) {
            return { kind: "noop" };
          }
          const ordered = row.cells.slice();
          const [movedCell] = ordered.splice(fromPos, 1);
          const destPos = fromPos < insertPos ? insertPos - 1 : insertPos;
          ordered.splice(destPos, 0, movedCell);

          let col = 0;
          const slots = ordered.map((c) => {
            const box = colRangeRect(col, c.colSpan, bodyWidth, gapPx);
            const item = {
              active: c === movedCell,
              colStart: col,
              colSpan: c.colSpan,
              rect: { left: box.left, top: row.top, width: box.width, height: row.height },
              label: formatSpanLabel(c.colSpan),
            };
            col += c.colSpan;
            return item;
          });
          const activeSlot = slots.find((s) => s.active);
          return {
            kind: "row-reorder",
            insertIndex: side === "left" ? targetCell.blockIndex : targetCell.blockIndex + 1,
            slots,
            guides: [activeSlot.colStart, activeSlot.colStart + activeSlot.colSpan],
            label: `${dragLabel} · 같은 줄 위치 변경 (${formatSpanLabel(activeSlot.colSpan)})`,
          };
        }

        // Inserting into this row alongside existing cells
        const maxCells = Math.min(MAX_ROW_BLOCKS, gridCols);
        if (otherCells.length < maxCells && !targetCell.repeated) {
          const newCount = otherCells.length + 1;
          const insertPos = side === "left" ? cellPosInRow : cellPosInRow + 1;
          const spans = distributeRowSpans(newCount, gridCols);
          const insertIndex = side === "left" ? targetCell.blockIndex : targetCell.blockIndex + 1;

          const rowWidths = new Map();
          const slots = [];
          let col = 0;
          let existingPtr = 0;
          for (let i = 0; i < newCount; i++) {
            const span = spans[i];
            const box = colRangeRect(col, span, bodyWidth, gapPx);
            const isNewSlot = i === insertPos;
            if (!isNewSlot) {
              const existingCell = otherCells[existingPtr++];
              const existingBlock = blocks[existingCell.blockIndex];
              if (existingBlock) rowWidths.set(existingBlock, spanToWidth(span, gridCols));
            }
            slots.push({
              active: isNewSlot,
              colStart: col,
              colSpan: span,
              rect: { left: box.left, top: row.top, width: box.width, height: row.height },
              label: formatSpanLabel(span),
            });
            col += span;
          }
          const activeSlot = slots.find((s) => s.active);
          return {
            kind: "row-insert",
            insertIndex,
            droppedWidth: spanToWidth(activeSlot.colSpan, gridCols),
            rowWidths,
            slots,
            guides: [activeSlot.colStart, activeSlot.colStart + activeSlot.colSpan],
            label: `${dragLabel} · 같은 줄 ${side === "left" ? "왼쪽" : "오른쪽"} · ${formatSpanLabel(activeSlot.colSpan)}`,
          };
        }
      }

      // Between row r and row r + 1
      if (nextRow) {
        const nextBand = Math.min(16, Math.max(8, nextRow.height * 0.22));
        if (relY < nextRow.top + nextBand) {
          const insertIndex = nextRow.cells[0].blockIndex;
          const lastInPrev = row.cells[row.cells.length - 1].blockIndex;
          if (
            dragState.mode === "move" &&
            ((dragState.fromIndex === lastInPrev && row.cells.length === 1) ||
              (dragState.fromIndex === insertIndex && nextRow.cells.length === 1))
          ) {
            return { kind: "noop" };
          }
          return {
            kind: "new-row",
            insertIndex,
            lineY: (row.bottom + nextRow.top) / 2,
            guides: [0, gridCols],
            label: `${dragLabel} · 새 줄에 배치 (${formatSpanLabel(gridCols)})`,
          };
        }
      }
    }

    // Below the last row
    const lastRow = rows[rows.length - 1];
    const lastBlockIndex = lastRow.cells[lastRow.cells.length - 1].blockIndex;
    if (dragState.mode === "move" && dragState.fromIndex === lastBlockIndex && lastRow.cells.length === 1) {
      return { kind: "noop" };
    }
    const top = lastRow.bottom + 14;
    return {
      kind: "new-row",
      insertIndex: blocks.length,
      rect: { left: 0, top, width: bodyWidth, height: 64 },
      guides: [0, gridCols],
      label: `${dragLabel} · 아래 새 줄 (${formatSpanLabel(gridCols)})`,
    };
  }

  function computeResizeTarget(relX, resizeState, altKey) {
    if (!layout || !selected) return null;
    const { bodyWidth, gapPx } = layout;
    const { row, cellIndex } = resizeState;
    const cell = row.cells[cellIndex];
    const nextCell = row.cells[cellIndex + 1];
    const useSnap = altKey ? !snapEnabled : snapEnabled;

    const normX = Math.min(1, Math.max(0.05, relX / bodyWidth));
    const startCol = cell.colStart;

    if (!useSnap) {
      const startPct = Math.round((cell.left / bodyWidth) * 100);
      const rightPct = Math.max(startPct + 10, Math.min(100, Math.round(normX * 100)));
      const widthPct = rightPct - startPct;
      const widthValue = widthPct >= 99 ? null : `${widthPct}%`;
      const leftPx = (startPct / 100) * bodyWidth;
      const widthPx = (widthPct / 100) * bodyWidth;
      return {
        width: widthValue,
        siblingBlock: null,
        siblingWidth: null,
        guides: [],
        slots: [{
          active: true,
          rect: { left: leftPx, top: cell.top, width: widthPx, height: cell.height },
          label: widthValue || "전체 (100%)",
        }],
        label: `자유 너비 · ${widthValue || "전체 (100%)"}`,
      };
    }

    const snappedRightCol = snapColumn(normX, gridCols, startCol + 1, gridCols);
    const newSpan = snappedRightCol - startCol;

    // Split adjustment with adjacent sibling in the same row
    if (nextCell && nextCell.blockIndex !== cell.blockIndex) {
      const pairEndCol = nextCell.colStart + nextCell.colSpan;
      const pairSpan = cell.colSpan + nextCell.colSpan;
      if (snappedRightCol < pairEndCol) {
        const siblingSpan = pairSpan - newSpan;
        const boxA = colRangeRect(startCol, newSpan, bodyWidth, gapPx);
        const boxB = colRangeRect(startCol + newSpan, siblingSpan, bodyWidth, gapPx);
        return {
          width: spanToWidth(newSpan, gridCols),
          siblingBlock: selected.blocks[nextCell.blockIndex],
          siblingWidth: spanToWidth(siblingSpan, gridCols),
          guides: [startCol + newSpan],
          slots: [
            { active: true, rect: { left: boxA.left, top: cell.top, width: boxA.width, height: cell.height }, label: formatSpanLabel(newSpan) },
            { active: false, rect: { left: boxB.left, top: nextCell.top, width: boxB.width, height: nextCell.height }, label: formatSpanLabel(siblingSpan) },
          ],
          label: `열 비율 · ${spanToWidth(newSpan) || "1"} : ${spanToWidth(siblingSpan) || "1"}`,
        };
      }
      // Dragged past sibling's right edge -> expand and push sibling to next row
      const boxFull = colRangeRect(startCol, newSpan, bodyWidth, gapPx);
      return {
        width: spanToWidth(newSpan, gridCols),
        siblingBlock: null,
        siblingWidth: null,
        guides: [startCol + newSpan],
        slots: [
          { active: true, rect: { left: boxFull.left, top: cell.top, width: boxFull.width, height: cell.height }, label: formatSpanLabel(newSpan) },
        ],
        label: `${formatSpanLabel(newSpan)} · 다음 블록 아래 줄로`,
      };
    }

    // Last or sole cell in row
    const box = colRangeRect(startCol, newSpan, bodyWidth, gapPx);
    return {
      width: spanToWidth(newSpan, gridCols),
      siblingBlock: null,
      siblingWidth: null,
      guides: [startCol + newSpan],
      slots: [
        { active: true, rect: { left: box.left, top: cell.top, width: box.width, height: cell.height }, label: formatSpanLabel(newSpan) },
      ],
      label: `너비 스냅 · ${formatSpanLabel(newSpan)}`,
    };
  }

  function applyDrop(target, dragState) {
    if (!target || target.kind === "noop" || !selected) return;
    if (dragState.mode === "component") {
      mountComponentBlock(dragState.component, target);
      return;
    }
    const blocks = selected.blocks;
    let movedBlock;

    if (dragState.mode === "new") {
      const initialWidth = target.kind === "row-append"
        ? target.width
        : target.kind === "row-insert"
          ? target.droppedWidth
          : null;
      movedBlock = createBlock(dragState.blockType, initialWidth);
      const insertAt = Math.max(0, Math.min(blocks.length, target.insertIndex));
      blocks.splice(insertAt, 0, movedBlock);
    } else {
      const fromIndex = dragState.fromIndex;
      if (fromIndex < 0 || fromIndex >= blocks.length) return;
      [movedBlock] = blocks.splice(fromIndex, 1);
      const dest = fromIndex < target.insertIndex ? target.insertIndex - 1 : target.insertIndex;
      const clamped = Math.max(0, Math.min(blocks.length, dest));
      blocks.splice(clamped, 0, movedBlock);
      if (target.kind === "new-row") {
        movedBlock.edits.width = null;
      } else if (target.kind === "row-append") {
        movedBlock.edits.width = target.width;
      } else if (target.kind === "row-insert") {
        movedBlock.edits.width = target.droppedWidth;
      }
    }

    if (target.rowWidths) {
      for (const [block, widthValue] of target.rowWidths.entries()) {
        block.edits.width = widthValue;
      }
    }

    const newIndex = blocks.indexOf(movedBlock);
    commitLayoutChange(newIndex >= 0 ? newIndex : 0);
  }

  function applyResize(result, resizeState) {
    if (!result || !selected) return;
    const block = selected.blocks[resizeState.blockIndex];
    if (!block) return;
    block.edits.width = result.width;
    if (result.siblingBlock) {
      result.siblingBlock.edits.width = result.siblingWidth;
    }
    commitLayoutChange(resizeState.blockIndex);
  }

  function renderColumns(container) {
    container.replaceChildren();
    if (!layout || layout.isCover || (!gridVisible && !active)) return;
    const scale = layout.scale;
    const width = layout.bodyWidth * scale;
    const colW = width / gridCols;

    const ruler = el("div", "grid-ruler");
    for (let i = 0; i < gridCols; i++) {
      const track = el("div", "grid-col");
      track.style.left = (i * colW) + "px";
      track.style.width = colW + "px";
      if (gridCols === 12 && (i === 3 || i === 4 || i === 6 || i === 8 || i === 9)) {
        track.classList.add("is-major");
      }
      container.append(track);

      const tick = el("span", "grid-tick", String(i + 1));
      tick.style.left = (i * colW) + "px";
      tick.style.width = colW + "px";
      ruler.append(tick);
    }
    container.append(ruler);
  }

  function renderHandles(container) {
    container.replaceChildren();
    if (!layout || !canEditLayout() || active) return;
    const scale = layout.scale;
    const activeBlockIdx = tab === "block" ? blockIndex : -1;

    for (const row of layout.rows) {
      for (const cell of row.cells) {
        const isSelected = cell.blockIndex === activeBlockIdx;
        const isHovered = cell.blockIndex === hoveredBlock;
        if (!isSelected && !isHovered) continue;

        const block = selected.blocks[cell.blockIndex];
        if (!block) continue;

        const box = el("div", "grid-cell-chrome");
        if (isSelected) box.classList.add("is-selected");
        if (isHovered) box.classList.add("is-hovered");
        box.style.left = (cell.left * scale) + "px";
        box.style.top = (cell.top * scale) + "px";
        box.style.width = Math.max(24, cell.width * scale) + "px";
        box.style.height = Math.max(20, cell.height * scale) + "px";

        const pill = el("button", "grid-drag-pill");
        pill.type = "button";
        pill.title = "드래그하여 위치 이동";
        const widthTag = layout.isCover ? "" : " · " + formatWidthValue(effectiveWidth(block));
        const compRef = block.includeName || block.source?.path || "";
        const compMeta = compRef && typeof findComponentMeta === "function"
          ? findComponentMeta("block", block)
          : null;
        const blockTag = compRef
          ? componentLabel(compMeta || compRef)
          : (blockLabels[block.type] || block.type);
        pill.textContent = "⠿ " + blockTag + widthTag;
        pill.addEventListener("pointerdown", (event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.stopPropagation();
          startBlockDrag(cell.blockIndex, event.clientX, event.clientY, true);
        });
        box.append(pill);

        if (!layout.isCover && !cell.repeated) {
          const handle = el("div", "grid-resize-handle");
          handle.title = "드래그하여 자석 그리드 너비 조절 (더블클릭: 전체/채우기)";
          handle.addEventListener("pointerdown", (event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            event.stopPropagation();
            startResize(row, cell.cellIndex, event.clientX, event.clientY);
          });
          handle.addEventListener("dblclick", (event) => {
            event.preventDefault();
            event.stopPropagation();
            const isLast = cell.cellIndex === row.cells.length - 1;
            const targetSpan = isLast ? cell.colSpan + row.remainingCols : gridCols;
            block.edits.width = spanToWidth(targetSpan, gridCols);
            commitLayoutChange(cell.blockIndex);
          });
          box.append(handle);
        }

        container.append(box);
      }
    }
  }

  function renderSnapPreview(container, target) {
    container.replaceChildren();
    if (!layout || !target || target.kind === "noop") return;
    const scale = layout.scale;
    const width = layout.bodyWidth * scale;

    if (target.guides) {
      for (const col of target.guides) {
        const beam = el("div", "grid-snap-beam");
        beam.style.left = ((col / gridCols) * width) + "px";
        container.append(beam);
      }
    }

    if (target.lineY !== undefined) {
      const line = el("div", "grid-snap-line");
      line.style.top = (target.lineY * scale) + "px";
      container.append(line);
      if (target.label) {
        const badge = el("span", "grid-snap-badge", target.label);
        badge.style.left = "8px";
        badge.style.top = Math.max(4, target.lineY * scale - 24) + "px";
        container.append(badge);
      }
    }

    if (target.rect) {
      const slot = el("div", "grid-snap-slot is-active");
      slot.style.left = (target.rect.left * scale) + "px";
      slot.style.top = (target.rect.top * scale) + "px";
      slot.style.width = Math.max(20, target.rect.width * scale) + "px";
      slot.style.height = Math.max(24, target.rect.height * scale) + "px";
      if (target.label) slot.append(el("span", "grid-snap-badge", target.label));
      container.append(slot);
    }

    if (target.slots) {
      for (const item of target.slots) {
        const slot = el("div", "grid-snap-slot" + (item.active ? " is-active" : " is-sibling"));
        slot.style.left = (item.rect.left * scale) + "px";
        slot.style.top = (item.rect.top * scale) + "px";
        slot.style.width = Math.max(20, item.rect.width * scale) + "px";
        slot.style.height = Math.max(24, item.rect.height * scale) + "px";
        if (item.active && target.label) {
          slot.append(el("span", "grid-snap-badge", target.label));
        } else if (item.label) {
          slot.append(el("span", "grid-snap-sub", item.label));
        }
        container.append(slot);
      }
    }
  }

  function renderOverlay() {
    if (!overlay) return;
    if (!layout || !selected || paper.hidden) {
      overlay.hidden = true;
      return;
    }
    overlay.hidden = false;
    const scale = layout.scale;
    overlay.style.left = (layout.bodyLeft * scale) + "px";
    overlay.style.top = (layout.bodyTop * scale) + "px";
    overlay.style.width = (layout.bodyWidth * scale) + "px";
    overlay.style.height = (layout.bodyHeight * scale) + "px";
    overlay.classList.toggle("is-grid-visible", gridVisible || Boolean(active));
    overlay.classList.toggle("is-active", Boolean(active));

    renderColumns(overlay.querySelector(".grid-columns"));
    renderHandles(overlay.querySelector(".grid-handles"));

    if (!active) {
      overlay.querySelector(".grid-snap-layer").replaceChildren();
    }
  }

  function updateGhost(clientX, clientY, label, icon) {
    if (!ghost) return;
    ghost.hidden = false;
    ghost.textContent = (icon ? icon + " " : "⠿ ") + label;
    ghost.style.left = (clientX + 14) + "px";
    ghost.style.top = (clientY + 14) + "px";
  }

  function hideGhost() {
    if (ghost) ghost.hidden = true;
  }

  function stopAutoScroll() {
    if (scrollFrame) {
      cancelAnimationFrame(scrollFrame);
      scrollFrame = 0;
    }
  }

  function maybeAutoScroll(clientY) {
    stopAutoScroll();
    const rect = canvas.getBoundingClientRect();
    const edge = 46;
    let delta = 0;
    if (clientY < rect.top + edge) delta = -10;
    else if (clientY > rect.bottom - edge) delta = 10;
    if (!delta) return;
    const step = () => {
      if (!active) return;
      canvas.scrollTop += delta;
      scrollFrame = requestAnimationFrame(step);
    };
    scrollFrame = requestAnimationFrame(step);
  }

  function beginActive(nextActive, clientX, clientY) {
    if (!measurePageLayout()) return;
    active = nextActive;
    document.body.classList.add("is-grid-dragging");
    if (active.kind === "resize") {
      document.body.classList.add("is-grid-resizing");
    } else {
      updateGhost(clientX, clientY, active.label, active.icon);
    }
    renderOverlay();
    handlePointerMove(clientX, clientY, false);
  }

  function startPaletteDrag(blockType, startX, startY) {
    if (!canEditLayout()) return;
    let started = false;
    const onMove = (event) => {
      if (!started && Math.hypot(event.clientX - startX, event.clientY - startY) >= DRAG_THRESHOLD) {
        started = true;
        beginActive({
          kind: "drop",
          mode: "new",
          blockType,
          label: blockLabels[blockType] || blockType,
          icon: blockIcons[blockType] || "+",
          target: null,
        }, event.clientX, event.clientY);
      }
      if (started) {
        handlePointerMove(event.clientX, event.clientY, event.altKey);
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) {
        finishActive(true);
      } else {
        // Simple click on palette chip adds block right away
        const blocks = selected.blocks;
        const block = createBlock(blockType, null);
        const offset = blocks.length ? blockIndex + 1 : 0;
        blocks.splice(offset, 0, block);
        commitLayoutChange(offset);
      }
    };
    const onCancel = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) finishActive(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
  }

  function startBlockDrag(fromIndex, startX, startY, immediate = false) {
    if (!canEditLayout() || !selected?.blocks[fromIndex]) return;
    const block = selected.blocks[fromIndex];
    const startNow = (cx, cy) => {
      beginActive({
        kind: "drop",
        mode: "move",
        fromIndex,
        label: blockLabels[block.type] || block.type,
        icon: blockIcons[block.type] || "⠿",
        target: null,
      }, cx, cy);
    };
    let started = immediate;
    if (immediate) startNow(startX, startY);

    const onMove = (event) => {
      if (!started && Math.hypot(event.clientX - startX, event.clientY - startY) >= DRAG_THRESHOLD) {
        started = true;
        startNow(event.clientX, event.clientY);
      }
      if (started) handlePointerMove(event.clientX, event.clientY, event.altKey);
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) finishActive(true);
    };
    const onCancel = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) finishActive(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
  }

  function startResize(row, cellIndex, startX, startY) {
    if (!canEditLayout()) return;
    const cell = row.cells[cellIndex];
    beginActive({
      kind: "resize",
      row,
      cellIndex,
      blockIndex: cell.blockIndex,
      target: null,
    }, startX, startY);

    const onMove = (event) => handlePointerMove(event.clientX, event.clientY, event.altKey);
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      finishActive(true);
    };
    const onCancel = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      finishActive(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
  }

  function handlePointerMove(clientX, clientY, altKey) {
    if (!active || !layout) return;
    if (active.kind === "drop") {
      updateGhost(clientX, clientY, active.label, active.icon);
    }
    maybeAutoScroll(clientY);
    const pos = pointerToGrid(clientX, clientY);
    const snapLayer = overlay.querySelector(".grid-snap-layer");
    if (!pos || (active.kind === "drop" && !pos.inside)) {
      active.target = null;
      snapLayer.replaceChildren();
      return;
    }
    if (active.kind === "drop") {
      active.target = computeDropTarget(pos.x, pos.y, active);
      renderSnapPreview(snapLayer, active.target);
    } else if (active.kind === "resize") {
      active.target = computeResizeTarget(pos.x, active, altKey);
      renderSnapPreview(snapLayer, active.target);
    }
  }

  function finishActive(commit) {
    stopAutoScroll();
    hideGhost();
    document.body.classList.remove("is-grid-dragging", "is-grid-resizing");
    const completed = active;
    active = null;
    suppressClickUntil = Date.now() + 180;
    if (commit && completed?.target) {
      if (completed.kind === "drop") applyDrop(completed.target, completed);
      else if (completed.kind === "resize") applyResize(completed.target, completed);
    }
    renderOverlay();
  }

  function attachFrame(doc) {
    if (!doc) return;
    doc.addEventListener("pointermove", (event) => {
      if (active) return;
      if (pendingIframeDrag) {
        const dx = event.clientX - pendingIframeDrag.frameX;
        const dy = event.clientY - pendingIframeDrag.frameY;
        const scale = currentScale();
        if (Math.hypot(dx * scale, dy * scale) >= DRAG_THRESHOLD) {
          const { blockIndex: fromIndex } = pendingIframeDrag;
          pendingIframeDrag = null;
          doc.getSelection()?.removeAllRanges();
          const frameRect = frame.getBoundingClientRect();
          const parentX = frameRect.left + event.clientX * scale;
          const parentY = frameRect.top + event.clientY * scale;
          startBlockDrag(fromIndex, parentX, parentY, true);
        }
        return;
      }
      const cell = event.target.closest?.("[data-block-index]");
      const next = cell ? Number(cell.dataset.blockIndex) : null;
      if (next !== hoveredBlock) {
        hoveredBlock = next;
        renderHandles(overlay.querySelector(".grid-handles"));
      }
    });

    doc.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !canEditLayout() || !isPreviewCurrent()) return;
      if (event.target.closest?.("a")) return;
      const cell = event.target.closest?.("[data-block-index]");
      if (!cell) return;
      const idx = Number(cell.dataset.blockIndex);
      if (!selected?.blocks[idx]) return;
      pendingIframeDrag = { blockIndex: idx, frameX: event.clientX, frameY: event.clientY };
    });

    const clearPending = () => { pendingIframeDrag = null; };
    doc.addEventListener("pointerup", clearPending);
    doc.addEventListener("pointercancel", clearPending);
  }

  function startComponentDrag(comp, startX, startY) {
    if (!canEditLayout()) return;
    let started = false;
    const onMove = (event) => {
      if (!started && Math.hypot(event.clientX - startX, event.clientY - startY) >= DRAG_THRESHOLD) {
        started = true;
        const label = componentLabel(comp);
        beginActive({
          kind: "drop",
          mode: "component",
          component: comp,
          label,
          icon: blockIcons[comp.blockType] || "❖",
          target: null,
        }, event.clientX, event.clientY);
      }
      if (started) {
        handlePointerMove(event.clientX, event.clientY, event.altKey);
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) {
        finishActive(true);
      } else {
        mountComponentBlock(comp, null);
      }
    };
    const onCancel = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      if (started) finishActive(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
  }

  function renderComponentPalette() {
    if (!componentPalette) return;
    const blockComponents = (state?.components || []).filter((comp) => comp.kind === "block");
    const enabled = Boolean(selected) && includeTrail.at(-1)?.kind !== "block" && blockComponents.length > 0;
    componentPalette.hidden = !enabled;
    const items = componentPalette.querySelector(".palette-items");
    if (!items) return;
    const sig = blockComponents
      .map((c) => `${c.path}:${componentLabel(c)}:${(c.props || []).join(",")}`)
      .join("\n");
    if (sig === lastComponentSig) return;
    lastComponentSig = sig;
    items.replaceChildren();
    for (const comp of blockComponents) {
      const label = componentLabel(comp);
      const icon = blockIcons[comp.blockType] || "❖";
      const chip = el("button", "palette-chip component-chip");
      chip.type = "button";
      chip.dataset.componentPath = comp.path;
      const propHint = comp.props?.length ? `props: ${comp.props.join(", ")}` : "props 없음";
      chip.title = `${label} (${comp.path} · ${propHint}) · 페이지 그리드로 드래그하거나 클릭해 추가`;
      chip.append(el("span", "palette-icon component-icon", icon), el("span", "", label));
      chip.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        startComponentDrag(comp, event.clientX, event.clientY);
      });
      chip.addEventListener("keydown", (event) => {
        if ((event.key === "Enter" || event.key === " ") && canEditLayout()) {
          event.preventDefault();
          mountComponentBlock(comp, null);
        }
      });
      items.append(chip);
    }
  }

  function renderPalette() {
    if (!palette) return;
    const enabled = Boolean(selected) && includeTrail.at(-1)?.kind !== "block";
    palette.hidden = !enabled;
    const items = palette.querySelector(".palette-items");
    if (items && !items.childElementCount) {
      for (const [kind, label] of Object.entries(blockLabels)) {
        const chip = el("button", "palette-chip");
        chip.type = "button";
        chip.dataset.blockType = kind;
        chip.title = `${label} 블록을 페이지 그리드로 드래그하거나 클릭해 추가`;
        chip.append(el("span", "palette-icon", blockIcons[kind] || "+"), el("span", "", label));
        chip.addEventListener("pointerdown", (event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          startPaletteDrag(kind, event.clientX, event.clientY);
        });
        chip.addEventListener("keydown", (event) => {
          if ((event.key === "Enter" || event.key === " ") && canEditLayout()) {
            event.preventDefault();
            const blocks = selected.blocks;
            const block = createBlock(kind, null);
            const offset = blocks.length ? blockIndex + 1 : 0;
            blocks.splice(offset, 0, block);
            commitLayoutChange(offset);
          }
        });
        items.append(chip);
      }
    }
    renderComponentPalette();
  }

  function init() {
    overlay = byId("grid-overlay");
    palette = byId("block-palette");
    componentPalette = byId("component-palette");
    ghost = el("div", "drag-ghost");
    ghost.hidden = true;
    document.body.append(ghost);

    const gridToggle = byId("toggle-grid");
    const snapToggle = byId("toggle-snap");
    const colsSelect = byId("grid-cols");

    if (gridToggle) {
      gridToggle.setAttribute("aria-pressed", String(gridVisible));
      gridToggle.addEventListener("click", () => {
        gridVisible = !gridVisible;
        gridToggle.setAttribute("aria-pressed", String(gridVisible));
        renderOverlay();
      });
    }
    if (snapToggle) {
      snapToggle.setAttribute("aria-pressed", String(snapEnabled));
      snapToggle.addEventListener("click", () => {
        snapEnabled = !snapEnabled;
        snapToggle.setAttribute("aria-pressed", String(snapEnabled));
      });
    }
    if (colsSelect) {
      colsSelect.value = String(gridCols);
      colsSelect.addEventListener("change", () => {
        gridCols = Number(colsSelect.value) || 12;
        sync();
      });
    }

    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && active) {
        event.preventDefault();
        finishActive(false);
      }
    });

    paper.addEventListener("mouseleave", () => {
      if (!active && hoveredBlock !== null) {
        hoveredBlock = null;
        if (overlay) renderHandles(overlay.querySelector(".grid-handles"));
      }
    });
  }

  function sync() {
    renderPalette();
    measurePageLayout();
    renderOverlay();
  }

  function shouldSuppressClick() {
    return Date.now() < suppressClickUntil;
  }

  return {
    init,
    sync,
    attachFrame,
    shouldSuppressClick,
    // Pure helpers exposed for testing
    spanToWidth,
    parseWidthFraction,
    widthToSpan,
    snapColumn,
    distributeRowSpans,
    computeDropTarget,
    computeResizeTarget,
    getState: () => ({ gridVisible, snapEnabled, gridCols, layout }),
  };
})();

window.ReportKitGrid = gridDnd;
