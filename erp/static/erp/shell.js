/* Sidebar open / close on phones and tablets. */
(function () {
  "use strict";
  var btn = document.getElementById("menu-btn"), scrim = document.getElementById("scrim");
  function set(open) { document.body.classList.toggle("nav-open", open); if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false"); }
  if (btn) btn.addEventListener("click", function () { set(!document.body.classList.contains("nav-open")); });
  if (scrim) scrim.addEventListener("click", function () { set(false); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") set(false); });
})();

/* Bell dropdown: the latest notifications with their tags. Without JavaScript the bell
   simply opens the Notifications page. */
(function () {
  "use strict";
  var wrap = document.getElementById("bell"), btn = document.getElementById("bell-btn"),
      panel = document.getElementById("bell-panel");
  if (!wrap || !btn || !panel) return;
  function isOpen() { return !panel.hidden; }
  function set(open, focusBack) {
    panel.hidden = !open;
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    wrap.classList.toggle("open", open);
    if (open) { var first = panel.querySelector(".notes button, a, button"); if (first) first.focus({ preventScroll: true }); }
    else if (focusBack) btn.focus();
  }
  btn.addEventListener("click", function (e) { e.preventDefault(); set(!isOpen()); });
  document.addEventListener("click", function (e) { if (isOpen() && !wrap.contains(e.target)) set(false); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && isOpen()) set(false, true); });
})();
