/* Keep form security tokens current.
   Django changes the CSRF token whenever someone signs in. The ERP and the admin panel share
   one browser session, so a page left open in another tab still carries the old token and
   its next submit would be refused ("CSRF token incorrect"). Just before any POST form is
   sent, copy the browser's current token into it. */
(function () {
  "use strict";
  function token() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }
  document.addEventListener("submit", function (e) {
    var f = e.target, t = token();
    if (!t || !f || !f.querySelectorAll || (f.getAttribute("method") || "").toLowerCase() !== "post") return;
    var inputs = f.querySelectorAll('input[name="csrfmiddlewaretoken"]');
    for (var i = 0; i < inputs.length; i++) inputs[i].value = t;
  }, true);
})();
