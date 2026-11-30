/* Vendor proposal form: fills each vendor's last agreed prices, keeps the bill totals live. */
(function () {
  "use strict";
  var form = document.getElementById("prop-form");
  if (!form) return;
  var ratesEl = document.getElementById("vendor-rates");
  var rates = {};
  try { rates = JSON.parse(ratesEl ? ratesEl.textContent : "{}"); } catch (e) { rates = {}; }
  var vendor = form.querySelector("#pv-vendor");
  var note = form.querySelector("#pv-rate-note");
  var touched = new WeakSet();
  // prices already in the form (kept after an error) count as typed by the Manager
  form.querySelectorAll(".pv-rate").forEach(function (r) { if (r.value) touched.add(r); });

  function inr(n) {
    var s = String(Math.round(n || 0)), head = s.slice(0, -3), tail = s.slice(-3);
    if (!head) return tail;
    return head.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + tail;
  }
  function num(el) { var v = parseInt((el && el.value) || "0", 10); return isNaN(v) || v < 0 ? 0 : v; }

  function total() {
    var material = 0;
    form.querySelectorAll(".bill-edit tr").forEach(function (tr) {
      var q = tr.querySelector(".pv-qty"), r = tr.querySelector(".pv-rate"), a = tr.querySelector(".pv-amt");
      if (!q || !r || !a) return;
      var amt = num(q) * num(r);
      a.textContent = inr(amt);
      material += amt;
    });
    var sub = material + num(form.querySelector("#pv-inst")) + num(form.querySelector("#pv-trans"));
    var gst = Math.round(sub * num(form.querySelector("#pv-gst")) / 100);
    form.querySelector("#pv-sub").textContent = inr(sub);
    form.querySelector("#pv-gst-amt").textContent = inr(gst);
    form.querySelector("#pv-total").textContent = inr(sub + gst);
  }

  function fill() {
    var mine = rates[vendor.value] || {}, filled = 0, fresh = 0;
    form.querySelectorAll(".pv-rate").forEach(function (r) {
      if (touched.has(r)) return; // never overwrite a price the Manager typed
      var v = mine[r.dataset.item];
      r.value = v ? v : "";
      if (v) filled++; else fresh++;
    });
    if (note && vendor.value) {
      note.textContent = filled
        ? "Filled " + filled + " price(s) from the last proposal agreed with this vendor" + (fresh ? "; enter the other " + fresh + "." : ".") + " Change any price — prices can be different for every vendor."
        : "No earlier prices with this vendor — enter this vendor's prices.";
    }
    total();
  }

  form.addEventListener("input", function (e) {
    if (e.target.classList.contains("pv-rate")) touched.add(e.target);
    total();
  });
  form.addEventListener("change", function (e) { if (e.target === vendor) fill(); else total(); });
  form.addEventListener("submit", function (e) {
    var btn = e.submitter;
    if (!vendor.value) { e.preventDefault(); alert("Choose the vendor."); vendor.focus(); return; }
    var missing = [];
    form.querySelectorAll(".bill-edit tr").forEach(function (tr) {
      var q = tr.querySelector(".pv-qty"), r = tr.querySelector(".pv-rate");
      if (q && r && num(q) > 0 && num(r) === 0) missing.push(r.dataset.item);
    });
    if (missing.length && btn && btn.value === "send") {
      e.preventDefault();
      alert("Enter this vendor's price for: " + missing.join(", ") + ".");
    }
  });
  if (vendor.value) fill(); else total();
})();
