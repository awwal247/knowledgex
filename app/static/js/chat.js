// knowledgex/app/static/js/chat.js
// Document chat with real SSE streaming. Partial answers are never shown as saved.
import { request, streamEvents } from "./api.js";
import { confirmDialog, el, setBusy, toast } from "./ui.js";

const TAG_SPLIT = /(\[(?:S|W)\d+\])/;
const TAG_ONLY = /^\[(?:S|W)\d+\]$/;

function renderBody(container, text) {
  container.replaceChildren(
    ...text.split(TAG_SPLIT).map((part) =>
      TAG_ONLY.test(part)
        ? el("span", { class: part.startsWith("[W") ? "cite cite-web" : "cite", text: part })
        : document.createTextNode(part),
    ),
  );
}

function locationText(c) {
  const bits = [];
  if (c.page_number) bits.push(`page ${c.page_number}`);
  const loc = c.location || {};
  if (loc.sheet) bits.push(`sheet ${loc.sheet}`);
  if (loc.slide) bits.push(`slide ${loc.slide}`);
  if (loc.section) bits.push(`section ${loc.section}`);
  return bits.length ? ` (${bits.join(", ")})` : "";
}

function sourcesView(documentCitations, external) {
  const wrap = el("div", {});
  if (documentCitations && documentCitations.length) {
    wrap.append(el("h5", { class: "mt-4", text: "From your documents" }));
    wrap.append(el("ul", { class: "sources" }, documentCitations.map((c) =>
      el("li", {}, el("span", { class: "cite", text: `[${c.tag}]` }), " ", `${c.filename}${locationText(c)}`,
        c.snippet ? el("div", { class: "muted small", text: c.snippet }) : null))));
  }
  if (external && external.length) {
    wrap.append(el("h5", { class: "mt-4", text: "External web sources (not from your documents)" }));
    wrap.append(el("ul", { class: "sources sources-web" }, external.map((w) =>
      el("li", {}, el("span", { class: "cite cite-web", text: `[${w.tag}]` }), " ",
        el("a", { href: w.url, rel: "noopener noreferrer", target: "_blank", text: w.title || w.url })))));
  }
  return wrap;
}

function messageNode(role, text, citations, external) {
  const body = el("div", { class: "msg-body" });
  renderBody(body, text);
  const node = el("article", { class: `msg msg-${role}` }, el("div", { class: "visually-hidden", text: role === "user" ? "You said" : "Answer" }), body);
  if (role === "assistant") node.append(sourcesView(citations, external));
  return node;
}

export function init() {
  const root = document.querySelector("[data-chat]");
  const list = root.querySelector("[data-messages]");
  const form = root.querySelector("[data-chat-form]");
  const input = form.querySelector("textarea");
  const send = form.querySelector('button[type="submit"]');
  const stop = form.querySelector("[data-stop]");
  const modelSelect = root.querySelector("[data-model-select]");
  const web = root.querySelector("[data-web]");
  const fixedDoc = root.dataset.docId || "";
  let conversationId = root.dataset.conversation || "";
  let controller = null;

  const scroll = () => list.lastElementChild && list.lastElementChild.scrollIntoView({ block: "end" });
  const selectedDocs = () => Array.from(root.querySelectorAll('input[name="doc"]:checked')).map((i) => i.value);

  async function loadHistory() {
    if (!conversationId) return;
    try {
      const data = await request(`/api/conversations/${conversationId}/messages`);
      list.replaceChildren(...data.messages.map((m) => messageNode(m.role, m.content, m.citations, m.external_sources)));
      const ids = new Set(data.conversation.document_ids);
      root.querySelectorAll('input[name="doc"]').forEach((i) => { i.checked = ids.has(i.value); });
      scroll();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || controller) return; // guards duplicate submissions
    const docs = fixedDoc ? [fixedDoc] : selectedDocs();
    if (!docs.length) { toast("Select at least one document to ask about.", "error"); return; }

    const mine = messageNode("user", question);
    const reply = el("article", { class: "msg msg-assistant" }, el("div", { class: "msg-body typing", "aria-live": "polite" }));
    list.append(mine, reply);
    scroll();
    input.value = "";
    setBusy(send, true, "Answering…");
    stop.classList.remove("hidden");
    controller = new AbortController();

    const body = reply.querySelector(".msg-body");
    let text = "";
    let completed = false;
    const url = fixedDoc ? `/api/documents/${fixedDoc}/chat` : "/api/chat/stream";
    const payload = { question, model: modelSelect && modelSelect.value || undefined, web_research: !!(web && web.checked) };
    if (conversationId) payload.conversation_id = conversationId;
    if (!fixedDoc) payload.document_ids = docs;

    try {
      await streamEvents(url, payload, {
        meta: (m) => {
          if (m.insufficient_evidence) body.dataset.note = "No relevant passages were found.";
          if (m.flagged_passages) toast(`${m.flagged_passages} retrieved passage(s) contained instruction-like text and were treated as data only.`, "info");
        },
        notice: (n) => toast(n.message, "info"),
        delta: (d) => { text += d.text; body.textContent = text; scroll(); },
        citations: (c) => {
          body.classList.remove("typing");
          renderBody(body, text);
          reply.append(sourcesView(c.document, c.external));
        },
        done: (d) => {
          completed = true;
          conversationId = d.conversation_id;
          history.replaceState(null, "", `/chat/${conversationId}`);
        },
        error: (e) => { toast(e.message, "error"); },
      }, controller.signal);
    } catch (error) {
      if (error.name !== "AbortError") toast(error.message, "error");
    } finally {
      body.classList.remove("typing");
      if (!completed) {
        // Nothing was saved server-side for an unfinished answer; say so instead of implying it was.
        reply.append(el("p", { class: "small muted", text: "This answer didn't finish and wasn't saved. Ask again to retry." }));
        input.value = input.value || question;
      }
      controller = null;
      setBusy(send, false);
      stop.classList.add("hidden");
      input.focus();
    }
  });

  stop.addEventListener("click", () => controller && controller.abort());
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) form.requestSubmit();
  });

  root.querySelectorAll("[data-delete-convo]").forEach((button) => {
    button.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Delete this conversation?",
        message: "The messages will be permanently removed. Your documents are not affected.",
        confirmLabel: "Delete conversation",
        danger: true,
      });
      if (!ok) return;
      try {
        await request(`/api/conversations/${button.dataset.deleteConvo}`, { method: "DELETE" });
        if (button.dataset.deleteConvo === conversationId) window.location.assign("/chat");
        else button.closest("li").remove();
      } catch (error) {
        toast(error.message, "error");
      }
    });
  });

  loadHistory();
}
