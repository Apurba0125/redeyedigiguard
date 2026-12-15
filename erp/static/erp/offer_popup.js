/* Pop-up when a candidate accepts an offer letter, for HR and the Super Admin.
   Asks the server on page load and every 30 seconds while the page is being looked at. The server sends the
   pop-up's HTML (empty when there is nothing new). It stays until it is opened or closed, in any tab. */
(function () {
  "use strict";
  var me = document.currentScript, url = me && me.getAttribute("data-url"), EVERY = 30000;
  if (!url || !window.fetch) return;
  var box = null, shown = "", busy = false;

  function show(html) {
    if (!box) {
      box = document.createElement("div");
      box.id = "offer-popup";
      document.body.appendChild(box);
    }
    box.innerHTML = html;
    var card = box.querySelector(".op-card");
    return card ? card.getAttribute("data-ids") : "";
  }

  function check() {
    if (busy || document.hidden) return;
    busy = true;
    fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" } }).then(function (r) {
      return r.ok && !r.redirected ? r.text() : null;  // signed out: the login page came back
    }).then(function (html) {
      if (html === null) return;
      var m = html.match(/data-ids="([^"]*)"/), ids = m ? m[1] : "";
      if (ids !== shown) shown = show(html);  // unchanged: leave it alone (someone may be pressing a button)
    }).catch(function () { /* no connection: try again next time */ }).then(function () { busy = false; });
  }

  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.hasAttribute || !f.hasAttribute("data-op-close")) return;
    e.preventDefault();
    var data = new FormData(f);
    show("");
    fetch(url, { method: "POST", credentials: "same-origin", body: data }).catch(function () {})
      .then(function () { shown = ""; });
  });
  document.addEventListener("visibilitychange", check);
  setInterval(check, EVERY);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", check); else check();
})();
