// Before first paint, so the page never flashes the wrong theme. A file, not inline: the CSP allows no inline script.
try {
  var t = localStorage.getItem("lexilingo-admin-theme");
  if (t !== "light" && t !== "dark") t = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = t;
} catch (e) {}
