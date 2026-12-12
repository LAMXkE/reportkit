"use strict";

function setupProof({ byId, request, payload }) {
  const dialog = byId("proof-dialog");
  const format = byId("proof-format");
  const status = byId("proof-status");
  const nav = byId("proof-nav");
  const number = byId("proof-number");
  const prev = byId("proof-prev");
  const next = byId("proof-next");
  const view = byId("proof-view");
  const image = byId("proof-image");
  const html = byId("proof-html");
  const download = byId("proof-download");
  const retry = byId("proof-retry");
  const zoom = byId("proof-zoom");
  let proof;
  let generation = 0;
  let page = 1;

  function reset() {
    generation++;
    proof = null;
    nav.hidden = download.hidden = html.hidden = image.hidden = retry.hidden = true;
    html.removeAttribute("srcdoc");
    image.removeAttribute("src");
    download.removeAttribute("href");
  }

  function resize() {
    const fit = zoom.value === "fit";
    image.style.width = (Number(zoom.value) || 1) * 100 + "%";
    image.style.height = fit ? "100%" : "auto";
  }

  async function showPage(target) {
    if (!proof?.count) return;
    const version = ++generation;
    page = Math.max(1, Math.min(proof.count, Math.trunc(target) || 1));
    number.value = page;
    prev.disabled = page === 1;
    next.disabled = page === proof.count;
    image.hidden = true;
    status.textContent = page + "쪽을 불러오는 중…";
    try {
      const result = await request("proof-page", { token: proof.token, page });
      if (generation !== version) return;
      image.src = result.image;
      await image.decode();
      if (generation !== version) return;
      image.alt = proof.filename + " · " + page + "쪽";
      resize();
      image.hidden = false;
      view.scrollTo(0, 0);
      const source = proof.engine === "PDF" ? "PDF 원본" : proof.engine + " 인쇄 결과";
      status.textContent = proof.filename + " · " + source +
        (proof.engine === "LibreOffice" ? " · 다른 앱에서는 배치가 달라질 수 있습니다." : "") +
        (proof.warnings?.length ? " · " + proof.warnings.join(" · ") : "");
    } catch (error) {
      if (generation === version) status.textContent = error.message;
    }
  }

  async function prepare() {
    reset();
    const version = generation;
    format.disabled = true;
    const fmt = format.value;
    status.textContent = fmt.toUpperCase() + " 출력 파일을 만드는 중…" +
      (fmt === "hwpx" ? " 한글에서 파일 접근 확인을 요청할 수 있습니다." : "");
    try {
      const result = await request("proof", { ...payload(), format: fmt });
      if (generation !== version) return;
      proof = result;
      format.disabled = false;
      download.href = "original/" + result.token;
      download.download = result.filename;
      download.hidden = false;
      if (result.warning) {
        retry.hidden = false;
        status.textContent = result.warning + " 원본을 내려받아 확인할 수 있습니다.";
      } else if (fmt === "html") {
        html.srcdoc = result.markup;
        html.hidden = false;
        status.textContent = result.filename + " · HTML 원본 · 창 너비에 따라 배치가 달라집니다.";
      } else {
        number.max = result.count;
        byId("proof-total").textContent = "/ " + result.count;
        nav.hidden = false;
        showPage(1);
      }
    } catch (error) {
      if (generation === version) {
        status.textContent = "출력 미리보기 실패 · " + error.message;
        retry.hidden = false;
        format.disabled = false;
      }
    }
  }

  byId("open-proof").addEventListener("click", () => {
    const selected = byId("preview-format");
    format.replaceChildren(...Array.from(selected.options, (opt) => opt.cloneNode(true)));
    format.value = selected.value;
    dialog.showModal();
    prepare();
  });
  byId("proof-close").addEventListener("click", () => dialog.close());
  retry.addEventListener("click", prepare);
  dialog.addEventListener("close", reset);
  prev.addEventListener("click", () => showPage(page - 1));
  next.addEventListener("click", () => showPage(page + 1));
  number.addEventListener("change", () => showPage(Number(number.value)));
  zoom.addEventListener("change", resize);
  format.addEventListener("change", prepare);
  dialog.addEventListener("keydown", (event) => {
    if (nav.hidden || event.target.matches("input, select")) return;
    if (["ArrowRight", "ArrowLeft"].includes(event.key)) {
      event.preventDefault();
      showPage(page + (event.key === "ArrowRight" ? 1 : -1));
    }
  });
}
