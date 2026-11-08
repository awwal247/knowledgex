// knowledgex/app/static/js/api.js
// Fetch helpers: CSRF header, JSON errors, file downloads and POST-based SSE.

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export function csrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.content : "";
}

async function errorFrom(response) {
  let message = "Something went wrong. Try again.";
  try {
    const data = await response.json();
    if (data && data.error && data.error.message) message = data.error.message;
  } catch (e) { /* non-JSON error body */ }
  if (response.status === 401) message = "Your session ended. Sign in again.";
  return new ApiError(message, response.status);
}

export async function request(url, { method = "GET", json, formData, signal } = {}) {
  const headers = { Accept: "application/json" };
  let body;
  if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (formData) {
    body = formData;
  }
  let response;
  try {
    response = await fetch(url, { method, headers, body, signal, credentials: "same-origin" });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }
  if (!response.ok) throw await errorFrom(response);
  return response.json();
}

function filenameFrom(response, fallback) {
  const header = response.headers.get("Content-Disposition") || "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (star) {
    try { return decodeURIComponent(star[1]); } catch (e) { /* fall through */ }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain ? plain[1] : fallback;
}

// POST JSON, receive a file. Returns { blob, filename, warnings }.
export async function downloadFile(url, payload, fallbackName = "download") {
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(payload),
      credentials: "same-origin",
    });
  } catch (e) {
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }
  if (!response.ok) throw await errorFrom(response);
  let warnings = [];
  const raw = response.headers.get("X-Conversion-Warnings");
  if (raw) {
    try { warnings = JSON.parse(decodeURIComponent(raw)); } catch (e) { warnings = []; }
  }
  return { blob: await response.blob(), filename: filenameFrom(response, fallbackName), warnings };
}

export function saveBlob(blob, filename) {
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 10000);
}

// POST JSON and read a text/event-stream. handlers: { eventName: (data) => void }.
// Resolves when the stream ends; rejects on network/HTTP errors. Abort via signal.
export async function streamEvents(url, payload, handlers, signal) {
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "X-CSRFToken": csrfToken(),
      },
      body: JSON.stringify(payload),
      signal,
      credentials: "same-origin",
    });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }
  if (!response.ok) throw await errorFrom(response);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split;
    while ((split = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      let name = "message";
      const dataLines = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^ /, ""));
      }
      if (!dataLines.length || !handlers[name]) continue;
      try {
        handlers[name](JSON.parse(dataLines.join("\n")));
      } catch (e) {
        if (e instanceof SyntaxError) continue;
        throw e;
      }
    }
  }
}
