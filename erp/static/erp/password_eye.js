/* An eye button in every password box (staff login, client login, reset / change password, admin panel): press it to
   see what was typed, press again to hide it. The box is hidden again when the form is sent or the page is left.
   Carries its own icon and style, so it also works in the admin panel, which does not load erp.css. */
(function () {
  "use strict";
  var EYE = '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>';
  var CSS = ".pw-wrap{position:relative;display:block}.pw-wrap.pw-inline{display:inline-block;width:-moz-fit-content;width:fit-content;max-width:100%;flex:0 1 auto;align-self:flex-start}" +
    "input.pw-input{padding-right:46px!important}" +
    "input.pw-input::-ms-reveal,input.pw-input::-ms-clear{display:none}" +   /* Edge has its own eye: not two */
    "button.pw-eye{position:absolute;right:3px;top:50%;transform:translateY(-50%);width:40px;height:36px;margin:0;padding:0;" +
    "display:flex;align-items:center;justify-content:center;border:0;border-radius:8px;background:none;color:#64748b;cursor:pointer}" +
    "button.pw-eye:hover,button.pw-eye[aria-pressed=true]{color:#2563eb}" +
    "button.pw-eye:focus-visible{outline:2px solid #2563eb;outline-offset:-2px}" +
    "button.pw-eye svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}";
  var all = [];

  function add(input) {
    if (input.classList.contains("pw-input")) return;
    var box = input.parentNode, focused = document.activeElement === input;
    if (!box.classList.contains("field-icon")) {   // the login pages' box already holds only the input
      box = document.createElement("span");
      box.className = "pw-wrap";
      if (document.getElementById("container") && !document.body.classList.contains("login")) box.className += " pw-inline";  // admin forms
      input.parentNode.insertBefore(box, input);
      box.appendChild(input);
      if (focused) input.focus();
    }
    input.classList.add("pw-input");
    var b = document.createElement("button");
    b.type = "button";
    b.className = "pw-eye";
    if (input.id) b.setAttribute("aria-controls", input.id);
    function set(show) {
      input.type = show ? "text" : "password";
      b.setAttribute("aria-pressed", show ? "true" : "false");
      b.setAttribute("aria-label", "Show password");
      b.title = show ? "Hide password" : "Show password";
      b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + EYE + (show ? '<path d="M4 4l16 16"/>' : "") + "</svg>";
    }
    b.addEventListener("mousedown", function (e) { e.preventDefault(); });   // the cursor stays in the box
    b.addEventListener("click", function () { set(input.type === "password"); });
    set(false);
    box.appendChild(b);
    all.push({input: input, hide: function () { set(false); }});
  }
  function start() {
    var found = document.querySelectorAll("input[type=password]");
    if (!found.length) return;
    var st = document.createElement("style");
    st.textContent = CSS;
    document.head.appendChild(st);
    Array.prototype.forEach.call(found, add);
    /* sent as a password box, so the browser never keeps the password as ordinary typed text */
    document.addEventListener("submit", function (e) {
      all.forEach(function (p) { if (p.input.form === e.target) p.hide(); });
    }, true);
    window.addEventListener("pagehide", function () { all.forEach(function (p) { p.hide(); }); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
