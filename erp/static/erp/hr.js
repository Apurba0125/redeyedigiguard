/* HR Section form: show only the fields that apply, filter police stations by district,
   copy the mobile number to WhatsApp, and show the name / preview of a chosen file. */
(function () {
  "use strict";
  var form = document.querySelector(".hr-form");
  if (!form) return;
  form.classList.add("js-files");

  function box(name) { return form.querySelector('[data-field="' + name + '"]'); }
  function picked(name) { var c = form.querySelector('input[name="' + name + '"]:checked'); return c ? c.value : ""; }
  function show(name, on) {
    var b = box(name);
    if (!b) return;
    b.hidden = !on;
    var row = b.parentElement;  // hide an empty two-field row completely
    if (row && row.classList.contains("hr-row")) {
      row.hidden = Array.prototype.every.call(row.querySelectorAll(".hf"), function (x) { return x.hidden; });
    }
  }
  function sync() {
    var exp = picked("has_experience") === "yes";
    show("experience_field", exp);
    show("experience_years", exp);
    show("police_verification_document", picked("police_verification_status") === "submitted");
    show("vendor", picked("payroll") === "vendor");
  }
  form.addEventListener("change", function (e) {
    var n = e.target && e.target.name;
    if (n === "has_experience" || n === "police_verification_status" || n === "payroll") sync();
  });
  sync();

  // WhatsApp: copy the mobile number while the WhatsApp box is still empty
  var mobile = form.querySelector('input[name="mobile"]'), wa = form.querySelector('input[name="whatsapp"]');
  if (mobile && wa) mobile.addEventListener("change", function () { if (!wa.value) wa.value = mobile.value; });

  // District -> police stations of that district only
  var district = form.querySelector('select[name="district"]'), ps = form.querySelector('select[name="police_station"]');
  var mapEl = document.getElementById("police-map");
  var map = {};
  try { map = mapEl ? JSON.parse(mapEl.textContent) : {}; } catch (err) { map = {}; }
  function fillStations() {
    if (!district || !ps) return;
    var keep = ps.value, list = map[district.value] || [];
    while (ps.options.length) ps.remove(0);
    ps.add(new Option(district.value ? (list.length ? "Choose police station" : "No police station listed for this district") : "Choose the district first", ""));
    list.forEach(function (s) { ps.add(new Option(s[1], String(s[0]))); });
    ps.value = list.some(function (s) { return String(s[0]) === keep; }) ? keep : "";
    ps.disabled = !district.value;
  }
  if (district && ps) { district.addEventListener("change", fillStations); fillStations(); }

  // Chosen file: show its name and size, and a preview for the photo
  form.addEventListener("change", function (e) {
    var input = e.target;
    if (!input || input.type !== "file") return;
    var wrap = input.closest(".upload"), out = wrap && wrap.querySelector(".up-chosen");
    var f = input.files && input.files[0];
    if (out) {
      out.textContent = f ? "Selected: " + f.name + " (" + (f.size / 1048576).toFixed(1) + " MB)" + (f.size > 5242880 ? " — too big, 5 MB max" : "") : "No file chosen";
      out.classList.toggle("bad", !!(f && f.size > 5242880));
    }
    if (input.name === "photo" && f && /^image\//.test(f.type) && wrap) {
      var img = wrap.querySelector(".up-photo");
      if (!img) {
        img = document.createElement("img"); img.className = "up-photo"; img.alt = "New photo";
        var ic = wrap.querySelector(".up-ic"); if (ic) ic.replaceWith(img); else wrap.prepend(img);
      }
      img.src = URL.createObjectURL(f);
    }
  });

  Array.prototype.forEach.call(form.querySelectorAll(".upload"), function (u) {
    var out = u.querySelector(".up-chosen");
    if (out && !u.classList.contains("has-file")) out.textContent = "No file chosen";
  });

  // after a failed save, jump to the first field with an error
  var firstErr = form.querySelector(".has-err");
  if (firstErr) firstErr.scrollIntoView({ block: "center" });
})();
