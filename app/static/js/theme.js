// knowledgex/app/static/js/theme.js
// Loaded in <head> (not deferred) so the theme is applied before first paint.
(function () {
  var root = document.documentElement;
  var saved = root.getAttribute("data-theme-user");
  var stored = null;
  try { stored = localStorage.getItem("kx-theme"); } catch (e) { /* storage blocked */ }
  var prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  var theme = saved || stored || (prefersDark ? "dark" : "light");
  root.setAttribute("data-theme", theme === "dark" ? "dark" : "light");
})();
