// knowledgex/app/static/js/optimistic-ui.js
// "Update first, sync later" for reversible actions only (favourites).
// Document deletion is NOT optimistic: it waits for the server and shows progress.
import { request } from "./api.js";
import { confirmDialog, toast } from "./ui.js";

// Latest-request-wins counter per document, so a slow older response can't overwrite newer state.
const latest = new Map();

function paint(button, value) {
  button.setAttribute("aria-pressed", String(value));
  button.textContent = value ? "★ Favourite" : "☆ Favourite";
}

export function init() {
  document.querySelectorAll("[data-fav]").forEach((button) => {
    button.addEventListener("click", async () => {
      const id = button.dataset.fav;
      const previous = button.getAttribute("aria-pressed") === "true";
      const next = !previous;
      const ticket = (latest.get(id) || 0) + 1;
      latest.set(id, ticket);
      paint(button, next);
      button.classList.add("is-pending");
      try {
        await request(`/api/documents/${id}/favorite`, { method: "PATCH", json: { is_favorite: next } });
        if (latest.get(id) === ticket) button.classList.remove("is-pending");
      } catch (error) {
        if (latest.get(id) === ticket) {
          paint(button, previous);
          button.classList.remove("is-pending");
          toast("Not saved: " + error.message, "error");
        }
      }
    });
  });

  document.querySelectorAll("[data-delete-doc]").forEach((button) => {
    button.addEventListener("click", async () => {
      const id = button.dataset.deleteDoc;
      const ok = await confirmDialog({
        title: "Delete this document?",
        message: `"${button.dataset.name}" and everything derived from it (versions, indexed passages) will be permanently removed.`,
        confirmLabel: "Delete document",
        danger: true,
      });
      if (!ok) return;
      button.disabled = true;
      button.textContent = "Deleting…";
      try {
        await request(`/api/documents/${id}`, { method: "DELETE" });
        toast("Document deleted.", "success");
        const redirect = button.dataset.redirect;
        if (redirect) window.location.assign(redirect);
        else (button.closest("[data-doc-row]") || button).remove();
      } catch (error) {
        button.disabled = false;
        button.textContent = "Delete";
        toast(error.message, "error");
      }
    });
  });
}
