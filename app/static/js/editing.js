// knowledgex/app/static/js/editing.js
// Edit proposals with before/after preview, accept/reject, and version history.
// Nothing is saved as a new version until the person accepts AND the server confirms.
import { request } from "./api.js";
import { confirmDialog, el, setBusy, toast } from "./ui.js";

function diffView(changes) {
  if (!changes || !changes.length) return el("p", { class: "muted", text: "The proposal made no visible changes." });
  return el("div", {}, changes.map((c) =>
    el("div", { class: "diff-item" },
      el("div", { class: "diff-loc", text: c.location || "Change" }),
      el("div", { class: "diff-before" }, el("span", { class: "diff-label", text: "Before" }), c.before == null ? "(empty)" : String(c.before)),
      el("div", { class: "diff-after" }, el("span", { class: "diff-label", text: "After" }), c.after == null ? "(empty)" : String(c.after)))));
}

export function init() {
  const root = document.querySelector("[data-editor]");
  const fixed = root.dataset.docId || "";
  const select = root.querySelector("[data-doc-select]");
  const instruction = root.querySelector("[data-instruction]");
  const propose = root.querySelector("[data-propose]");
  const modelSelect = root.querySelector("[data-model-select]");
  const proposals = root.querySelector("[data-proposals]");
  const versions = root.querySelector("[data-versions]");
  const docId = () => fixed || (select && select.value) || "";

  async function refresh() {
    const id = docId();
    if (!id) { proposals.replaceChildren(); versions.replaceChildren(); return; }
    try {
      const [p, v] = await Promise.all([
        request(`/api/documents/${id}/edit-proposals`),
        request(`/api/documents/${id}/versions`),
      ]);
      renderProposals(id, p.proposals);
      renderVersions(id, v.versions, v.current);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function renderProposals(id, items) {
    proposals.replaceChildren(...items.map((item) => {
      const accept = el("button", { class: "btn btn-primary btn-small", type: "button", text: "Accept" });
      const reject = el("button", { class: "btn btn-secondary btn-small", type: "button", text: "Reject" });
      const act = async (button, path, verb) => {
        setBusy(button, true, `${verb}…`);
        accept.disabled = reject.disabled = true;
        try {
          await request(`/api/documents/${id}/edit-proposals/${item.id}/${path}`, { method: "POST" });
          toast(path === "accept" ? "Edit accepted and saved as a new version." : "Edit rejected. Nothing was changed.", "success");
          refresh();
        } catch (error) {
          accept.disabled = reject.disabled = false;
          setBusy(button, false);
          toast(error.message, "error");
        }
      };
      accept.addEventListener("click", () => act(accept, "accept", "Accepting"));
      reject.addEventListener("click", () => act(reject, "reject", "Rejecting"));
      return el("div", { class: "card mb-4" },
        el("h4", { text: item.change_description || "Proposed edit" }),
        diffView(item.changes),
        el("div", { class: "row mt-4" }, accept, reject));
    }));
    if (!items.length) proposals.append(el("p", { class: "muted", text: "No pending edit proposals." }));
  }

  function renderVersions(id, items, current) {
    const original = el("li", {},
      el("div", { class: "grow" }, el("strong", { text: "Original file" }), current === "original" ? el("span", { class: "badge badge-accepted", text: "current" }) : null),
      current === "original" ? null : restoreButton("Restore original", async () => request(`/api/documents/${id}/versions/original/restore`, { method: "POST" })));
    const rows = items.filter((v) => v.state === "accepted").reverse().map((v) =>
      el("li", {},
        el("div", { class: "grow" },
          el("strong", { text: `Version ${v.version_number}` }), " ",
          v.id === current ? el("span", { class: "badge badge-accepted", text: "current" }) : null,
          el("div", { class: "muted small", text: v.change_description || "" })),
        v.id === current ? null : restoreButton("Restore", () => request(`/api/documents/${id}/versions/${v.id}/restore`, { method: "POST" })),
        v.id === current ? null : deleteButton(id, v)));
    versions.replaceChildren(original, ...rows);

    function restoreButton(label, call) {
      const button = el("button", { class: "btn btn-secondary btn-small", type: "button", text: label });
      button.addEventListener("click", async () => {
        setBusy(button, true, "Restoring…");
        try { await call(); toast("Restored as a new version.", "success"); refresh(); }
        catch (error) { setBusy(button, false); toast(error.message, "error"); }
      });
      return button;
    }
  }

  function deleteButton(id, version) {
    const button = el("button", { class: "btn btn-secondary btn-small", type: "button", text: "Delete" });
    button.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: `Delete version ${version.version_number}?`,
        message: "This version's file will be permanently removed. The original file is never deleted this way.",
        confirmLabel: "Delete version",
        danger: true,
      });
      if (!ok) return;
      setBusy(button, true, "Deleting…");
      try { await request(`/api/documents/${id}/versions/${version.id}`, { method: "DELETE" }); toast("Version deleted.", "success"); refresh(); }
      catch (error) { setBusy(button, false); toast(error.message, "error"); }
    });
    return button;
  }

  propose.addEventListener("click", async () => {
    const id = docId();
    const text = instruction.value.trim();
    if (!id) { toast("Choose a document first.", "error"); return; }
    if (!text) { toast("Describe the change you want.", "error"); return; }
    setBusy(propose, true, "Preparing preview…");
    try {
      await request(`/api/documents/${id}/edit-proposals`, {
        method: "POST",
        json: { instruction: text, model: modelSelect && modelSelect.value || undefined },
      });
      instruction.value = "";
      toast("Preview ready. Review it below, then accept or reject.", "success");
      refresh();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(propose, false);
    }
  });

  if (select) select.addEventListener("change", refresh);
  refresh();
}
