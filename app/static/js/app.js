// knowledgex/app/static/js/app.js
// Entry point loaded on every page: navigation drawer, theme toggle, model pickers, page modules.
import { request } from "./api.js";
import { populateModels, toast } from "./ui.js";

function initNavigation() {
  const toggle = document.getElementById("menu-toggle");
  const nav = document.getElementById("primary-nav");
  const backdrop = document.getElementById("drawer-backdrop");
  if (!toggle || !nav) return;
  const setOpen = (open) => {
    nav.classList.toggle("is-open", open);
    backdrop.classList.toggle("hidden", !open);
    toggle.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("no-scroll", open);
  };
  toggle.addEventListener("click", () => setOpen(!nav.classList.contains("is-open")));
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setOpen(false);
  });
}

function initThemeToggle() {
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    button.addEventListener("click", async () => {
      const root = document.documentElement;
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      const previous = root.getAttribute("data-theme");
      root.setAttribute("data-theme", next); // optimistic: purely visual and reversible
      try { localStorage.setItem("kx-theme", next); } catch (e) { /* storage blocked */ }
      try {
        await request("/api/settings/theme", { method: "PATCH", json: { theme: next } });
      } catch (error) {
        root.setAttribute("data-theme", previous);
        try { localStorage.setItem("kx-theme", previous); } catch (e) { /* storage blocked */ }
        toast("Couldn't save your theme. " + error.message, "error");
      }
    });
  });
}

async function initModelPickers() {
  const pickers = document.querySelectorAll("[data-model-select]");
  if (!pickers.length) return;
  try {
    const { models } = await request("/api/models?free=1");
    pickers.forEach((select) => populateModels(select, models));
  } catch (error) {
    pickers.forEach((select) => {
      select.replaceChildren(new Option("Models unavailable", ""));
      select.title = error.message;
    });
  }
}

function initFlashes() {
  document.querySelectorAll("[data-dismiss]").forEach((button) => {
    button.addEventListener("click", () => button.closest(".alert").remove());
  });
}

async function loadPageModules() {
  const modules = {
    "[data-uploader]": "./uploads.js",
    "[data-fav], [data-delete-doc]": "./optimistic-ui.js",
    "[data-chat]": "./chat.js",
    "[data-analysis]": "./analysis.js",
    "[data-editor]": "./editing.js",
    "[data-export], [data-convert], [data-generate]": "./conversion.js",
    "[data-settings]": "./settings.js",
    "[data-preview]": "./preview.js",
  };
  for (const [selector, path] of Object.entries(modules)) {
    if (document.querySelector(selector)) {
      try {
        const mod = await import(path);
        if (mod.init) mod.init();
      } catch (error) {
        console.error("Module failed to load", path, error);
        toast("Part of this page failed to load. Refresh and try again.", "error");
      }
    }
  }
}

initNavigation();
initThemeToggle();
initFlashes();
initModelPickers();
loadPageModules();
