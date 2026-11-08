// knowledgex/app/static/js/conversion.js
// Export / convert an authorised copy, and generate new files. Conversion limitations are shown, not hidden.
import { downloadFile, request, saveBlob } from "./api.js";
import { el, setBusy, toast } from "./ui.js";

function showWarnings(host, warnings) {
  host.replaceChildren();
  if (!warnings || !warnings.length) return;
  host.append(el("div", { class: "alert alert-warning", role: "status" },
    el("strong", { text: "Conversion notes" }),
    el("ul", {}, warnings.map((w) => el("li", { text: w })))));
}

async function loadFormats(select, id) {
  select.replaceChildren(new Option("Loading formats…", ""));
  try {
    const { formats } = await request(`/api/documents/${id}/export/formats`);
    select.replaceChildren(...formats.map((f) => new Option(f.toUpperCase(), f)));
    if (!formats.length) select.replaceChildren(new Option("No formats available", ""));
  } catch (error) {
    select.replaceChildren(new Option("Unavailable", ""));
    toast(error.message, "error");
  }
}

function initExport(root) {
  const fixed = root.dataset.docId || "";
  const docSelect = root.querySelector("[data-doc-select]");
  const formatSelect = root.querySelector("[data-format-select]");
  const versionSelect = root.querySelector("[data-version-select]");
  const button = root.querySelector("[data-export-button]");
  const notes = root.querySelector("[data-warnings]");
  const docId = () => fixed || (docSelect && docSelect.value) || "";

  async function loadVersions() {
    const id = docId();
    if (!versionSelect) return;
    versionSelect.replaceChildren(new Option("Current version", "current"), new Option("Original file", "original"));
    if (!id) return;
    try {
      const { versions } = await request(`/api/documents/${id}/versions`);
      versions.filter((v) => v.state === "accepted").forEach((v) =>
        versionSelect.append(new Option(`Version ${v.version_number}`, v.id)));
    } catch (e) { /* the two defaults still work */ }
  }

  async function onDocChange() {
    const id = docId();
    notes.replaceChildren();
    if (!id) { formatSelect.replaceChildren(new Option("Choose a document", "")); return; }
    await loadFormats(formatSelect, id);
    loadVersions();
  }

  button.addEventListener("click", async () => {
    const id = docId();
    if (!id || !formatSelect.value) { toast("Choose a document and a format.", "error"); return; }
    setBusy(button, true, "Preparing file…");
    try {
      const { blob, filename, warnings } = await downloadFile(`/api/documents/${id}/export`, {
        format: formatSelect.value,
        version: versionSelect ? versionSelect.value : "current",
      }, `export.${formatSelect.value}`);
      saveBlob(blob, filename);
      showWarnings(notes, warnings);
      toast("Your file is ready.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  });

  if (docSelect) docSelect.addEventListener("change", onDocChange);
  onDocChange();
}

function initGenerate(root) {
  const prompt = root.querySelector("[data-prompt]");
  const format = root.querySelector("[data-gen-format]");
  const button = root.querySelector("[data-generate-button]");
  const modelSelect = root.querySelector("[data-model-select]");
  const notes = root.querySelector("[data-warnings]");
  button.addEventListener("click", async () => {
    const text = prompt.value.trim();
    if (!text) { toast("Describe what to generate.", "error"); return; }
    const ids = Array.from(root.querySelectorAll('input[name="gen-doc"]:checked')).map((i) => i.value);
    setBusy(button, true, "Generating…");
    try {
      const { blob, filename, warnings } = await downloadFile("/api/generate", {
        prompt: text,
        format: format.value,
        document_ids: ids.length ? ids : undefined,
        model: modelSelect && modelSelect.value || undefined,
      }, `generated.${format.value}`);
      saveBlob(blob, filename);
      showWarnings(notes, warnings);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  });
}

export function init() {
  document.querySelectorAll("[data-export]").forEach(initExport);
  document.querySelectorAll("[data-generate]").forEach(initGenerate);
}
