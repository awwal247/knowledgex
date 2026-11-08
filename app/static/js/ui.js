// knowledgex/app/static/js/ui.js
// Small shared UI helpers: element builder, toasts, confirmation dialog, formatting.

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("data-") || key.startsWith("aria-") || key === "role" || key === "type" || key === "href" || key === "for" || key === "id" || key === "name" || key === "value" || key === "title") {
      node.setAttribute(key, value === true ? "" : value);
    } else node[key] = value;
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function toast(message, kind = "info", ms = 5000) {
  const host = document.getElementById("toasts");
  if (!host) return;
  const node = el("div", { class: `toast toast-${kind}`, role: kind === "error" ? "alert" : "status", text: message });
  host.append(node);
  setTimeout(() => node.remove(), ms);
}

// Resolves true when confirmed. Optional `input` asks the person to type a phrase or password.
export function confirmDialog({ title, message, confirmLabel = "Confirm", danger = false, fields = [] }) {
  return new Promise((resolve) => {
    const dialog = el("dialog", { class: "dialog", "aria-labelledby": "dlg-title" });
    const form = el("form", { method: "dialog" });
    form.append(el("h3", { id: "dlg-title", text: title }), el("p", { text: message }));
    const inputs = {};
    fields.forEach((field, index) => {
      const id = `dlg-field-${index}`;
      const input = el("input", { class: "input", id, type: field.type || "text", autocomplete: "off" });
      inputs[field.name] = input;
      form.append(el("div", { class: "field" }, el("label", { for: id, text: field.label }), input));
    });
    const cancel = el("button", { class: "btn btn-secondary", type: "button", text: "Cancel" });
    const ok = el("button", { class: `btn ${danger ? "btn-danger" : "btn-primary"}`, type: "submit", text: confirmLabel });
    form.append(el("div", { class: "dialog-actions" }, cancel, ok));
    dialog.append(form);
    document.body.append(dialog);
    let result = null;
    cancel.addEventListener("click", () => dialog.close());
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      result = {};
      for (const [name, input] of Object.entries(inputs)) result[name] = input.value;
      dialog.close();
    });
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve(fields.length ? result : result !== null);
    });
    dialog.showModal();
    (Object.values(inputs)[0] || ok).focus();
  });
}

export function formatBytes(n) {
  if (!Number.isFinite(n)) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function statusBadge(status) {
  return el("span", { class: `badge badge-${status}`, text: status });
}

export function setBusy(button, busy, label) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.disabled = true;
    if (label) button.textContent = label;
  } else {
    button.disabled = false;
    if (button.dataset.label) button.textContent = button.dataset.label;
  }
}

export function populateModels(select, models) {
  select.replaceChildren(el("option", { value: "", text: "Automatic (first free model)" }));
  for (const model of models) {
    select.append(el("option", { value: model.id, text: model.name || model.id }));
  }
}
