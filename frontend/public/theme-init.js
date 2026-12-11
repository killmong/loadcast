// Runs before the page draws: picks light or dark so the page does not flash. See src/theme.ts.
(function () {
  var p = null;
  try { p = localStorage.getItem("theme"); } catch (e) {}
  var dark = p === "dark" || (p !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();
