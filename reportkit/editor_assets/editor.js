"use strict";

const byId = (id) => document.getElementById(id);
const frame = byId("preview-frame");
const canvas = byId("preview-canvas");
const paper = byId("paper");
const inspector = byId("inspector");
const language = byId("language");
const profile = byId("profile");
const instance = byId("instance");
const save = byId("save");
const reportTitle = byId("report-title");
const saveDialog = byId("save-dialog");
const includeDialog = byId("include-dialog");
const includePath = byId("include-path");
const componentDialog = byId("component-dialog");
const customHeaders = new Map();
const usedPageIds = new Set();
const collapsedPages = new Set();
const blockLabels = {
  heading: "제목", text: "텍스트", metrics: "지표", table: "표",
  chart: "차트", image: "이미지", kv: "항목 목록", spacer: "빈 공간", divider: "구분선", link: "하이퍼링크", flex: "플렉스",
};

let state;
let selected;
let tab = "page";
let blockIndex = 0;
let previewPages = [];
let previewVersion = 0;
let frameVersion = 0;
let appliedVersion = 0;
let editVersion = 0;
let savedVersion = 0;
let previewTimer;
let saving = false;
let newReport = false;
let nextPage = 1;
let includeKind;
let includeGroup = 0;
let background;
let includeTrail = [];
let componentSaveTarget = null;
let rawReportTitle = "";
let reportTitleDirty = false;
let resolvedTitle = "";
let resolvedPageTitles = {};
let resolvedPageSubtitles = {};
let resolvedComponentLabels = {};

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function options(select, items) {
  select.replaceChildren(...items.map(([value, text]) => new Option(text, value)));
}

function status(message, details = "", error = false) {
  byId("status").textContent = message;
  byId("status").parentElement.dataset.error = String(error);
  byId("details").hidden = !details;
  byId("details").open = error;
  byId("detail-text").textContent = details;
}

async function request(route, payload) {
  const response = await fetch(route, payload === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function itemButton(index, title, subtitle, current, action, drillDown) {
  const button = el("button", "item");
  button.type = "button";
  button.dataset.editIndex = String(index);
  button.setAttribute("aria-current", String(current));
  const text = el("span", "", title);
  if (subtitle) text.append(el("small", "", subtitle));
  button.append(el("span", "number", String(index + 1)), text);
  button.addEventListener("click", action);
  if (drillDown) {
    button.title = "더블클릭하여 편집 화면 열기";
    button.addEventListener("dblclick", drillDown);
  }
  return button;
}

function highlightItem(list, selectedIndex) {
  for (const node of list.children) {
    const target = node.matches?.("[data-edit-index]") ? node : node.querySelector?.("[data-edit-index]");
    if (target) {
      target.setAttribute("aria-current", String(Number(target.dataset.editIndex) === selectedIndex));
    }
  }
}

function pageParent(page) {
  if (!page) return null;
  const raw = Object.hasOwn(page.edits, "parent") ? page.edits.parent : (page.parent ?? null);
  return raw || null;
}

function pageDepth(page, pages = state.pages) {
  const byPageId = new Map(pages.map((item) => [item.id, item]));
  const visited = new Set([page.id]);
  let depth = 0;
  let cur = pageParent(page);
  while (cur && !visited.has(cur)) {
    const parent = byPageId.get(cur);
    if (!parent) break;
    visited.add(cur);
    depth += 1;
    cur = pageParent(parent);
  }
  return depth;
}

function pageDescendants(pageId, pages = state.pages) {
  const descendants = new Set();
  const queue = [pageId];
  while (queue.length) {
    const currentId = queue.shift();
    for (const item of pages) {
      if (item.id !== pageId && !descendants.has(item.id) && pageParent(item) === currentId) {
        descendants.add(item.id);
        queue.push(item.id);
      }
    }
  }
  return descendants;
}

function subtreeEndIndex(page, pages = state.pages) {
  const start = pages.indexOf(page);
  if (start < 0) return pages.length;
  const descendants = pageDescendants(page.id, pages);
  let idx = start + 1;
  while (idx < pages.length && descendants.has(pages[idx].id)) {
    idx += 1;
  }
  return idx;
}

function isPageCollapsedHidden(page, pages = state.pages) {
  const byPageId = new Map(pages.map((item) => [item.id, item]));
  const visited = new Set([page.id]);
  let cur = pageParent(page);
  while (cur && !visited.has(cur)) {
    if (collapsedPages.has(cur)) return true;
    const parent = byPageId.get(cur);
    if (!parent) break;
    visited.add(cur);
    cur = pageParent(parent);
  }
  return false;
}

function updateSubpageButton() {
  const btn = byId("add-subpage");
  if (btn) btn.disabled = !selected;
}

function pageValue(key) {
  return Object.hasOwn(selected.edits, key) ? selected.edits[key] : selected[key];
}

function blockValue(key) {
  const block = selected.blocks[blockIndex];
  return Object.hasOwn(block.edits, key) ? block.edits[key] : block[key];
}

function displayPageTitle(page) {
  if (!page) return "";
  if (Object.hasOwn(page.edits, "title")) {
    const edited = page.edits.title ?? "";
    if (!String(edited).includes("{{")) return edited;
  }
  const resolved = resolvedPageTitles[page.id];
  if (resolved) return resolved;
  return page.edits.title ?? page.title ?? page.id;
}

function displayComponentLabel(comp) {
  if (!comp) return "";
  if (typeof comp === "string") {
    const matched = (state?.components || []).find((c) => c.path === comp || c.name === comp);
    if (matched) return displayComponentLabel(matched);
    const cleaned = comp.split(/[\\/]/).pop().replace(/\.(?:ya?ml)$/i, "").replace(/[_-]+/g, " ").trim();
    return resolvedComponentLabels[comp] || cleaned || comp;
  }
  return resolvedComponentLabels[comp.path] || comp.label || comp.name || "";
}

function syncReportTitleInput() {
  if (!reportTitleDirty) {
    reportTitle.value = resolvedTitle || rawReportTitle;
  }
  reportTitle.title = rawReportTitle.includes("{{") ? "템플릿: " + rawReportTitle : "";
}

function syncResolvedHint(fieldEl, rawVal, resolvedVal) {
  const hintEl = fieldEl?.querySelector("[data-resolved-hint]");
  if (!hintEl) return;
  const show = typeof rawVal === "string" && rawVal.includes("{{") && Boolean(resolvedVal) && resolvedVal !== rawVal;
  hintEl.textContent = show ? "표시: " + resolvedVal : "";
  hintEl.hidden = !show;
}

function syncResolvedInspectorHints() {
  if (tab === "page" && selected) {
    const titleHint = inspector.querySelector('[data-resolved-hint="title"]');
    if (titleHint) {
      syncResolvedHint(titleHint.parentElement, pageValue("title"), resolvedPageTitles[selected.id]);
    }
    const subtitleHint = inspector.querySelector('[data-resolved-hint="subtitle"]');
    if (subtitleHint) {
      syncResolvedHint(subtitleHint.parentElement, pageValue("subtitle"), resolvedPageSubtitles[selected.id]);
    }
    const parentSelect = inspector.querySelector('select[data-parent-page-select="true"]');
    if (parentSelect) {
      const byIdMap = new Map(state.pages.map((item) => [item.id, item]));
      for (const opt of parentSelect.options) {
        if (!opt.value) continue;
        const item = byIdMap.get(opt.value);
        if (item) {
          const depth = pageDepth(item);
          const prefix = depth > 0 ? "— ".repeat(depth) : "";
          opt.textContent = prefix + displayPageTitle(item);
        }
      }
    }
  } else if (tab === "block") {
    const bannerTag = inspector.querySelector(".component-banner-tag[data-component-ref]");
    if (bannerTag) {
      const ref = bannerTag.dataset.componentRef;
      const block = selected?.blocks?.[blockIndex];
      const compMeta = block ? findComponentMeta("block", block) : null;
      bannerTag.textContent = "❖ " + displayComponentLabel(compMeta || ref);
    }
    const targetSelect = inspector.querySelector('select[data-target-page-select="true"]');
    if (targetSelect) {
      const byIdMap = new Map(state.pages.map((item) => [item.id, item]));
      for (const opt of targetSelect.options) {
        if (!opt.value.startsWith("#")) continue;
        const item = byIdMap.get(opt.value.slice(1));
        if (item) opt.textContent = displayPageTitle(item);
      }
    }
  }
}

function payload() {
  const edits = Object.fromEntries(state.pages.map((page) => [page.id, {
    fields: page.edits,
    blocks: Object.fromEntries(page.blocks.map((block, index) => [index, block.edits])),
  }]));
  return {
    new: newReport, title: rawReportTitle, edits, background,
    structure: state.pages.map((page) => ({
      id: page.id, include: page.include, blocks: page.blocks.map((block) => block.source),
    })),
    lang: language.value, profile: profile.value || null,
  };
}

function updateSave() {
  save.disabled = saving || editVersion === savedVersion || !state.pages.length;
  byId("export-report").disabled = !state.pages.length || !state.formats;
  byId("open-proof").disabled = byId("export-report").disabled;
}

function createBlock(kind, initialWidth = null) {
  const block = { ...structuredClone(state.blocks[kind]), type: kind, source: kind, edits: {} };
  if (kind === "link") block.edits.target = "#" + selected.id;
  if (initialWidth !== null && initialWidth !== undefined) block.edits.width = initialWidth;
  return block;
}

function isPreviewCurrent() {
  return appliedVersion === previewVersion;
}

function commitLayoutChange(nextBlockIndex) {
  tab = "block";
  blockIndex = Math.max(0, Math.min(selected.blocks.length - 1, nextBlockIndex));
  renderInspector();
  highlightBlock();
  editVersion += 1;
  updateSave();
  schedulePreview(0);
}

function changed() {
  editVersion += 1;
  updateSave();
  schedulePreview();
}

function setPage(key, value) {
  selected.edits[key] = value;
  changed();
}

function setBlock(key, value) {
  selected.blocks[blockIndex].edits[key] = value;
  changed();
}

function listPages() {
  const pages = visiblePages();
  byId("page-count").textContent = String(pages.length);
  const pageIds = new Set(pages.map((item) => item.id));
  const parentIdsWithChildren = new Set();
  for (const page of pages) {
    const pid = pageParent(page);
    if (pid && pageIds.has(pid)) parentIdsWithChildren.add(pid);
  }
  const hasTree = parentIdsWithChildren.size > 0 && !includeTrail.length;
  const rows = [];
  for (const [visibleIndex, page] of pages.entries()) {
    if (!includeTrail.length && isPageCollapsedHidden(page, pages)) continue;
    const depth = includeTrail.length ? 0 : pageDepth(page, pages);
    const hasChildren = !includeTrail.length && parentIdsWithChildren.has(page.id);
    const title = displayPageTitle(page);
    const info = [title && title !== page.id ? page.id : "", page.includeName].filter(Boolean).join(" · ");

    const row = el("div", "page-tree-row" + (depth > 0 ? " is-child" : ""));
    row.style.setProperty("--depth", String(depth));
    if (hasTree) {
      if (hasChildren) {
        const collapsed = collapsedPages.has(page.id);
        const toggle = el("button", "tree-toggle", collapsed ? "▸" : "▾");
        toggle.type = "button";
        toggle.setAttribute("aria-expanded", String(!collapsed));
        toggle.setAttribute("aria-label", (title || page.id) + (collapsed ? " 하위 페이지 펼치기" : " 하위 페이지 접기"));
        toggle.addEventListener("click", (event) => {
          event.stopPropagation();
          if (collapsedPages.has(page.id)) collapsedPages.delete(page.id);
          else collapsedPages.add(page.id);
          listPages();
        });
        row.append(toggle);
      } else {
        row.append(el("span", "tree-toggle-spacer"));
      }
    }

    const button = itemButton(visibleIndex, title || page.id, info, page === selected, () => selectPage(page),
      page.includePath ? () => editIncluded(page) : null);
    if (depth > 0) {
      const branch = el("span", "tree-branch", "└");
      branch.setAttribute("aria-hidden", "true");
      button.prepend(branch);
      const labelSpan = button.querySelector("span:not(.number):not(.tree-branch)");
      if (labelSpan) {
        const badge = el("span", "tree-child-badge", "하위");
        const small = labelSpan.querySelector("small");
        if (small) labelSpan.insertBefore(badge, small);
        else labelSpan.append(badge);
      }
    }
    row.append(button);
    rows.push(row);
  }
  byId("page-list").replaceChildren(...rows);
  updateSubpageButton();
}

function action(label, run, className = "") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", run);
  return button;
}

function visiblePages() {
  const scope = includeTrail.at(-1);
  if (!scope) return state.pages;
  if (scope.kind === "block") return [scope.page];
  return state.pages.filter((page) => page.includePath === scope.path);
}

function blockInScope(block, scope) {
  return scope?.kind !== "block" || (scope.path ? block?.includePath === scope.path : block === scope.block);
}

function renderIncludeNavigation() {
  const navigation = byId("include-navigation");
  const scope = includeTrail.at(-1);
  navigation.hidden = !scope;
  byId("page-tools").hidden = Boolean(scope);
  byId("report-tab").hidden = Boolean(scope);
  byId("page-tab").hidden = scope?.kind === "block";
  byId("pages-title").textContent = scope?.kind === "page" ? "포함 페이지" : "페이지";
  byId("properties-title").textContent = scope?.kind === "block" ? blockLabels[scope.block.type] + " 블록 속성" : "속성";
  if (!scope) return;
  navigation.replaceChildren(action("보고서 전체", () => leaveIncluded(0)));
  for (const [index, crumb] of includeTrail.entries()) {
    const separator = el("span", "breadcrumb-divider", "›");
    separator.setAttribute("aria-hidden", "true");
    navigation.append(separator);
    if (crumb === scope) {
      const current = el("span", "", crumb.name);
      current.setAttribute("aria-current", "page");
      navigation.append(current);
    } else {
      navigation.append(action(crumb.name, () => leaveIncluded(index + 1)));
    }
  }
}

function refreshIncludeView() {
  renderIncludeNavigation();
  listPages();
  renderInspector();
  showInstances();
  gridDnd.sync();
}

function editIncluded(page, index = null) {
  const block = page.blocks[index];
  if (!page.includePath && !block) return;
  includeTrail = [];
  if (page.includePath) includeTrail.push({ kind: "page", path: page.includePath, name: page.includeName });
  if (block) {
    includeTrail.push({
      kind: "block", path: block.includePath, name: block.includeName || blockLabels[block.type] + " 블록",
      page, block,
    });
  }
  selected = page;
  tab = block ? "block" : "page";
  blockIndex = block ? index : 0;
  refreshIncludeView();
}

function leaveIncluded(depth) {
  includeTrail.length = depth;
  refreshIncludeView();
}

function rootAncestor(page, pages = state.pages) {
  const byPageId = new Map(pages.map((item) => [item.id, item]));
  const visited = new Set([page.id]);
  let current = page;
  while (true) {
    const pid = pageParent(current);
    if (!pid || visited.has(pid)) break;
    const parent = byPageId.get(pid);
    if (!parent) break;
    visited.add(pid);
    current = parent;
  }
  return current;
}

function addPage(layout = "default", parentPage = null) {
  let id;
  do {
    id = "page-" + nextPage++;
  } while (usedPageIds.has(id));
  usedPageIds.add(id);
  const page = {
    id,
    blocks: [],
    edits: {
      layout,
      title: layout === "toc" ? "목차" : "페이지 " + (state.pages.length + 1),
      ...(parentPage ? { parent: parentPage.id } : {}),
    },
  };
  let insertAt = 0;
  if (parentPage) {
    collapsedPages.delete(parentPage.id);
    insertAt = subtreeEndIndex(parentPage);
  } else if (selected) {
    insertAt = subtreeEndIndex(rootAncestor(selected));
  }
  state.pages.splice(insertAt, 0, page);
  tab = "page";
  selectPage(page);
  listPages();
  changed();
}

function findPrevSiblingSubtreeStart(page) {
  const idx = state.pages.indexOf(page);
  if (idx <= 0) return -1;
  const myParent = pageParent(page);
  for (let i = idx - 1; i >= 0; i -= 1) {
    const candidate = state.pages[i];
    if (myParent && candidate.id === myParent) return -1;
    if (pageParent(candidate) === myParent && subtreeEndIndex(candidate) === idx) {
      return i;
    }
  }
  return -1;
}

function findNextSiblingSubtreeEnd(page) {
  const myEnd = subtreeEndIndex(page);
  if (myEnd >= state.pages.length) return -1;
  const myParent = pageParent(page);
  const next = state.pages[myEnd];
  if (pageParent(next) !== myParent && myParent) return -1;
  if (!myParent && pageParent(next)) return -1;
  return subtreeEndIndex(next);
}

function deletePageFromTree(page) {
  const idx = state.pages.indexOf(page);
  if (idx < 0) return;
  const nextParent = pageParent(page) || null;
  for (const item of state.pages) {
    if (pageParent(item) === page.id) {
      item.edits.parent = nextParent;
    }
  }
  collapsedPages.delete(page.id);
  state.pages.splice(idx, 1);
  selectPage(state.pages[Math.min(idx, state.pages.length - 1)]);
  listPages();
  changed();
}

function pageOrderControls(page) {
  const bar = el("div", "row-actions");
  const idx = state.pages.indexOf(page);
  const prevStart = findPrevSiblingSubtreeStart(page);
  const nextEnd = findNextSiblingSubtreeEnd(page);

  const up = action("위로", () => {
    if (prevStart < 0) return;
    const end = subtreeEndIndex(page);
    const block = state.pages.splice(idx, end - idx);
    state.pages.splice(prevStart, 0, ...block);
    renderInspector();
    listPages();
    changed();
  });
  const down = action("아래로", () => {
    if (nextEnd < 0) return;
    const myEnd = subtreeEndIndex(page);
    const nextLen = nextEnd - myEnd;
    const block = state.pages.splice(idx, myEnd - idx);
    state.pages.splice(idx + nextLen, 0, ...block);
    renderInspector();
    listPages();
    changed();
  });
  up.setAttribute("aria-label", "페이지 위로 이동");
  down.setAttribute("aria-label", "페이지 아래로 이동");
  up.disabled = prevStart < 0;
  down.disabled = nextEnd < 0;

  const remove = action("삭제", () => {
    if (!window.confirm("페이지를 삭제할까요?")) return;
    deletePageFromTree(page);
  }, "remove");
  remove.setAttribute("aria-label", "페이지 삭제");
  bar.append(up, down, remove);
  return bar;
}

function reparentPage(page, nextParentId) {
  const normalized = nextParentId || null;
  const oldParentId = pageParent(page);
  if (normalized === oldParentId) return;
  const oldRoot = oldParentId ? rootAncestor(page) : null;
  page.edits.parent = normalized;

  const start = state.pages.indexOf(page);
  const end = subtreeEndIndex(page);
  const subtree = state.pages.splice(start, end - start);

  if (normalized) {
    const newParent = state.pages.find((item) => item.id === normalized);
    if (newParent) {
      collapsedPages.delete(newParent.id);
      state.pages.splice(subtreeEndIndex(newParent), 0, ...subtree);
    } else {
      state.pages.splice(start, 0, ...subtree);
    }
  } else if (oldRoot && state.pages.includes(oldRoot)) {
    state.pages.splice(subtreeEndIndex(oldRoot), 0, ...subtree);
  } else {
    state.pages.splice(start, 0, ...subtree);
  }
  renderInspector();
  listPages();
  changed();
}

function orderControls(items, index, name, afterChange) {
  const bar = el("div", "row-actions");
  const move = (step) => {
    const target = index + step;
    [items[target], items[index]] = [items[index], items[target]];
    afterChange(target, false);
  };
  const up = action("위로", () => move(-1));
  const down = action("아래로", () => move(1));
  up.setAttribute("aria-label", name + " 위로 이동");
  down.setAttribute("aria-label", name + " 아래로 이동");
  up.disabled = index <= 0;
  down.disabled = index >= items.length - 1;
  const remove = action("삭제", () => {
    if (!window.confirm(name + "를 삭제할까요?")) return;
    items.splice(index, 1);
    afterChange(Math.min(index, items.length - 1), true);
  }, "remove");
  remove.setAttribute("aria-label", name + " 삭제");
  bar.append(up, down, remove);
  return bar;
}

function selectPage(page, previewId = "") {
  const exitScope = includeTrail.length && !visiblePages().includes(page);
  if (exitScope) includeTrail = [];
  if (page !== selected) {
    selected = page;
    blockIndex = 0;
    renderInspector();
    if (exitScope) {
      renderIncludeNavigation();
      listPages();
    } else {
      highlightItem(byId("page-list"), visiblePages().indexOf(page));
      updateSubpageButton();
    }
    gridDnd.sync();
  } else {
    updateSubpageButton();
  }
  showInstances(previewId);
  canvas.scrollTop = 0;
}

function field(label, value, onInput, attrs = {}) {
  const wrapper = el("label", "", label);
  const input = el(attrs.multiline ? "textarea" : "input");
  for (const [key, setting] of Object.entries(attrs)) {
    if (key !== "multiline") input.setAttribute(key, setting);
  }
  input.value = value ?? "";
  input.addEventListener("input", () => onInput(input));
  wrapper.append(input);
  return wrapper;
}

function selectField(label, items, value, onChange) {
  const wrapper = el("label", "", label);
  const input = el("select");
  options(input, items);
  input.value = value;
  input.addEventListener("change", () => onChange(input.value));
  wrapper.append(input);
  return wrapper;
}

function group(title) {
  const section = el("section", "field-group");
  section.append(el("h3", "", title));
  return section;
}

function asBackground(value) {
  return typeof value === "string" ? { image: value } : { ...(value || {}) };
}

function backgroundFields(raw, isPage, update) {
  const section = group("배경 · 워터마크");
  const modes = isPage
    ? [["inherit", "문서 배경 상속"], ["custom", "페이지 배경 지정"], ["off", "배경 끄기"]]
    : [["off", "배경 없음"], ["custom", "문서 배경 지정"]];
  const custom = Boolean(raw && raw !== true);
  section.append(selectField("배경 적용", modes, custom ? "custom" : isPage && raw !== false ? "inherit" : "off",
    (mode) => update(mode === "custom" ? { opacity: 0.15, fit: "contain" } : mode === "inherit" ? true : isPage ? false : null, true)));
  if (!custom) return section;

  const spec = asBackground(raw);
  const set = (key, value, refresh = false) => {
    spec[key] = value;
    update({ ...spec }, refresh);
  };
  const source = spec.image ?? "";
  section.append(field("워터마크 이미지 경로", source.startsWith("data:") ? "" : source, (input) => {
    set("image", input.value.trim() || null);
  }, { placeholder: source.startsWith("data:") ? "이미지 파일 포함됨" : "예: assets/watermark.png" }));
  const fileField = el("label", "watermark-field", "워터마크 이미지 파일");
  const fileInput = el("input");
  fileInput.type = "file";
  fileInput.accept = "image/png,image/jpeg,image/webp,image/gif";
  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    if (!file) return;
    const page = selected;
    const activeTab = tab;
    const reader = new FileReader();
    reader.addEventListener("load", () => {
      if (activeTab === tab && (!isPage || page === selected)) set("image", reader.result, true);
    });
    reader.addEventListener("error", () => status("이미지 파일을 읽을 수 없습니다.", file.name, true));
    reader.readAsDataURL(file);
  });
  fileField.append(fileInput);
  section.append(fileField);
  section.append(field("배경색", spec.color, (input) => set("color", input.value.trim() || null),
    { placeholder: "#FFFFFF" }));
  section.append(field("이미지 불투명도", spec.opacity ?? 1, (input) => {
    if (input.value && input.validity.valid) set("opacity", input.valueAsNumber);
  }, { type: "number", min: "0", max: "1", step: "any" }));
  section.append(selectField("이미지 배치", [["contain", "페이지 안에 맞춤"], ["cover", "페이지 가득 채움"],
    ["stretch", "페이지 비율로 늘림"]], spec.fit ?? "cover", (value) => set("fit", value)));
  if (!isPage) {
    const label = el("label", "compact-toggle");
    const checkbox = el("input");
    checkbox.type = "checkbox";
    checkbox.checked = spec.include_cover ?? false;
    checkbox.addEventListener("change", () => set("include_cover", checkbox.checked));
    label.append(checkbox, document.createTextNode("표지에도 적용"));
    section.append(label);
  }
  return section;
}

function asBand(value) {
  return typeof value === "string" ? { right: value } : { ...value };
}

function renderPageFields() {
  const rawTitle = pageValue("title");
  const title = field("페이지 제목", rawTitle, (input) => {
    setPage("title", input.value);
    listPages();
    syncResolvedHint(title, input.value, resolvedPageTitles[selected.id]);
  });
  const titleHint = el("span", "resolved-preview-hint");
  titleHint.dataset.resolvedHint = "title";
  title.append(titleHint);
  syncResolvedHint(title, rawTitle, resolvedPageTitles[selected.id]);

  const rawSubtitle = pageValue("subtitle");
  const subtitle = field("부제목", rawSubtitle, (input) => {
    setPage("subtitle", input.value);
    syncResolvedHint(subtitle, input.value, resolvedPageSubtitles[selected.id]);
  });
  const subtitleHint = el("span", "resolved-preview-hint");
  subtitleHint.dataset.resolvedHint = "subtitle";
  subtitle.append(subtitleHint);
  syncResolvedHint(subtitle, rawSubtitle, resolvedPageSubtitles[selected.id]);

  const layout = selectField("페이지 종류", [["default", "본문"], ["cover", "표지"], ["toc", "목차"]],
    pageValue("layout") ?? "default", (value) => {
      setPage("layout", value);
      renderInspector();
    });
  inspector.append(title, subtitle, layout);
  if (!includeTrail.length) {
    const descendants = pageDescendants(selected.id);
    const parentChoices = [
      ["", "(최상위)"],
      ...state.pages
        .filter((item) => item.id !== selected.id && !descendants.has(item.id))
        .map((item) => {
          const depth = pageDepth(item);
          const prefix = depth > 0 ? "— ".repeat(depth) : "";
          return [item.id, prefix + displayPageTitle(item)];
        }),
    ];
    const parentField = selectField("상위 페이지", parentChoices, pageParent(selected) ?? "", (value) => {
      reparentPage(selected, value || null);
    });
    const parentSelect = parentField.querySelector("select");
    if (parentSelect) parentSelect.dataset.parentPageSelect = "true";
    inspector.append(parentField);
  }
  if (selected.includePath && !includeTrail.length) {
    inspector.append(action("포함 페이지 편집 · " + selected.includeName, () => editIncluded(selected), "include-note"));
  }
  if (pageValue("layout") === "toc") {
    inspector.append(selectField("목차 깊이", [["1", "페이지 제목"], ["2", "페이지 제목과 소제목"]],
      String(pageValue("toc_depth") ?? 1), (value) => setPage("toc_depth", Number(value))));
  }
  if (!includeTrail.length) {
    inspector.append(pageOrderControls(selected));
    inspector.append(action("페이지 컴포넌트로 저장…", () => openComponentDialog("page", selected), "component-save-btn"));
  }

  const pageMeta = findComponentMeta("page", selected);
  const propsGroup = group("페이지 Props (with)");
  propsGroup.append(propsOption(pageValue("with"), (value) => setPage("with", value),
    pageMeta?.props ?? [], pageMeta?.defaults ?? {}, ""));
  inspector.append(propsGroup);

  const header = group("상단바");
  const raw = pageValue("header");
  const modeLabel = el("label", "", "표시 방식");
  const mode = el("select");
  options(mode, [["inherit", "문서 설정 상속"], ["custom", "페이지 설정"], ["off", "숨김"]]);
  mode.value = raw === false ? "off" : raw === undefined || raw === true ? "inherit" : "custom";
  mode.addEventListener("change", () => {
    const previous = pageValue("header");
    if (typeof previous === "string" || (previous && typeof previous === "object")) {
      customHeaders.set(selected.id, asBand(previous));
    }
    const custom = customHeaders.get(selected.id) ?? asBand(selected.header);
    setPage("header", mode.value === "custom" ? custom : mode.value === "inherit");
    renderInspector();
  });
  modeLabel.append(mode);
  header.append(modeLabel);
  if (mode.value === "custom") {
    const inherited = asBand(state.header);
    for (const [key, label] of [["left", "왼쪽 문구"], ["center", "가운데 문구"], ["right", "오른쪽 문구"]]) {
      const row = el("div", "header-input");
      const toggle = el("label", "compact-toggle");
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.checked = !Object.hasOwn(asBand(raw), key);
      toggle.append(checkbox, document.createTextNode("상속"));
      checkbox.setAttribute("aria-label", label + " 상속");
      const inputField = field(label, checkbox.checked ? inherited[key] : asBand(raw)[key], (input) => {
        setPage("header", { ...asBand(pageValue("header")), [key]: input.value });
      });
      inputField.querySelector("input").disabled = checkbox.checked;
      checkbox.addEventListener("change", () => {
        const band = asBand(pageValue("header"));
        if (checkbox.checked) delete band[key];
        else band[key] = inherited[key] ?? "";
        setPage("header", band);
        renderInspector();
      });
      row.append(inputField, toggle);
      header.append(row);
    }
    if (pageValue("layout") === "cover") {
      const label = el("label", "compact-toggle");
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.checked = asBand(raw).show_on_cover ?? inherited.show_on_cover ?? false;
      checkbox.addEventListener("change", () => {
        setPage("header", { ...asBand(pageValue("header")), show_on_cover: checkbox.checked });
      });
      label.append(checkbox, document.createTextNode("표지에 표시"));
      header.append(label);
    }
    header.append(el("p", "hint", "{page}와 {pages}로 현재 쪽 번호와 전체 쪽 수를 표시합니다."));
  }
  inspector.append(header);
  inspector.append(backgroundFields(pageValue("background"), true, (value, refresh) => {
    setPage("background", value);
    if (refresh) renderInspector();
  }));
}

function chooseBlock(index, keepList = false) {
  tab = "block";
  blockIndex = index;
  const settings = keepList && inspector.querySelector(".block-settings");
  if (settings) {
    highlightItem(inspector.querySelector(".block-list"), index);
    renderSelectedBlock(settings);
  } else {
    renderInspector();
  }
  highlightBlock();
}

function renderBlockFields() {
  const blocks = selected.blocks ?? [];
  const scope = includeTrail.at(-1);
  const editingIncludedBlock = scope?.kind === "block";
  if (!editingIncludedBlock) {
    const add = el("div", "add-block");
    const type = el("select");
    const typeLabel = el("label", "", "블록 종류");
    typeLabel.append(type);
    options(type, Object.entries(blockLabels));
    type.value = "text";
    add.append(typeLabel, action("+ 블록 추가", () => {
      const block = createBlock(type.value);
      const offset = blocks.length ? blockIndex + 1 : 0;
      blocks.splice(offset, 0, block);
      chooseBlock(offset);
      changed();
    }));
    inspector.append(add, action("블록 YAML 포함…", () => openInclude("block")));
  }
  if (!blocks.length) {
    inspector.append(el("p", "hint", "이 페이지에 블록이 없습니다."));
    return;
  }
  const list = el("div", "block-list");
  let draggedListIndex = null;
  for (const [index, block] of blocks.entries()) {
    if (!blockInScope(block, scope)) continue;
    const title = block.edits.title ?? block.edits.caption ?? block.edits.text ?? block.title ?? block.caption ?? block.text ?? "";
    const widthVal = Object.hasOwn(block.edits, "width") ? block.edits.width : block.width;
    const info = [widthVal ? String(widthVal) : "", block.id || title.slice(0, 40), block.includeName].filter(Boolean).join(" · ");
    const item = itemButton(index, blockLabels[block.type], info, index === blockIndex,
      () => chooseBlock(index, true), () => editIncluded(selected, index));
    if (!editingIncludedBlock) {
      item.draggable = true;
      item.addEventListener("dragstart", (event) => {
        draggedListIndex = index;
        item.classList.add("is-list-dragging");
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", String(index));
      });
      item.addEventListener("dragend", () => {
        draggedListIndex = null;
        item.classList.remove("is-list-dragging");
        for (const node of list.children) node.classList.remove("is-drop-before", "is-drop-after");
      });
      item.addEventListener("dragover", (event) => {
        if (draggedListIndex === null || draggedListIndex === index) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        const rect = item.getBoundingClientRect();
        const after = event.clientY >= rect.top + rect.height / 2;
        item.classList.toggle("is-drop-before", !after);
        item.classList.toggle("is-drop-after", after);
      });
      item.addEventListener("dragleave", () => {
        item.classList.remove("is-drop-before", "is-drop-after");
      });
      item.addEventListener("drop", (event) => {
        if (draggedListIndex === null || draggedListIndex === index) return;
        event.preventDefault();
        const rect = item.getBoundingClientRect();
        const after = event.clientY >= rect.top + rect.height / 2;
        const targetPos = after ? index + 1 : index;
        const [moved] = blocks.splice(draggedListIndex, 1);
        const dest = draggedListIndex < targetPos ? targetPos - 1 : targetPos;
        blocks.splice(dest, 0, moved);
        draggedListIndex = null;
        commitLayoutChange(dest);
      });
    }
    list.append(item);
  }
  const settings = el("div", "block-settings");
  inspector.append(list, settings);
  renderSelectedBlock(settings);
}

function renderSelectedBlock(settings) {
  settings.replaceChildren();
  const blocks = selected.blocks;
  const editingIncludedBlock = includeTrail.at(-1)?.kind === "block";
  if (!editingIncludedBlock) {
    settings.append(orderControls(blocks, blockIndex, "블록", (index) => {
      blockIndex = Math.max(0, index);
      renderInspector();
      changed();
    }));
  }
  const block = blocks[blockIndex];
  const compRef = block.includeName || block.source?.path || "";
  const isComponent = Boolean(compRef);
  if (isComponent) {
    const compMeta = findComponentMeta("block", block);
    const compLabel = displayComponentLabel(compMeta || compRef);
    const banner = el("div", "component-banner");
    const head = el("div", "component-banner-head");
    const bannerTag = el("span", "component-banner-tag", "❖ " + compLabel);
    bannerTag.dataset.componentRef = compRef;
    head.append(bannerTag);
    head.append(el("span", "component-banner-path", compRef));
    banner.append(
      head,
      el("p", "component-banner-hint", "Props와 아래 블록 설정을 바꾸면 이 위치의 인스턴스만 커스터마이징됩니다."),
    );
    settings.append(banner);
  }
  if (!editingIncludedBlock) {
    settings.append(action(blockLabels[block.type] + " 블록 편집",
      () => editIncluded(selected, blockIndex), "include-note"));
    settings.append(action(isComponent ? "새 컴포넌트로 저장…" : "컴포넌트로 저장…",
      () => openComponentDialog("block", block, blockIndex), "component-save-btn"));
  }
  appendBlockOptions(block.type, settings);
}

async function mountComponentBlock(comp, target = null) {
  if (!selected) return;
  const page = selected;
  try {
    const { items } = await request("include", { kind: "block", path: comp.path });
    const group = ++includeGroup;
    const initialWidth = target?.kind === "row-append"
      ? target.width
      : target?.kind === "row-insert"
        ? target.droppedWidth
        : null;
    const mounted = items.map((block, index) => {
      block.source = { path: comp.path, index, group };
      block.edits = {};
      if (comp.props?.length) block.componentProps = [...comp.props];
      if (comp.defaults && Object.keys(comp.defaults).length) block.componentDefaults = { ...comp.defaults };
      if (initialWidth !== null && initialWidth !== undefined && (items.length === 1 || index === 0)) {
        block.edits.width = initialWidth;
      }
      return block;
    });
    if (target?.rowWidths) {
      for (const [sibling, widthValue] of target.rowWidths.entries()) {
        sibling.edits.width = widthValue;
      }
    }
    const blocks = page.blocks;
    const insertAt = target
      ? Math.max(0, Math.min(blocks.length, target.insertIndex))
      : (blocks.length ? blockIndex + 1 : 0);
    blocks.splice(insertAt, 0, ...mounted);
    if (selected === page) {
      commitLayoutChange(insertAt);
      queueMicrotask(() => inspector.querySelector(".prop-row.is-missing-prop .prop-value")?.focus());
    } else {
      editVersion += 1;
      updateSave();
      schedulePreview(0);
    }
  } catch (error) {
    status("컴포넌트를 추가할 수 없습니다.", error.message, true);
  }
}

function buildEffectiveBlock(block) {
  const merged = structuredClone({ ...block, ...block.edits });
  for (const key of ["includeName", "includePath", "source", "edits", "componentProps", "componentDefaults", "width"]) {
    delete merged[key];
  }
  for (const [key, value] of Object.entries(merged)) {
    if (value === undefined || value === null) delete merged[key];
  }
  return merged;
}

function buildEffectivePage(page) {
  const merged = structuredClone({ ...page, ...page.edits });
  for (const key of ["includeName", "includePath", "source", "edits", "include", "parent"]) {
    delete merged[key];
  }
  merged.blocks = (page.blocks || []).map((block) => {
    const cleaned = structuredClone({ ...block, ...block.edits });
    for (const key of ["includeName", "includePath", "source", "edits", "componentProps", "componentDefaults"]) {
      delete cleaned[key];
    }
    for (const [key, value] of Object.entries(cleaned)) {
      if (value === undefined || value === null) delete cleaned[key];
    }
    return cleaned;
  });
  for (const [key, value] of Object.entries(merged)) {
    if (value === undefined || value === null) delete merged[key];
  }
  return merged;
}

function openComponentDialog(kind, item, targetBlockIndex = null) {
  componentSaveTarget = { kind, page: selected, block: kind === "block" ? item : null, blockIndex: targetBlockIndex };
  byId("component-title").textContent = kind === "page" ? "페이지 컴포넌트로 저장" : "블록 컴포넌트로 저장";
  byId("component-name").value = "";
  byId("component-name").placeholder = kind === "page" ? "예: summary_subpage" : "예: kpi_card, target_alert";
  byId("component-link").checked = true;
  byId("component-link-label").textContent = kind === "page"
    ? "현재 페이지를 이 컴포넌트(include)로 연결"
    : "현재 블록을 이 컴포넌트(include)로 연결";
  byId("component-error").hidden = true;
  componentDialog.showModal();
}

async function saveAsComponent() {
  const nameInput = byId("component-name");
  if (!nameInput.reportValidity() || !componentSaveTarget) return;
  const confirmBtn = byId("confirm-component");
  const errorEl = byId("component-error");
  const { kind, page, block, blockIndex: targetIndex } = componentSaveTarget;
  const name = nameInput.value.trim();
  const linkInPlace = byId("component-link").checked;

  confirmBtn.disabled = true;
  errorEl.hidden = true;
  try {
    const payloadBody = kind === "page"
      ? { name, kind: "page", page: buildEffectivePage(page) }
      : { name, kind: "block", block: buildEffectiveBlock(block) };
    const result = await request("create-component", payloadBody);
    state.components = result.components || [];
    const created = result.component;

    if (linkInPlace && created) {
      const { items } = await request("include", { kind, path: created.path });
      const group = ++includeGroup;
      if (kind === "block" && page && targetIndex !== null && page.blocks[targetIndex] === block) {
        const currentWidth = Object.hasOwn(block.edits, "width") ? block.edits.width : block.width;
        const mounted = items[0];
        mounted.source = { path: created.path, index: 0, group };
        mounted.edits = {};
        if (created.props?.length) mounted.componentProps = [...created.props];
        if (created.defaults && Object.keys(created.defaults).length) mounted.componentDefaults = { ...created.defaults };
        if (currentWidth !== undefined && currentWidth !== null) mounted.edits.width = currentWidth;
        page.blocks.splice(targetIndex, 1, mounted);
        if (selected === page) {
          tab = "block";
          blockIndex = targetIndex;
          renderInspector();
          highlightBlock();
        }
        changed();
      } else if (kind === "page") {
        const pagePos = state.pages.indexOf(page);
        if (pagePos >= 0 && items[0]) {
          const currentParent = pageParent(page);
          const currentWith = Object.hasOwn(page.edits, "with") ? page.edits.with : page.with;
          const mountedPage = items[0];
          usedPageIds.add(mountedPage.id);
          mountedPage.edits = {};
          if (currentParent) mountedPage.edits.parent = currentParent;
          if (currentWith && Object.keys(currentWith).length) mountedPage.edits.with = currentWith;
          mountedPage.include = { path: created.path, index: 0, group };
          for (const [i, blk] of mountedPage.blocks.entries()) {
            blk.source = i;
            blk.edits = {};
          }
          state.pages.splice(pagePos, 1, mountedPage);
          if (selected === page) selected = mountedPage;
          listPages();
          renderInspector();
          changed();
        }
      }
    }
    gridDnd.sync();
    componentDialog.close();
    status("컴포넌트 저장됨 · " + (created?.path || name));
  } catch (error) {
    errorEl.textContent = error.message;
    errorEl.hidden = false;
  } finally {
    confirmBtn.disabled = false;
  }
}

function renderInspector() {
  inspector.replaceChildren();
  for (const name of ["report", "page", "block"]) {
    byId(name + "-tab").setAttribute("aria-pressed", String(tab === name));
  }
  if (tab === "report") {
    inspector.append(backgroundFields(background, false, (value, refresh) => {
      background = value;
      changed();
      if (refresh) renderInspector();
    }));
    return;
  }
  if (!selected) {
    inspector.append(el("p", "hint", "페이지를 추가한 뒤 속성을 편집할 수 있습니다."));
    return;
  }
  if (tab === "page") renderPageFields();
  else renderBlockFields();
}

function highlightBlock() {
  const current = frame.contentDocument?.getElementById(instance.value);
  if (current) {
    for (const block of current.querySelectorAll("[data-block-index]")) {
      const active = tab === "block" && Number(block.dataset.blockIndex) === blockIndex;
      block.style.outline = active ? "2px solid #3577dd" : "";
      block.style.outlineOffset = active ? "3px" : "";
    }
  }
  gridDnd.sync();
}

function fitPaper() {
  const rendered = frame.contentDocument?.getElementById(instance.value);
  if (paper.hidden || !rendered) {
    gridDnd.sync();
    return;
  }
  const paperWidth = rendered.offsetWidth;
  const paperHeight = rendered.offsetHeight;
  const zoom = byId("zoom").value;
  const scale = zoom === "fit" ? Math.min(1, Math.max(0.1, (canvas.clientWidth - 40) / paperWidth)) : parseFloat(zoom) / 100;
  paper.style.width = paperWidth * scale + "px";
  paper.style.height = paperHeight * scale + "px";
  frame.style.height = paperHeight + "px";
  frame.style.clipPath = "inset(0 " + (frame.offsetWidth - paperWidth) + "px 0 0)";
  frame.style.transform = "scale(" + scale + ")";
  gridDnd.sync();
}

function showInstances(desired = instance.value) {
  const output = previewPages.filter((page) => page.source === selected?.id);
  options(instance, output.map((page, index) => [page.id, String(index + 1) + " · " + (page.title || page.id)]));
  if (output.some((page) => page.id === desired)) instance.value = desired;
  byId("instance-control").hidden = output.length < 2;
  byId("preview-count").textContent = previewPages.length ? previewPages.length + "쪽" : "";
  const rendered = frame.contentDocument?.getElementById(instance.value);
  paper.hidden = !rendered;
  byId("preview-empty").hidden = Boolean(rendered);
  byId("preview-empty").textContent = selected
    ? "현재 데이터와 프로필에서 이 페이지가 출력되지 않습니다."
    : "왼쪽에서 페이지를 추가해 보고서를 시작하세요.";
  if (!rendered) {
    gridDnd.sync();
    return;
  }
  for (const page of frame.contentDocument.querySelectorAll(".page")) page.hidden = page !== rendered;
  highlightBlock();
  fitPaper();
}

frame.addEventListener("load", () => {
  appliedVersion = frameVersion;
  const doc = frame.contentDocument;
  if (!doc?.querySelector(".page")) {
    showInstances();
    return;
  }
  const css = el("style", "", `
    html { overflow: hidden; }
    .mode-screen { background: white; padding: 0; }
    .mode-screen .page { margin: 0; box-shadow: none; }
    .mode-screen .page[hidden] { display: none; }
    [data-block-index] { cursor: grab; user-select: none; }
    [data-block-index]:hover { box-shadow: 0 0 0 2px #a3c3f6; }
  `);
  doc.head.append(css);
  const width = parseFloat(getComputedStyle(doc.documentElement).getPropertyValue("--page-w"));
  frame.style.width = Math.max(900, Math.ceil(width * 96 / 25.4) + 10) + "px";
  gridDnd.attachFrame(doc);
  doc.addEventListener("click", (event) => {
    if (appliedVersion !== previewVersion || gridDnd.shouldSuppressClick()) return;
    const link = event.target.closest("a");
    if (link) {
      event.preventDefault();
      if (!link.getAttribute("href")?.startsWith("#")) {
        if (["http:", "https:"].includes(link.protocol)) window.open(link.href, "_blank", "noopener,noreferrer");
        return;
      }
      const target = doc.getElementById(decodeURIComponent(link.hash.slice(1)));
      const page = target?.closest(".page");
      if (page) {
        selectPage(state.pages.find((source) => source.id === page.dataset.page), page.id);
        canvas.scrollTop = target.offsetTop * (paper.offsetWidth / page.offsetWidth);
      }
      return;
    }
    const block = event.target.closest("[data-block-index]");
    const scope = includeTrail.at(-1);
    if (block) {
      const index = Number(block.dataset.blockIndex);
      if (blockInScope(selected.blocks[index], scope)) chooseBlock(index);
    }
    if (scope?.kind !== "block" && event.target.closest(".band--head")) {
      tab = "page";
      renderInspector();
      highlightBlock();
    }
  });
  doc.addEventListener("dblclick", (event) => {
    if (appliedVersion !== previewVersion || event.target.closest("a")) return;
    const section = event.target.closest(".page");
    const page = state.pages.find((item) => item.id === section?.dataset.page);
    if (!page) return;
    const block = event.target.closest("[data-block-index]");
    editIncluded(page, block ? Number(block.dataset.blockIndex) : null);
  });
  showInstances();
  doc.fonts.ready.then(fitPaper);
});

function schedulePreview(delay = 280) {
  clearTimeout(previewTimer);
  const version = ++previewVersion;
  previewTimer = setTimeout(async () => {
    status("미리보기 생성 중…");
    try {
      const result = await request("preview", { ...payload(), format: byId("preview-format").value });
      if (version !== previewVersion) return;
      previewPages = result.pages;
      resolvedTitle = result.resolvedTitle ?? resolvedTitle;
      resolvedPageTitles = result.resolvedPageTitles ?? {};
      resolvedPageSubtitles = result.resolvedPageSubtitles ?? {};
      resolvedComponentLabels = result.resolvedComponentLabels ?? resolvedComponentLabels;
      syncReportTitleInput();
      listPages();
      syncResolvedInspectorHints();
      gridDnd.sync();
      frameVersion = version;
      frame.srcdoc = result.markup;
      status(result.warnings.length ? "미리보기 경고 " + result.warnings.length + "건" : "미리보기 갱신됨",
        result.warnings.join("\n"));
    } catch (error) {
      if (version === previewVersion) {
        const message = previewPages.length ? "미리보기 실패 · 이전 미리보기를 표시합니다." : "미리보기 실패";
        status(message, error.message, true);
      }
    }
  }, delay);
}

function reportControls() {
  byId("filename").textContent = newReport ? "새 보고서" : state.filename;
  save.textContent = newReport ? "YAML 저장" : "YAML 사본 저장";
  rawReportTitle = state.title ?? "";
  reportTitleDirty = false;
  resolvedTitle = state.resolvedTitle ?? rawReportTitle;
  resolvedPageTitles = { ...(state.resolvedPageTitles || {}) };
  resolvedPageSubtitles = { ...(state.resolvedPageSubtitles || {}) };
  resolvedComponentLabels = { ...(state.resolvedComponentLabels || {}) };
  syncReportTitleInput();
  options(language, state.languages.map((name) => [name, name]));
  language.value = state.defaultLanguage;
  options(profile, [["", "기본"], ...state.profiles.map((name) => [name, name])]);
  if (state.formats) {
    const previewFormat = byId("preview-format");
    options(previewFormat, state.formats.map((fmt) => [fmt, fmt.toUpperCase()]));
    previewFormat.value = state.formats.includes("html") ? "html" : state.formats[0];
    options(byId("export-format"), [...state.formats.map((fmt) => [fmt, fmt.toUpperCase()]), ["all", "허용 형식 전체 (ZIP)"]]);
    byId("export-format").value = state.formats.includes("pdf") ? "pdf" : state.formats[0];
  }
  selected = state.pages[0];
  tab = "page";
  blockIndex = 0;
  includeTrail = [];
  renderIncludeNavigation();
  listPages();
  renderInspector();
  updateSave();
}

function openInclude(kind) {
  includeKind = kind;
  byId("include-title").textContent = kind === "page" ? "페이지 YAML 포함" : "블록 YAML 포함";
  includePath.placeholder = kind === "page" ? "pages/summary.yaml" : "blocks/note.yaml";
  includePath.value = "";
  byId("include-error").hidden = true;

  const chipsBox = byId("include-components");
  const chipsContainer = byId("include-component-chips");
  const matching = (state?.components || []).filter((comp) => comp.kind === kind);
  chipsBox.hidden = matching.length === 0;
  chipsContainer.replaceChildren(...matching.map((comp) => {
    const chip = el("button", "component-pick-chip", "❖ " + displayComponentLabel(comp));
    chip.type = "button";
    chip.title = comp.path;
    chip.addEventListener("click", () => {
      includePath.value = comp.path;
      byId("include-error").hidden = true;
    });
    return chip;
  }));

  const subpageRow = byId("include-subpage-row");
  const subpageCheck = byId("include-as-subpage");
  subpageRow.hidden = !(kind === "page" && selected && !includeTrail.length);
  subpageCheck.checked = false;

  includeDialog.showModal();
}

async function includeYaml() {
  if (!includePath.reportValidity()) return;
  const confirm = byId("confirm-include");
  const error = byId("include-error");
  const path = includePath.value.trim();
  const kind = includeKind;
  confirm.disabled = true;
  error.hidden = true;
  try {
    const { items } = await request("include", { kind, path });
    const group = ++includeGroup;
    if (kind === "page") {
      const existing = new Map(state.pages.map((page) => [page.id, page]));
      const additions = [];
      for (const [index, page] of items.entries()) {
        const duplicate = existing.get(page.id);
        if (duplicate) {
          if (duplicate.includePath && duplicate.includePath === page.includePath) continue;
          throw new Error("이 파일의 페이지 ID가 현재 보고서의 다른 페이지와 겹칩니다. " + page.id);
        }
        existing.set(page.id, page);
        additions.push([index, page]);
      }
      const added = [];
      for (const [index, page] of additions) {
        usedPageIds.add(page.id);
        page.edits = {};
        page.include = { path, index, group };
        for (const [i, block] of page.blocks.entries()) {
          block.source = i;
          block.edits = {};
        }
        added.push(page);
      }
      tab = "page";
      if (!added.length) {
        const page = existing.get(items[0].id);
        includeDialog.close();
        editIncluded(page);
        return;
      }
      const attachAsSubpage = Boolean(selected && !includeTrail.length && byId("include-as-subpage").checked);
      if (attachAsSubpage) {
        const addedIds = new Set(added.map((page) => page.id));
        for (const page of added) {
          if (!page.parent || !addedIds.has(page.parent)) {
            page.edits.parent = selected.id;
          }
        }
        collapsedPages.delete(selected.id);
      }
      const offset = selected ? subtreeEndIndex(selected) : 0;
      state.pages.splice(offset, 0, ...added);
      selectPage(added[0]);
      listPages();
    } else {
      for (const [index, block] of items.entries()) {
        block.source = { path, index, group };
        block.edits = {};
      }
      const offset = selected.blocks.length ? blockIndex + 1 : 0;
      selected.blocks.splice(offset, 0, ...items);
      chooseBlock(offset);
    }
    includeDialog.close();
    changed();
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
  } finally {
    confirm.disabled = false;
  }
}

async function saveReport(filename) {
  if (inspector.querySelector(":invalid")) {
    inspector.querySelector(":invalid").reportValidity();
    return;
  }
  saving = true;
  const version = editVersion;
  updateSave();
  try {
    const result = await request("save", { ...payload(), filename });
    savedVersion = version;
    if (saveDialog.open) saveDialog.close();
    byId("filename").textContent = result.filename;
    status("저장됨 · " + result.filename, result.path);
  } catch (error) {
    if (saveDialog.open) {
      byId("save-filename").setCustomValidity(error.message);
      byId("save-filename").reportValidity();
    }
    status("저장 실패", error.message, true);
  } finally {
    saving = false;
    updateSave();
  }
}

async function exportReport() {
  const dialog = byId("export-dialog");
  const button = byId("confirm-export");
  const message = byId("export-error");
  button.disabled = true;
  message.hidden = false;
  message.textContent = "출력 파일을 만드는 중입니다.";
  try {
    const response = await fetch("export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload(), format: byId("export-format").value }),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    const filename = decodeURIComponent(response.headers.get("Content-Disposition").split("''")[1]);
    const url = URL.createObjectURL(await response.blob());
    const link = el("a");
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    dialog.close();
    status("다운로드 시작 · " + filename);
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function start() {
  try {
    state = await request("state");
  } catch (error) {
    status("템플릿을 열 수 없습니다.", error.message, true);
    return;
  }
  byId("data-name").textContent = state.data || "연결된 데이터 파일 없음";
  newReport = state.creating;
  background = state.background;
  for (const page of state.pages) {
    usedPageIds.add(page.id);
    page.edits = {};
    for (const [index, block] of page.blocks.entries()) {
      block.source = index;
      block.edits = {};
    }
  }
  gridDnd.init();
  reportControls();
  gridDnd.sync();
  schedulePreview(0);

  const exportDialog = byId("export-dialog");
  if (state.formats) {
    byId("export-report").addEventListener("click", () => {
      byId("export-error").hidden = true;
      exportDialog.showModal();
    });
    byId("cancel-export").addEventListener("click", () => exportDialog.close());
    byId("confirm-export").addEventListener("click", exportReport);
  }

  byId("add-page").addEventListener("click", () => addPage());
  byId("add-subpage").addEventListener("click", () => {
    if (selected) addPage("default", selected);
  });
  byId("add-toc").addEventListener("click", () => addPage("toc"));
  byId("include-page").addEventListener("click", () => openInclude("page"));
  byId("cancel-include").addEventListener("click", () => includeDialog.close());
  byId("confirm-include").addEventListener("click", includeYaml);
  includePath.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !byId("confirm-include").disabled) {
      event.preventDefault();
      includeYaml();
    }
  });
  byId("cancel-component").addEventListener("click", () => componentDialog.close());
  byId("confirm-component").addEventListener("click", saveAsComponent);
  byId("component-name").addEventListener("input", () => {
    byId("component-error").hidden = true;
  });
  byId("component-name").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !byId("confirm-component").disabled) {
      event.preventDefault();
      saveAsComponent();
    }
  });
  byId("new-report").addEventListener("click", () => {
    if (editVersion !== savedVersion && !window.confirm("저장하지 않은 변경을 지우고 새 보고서를 만들까요?")) return;
    newReport = true;
    background = null;
    usedPageIds.clear();
    collapsedPages.clear();
    customHeaders.clear();
    previewPages = [];
    nextPage = 1;
    state = {
      ...state,
      pages: [],
      title: "새 보고서",
      resolvedTitle: "새 보고서",
      resolvedPageTitles: {},
      resolvedPageSubtitles: {},
      resolvedComponentLabels: {},
      header: null,
      languages: ["ko"],
      defaultLanguage: "ko",
      profiles: [],
      formats: state.availableFormats ?? state.formats,
    };
    savedVersion = editVersion;
    reportControls();
    gridDnd.sync();
    showInstances();
    schedulePreview(0);
  });
  reportTitle.addEventListener("input", () => {
    rawReportTitle = reportTitle.value;
    reportTitleDirty = true;
    reportTitle.title = rawReportTitle.includes("{{") ? "템플릿: " + rawReportTitle : "";
    changed();
  });
  byId("refresh").addEventListener("click", () => schedulePreview(0));
  language.addEventListener("change", () => schedulePreview(0));
  profile.addEventListener("change", () => schedulePreview(0));
  byId("preview-format").addEventListener("change", () => {
    byId("export-format").value = byId("preview-format").value;
    schedulePreview(0);
  });
  setupProof({ byId, request, payload });
  instance.addEventListener("change", () => { showInstances(); canvas.scrollTop = 0; });
  byId("zoom").addEventListener("change", fitPaper);
  new ResizeObserver(fitPaper).observe(canvas);
  for (const name of ["report", "page", "block"]) {
    byId(name + "-tab").addEventListener("click", () => {
      tab = name;
      renderInspector();
      highlightBlock();
    });
  }
  save.addEventListener("click", () => {
    if (newReport) saveDialog.showModal();
    else saveReport();
  });
  const filename = byId("save-filename");
  filename.addEventListener("input", () => filename.setCustomValidity(""));
  byId("cancel-save").addEventListener("click", () => saveDialog.close());
  const confirmSave = () => {
    if (!saving && filename.reportValidity()) saveReport(filename.value);
  };
  byId("confirm-save").addEventListener("click", confirmSave);
  filename.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      confirmSave();
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (editVersion !== savedVersion) event.preventDefault();
  });
}

start();
