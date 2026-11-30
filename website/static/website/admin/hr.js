/* HR Section form: show only the fields that apply. */
(function () {
  "use strict";
  function row(name) {
    return document.querySelector(".form-row.field-" + name) || document.querySelector(".field-" + name);
  }
  function picked(name) {
    var c = document.querySelector('input[name="' + name + '"]:checked');
    return c ? c.value : "";
  }
  function show(name, on) {
    var r = row(name);
    if (r) r.style.display = on ? "" : "none";
  }
  function sync() {
    var exp = picked("has_experience") === "yes";
    show("experience_field", exp);
    show("experience_years", exp);
    var pv = picked("police_verification_status");
    show("police_verification_document", pv === "submitted");
    show("police_verification_due", pv === "pending");
  }
  document.addEventListener("change", function (e) {
    var n = e.target && e.target.name;
    if (n === "has_experience" || n === "police_verification_status") sync();
  });
  // WhatsApp: copy the mobile number when the WhatsApp box is still empty
  document.addEventListener("change", function (e) {
    if (e.target && e.target.name === "mobile") {
      var wa = document.querySelector('input[name="whatsapp"]');
      if (wa && !wa.value) wa.value = e.target.value;
    }
  });
  document.addEventListener("DOMContentLoaded", sync);
})();
