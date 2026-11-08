// knowledgex/app/static/js/settings.js
// Privacy & Security actions. Destructive actions wait for the server; none are optimistic.
import { request } from "./api.js";
import { confirmDialog, setBusy, toast } from "./ui.js";

export function init() {
  const root = document.querySelector("[data-settings]");

  const deleteConvos = root.querySelector("[data-delete-conversations]");
  if (deleteConvos) {
    deleteConvos.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Delete all conversations?",
        message: "Every conversation and message will be permanently removed. Documents are not affected.",
        confirmLabel: "Delete all",
        danger: true,
      });
      if (!ok) return;
      setBusy(deleteConvos, true, "Deleting…");
      try {
        const { deleted } = await request("/api/settings/privacy/delete-conversations", { method: "POST", json: {} });
        toast(`Deleted ${deleted} conversation(s).`, "success");
        const count = root.querySelector("[data-convo-count]");
        if (count) count.textContent = "0";
      } catch (error) {
        toast(error.message, "error");
      } finally {
        setBusy(deleteConvos, false);
      }
    });
  }

  const deleteAccount = root.querySelector("[data-delete-account]");
  if (deleteAccount) {
    deleteAccount.addEventListener("click", async () => {
      const values = await confirmDialog({
        title: "Delete your account?",
        message: "This permanently removes your account, documents, versions, indexed passages and conversations. It can't be undone. Type DELETE and enter your password to confirm.",
        confirmLabel: "Delete my account",
        danger: true,
        fields: [
          { name: "confirm", label: "Type DELETE" },
          { name: "password", label: "Password", type: "password" },
        ],
      });
      if (!values) return;
      setBusy(deleteAccount, true, "Deleting…");
      try {
        const result = await request("/api/settings/privacy/delete-account", {
          method: "POST",
          json: { confirm: values.confirm, password: values.password },
        });
        toast(result.message || "Your account was deleted.", "success");
        setTimeout(() => window.location.assign("/login"), 1500);
      } catch (error) {
        setBusy(deleteAccount, false);
        toast(error.message, "error");
      }
    });
  }
}
