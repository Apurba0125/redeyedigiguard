/* West Bengal map: districts shaded by how many people / firms are from there, one dot per village or town.
   Press a district to zoom in and read the names. Plain SVG, no library. Data: #wb-data (erp/geo.py). */
(function () {
  "use strict";
  var root = document.getElementById("wb-map"), source = document.getElementById("wb-data");
  if (!root || !source) return;
  var D = JSON.parse(source.textContent), NS = "http://www.w3.org/2000/svg";
  var SHADES = ["#d3e3f9", "#a9caf3", "#7baeea", "#4f91df", "#2a78d6"], EMPTY = "#eef1f6";
  var $ = function (id) { return document.getElementById(id); };
  var plot = $("wbm-plot"), tip = $("wbm-tip"), list = $("wbm-list"), q = $("wbm-q"), back = $("wbm-back");
  var ONE = {}, MANY = {};
  D.kinds.forEach(function (k) { ONE[k.key] = k.one; MANY[k.key] = k.label; });
  var S = { kind: "all", district: "", find: "", place: null }, M = null, svg = null, still = 0;
  var calm = window.matchMedia && matchMedia("(prefers-reduced-motion:reduce)").matches;

  function el(tag, attrs, parent) {
    var n = document.createElementNS(NS, tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function h(tag, cls, text, parent) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function plural(n, kind) {
    if (kind === "all") return n + (n === 1 ? " record" : " records");
    return n + " " + (n === 1 ? ONE[kind] : MANY[kind]).toLowerCase();
  }
  function split(items) {  // "3 clients · 1 vendor"
    var out = [];
    D.kinds.forEach(function (k) {
      var n = items.filter(function (i) { return i.k === k.key; }).length;
      if (n) out.push(plural(n, k.key));
    });
    return out.join(" · ");
  }

  // the places that match the chosen tab and the search
  function view() {
    var f = S.find.trim().toLowerCase(), out = [];
    D.places.forEach(function (p, i) {
      var items = p.items.filter(function (x) { return S.kind === "all" || x.k === S.kind; });
      if (f && (p.d + " " + p.n + " " + p.a + " " + p.pin).toLowerCase().indexOf(f) < 0)
        items = items.filter(function (x) { return (x.n + " " + x.s).toLowerCase().indexOf(f) >= 0; });
      if (items.length) out.push({ id: i, p: p, items: items });
    });
    return out;
  }
  function byDistrict(places) {
    var c = {};
    M.districts.forEach(function (d) { c[d.name] = []; });
    places.forEach(function (v) { if (c[v.p.d]) c[v.p.d] = c[v.p.d].concat(v.items); });
    return c;
  }
  // at most five steps: 1, 2, 3… for small numbers, even steps for bigger ones
  function steps(max) {
    if (max <= SHADES.length) { var a = []; for (var i = 1; i <= Math.max(1, max); i++) a.push([i, i]); return a; }
    var w = Math.ceil(max / SHADES.length), b = [];
    for (var j = 0; j < SHADES.length && j * w < max; j++) b.push([j * w + 1, (j + 1) * w]);
    return b;
  }
  function shade(n, st) {
    if (!n) return EMPTY;
    for (var i = 0; i < st.length; i++)
      if (n <= st[i][1]) return SHADES[st.length === 1 ? 2 : Math.round(i * (SHADES.length - 1) / (st.length - 1))];
    return SHADES[SHADES.length - 1];
  }

  function frame() {  // the part of the map to show: the whole state or one district with a margin
    if (!S.district) return [0, 0, M.w, M.h];
    var b = M.districts.filter(function (d) { return d.name === S.district; })[0].box;
    var m = Math.max(b[2] - b[0], b[3] - b[1]) * 0.1;
    return [b[0] - m, b[1] - m, b[2] - b[0] + 2 * m, b[3] - b[1] + 2 * m];
  }
  function unit(box) {  // map units in one screen pixel
    var r = svg.getBoundingClientRect();
    return r.width ? 1 / Math.min(r.width / box[2], r.height / box[3]) : 1;
  }

  function showTip(e, title, sub) {
    tip.textContent = "";
    h("b", "", title, tip);
    sub.forEach(function (s) { if (s) h("span", "", s, tip); });
    tip.style.display = "block";
    var b = plot.getBoundingClientRect(), x, y;
    if (e.clientX || e.clientY) { x = e.clientX - b.left; y = e.clientY - b.top; }
    else { var t = e.target.getBoundingClientRect(); x = t.left + t.width / 2 - b.left; y = t.top + t.height / 2 - b.top; }
    var w = tip.offsetWidth, hh = tip.offsetHeight;
    tip.style.left = Math.max(0, Math.min(x + 14, b.width - w)) + "px";
    tip.style.top = Math.max(0, y + 16 + hh > b.height ? y - hh - 12 : y + 16) + "px";
  }
  function hideTip() { tip.style.display = "none"; }
  function hover(node, title, sub) {
    node.addEventListener("mousemove", function (e) { showTip(e, title, sub); });
    node.addEventListener("mouseleave", hideTip);
    node.addEventListener("focus", function (e) { if (node.matches(":focus-visible")) showTip(e, title, sub); });
    node.addEventListener("blur", hideTip);
  }

  function open(name, place) {
    S.district = name; S.place = place == null ? null : place;
    hideTip(); draw(true);
    if (place != null) {
      var row = list.querySelector('[data-place="' + place + '"]');
      if (row) list.scrollTop = row.offsetTop - list.offsetTop;
    }
  }

  function draw(move) {
    var places = view(), counts = byDistrict(places), box = frame();
    var max = Math.max.apply(null, M.districts.map(function (d) { return counts[d.name].length; })), st = steps(max);
    var old = svg ? svg.getAttribute("viewBox").split(" ").map(Number) : box;
    var focused = document.activeElement && document.activeElement.getAttribute && document.activeElement.getAttribute("data-d");
    plot.textContent = "";
    svg = el("svg", { viewBox: box.join(" "), role: "group", "aria-label": "Map of West Bengal, " + (S.district || "all districts") }, plot);
    var u = unit(box), shapes = el("g", {}, svg), dots = el("g", {}, svg), words = el("g", {}, svg);
    M.districts.forEach(function (d) {
      var items = counts[d.name];
      var path = el("path", { d: d.d, fill: shade(items.length, st), tabindex: 0, role: "button", "data-d": d.name,
        "class": "wbm-d" + (S.district && S.district !== d.name ? " off" : ""),
        "aria-label": d.name + ": " + plural(items.length, S.kind) }, shapes);
      hover(path, d.name, [items.length ? split(items) : "None", S.district === d.name ? "" : "Press to open"]);
      path.addEventListener("click", function () { open(d.name); });
      path.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(d.name); }
      });
      if (focused === d.name) path.focus({ preventScroll: true });
    });
    // biggest first, so a small dot is never hidden under a large one
    var shown = places.filter(function (v) { return !S.district || v.p.d === S.district; })
      .sort(function (a, b) { return b.items.length - a.items.length; });
    var taken = [];
    shown.forEach(function (v) {
      var p = v.p, r = Math.min(13, 3.2 + 1.8 * Math.sqrt(v.items.length)) * u;
      var sub = [p.d + (p.pin ? " · PIN " + p.pin : ""), split(v.items), p.exact ? "" : "Shown about here: only the PIN code or district is known"];
      var c = el("circle", { cx: p.x, cy: p.y, r: r, "class": "wbm-p" + (p.exact ? "" : " about") + (S.place === v.id ? " on" : "") }, dots);
      var hit = el("circle", { cx: p.x, cy: p.y, r: Math.max(r, 11 * u), "class": "wbm-hit" }, dots);
      hover(hit, p.n, sub);
      hit.addEventListener("click", function () { open(p.d, v.id); });
      taken.push([p.x - r, p.y - r, p.x + r, p.y + r]);
      v.r = r; v.c = c;
    });
    function label(x, y, text, size) {  // only where it does not cover another name or a dot
      var w = text.length * size * 0.29, b = [x - w, y - size * 0.8, x + w, y + size * 0.25];
      if (b[0] < box[0] || b[2] > box[0] + box[2]) return false;
      for (var i = 0; i < taken.length; i++)
        if (b[0] < taken[i][2] && b[2] > taken[i][0] && b[1] < taken[i][3] && b[3] > taken[i][1]) return false;
      taken.push(b);
      el("text", { x: x, y: y, "class": "wbm-t", "font-size": size, "stroke-width": 3 * u }, words).textContent = text;
      return true;
    }
    if (S.district) {
      shown.forEach(function (v) {
        var s = 12.5 * u;
        if (!label(v.p.x, v.p.y - v.r - 4 * u, v.p.n, s)) label(v.p.x, v.p.y + v.r + s, v.p.n, s);
      });
    } else {
      M.districts.slice().sort(function (a, b) { return counts[b.name].length - counts[a.name].length; }).forEach(function (d) {
        // at the middle of the district, else the nearest free spot that is still inside it
        var s = 12 * u, path = shapes.querySelector('[data-d="' + d.name + '"]'), pt = svg.createSVGPoint();
        if (label(d.c[0], d.c[1], d.name, s)) return;
        for (var r = 1; r <= 5; r++) for (var a = 0; a < 8; a++) {
          pt.x = d.c[0] + Math.sin(a * Math.PI / 4) * r * 11 * u; pt.y = d.c[1] + Math.cos(a * Math.PI / 4) * r * 11 * u;
          if (path.isPointInFill(pt) && label(pt.x, pt.y, d.name, s)) return;
        }
      });
    }
    if (move && !calm && old.join() !== box.join()) slide(old, box);
    side(places, counts);
    legend(st, max);
    $("wbm-title").textContent = S.district || "West Bengal";
    back.hidden = !S.district;
  }
  function slide(from, to) {
    var node = svg, t0 = null, run = ++still;
    node.setAttribute("viewBox", from.join(" "));
    requestAnimationFrame(function step(t) {
      if (run !== still) return;
      t0 = t0 || t;
      var k = Math.min(1, (t - t0) / 320), e = 1 - Math.pow(1 - k, 3);
      node.setAttribute("viewBox", from.map(function (a, i) { return a + (to[i] - a) * e; }).join(" "));
      if (k < 1) requestAnimationFrame(step);
    });
  }

  function legend(st, max) {
    var box = $("wbm-legend");
    box.textContent = "";
    function key(style, text, cls) { var s = h("span", "", null, box), i = h("i", cls || "", null, s); if (style) i.style.background = style; s.appendChild(document.createTextNode(text)); }
    key(EMPTY, "None");
    if (max) st.forEach(function (r) { key(shade(r[1], st), r[0] === r[1] ? String(r[0]) : r[0] + "–" + r[1]); });
    key("", "Village / town", "dot");
    key("", "About here (only the PIN code or district is known)", "dot about");
  }

  function side(places, counts) {
    list.textContent = "";
    var title = $("wbm-side-title"), n = $("wbm-side-n");
    if (!S.district && !S.find.trim()) {
      title.textContent = "Districts";
      var rows = M.districts.map(function (d) { return { name: d.name, n: counts[d.name].length }; })
        .sort(function (a, b) { return b.n - a.n || (a.name < b.name ? -1 : 1); });
      var max = rows[0].n || 1;
      n.textContent = rows.filter(function (r) { return r.n; }).length + " of " + rows.length + " districts";
      var gone = [];  // the numbers on the buttons count everybody, so say who is missing here
      D.kinds.forEach(function (k) { if (S.kind === "all" || S.kind === k.key) gone = gone.concat(D.missing[k.key]); });
      if (gone.length) {
        var note = h("p", "wbm-gone", null, list);
        h("b", "", gone.length + " not on the map (no West Bengal address): ", note);
        gone.slice(0, 5).forEach(function (m, i) {
          if (i) note.appendChild(document.createTextNode(", "));
          if (m.h) h("a", "", m.n, note).href = m.h; else note.appendChild(document.createTextNode(m.n));
        });
        if (gone.length > 5) note.appendChild(document.createTextNode(" and " + (gone.length - 5) + " more. The full list is below the map."));
      }
      rows.forEach(function (r) {
        var b = h("button", "wbm-row", null, list);
        b.type = "button";
        h("span", "", r.name, b);
        var bar = h("span", "bar", null, b);
        if (r.n) h("i", "", null, bar).style.width = Math.max(4, 100 * r.n / max) + "%";
        h("b", "", r.n || "–", b);
        b.addEventListener("click", function () { open(r.name); });
      });
      return;
    }
    var mine = places.filter(function (v) { return !S.district || v.p.d === S.district; })
      .sort(function (a, b) { return b.items.length - a.items.length || (a.p.n < b.p.n ? -1 : 1); });
    var total = mine.reduce(function (t, v) { return t + v.items.length; }, 0);
    title.textContent = S.district ? "Villages and towns" : "Search results";
    n.textContent = plural(total, S.kind);
    if (!mine.length) h("p", "wbm-note", S.find.trim() ? "Nothing matches “" + S.find.trim() + "”" + (S.district ? " in " + S.district : "") + "."
      : "No " + (S.kind === "all" ? "records" : MANY[S.kind].toLowerCase()) + " from " + S.district + " yet.", list);
    mine.forEach(function (v) {
      var d = h("div", "wbm-place" + (S.place === v.id ? " on" : ""), null, list);
      d.setAttribute("data-place", v.id);
      h("h3", "", v.p.n, d);
      h("p", "", [S.district ? "" : v.p.d, v.p.a, v.p.pin ? "PIN " + v.p.pin : "", v.p.exact ? "" : "shown about here on the map"]
        .filter(Boolean).join(" · ") || v.p.d, d);
      var ul = h("ul", "", null, d);
      v.items.forEach(function (i) {
        var li = h("li", "", null, ul);
        if (S.kind === "all") h("em", "", ONE[i.k], li);
        if (i.h) h("a", "", i.n, li).href = i.h; else h("span", "", i.n, li);
        if (i.s) h("small", "", " " + i.s, li);
      });
    });
    var firms = D.serves[S.district];
    if (firms && (S.kind === "all" || S.kind === "vendor")) {
      var z = h("div", "wbm-place", null, list);
      h("h3", "", "Vendors who serve " + S.district, z);
      h("p", "", firms.join(", "), z);
    }
  }

  root.querySelectorAll(".wbm-tabs button").forEach(function (b) {
    b.addEventListener("click", function () {
      S.kind = b.getAttribute("data-kind"); S.place = null;
      root.querySelectorAll(".wbm-tabs button").forEach(function (x) { x.setAttribute("aria-pressed", x === b); });
      if (M) draw();
    });
  });
  q.addEventListener("input", function () { S.find = q.value; S.place = null; if (M) draw(); });
  back.addEventListener("click", function () { open(""); });
  root.addEventListener("keydown", function (e) { if (e.key === "Escape" && S.district) open(""); });
  var wait;
  window.addEventListener("resize", function () { clearTimeout(wait); wait = setTimeout(function () { if (M) draw(); }, 150); });

  fetch(root.getAttribute("data-shapes"), { credentials: "same-origin" }).then(function (r) {
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }).then(function (m) { M = m; draw(); }).catch(function () {
    plot.textContent = "";
    h("p", "wbm-note", "The map picture did not load. Reload the page, or open “Show as table” below.", plot);
  });
})();
