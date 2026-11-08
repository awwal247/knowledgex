// knowledgex/app/static/js/uploads.js
// Drag-and-drop / picker uploads. Shows the server's verification report for each file.
import { request } from "./api.js";
import { el, formatBytes, setBusy, statusBadge, toast } from "./ui.js";

const MAX_FILES = 10;

function reportView(entry) {
  const v = entry.verification || {};
  const rows = [
    ["Detected format", v.detected_format || "unknown"],
    ["Size", formatBytes(v.file_size)],
    ["Integrity", v.integrity || "unknown"],
    ["Malware scan", v.malware_scan || "unknown"],
    ["Eligible for processing", v.eligible ? "Yes" : "No"],
  ];
  const dl = el("dl", { class: "report" });
  rows.forEach(([k, val]) => dl.append(el("dt", { text: k }), el("dd", { text: String(val) })));
  const box = el("details", {}, el("summary", { text: "Verification report" }), dl);
  const notes = [...(v.rejection_reasons || []), ...(v.warnings || [])];
  if (notes.length) box.append(el("ul", {}, notes.map((n) => el("li", { text: n }))));
  return box;
}

export function init() {
  const root = document.querySelector("[data-uploader]");
  const input = root.querySelector('input[type="file"]');
  const zone = root.querySelector(".dropzone");
  const list = root.querySelector("[data-upload-list]");
  const button = root.querySelector("[data-upload-button]");
  let queue = [];

  const render = () => {
    list.replaceChildren(
      ...queue.map((file) =>
        el("li", { class: "upload-item" },
          el("div", { class: "grow" }, el("strong", { text: file.name }), el("div", { class: "muted small", text: formatBytes(file.size) })),
        ),
      ),
    );
    button.disabled = queue.length === 0;
  };

  const add = (files) => {
    const incoming = Array.from(files);
    if (queue.length + incoming.length > MAX_FILES) {
      toast(`Upload up to ${MAX_FILES} files at a time.`, "error");
      return;
    }
    queue = queue.concat(incoming);
    render();
  };

  input.addEventListener("change", () => { add(input.files); input.value = ""; });
  ["dragenter", "dragover"].forEach((name) =>
    zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.add("is-over"); }));
  ["dragleave", "drop"].forEach((name) =>
    zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.remove("is-over"); }));
  zone.addEventListener("drop", (e) => add(e.dataTransfer.files));

  button.addEventListener("click", async () => {
    if (!queue.length) return;
    const form = new FormData();
    queue.forEach((file) => form.append("files", file));
    setBusy(button, true, "Verifying and processing…");
    list.replaceChildren(el("li", { class: "muted", text: "Checking each file, then indexing it. This can take a moment." }));
    try {
      const { documents } = await request("/api/documents", { method: "POST", formData: form });
      list.replaceChildren(
        ...documents.map((entry) =>
          el("li", { class: "upload-item" },
            el("div", { class: "grow" },
              el("strong", { text: entry.filename }),
              entry.status_detail ? el("div", { class: "small muted", text: entry.status_detail }) : null,
              reportView(entry),
              entry.status === "indexed" ? el("a", { href: `/documents/${entry.id}`, text: "Open workspace" }) : null,
            ),
            statusBadge(entry.status),
          ),
        ),
      );
      queue = [];
      button.disabled = true;
      if (documents.some((d) => d.status === "indexed")) {
        toast("Upload finished. Refresh to see it in your list.", "success");
        const refresh = root.querySelector("[data-refresh]");
        if (refresh) refresh.classList.remove("hidden");
      }
    } catch (error) {
      list.replaceChildren();
      render();
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
      button.disabled = queue.length === 0;
    }
  });
  render();
}
