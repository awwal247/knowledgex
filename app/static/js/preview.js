// knowledgex/app/static/js/preview.js
// Shows the first indexed passages of a document in the workspace (text only, via textContent).
import { request } from "./api.js";
import { el } from "./ui.js";

export async function init() {
  const root = document.querySelector("[data-preview]");
  try {
    const { passages, total } = await request(`/api/documents/${root.dataset.docId}/preview`);
    if (!passages.length) {
      root.replaceChildren(el("p", { class: "muted", text: "No indexed text to preview." }));
      return;
    }
    root.replaceChildren(
      ...passages.map((p) => el("div", { class: "result-box mb-4" },
        p.page_number ? el("div", { class: "small muted", text: `Page ${p.page_number}` }) : null, p.text)),
      el("p", { class: "small muted", text: `Showing the first ${passages.length} of ${total} indexed passages.` }),
    );
  } catch (error) {
    root.replaceChildren(el("p", { class: "muted", text: error.message }));
  }
}
