/* Admin vendor form: "All West Bengal" picks every district and police station in one click; "Clear" removes them. */
(function () {
  "use strict";
  var FIELDS = ["districts", "police_stations"];

  function moveAll(field, toChosen) {
    var from = "id_" + field + "_from", to = "id_" + field + "_to";
    if (!window.SelectBox || !document.getElementById(from)) return;
    var search = document.getElementById("id_" + field + "_input");
    if (search && search.value) { search.value = ""; window.SelectBox.filter(from, ""); }
    if (toChosen) window.SelectBox.move_all(from, to); else window.SelectBox.move_all(to, from);
    if (window.SelectFilter && window.SelectFilter.refresh_icons) window.SelectFilter.refresh_icons("id_" + field);
  }

  function button(label, title, toChosen) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "button";
    b.textContent = label;
    b.title = title;
    b.style.marginRight = "8px";
    b.addEventListener("click", function () { FIELDS.forEach(function (f) { moveAll(f, toChosen); }); });
    return b;
  }

  function init() {
    var row = document.querySelector(".form-row.field-districts") || document.querySelector(".field-districts");
    if (!row || document.getElementById("area-quick")) return;
    var box = document.createElement("div");
    box.id = "area-quick";
    box.className = "form-row";
    box.appendChild(button("All West Bengal", "Choose every district and every police station", true));
    box.appendChild(button("Clear", "Remove every chosen district and police station", false));
    var help = document.createElement("span");
    help.className = "help";
    help.style.marginLeft = "4px";
    help.textContent = "For a vendor who serves the whole state.";
    box.appendChild(help);
    row.parentNode.insertBefore(box, row);
  }

  // Django builds the two-box pickers on page load; add the buttons after that.
  window.addEventListener("load", function () { setTimeout(init, 0); });
})();
