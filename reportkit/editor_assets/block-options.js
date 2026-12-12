"use strict";

const fieldLabels = {
  id: "블록 ID", when: "표시 조건", repeat: "반복 실행",
  width: "너비", min_height: "최소 높이 (in)", height: "높이 (in)",
  text: "문구", level: "제목 수준", align: "정렬", tone: "문단 스타일", size: "글자 크기",
  title: "제목", caption: "캡션", src: "이미지 경로", fit: "이미지 배치", border: "테두리",
  data: "데이터", chart: "차트 종류", x: "분류 필드", series: "계열",
  transparent_background: "차트 배경 투명", value_format: "값 표시 형식",
  show_values: "값 라벨 표시", legend: "범례",
  max_rows: "최대 행 수", sort_by: "정렬 필드", striped: "줄무늬 행",
  total: "합계 행", columns: "열 수", items: "항목",
  over: "반복할 데이터", as: "항목 이름", field: "데이터 필드", label: "이름",
  value: "값", format: "숫자 형식", delta: "증감 값", delta_format: "증감 형식",
  delta_label: "증감 라벨", good: "긍정적으로 표시할 방향", note: "비고", color: "계열 색상",
  sum: "합계 대상",
  direction: "배치 방향", justify: "주축 배치", gap: "간격 (mm)", grow: "남는 공간 비율",
};
const optionLabels = {
  left: "왼쪽", center: "가운데", right: "오른쪽", justify: "양쪽",
  small: "작게", normal: "기본", large: "크게", muted: "연하게", callout: "강조 상자",
  contain: "비율 유지", cover: "영역 채우기",
  up: "증가", down: "감소",
  bar: "막대", hbar: "가로 막대", stacked_bar: "누적 막대", line: "선",
  area: "영역", pie: "원형", donut: "도넛",
  row: "가로", column: "세로", start: "시작", end: "끝", between: "양끝 정렬",
  around: "양쪽 여백", stretch: "늘림",
};
const optionPlaceholders = {
  src: "예: assets/photo.png", format: "예: number:1", value_format: "예: compact_ko",
  delta_format: "예: +percent:1", over: "예: regions", when: "예: actual < target 또는 true (항상 표시)",
  sort_by: "예: -revenue", color: "예: #1F4E79",
};

function optionSchema(spec) {
  const branch = spec.anyOf?.find((node) => node.type !== "null") ?? spec;
  const definition = branch.$ref ? state.blockSchema.$defs[branch.$ref.split("/").at(-1)] : branch;
  return { ...spec, ...definition };
}

function scalarOption(key, spec, value, update, label = fieldLabels[key] ?? spec.title ?? key, attrs = {}) {
  const node = optionSchema(spec);
  const selectedValue = value ?? node.default;
  if (node.enum) {
    const choices = node.enum.map((option) => [option, optionLabels[option] ?? option]);
    if (spec.anyOf?.some((part) => part.type === "null")) choices.unshift(["", "자동"]);
    return selectField(label, choices, selectedValue ?? "", (next) => update(next || null));
  }
  if (node.type === "boolean") {
    if (spec.anyOf?.some((part) => part.type === "null")) {
      return selectField(label, [["", "자동"], ["true", "표시"], ["false", "숨김"]],
        value == null ? "" : String(value), (next) => update(next === "" ? null : next === "true"));
    }
    const labelNode = el("label", "compact-toggle");
    const checkbox = el("input");
    checkbox.type = "checkbox";
    checkbox.checked = Boolean(selectedValue);
    checkbox.addEventListener("change", () => update(checkbox.checked));
    labelNode.append(checkbox, document.createTextNode(label));
    return labelNode;
  }
  if (node.type === "integer" || node.type === "number") {
    const minimum = node.minimum ?? node.exclusiveMinimum;
    return field(label, value, (input) => {
      const number = input.valueAsNumber;
      const exclusive = input.value && node.exclusiveMinimum !== undefined && number <= node.exclusiveMinimum;
      input.setCustomValidity(exclusive ? label + " 값을 확인하세요." : "");
      if (input.validity.valid) update(input.value ? number : null);
    }, {
      type: "number", step: node.type === "integer" ? "1" : "any",
      ...(minimum !== undefined ? { min: minimum } : {}),
      ...(node.maximum !== undefined ? { max: node.maximum } : {}),
      placeholder: String(node.default ?? "자동"), ...attrs,
    });
  }
  if (!node.type) return jsonOption(label, value, update, false, null, attrs);
  return field(label, value, (input) => update(input.value || (node.default === undefined ? "" : null)), {
    placeholder: optionPlaceholders[key] ?? node.default ?? "", ...attrs,
  });
}

function jsonOption(label, value, update, multiline = true, empty = null, attrs = {}) {
  const text = value == null ? "" : typeof value === "string" ? value : JSON.stringify(value, null, multiline ? 2 : 0);
  return field(label, text, (input) => {
    const source = input.value.trim();
    let parsed = empty;
    try {
      if (source) {
        const json = (/^[\[{"]/.test(source) && !source.startsWith("{{")) ||
          /^(?:false|true|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)$/.test(source);
        parsed = json ? JSON.parse(source) : source;
      }
    } catch {
      input.setCustomValidity("JSON 문법을 확인해 주세요.");
      return;
    }
    input.setCustomValidity("");
    update(parsed);
  }, { multiline, class: "data-source", placeholder: "값 또는 데이터 표현식", ...attrs });
}

function resolveDataExpression(expr, snapshot = typeof state !== "undefined" ? state?.dataSnapshot : undefined) {
  if (typeof expr !== "string" || !snapshot || typeof snapshot !== "object") return undefined;
  let path = expr.trim();
  if (!path) return undefined;
  if (path.startsWith("{{") && path.endsWith("}}")) {
    path = path.slice(2, -2).trim();
  }
  if (!path || path.includes("{{") || path.includes("}}")) return undefined;
  if (!/^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*(?:\.(?:[A-Za-z_가-힣][A-Za-z0-9_가-힣]*|\d+))*$/.test(path)) {
    return undefined;
  }
  let current = snapshot;
  for (const segment of path.split(".")) {
    if (current == null || typeof current !== "object") return undefined;
    if (Array.isArray(current)) {
      if (!/^\d+$/.test(segment)) return undefined;
      const index = Number(segment);
      if (index < 0 || index >= current.length) return undefined;
      current = current[index];
    } else {
      if (!Object.hasOwn(current, segment)) return undefined;
      current = current[segment];
    }
  }
  return current;
}

function isObjectArray(candidate) {
  return Array.isArray(candidate) && candidate.length > 0 &&
    candidate.every((item) => item && typeof item === "object" && !Array.isArray(item));
}

function dataOption(value, update) {
  let linked = typeof value === "string";
  let expression = linked ? value : "";
  let data = linked ? [] : structuredClone(value ?? []);
  const panel = el("div", "option-list");
  const body = el("div", "option-group");
  const modeField = selectField("데이터 입력 방식", [["linked", "데이터 연결"], ["direct", "JSON 직접 입력"]],
    linked ? "linked" : "direct", (mode) => {
      linked = mode === "linked";
      if (!linked && (!Array.isArray(data) || data.length === 0)) {
        const resolved = resolveDataExpression(expression);
        if (Array.isArray(resolved) && resolved.length > 0) {
          data = structuredClone(resolved);
        }
      }
      update(linked ? expression : structuredClone(data));
      draw();
    });
  const modeSelect = modeField.querySelector("select");

  const draw = () => {
    if (linked) {
      const prefillSlot = el("div", "option-group");
      const renderPrefill = () => {
        const resolved = resolveDataExpression(expression);
        if (Array.isArray(resolved) && resolved.length > 0) {
          prefillSlot.replaceChildren(action(`현재 데이터(${resolved.length}행) 가져와 직접 편집`, () => {
            linked = false;
            data = structuredClone(resolved);
            if (modeSelect) modeSelect.value = "direct";
            update(structuredClone(data));
            draw();
          }, "prefill-data-btn"));
        } else {
          prefillSlot.replaceChildren();
        }
      };
      const exprField = field("데이터 표현식", expression, (input) => {
        expression = input.value;
        update(expression);
        renderPrefill();
      }, { placeholder: "예: monthly" });
      renderPrefill();
      body.replaceChildren(exprField, prefillSlot);
    } else {
      body.replaceChildren(field("데이터 JSON", JSON.stringify(data, null, 2), (input) => {
        try {
          data = JSON.parse(input.value || "[]");
        } catch {
          input.setCustomValidity("JSON 문법을 확인해 주세요.");
          return;
        }
        input.setCustomValidity("");
        update(data);
      }, { multiline: true, class: "data-source" }));
    }
  };
  panel.append(modeField, body);
  draw();
  return panel;
}

function optionList(label, value, update, addItem, renderItem) {
  const list = el("div", "option-list");
  const items = structuredClone(value ?? []);
  function commit() {
    update(structuredClone(items));
  }
  function draw() {
    list.replaceChildren();
    for (const [index, item] of items.entries()) {
      const row = el("fieldset", "option-row");
      row.append(el("legend", "", label + " " + (index + 1)));
      row.append(...renderItem(item, (next) => {
        items[index] = next;
        commit();
      }));
      row.append(orderControls(items, index, label + " " + (index + 1), () => {
        commit();
        draw();
      }));
      list.append(row);
    }
    list.append(action("+ " + label + " 추가", () => {
      items.push(addItem());
      commit();
      draw();
    }));
  }
  draw();
  return list;
}

function objectOptions(schema, values, update, labels = {}) {
  const item = { ...values };
  return Object.entries(schema.properties).map(([key, spec]) => {
    const assign = (value) => {
      if (value == null && !schema.required?.includes(key)) delete item[key];
      else item[key] = value;
      update({ ...item });
    };
    const label = labels[key] ?? fieldLabels[key] ?? spec.title ?? key;
    const node = optionSchema(spec);
    if (node.type === "array" && node.items.type === "string") {
      return optionList(label, item[key], assign, () => "", (entry, change) => [
        field("필드 이름", entry, (input) => change(input.value)),
      ]);
    }
    return scalarOption(key, spec, item[key], assign, label);
  });
}

function optionalObject(key, spec, value, update, initial) {
  const panel = el("div", "option-list");
  const schema = optionSchema(spec);
  let object = value ?? null;
  const toggle = el("label", "compact-toggle");
  const checkbox = el("input");
  checkbox.type = "checkbox";
  checkbox.checked = Boolean(object);
  toggle.append(checkbox, document.createTextNode(fieldLabels[key]));
  const fields = el("div", "option-group");
  const change = (next) => {
    object = next;
    update(next);
  };
  const draw = () => {
    fields.replaceChildren(...(object ? objectOptions(schema, object, change) : []));
  };
  checkbox.addEventListener("change", () => {
    change(checkbox.checked ? structuredClone(initial) : null);
    draw();
  });
  panel.append(toggle, fields);
  draw();
  return panel;
}

function itemOptions(kind, value, update) {
  const label = kind === "metrics" ? "지표" : "항목";
  const schema = state.blockSchema.$defs[kind === "metrics" ? "Metric" : "KVItem"];
  const initial = () => ({ label, value: kind === "metrics" ? 0 : "" });
  const panel = el("div", "option-list");
  let values = Array.isArray(value) ? structuredClone(value) : [];
  let expression = typeof value === "string" ? value : "";
  let linked = typeof value === "string";
  const body = el("div", "option-group");
  const modeField = selectField("항목 입력 방식", [["linked", "데이터 연결"], ["direct", "직접 입력"]],
    linked ? "linked" : "direct", (mode) => {
      linked = mode === "linked";
      if (!linked && values.length === 0) {
        const resolved = resolveDataExpression(expression);
        values = isObjectArray(resolved) ? structuredClone(resolved) : [initial()];
      }
      update(linked ? expression : structuredClone(values));
      draw();
    });
  const modeSelect = modeField.querySelector("select");

  const draw = () => {
    if (linked) {
      const prefillSlot = el("div", "option-group");
      const renderPrefill = () => {
        const resolved = resolveDataExpression(expression);
        if (isObjectArray(resolved)) {
          prefillSlot.replaceChildren(action(`현재 데이터(${resolved.length}개) 가져와 직접 편집`, () => {
            linked = false;
            values = structuredClone(resolved);
            if (modeSelect) modeSelect.value = "direct";
            update(structuredClone(values));
            draw();
          }, "prefill-data-btn"));
        } else {
          prefillSlot.replaceChildren();
        }
      };
      const exprField = field("데이터 표현식", expression, (input) => {
        expression = input.value;
        update(expression);
        renderPrefill();
      }, { placeholder: "예: kpis" });
      renderPrefill();
      body.replaceChildren(exprField, prefillSlot);
    } else {
      body.replaceChildren(optionList(label, values, (items) => {
        values = items;
        update(items);
      }, initial, (item, change) => objectOptions(schema, item, change)));
    }
  };
  panel.append(modeField, body);
  draw();
  return panel;
}

function targetOptions(value, update) {
  const panel = el("div", "option-group");
  const body = el("div");
  let target = value ?? "";
  const draw = () => {
    if (target.startsWith("#")) {
      const destinations = state.pages.map((page) => [
        "#" + page.id,
        typeof displayPageTitle === "function" ? displayPageTitle(page) : (page.edits.title || page.title || page.id),
      ]);
      if (!destinations.some(([id]) => id === target)) destinations.push([target, target.slice(1)]);
      const selectWrapper = selectField("이동할 페이지", destinations, target, update);
      const selectEl = selectWrapper.querySelector("select");
      if (selectEl) selectEl.dataset.targetPageSelect = "true";
      body.replaceChildren(selectWrapper);
    } else {
      body.replaceChildren(field("웹 주소 또는 표현식", target, (input) => update(input.value.trim()),
        { placeholder: "https://example.com" }));
    }
  };
  panel.append(selectField("이동 종류", [["page", "보고서 페이지"], ["url", "웹 주소"]],
    target.startsWith("#") ? "page" : "url", (mode) => {
      target = mode === "page" ? "#" + selected.id : "https://example.com";
      update(target);
      draw();
    }), body);
  draw();
  return panel;
}

function flexOptions(value, update) {
  const panel = el("div", "option-list");
  const select = el("select");
  const label = el("label", "", "추가할 블록 종류");
  label.append(select);
  options(select, Object.entries(blockLabels));
  select.value = "text";
  const list = optionList("자식 블록", value, update, () => ({
    ...structuredClone(state.blocks[select.value]), type: select.value,
  }), (item, change) => {
    const draft = { ...item };
    const details = el("details", "child-options");
    details.append(el("summary", "", blockLabels[item.type] ?? item.type));
    appendBlockOptions(item.type, details, (key) => draft[key], (key, next) => {
      if (next === null) delete draft[key];
      else draft[key] = next;
      change({ ...draft });
    });
    return [details];
  });
  panel.append(label, list);
  return panel;
}

function formatOptions(spec, value, update) {
  const options = optionSchema(spec).items.enum;
  const choices = el("fieldset", "option-row");
  choices.append(el("legend", "", "출력할 형식"));
  const selected = new Set(value ?? options);
  for (const fmt of options) {
    const label = el("label", "compact-toggle");
    const input = el("input");
    input.type = "checkbox";
    input.checked = selected.has(fmt);
    input.addEventListener("change", () => {
      if (input.checked) selected.add(fmt);
      else selected.delete(fmt);
      update(selected.size === options.length ? null : options.filter((kind) => selected.has(kind)));
    });
    label.append(input, document.createTextNode(fmt.toUpperCase()));
    choices.append(label);
  }
  return choices;
}

function findComponentMeta(kind, item) {
  if (!item || typeof state === "undefined" || !state?.components) return null;
  const ref = item.includeName || item.source?.path || item.include?.path;
  if (!ref) return null;
  return state.components.find((c) => c.kind === kind && (c.path === ref || c.name === ref)) ?? null;
}

function parsePropValue(rawText) {
  if (rawText === "") return "";
  const trimmed = rawText.trim();
  if (!trimmed) return rawText;
  if (trimmed.startsWith("{{")) return rawText;
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (trimmed === "null") return null;
  if (/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(trimmed)) {
    const num = Number(trimmed);
    if (Number.isFinite(num)) return num;
  }
  if ((trimmed.startsWith("[") && trimmed.endsWith("]")) ||
      (trimmed.startsWith("{") && trimmed.endsWith("}"))) {
    try {
      return JSON.parse(trimmed);
    } catch {
      return rawText;
    }
  }
  return rawText;
}

function formatPropValue(value) {
  if (value === undefined) return "";
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

function propValuesEqual(a, b) {
  if (Object.is(a, b)) return true;
  if (a == null || b == null || typeof a !== "object" || typeof b !== "object") return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) {
    return a.length === b.length && a.every((item, idx) => propValuesEqual(item, b[idx]));
  }
  const keysA = Object.keys(a);
  const keysB = Object.keys(b);
  return keysA.length === keysB.length && keysA.every((key) => Object.hasOwn(b, key) && propValuesEqual(a[key], b[key]));
}

function propsOption(value, update, suggestedKeys = [], defaults = {}, heading = "Props (with)") {
  const wrapper = el("div", "props-editor");
  if (heading) wrapper.append(el("span", "palette-label", heading));
  const list = el("div", "props-rows");
  const source = value && typeof value === "object" && !Array.isArray(value) ? value : {};
  const rows = [];
  const seen = new Set();

  for (const key of suggestedKeys) {
    if (seen.has(key)) continue;
    seen.add(key);
    const hasOwn = Object.hasOwn(source, key);
    rows.push({
      key,
      valText: hasOwn ? formatPropValue(source[key]) : "",
      hasValue: hasOwn,
      suggested: true,
    });
  }
  for (const [key, val] of Object.entries(source)) {
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      key,
      valText: formatPropValue(val),
      hasValue: true,
      suggested: false,
    });
  }

  function commit() {
    const next = {};
    for (const row of rows) {
      const k = row.key.trim();
      if (!k) continue;
      if (row.suggested && !row.hasValue) continue;
      if (!row.suggested && !row.hasValue && row.valText === "") {
        next[k] = "";
        continue;
      }
      next[k] = parsePropValue(row.valText);
    }
    update(Object.keys(next).length ? next : null);
  }

  function draw(focusNewRow = false) {
    list.replaceChildren();
    for (const [index, row] of rows.entries()) {
      const rowEl = el("div", "prop-row");
      const keyInput = el("input", "prop-key");
      keyInput.type = "text";
      keyInput.value = row.key;
      keyInput.placeholder = "Prop 이름";
      keyInput.setAttribute("aria-label", "Prop 이름");
      if (row.suggested) {
        keyInput.readOnly = true;
        keyInput.title = "컴포넌트 선언 Prop";
      } else {
        keyInput.addEventListener("input", () => {
          row.key = keyInput.value;
          commit();
        });
      }

      const hasDefault = row.suggested && Object.hasOwn(defaults, row.key);
      const defaultValue = hasDefault ? defaults[row.key] : undefined;
      const defaultText = hasDefault ? formatPropValue(defaultValue) : "";
      const isMissing = () => row.suggested && !hasDefault && !row.hasValue;
      const isOverridden = () => {
        if (!row.suggested) return Boolean(row.key.trim());
        if (!hasDefault) return row.hasValue;
        return row.hasValue && !propValuesEqual(parsePropValue(row.valText), defaultValue);
      };
      const isUsingDefault = () => row.suggested && hasDefault && !isOverridden();

      const valInput = el("input", "prop-value");
      valInput.type = "text";
      valInput.value = row.valText;
      valInput.placeholder = hasDefault
        ? "기본값: " + defaultText
        : (row.suggested ? "필수 입력 (값 또는 {{ 표현식 }})" : "값 또는 {{ 표현식 }}");
      valInput.setAttribute("aria-label", (row.key || "Prop") + " 값");

      const badge = row.suggested ? el("span", "prop-badge") : null;
      const actionBtn = el("button", hasDefault ? "prop-remove prop-reset" : "prop-remove", hasDefault ? "↺" : "×");
      actionBtn.type = "button";
      actionBtn.title = hasDefault ? "기본값으로 되돌리기" : (row.suggested ? "입력값 초기화" : "삭제");
      actionBtn.setAttribute("aria-label", (row.key || "Prop") + (hasDefault ? " 기본값으로 되돌리기" : " 삭제"));

      const syncRowState = () => {
        const missing = isMissing();
        const overridden = isOverridden();
        const usingDefault = isUsingDefault();
        rowEl.classList.toggle("is-missing-prop", missing);
        rowEl.classList.toggle("is-overridden-prop", overridden);
        rowEl.classList.toggle("is-default-prop", usingDefault);
        if (badge) {
          if (missing) {
            badge.className = "prop-badge is-missing";
            badge.textContent = "필수";
          } else if (overridden) {
            badge.className = "prop-badge is-overridden";
            badge.textContent = "재정의됨";
          } else {
            badge.className = "prop-badge is-default";
            badge.textContent = "기본값";
          }
        }
        if (hasDefault) {
          actionBtn.disabled = !overridden && row.valText === defaultText;
        } else if (row.suggested) {
          actionBtn.disabled = !row.hasValue;
        }
      };

      valInput.addEventListener("input", () => {
        row.valText = valInput.value;
        row.hasValue = valInput.value !== "";
        syncRowState();
        commit();
      });

      actionBtn.addEventListener("click", () => {
        if (hasDefault) {
          row.valText = defaultText;
          row.hasValue = defaultText !== "";
          valInput.value = row.valText;
          syncRowState();
        } else if (row.suggested) {
          row.valText = "";
          row.hasValue = false;
          valInput.value = "";
          syncRowState();
        } else {
          rows.splice(index, 1);
          draw();
        }
        commit();
      });

      syncRowState();
      rowEl.append(keyInput, valInput, actionBtn);
      if (badge) rowEl.append(badge);
      list.append(rowEl);
      if (focusNewRow && index === rows.length - 1) {
        queueMicrotask(() => keyInput.focus());
      }
    }
  }

  const addBtn = el("button", "prop-add", "+ Prop 추가");
  addBtn.type = "button";
  addBtn.addEventListener("click", () => {
    rows.push({ key: "", valText: "", hasValue: false, suggested: false });
    draw(true);
  });

  draw();
  wrapper.append(list, addBtn);
  return wrapper;
}

function blockOption(kind, key, spec, value, update, meta = null) {
  if (key === "data") return dataOption(value, update);
  if (key === "items" && kind === "flex") return flexOptions(value, update);
  if (key === "items") return itemOptions(kind, value, update);
  if (key === "formats") return formatOptions(spec, value, update);
  if (key === "when") {
    return jsonOption(fieldLabels[key] ?? spec.title ?? key, value, update, false, null, {
      placeholder: "예: actual < target 또는 true (항상 표시)",
    });
  }
  if (key === "with") {
    return propsOption(value, update, meta?.props ?? [], meta?.defaults ?? {}, "Props (with)");
  }
  if (key === "target") return targetOptions(value, update);
  if (key === "repeat") return optionalObject(key, spec, value, update, { over: "" });
  if (key === "total") return optionalObject(key, spec, value, update, { sum: [] });
  if (key === "series" || (key === "columns" && kind === "table")) {
    const column = key === "columns";
    const model = optionSchema(optionSchema(spec).items);
    return optionList(column ? "열" : "계열", value, update, () => ({ field: column ? "" : "value" }),
      (item, change) => objectOptions(model, item, change, column ? { value: "계산식", width: "상대 너비" } : {}));
  }
  if (key === "width") {
    const box = el("div", "width-option");
    const inputField = field("너비", value, (input) => {
      update(input.value.trim() || null);
      syncPresets(input.value.trim() || null);
    }, { placeholder: "1, 50% 또는 60mm" });
    const input = inputField.querySelector("input");
    const presets = el("div", "width-presets");
    const choices = [["1/4", "1/4"], ["1/3", "1/3"], ["1/2", "1/2"], ["2/3", "2/3"], ["3/4", "3/4"], [null, "전체"]];
    const buttons = choices.map(([preset, label]) => {
      const btn = el("button", "preset-chip", label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        input.value = preset ?? "";
        update(preset);
        syncPresets(preset);
      });
      presets.append(btn);
      return [preset, btn];
    });
    function syncPresets(current) {
      const normalized = current === "" || current === "1" || current === "100%" || current === 1 ? null : String(current ?? "");
      for (const [preset, btn] of buttons) {
        const active = preset === null ? normalized === null || normalized === "" : normalized === preset;
        btn.setAttribute("aria-pressed", String(active));
      }
    }
    syncPresets(value);
    box.append(inputField, presets);
    return box;
  }
  if (key === "size" && kind === "spacer") {
    return scalarOption(key, spec, value, update, "빈 공간 높이 (in)", { min: "0" });
  }
  if (key === "height") {
    return scalarOption(key, { ...spec, exclusiveMinimum: 0 }, value, update,
      kind === "chart" ? "차트 높이 (in)" : "이미지 높이 (in)");
  }
  return scalarOption(key, spec, value, update, undefined, {
    ...(key === "text" && kind === "text" ? { multiline: true } : {}),
    ...(key === "columns" && ["metrics", "kv"].includes(kind) ? { min: "1" } : {}),
  });
}

function appendBlockOptions(kind, container, get = blockValue, set = setBlock) {
  const reference = state.blockSchema.discriminator.mapping[kind];
  const { properties } = optionSchema({ $ref: reference });
  const currentBlock = get === blockValue && typeof selected !== "undefined" ? selected?.blocks?.[blockIndex] : null;
  const compMeta = findComponentMeta("block", currentBlock) ?? (
    currentBlock?.componentProps ? { props: currentBlock.componentProps, defaults: currentBlock.componentDefaults ?? {} } : null
  );
  const hasComponentProps = Boolean(
    properties.with && (compMeta?.props?.length || (currentBlock?.with && Object.keys(currentBlock.with).length)),
  );
  if (hasComponentProps) {
    const propsSection = group("컴포넌트 Props (with)");
    propsSection.append(blockOption(kind, "with", properties.with, get("with"), (value) => set("with", value), compMeta));
    container.append(propsSection);
  }
  const layout = ["width", "min_height", "height", "grow", "transparent_background"];
  if (kind === "spacer") layout.push("size");
  const conditions = hasComponentProps ? ["id", "when", "repeat", "formats"] : ["id", "when", "repeat", "formats", "with"];
  const contents = Object.keys(properties).filter(
    key => key !== "type" && !layout.includes(key) && !conditions.includes(key) && key !== "with",
  );
  for (const [title, keys] of [["크기와 배경", layout], ["내용과 표시", contents], ["조건과 반복", conditions]]) {
    const fields = keys.filter(key => properties[key]);
    if (!fields.length) continue;
    const section = group(title);
    section.append(...fields.map(key => blockOption(kind, key, properties[key], get(key), (value) => set(key, value), compMeta)));
    container.append(section);
  }
}
