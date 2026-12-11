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
  delta_format: "예: +percent:1", over: "예: regions", when: "예: show_summary",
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
  if (!node.type) return jsonOption(label, value, update, false);
  return field(label, value, (input) => update(input.value || (node.default === undefined ? "" : null)), {
    placeholder: optionPlaceholders[key] ?? node.default ?? "", ...attrs,
  });
}

function jsonOption(label, value, update, multiline = true, empty = null) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, multiline ? 2 : 0);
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
  }, { multiline, class: "data-source", placeholder: "값 또는 데이터 표현식" });
}

function dataOption(value, update) {
  let linked = typeof value === "string";
  let expression = linked ? value : "";
  let data = linked ? [] : value ?? [];
  const panel = el("div", "option-list");
  const body = el("div", "option-group");
  const draw = () => {
    if (linked) {
      body.replaceChildren(field("데이터 표현식", expression, (input) => {
        expression = input.value;
        update(expression);
      }, { placeholder: "예: monthly" }));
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
  panel.append(selectField("데이터 입력 방식", [["linked", "데이터 연결"], ["direct", "JSON 직접 입력"]],
    linked ? "linked" : "direct", (mode) => {
      linked = mode === "linked";
      update(linked ? expression : data);
      draw();
    }), body);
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
  let values = Array.isArray(value) ? value : [];
  let expression = typeof value === "string" ? value : "";
  let linked = typeof value === "string";
  const body = el("div", "option-group");
  const draw = () => {
    body.replaceChildren(linked ?
      field("데이터 표현식", expression, (input) => {
        expression = input.value;
        update(expression);
      }, { placeholder: "예: kpis" }) :
      optionList(label, values, (items) => {
        values = items;
        update(items);
      }, initial, (item, change) => objectOptions(schema, item, change)));
  };
  panel.append(selectField("항목 입력 방식", [["linked", "데이터 연결"], ["direct", "직접 입력"]],
    linked ? "linked" : "direct", (mode) => {
      linked = mode === "linked";
      if (!linked && values.length === 0) values = [initial()];
      update(linked ? expression : values);
      draw();
    }), body);
  draw();
  return panel;
}

function targetOptions(value, update) {
  const panel = el("div", "option-group");
  const body = el("div");
  let target = value ?? "";
  const draw = () => {
    if (target.startsWith("#")) {
      const destinations = state.pages.map((page) => ["#" + page.id, page.edits.title || page.title || page.id]);
      if (!destinations.some(([id]) => id === target)) destinations.push([target, target.slice(1)]);
      body.replaceChildren(selectField("이동할 페이지", destinations, target, update));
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

function blockOption(kind, key, spec, value, update) {
  if (key === "data") return dataOption(value, update);
  if (key === "items" && kind === "flex") return flexOptions(value, update);
  if (key === "items") return itemOptions(kind, value, update);
  if (key === "formats") return formatOptions(spec, value, update);
  if (key === "with") return jsonOption("템플릿 변수 (JSON)", value, update);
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
    return field("너비", value, (input) => update(input.value.trim() || null), { placeholder: "1, 50% 또는 60mm" });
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
  const layout = ["width", "min_height", "height", "grow", "transparent_background"];
  if (kind === "spacer") layout.push("size");
  const conditions = ["id", "when", "repeat", "formats", "with"];
  const contents = Object.keys(properties).filter(key => key !== "type" && !layout.includes(key) && !conditions.includes(key));
  for (const [title, keys] of [["크기와 배경", layout], ["내용과 표시", contents], ["조건과 반복", conditions]]) {
    const fields = keys.filter(key => properties[key]);
    if (!fields.length) continue;
    const section = group(title);
    section.append(...fields.map(key => blockOption(kind, key, properties[key], get(key), (value) => set(key, value))));
    container.append(section);
  }
}
