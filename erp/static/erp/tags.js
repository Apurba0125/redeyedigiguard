/* Tag inputs: <input data-tags="town|locality|pin"> becomes a box of removable tags.
   Type and press Enter (or comma) to add; paste "a, b, c" to add several; Backspace on an empty box
   removes the last tag. The original input keeps the comma-separated value that the server reads,
   so the form still works without JavaScript. */
(function () {
  "use strict";
  var PIN = /^7[0-4]\d{4}$/;

  function enhance(src) {
    var kind = src.getAttribute("data-tags");
    var tags = src.value.split(/[,;\n]+/).map(function (s) { return s.replace(/\s+/g, " ").trim(); }).filter(Boolean);
    var box = document.createElement("div");
    box.className = "tagbox" + (kind === "pin" ? " pins" : "");
    var list = document.createElement("span");
    list.className = "tags";
    var entry = document.createElement("input");
    entry.type = "text";
    entry.className = "tag-entry";
    entry.placeholder = src.placeholder || "Type and press Enter";
    entry.setAttribute("autocomplete", "off");
    if (src.getAttribute("inputmode")) entry.setAttribute("inputmode", src.getAttribute("inputmode"));
    if (kind === "pin") entry.maxLength = 6;
    var msg = document.createElement("div");
    msg.className = "tag-msg";
    msg.setAttribute("aria-live", "polite");
    // the label points at the box the user types in
    entry.id = src.id;
    src.id = src.id + "-value";
    src.type = "hidden";
    box.appendChild(list);
    box.appendChild(entry);
    src.parentNode.insertBefore(box, src.nextSibling);
    box.parentNode.insertBefore(msg, box.nextSibling);
    box.addEventListener("click", function (e) { if (e.target === box || e.target === list) entry.focus(); });

    function sync() { src.value = tags.join(", "); draw(); }
    function draw() {
      list.textContent = "";
      tags.forEach(function (t, i) {
        var chip = document.createElement("span");
        chip.className = "tag";
        chip.textContent = t;
        var x = document.createElement("button");
        x.type = "button";
        x.setAttribute("aria-label", "Remove " + t);
        x.textContent = "×";
        x.addEventListener("click", function () { tags.splice(i, 1); sync(); entry.focus(); });
        chip.appendChild(x);
        list.appendChild(chip);
      });
    }
    function add(text) {
      var bad = [];
      text.split(/[,;\n]+/).forEach(function (raw) {
        var t = raw.replace(/\s+/g, " ").trim();
        if (!t) return;
        if (kind === "pin") {
          t = t.replace(/\D/g, "");
          if (!PIN.test(t)) { bad.push(raw.trim()); return; }
        }
        var dup = tags.some(function (x) { return x.toLowerCase() === t.toLowerCase(); });
        if (!dup) tags.push(t);
      });
      msg.textContent = bad.length ? "Not a West Bengal PIN code (6 digits starting 70–74): " + bad.join(", ") : "";
      box.classList.toggle("bad", bad.length > 0);
      sync();
      return bad;
    }
    // add what was typed; leave only the refused parts in the box
    function commit() { entry.value = add(entry.value).join(", "); }
    entry.addEventListener("keydown", function (e) {
      if ((e.key === "Enter" || e.key === ",") && entry.value.trim()) {
        e.preventDefault();
        commit();
      } else if (e.key === "Enter") {
        e.preventDefault(); // never submit the whole form from this box
      } else if (e.key === "Backspace" && !entry.value && tags.length) {
        tags.pop();
        sync();
      }
    });
    entry.addEventListener("paste", function (e) {
      var text = (e.clipboardData || window.clipboardData).getData("text");
      if (/[,;\n]/.test(text)) { e.preventDefault(); entry.value = add(text).join(", "); }
    });
    entry.addEventListener("blur", function () { if (entry.value.trim()) commit(); });
    if (src.form) src.form.addEventListener("submit", function () { if (entry.value.trim()) commit(); });
    draw();
  }

  Array.prototype.forEach.call(document.querySelectorAll("input[data-tags]"), enhance);

  /* Police stations: show only those of the ticked districts, with a quick search. */
  var stations = document.querySelector("[data-stations]");
  if (stations) {
    var search = document.getElementById("ps-search"), counter = document.getElementById("ps-count"),
        none = document.getElementById("ps-none");
    var districtBoxes = document.querySelectorAll('input[name="districts"]');
    var items = Array.prototype.map.call(stations.querySelectorAll('input[name="police_stations"]'), function (cb) {
      return { cb: cb, row: cb.closest("label") ? (cb.closest("div") || cb.closest("label")) : cb.parentNode,
               ds: (cb.getAttribute("data-districts") || "").split(" ").filter(Boolean),
               name: (cb.closest("label") || cb.parentNode).textContent.toLowerCase() };
    });
    function filter() {
      var chosen = Array.prototype.filter.call(districtBoxes, function (d) { return d.checked; }).map(function (d) { return d.value; });
      var q = search ? search.value.trim().toLowerCase() : "";
      var shown = 0, picked = 0;
      items.forEach(function (it) {
        // nothing ticked yet: list only search results (the full list is long)
        var inDistrict = chosen.length ? it.ds.some(function (d) { return chosen.indexOf(d) >= 0; }) : !!q;
        var ok = (inDistrict && (!q || it.name.indexOf(q) >= 0)) || it.cb.checked;
        it.row.hidden = !ok;
        if (ok) shown++;
        if (it.cb.checked) picked++;
      });
      if (counter) counter.textContent = picked ? picked + " chosen" : "";
      if (none) {
        none.hidden = shown > 0;
        none.textContent = !chosen.length && !q ? "Tick the districts above, or search for a police station."
          : "No police station matches.";
      }
      stations.classList.toggle("all-districts", !chosen.length);
    }
    /* District-wise: ticking a district ticks all its police stations (untick the ones not served);
       unticking it removes them, unless another ticked district holds them too. "All West Bengal" ticks
       every district and police station in one click. */
    function chosenDistricts() {
      return Array.prototype.filter.call(districtBoxes, function (d) { return d.checked; }).map(function (d) { return d.value; });
    }
    Array.prototype.forEach.call(districtBoxes, function (d) {
      d.addEventListener("change", function () {
        var still = chosenDistricts();
        items.forEach(function (it) {
          if (it.ds.indexOf(d.value) < 0) return;
          if (d.checked) it.cb.checked = true;
          else if (!it.ds.some(function (x) { return still.indexOf(x) >= 0; })) it.cb.checked = false;
        });
      });
    });
    var quick = document.getElementById("area-quick"), allBtn = document.getElementById("area-all"),
        clearBtn = document.getElementById("area-clear");
    if (quick) quick.hidden = false;
    if (allBtn) allBtn.addEventListener("click", function () {
      Array.prototype.forEach.call(districtBoxes, function (d) { d.checked = true; });
      items.forEach(function (it) { it.cb.checked = true; });
      if (search) search.value = "";
      filter();
    });
    if (clearBtn) clearBtn.addEventListener("click", function () {
      Array.prototype.forEach.call(districtBoxes, function (d) { d.checked = false; });
      items.forEach(function (it) { it.cb.checked = false; });
      filter();
    });
    Array.prototype.forEach.call(districtBoxes, function (d) { d.addEventListener("change", filter); });
    stations.addEventListener("change", filter);
    if (search) search.addEventListener("input", filter);
    filter();
  }
})();
