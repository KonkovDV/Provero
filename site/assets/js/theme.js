// Loaded in <head> without defer, so the page is painted in the reader's theme from the first frame:
// the saved choice if there is one, otherwise the theme of the device.
(function () {
  var root = document.documentElement;
  var theme = null;
  try {
    theme = localStorage.getItem("provero-theme");
  } catch (e) {
    /* storage is blocked: fall back to the device theme */
  }
  if (theme !== "light" && theme !== "dark") {
    theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  root.setAttribute("data-theme", theme);
})();
