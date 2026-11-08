// knowledgex/app/static/js/analysis.js
// Runs analysis tasks and comparisons against the server and renders the results as text.
import { request } from "./api.js";
import { el, setBusy, toast } from "./ui.js";

function citationList(citations) {
  if (!citations || !citations.length) return null;
  return el("ul", { class: "sources" }, citations.map((c) =>
    el("li", {}, el("span", { class: "cite", text: `[${c.tag}]` }), ` ${c.filename}${c.page_number ? `, page ${c.page_number}` : ""}`)));
}

function renderResult(out, data) {
  out.replaceChildren();
  if (data.keywords) {
    out.append(el("div", { class: "chips" }, data.keywords.map((k) =>
      el("span", { class: "badge", text: `${k.term} · ${k.count}` }))));
    return;
  }
  if (data.task === "numeric") {
    const sheets = Object.entries(data.result || {});
    if (!sheets.length) { out.append(el("p", { class: "muted", text: "No numeric columns were found." })); return; }
    sheets.forEach(([name, info]) => {
      out.append(el("h4", { text: `${name} (${info.rows} rows)` }));
      const cols = Object.entries(info.numeric || {});
      if (!cols.length) { out.append(el("p", { class: "muted small", text: "No numeric columns." })); return; }
      const head = el("tr", {}, ["Column", "Count", "Sum", "Mean", "Min", "Max", "Std"].map((h) => el("th", { text: h })));
      const rows = cols.map(([col, s]) => el("tr", {}, [col, s.count, s.sum, s.mean, s.min, s.max, s.std].map((v) =>
        el("td", { text: typeof v === "number" ? String(Math.round(v * 1000) / 1000) : String(v) }))));
      out.append(el("div", { class: "table-wrap" }, el("table", { class: "table" }, el("thead", {}, head), el("tbody", {}, rows))));
    });
    return;
  }
  out.append(el("div", { class: "result-box", text: data.result || "" }));
  if (data.truncated) out.append(el("p", { class: "small muted", text: "Long document: only the first part of the indexed text was analysed." }));
  const cites = citationList(data.citations);
  if (cites) out.append(el("h5", { class: "mt-4", text: "Sources" }), cites);
  out.append(el("p", { class: "small muted", text: "AI-generated. Check the cited passages before relying on it." }));
}

export function init() {
  const root = document.querySelector("[data-analysis]");
  const out = root.querySelector("[data-result]");
  const modelSelect = root.querySelector("[data-model-select]");
  const focus = root.querySelector("[data-focus]");
  const fixed = root.dataset.docId || "";
  const select = root.querySelector("[data-doc-select]");

  async function run(button, call) {
    setBusy(button, true, "Working…");
    out.replaceChildren(el("p", { class: "muted", text: "Running…" }));
    try {
      renderResult(out, await call());
    } catch (error) {
      out.replaceChildren();
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  root.querySelectorAll("[data-task]").forEach((button) => {
    button.addEventListener("click", () => {
      const id = fixed || (select && select.value);
      if (!id) { toast("Choose a document first.", "error"); return; }
      run(button, () => request(`/api/documents/${id}/analysis`, {
        method: "POST",
        json: { task: button.dataset.task, focus: focus ? focus.value : "", model: modelSelect && modelSelect.value || undefined },
      }));
    });
  });

  const compare = root.querySelector("[data-compare]");
  if (compare) {
    compare.addEventListener("click", () => {
      const ids = Array.from(root.querySelectorAll('input[name="compare-doc"]:checked')).map((i) => i.value);
      if (ids.length < 2 || ids.length > 5) { toast("Select between 2 and 5 documents.", "error"); return; }
      run(compare, () => request("/api/analysis/compare", {
        method: "POST",
        json: { document_ids: ids, focus: focus ? focus.value : "", model: modelSelect && modelSelect.value || undefined },
      }));
    });
  }
}
