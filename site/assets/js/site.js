// Shared by every page: the theme switch in the header.
(function () {
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function saved() {
    try {
      return localStorage.getItem("provero-theme");
    } catch (e) {
      return null;
    }
  }

  function show(theme) {
    root.setAttribute("data-theme", theme);
    var buttons = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  }

  var buttons = document.querySelectorAll("[data-theme-toggle]");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("provero-theme", next);
      } catch (e) {
        /* the choice holds until the page is closed */
      }
      show(next);
    });
  }
  // Without a saved choice the page follows the device when its theme changes.
  if (media && media.addEventListener) {
    media.addEventListener("change", function (event) {
      if (!saved()) show(event.matches ? "dark" : "light");
    });
  }
  show(root.getAttribute("data-theme") === "dark" ? "dark" : "light");
})();
