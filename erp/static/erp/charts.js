/* Dashboard charts: column (with optional target line) and horizontal bar. Plain SVG, no library.
   Single-series charts use one hue; a hover tooltip on every mark; data also in a table under each chart. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var C = { series: "#257de0", hover: "#1b64be", grid: "#e7e7e7", axis: "#c2c2c2", ink: "#191919", ink2: "#666666", mark: "#9aa3b2" };

  function el(name, attrs, parent) {
    var n = document.createElementNS(NS, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function fmt(v, spec) {
    var s = Number(v).toLocaleString("en-IN");
    return spec.money ? "₹" + s : s;
  }
  function niceMax(v) {
    if (v <= 4) return 4;
    var p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
    var step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
    return step * p;
  }
  // a bar with 4px rounded data-end, square at the baseline
  function vbar(x, y, w, h) {
    var r = Math.min(4, w / 2, h);
    return "M" + x + "," + (y + h) + "V" + (y + r) + "Q" + x + "," + y + " " + (x + r) + "," + y +
      "H" + (x + w - r) + "Q" + (x + w) + "," + y + " " + (x + w) + "," + (y + r) + "V" + (y + h) + "Z";
  }
  function hbar(x, y, w, h) {
    var r = Math.min(4, h / 2, w);
    return "M" + x + "," + y + "H" + (x + w - r) + "Q" + (x + w) + "," + y + " " + (x + w) + "," + (y + r) +
      "V" + (y + h - r) + "Q" + (x + w) + "," + (y + h) + " " + (x + w - r) + "," + (y + h) + "H" + x + "Z";
  }
  function tipper(box) {
    var tip = box.querySelector(".viz-tip");
    return {
      show: function (html, x, y) {
        tip.innerHTML = html; tip.style.display = "block";
        var bw = box.clientWidth, tw = tip.offsetWidth;
        tip.style.left = Math.max(4, Math.min(bw - tw - 4, x - tw / 2)) + "px";
        tip.style.top = Math.max(0, y - tip.offsetHeight - 10) + "px";
      },
      hide: function () { tip.style.display = "none"; }
    };
  }
  function esc(s) { var d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; }

  function column(box, spec) {
    var plot = box.querySelector(".viz-plot"), tip = tipper(box);
    plot.innerHTML = "";
    var W = Math.max(280, plot.clientWidth), H = 230, m = { l: 40, r: 12, t: 16, b: 28 };
    var data = spec.data, n = data.length;
    var max = niceMax(Math.max.apply(null, data.map(function (d) { return d.value; }).concat([spec.target || 0, 1])));
    var svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": spec.title });
    plot.appendChild(svg);
    var iw = W - m.l - m.r, ih = H - m.t - m.b, band = iw / n;
    var y = function (v) { return m.t + ih - (v / max) * ih; };
    for (var t = 0; t <= 4; t++) {  // recessive grid + y ticks
      var v = max * t / 4, yy = y(v);
      el("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, stroke: t === 0 ? C.axis : C.grid, "stroke-width": 1 }, svg);
      var lab = el("text", { x: m.l - 8, y: yy + 4, "text-anchor": "end", "font-size": 11, fill: C.ink2, "font-variant-numeric": "tabular-nums" }, svg);
      lab.textContent = spec.money ? (v >= 100000 ? (v / 100000).toFixed(v % 100000 ? 1 : 0) + "L" : v >= 1000 ? (v / 1000) + "k" : v) : (v % 1 ? v.toFixed(1) : v);
    }
    var every = Math.max(1, Math.ceil(28 / band));
    var bw = Math.max(2, Math.min(38, band - Math.max(2, band * 0.3)));
    var bars = [];
    data.forEach(function (d, i) {
      var x = m.l + i * band + (band - bw) / 2;
      if (d.value > 0) bars.push(el("path", { d: vbar(x, y(d.value), bw, y(0) - y(d.value)), fill: C.series }, svg));
      else bars.push(null);
      if (i % every === 0 || i === n - 1) {
        var xl = el("text", { x: m.l + i * band + band / 2, y: H - 9, "text-anchor": "middle", "font-size": 11, fill: C.ink2 }, svg);
        xl.textContent = d.short || d.label;
      }
    });
    if (spec.target) {  // reference line, labelled
      var ty = y(spec.target);
      el("line", { x1: m.l, x2: W - m.r, y1: ty, y2: ty, stroke: C.ink2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, svg);
      var tl = el("text", { x: W - m.r, y: ty - 6, "text-anchor": "end", "font-size": 11, "font-weight": 600, fill: C.ink2 }, svg);
      tl.textContent = spec.target_label || "Target";
    }
    data.forEach(function (d, i) {  // hit targets bigger than the marks
      var hit = el("rect", { x: m.l + i * band, y: m.t, width: band, height: ih, fill: "transparent" }, svg);
      hit.addEventListener("mouseenter", function () {
        if (bars[i]) bars[i].setAttribute("fill", C.hover);
        var vs = fmt(d.value, spec) + (spec.money ? "" : " " + spec.unit);
        var extra = spec.target ? '<div class="viz-tip-sub">' + (d.value >= spec.target ? "On target" : "Below target (" + spec.target + ")") + "</div>"
          : d.note ? '<div class="viz-tip-sub">' + esc(d.note) + "</div>" : "";
        tip.show("<b>" + esc(d.label) + "</b><div>" + esc(vs) + "</div>" + extra, m.l + i * band + band / 2, y(Math.max(d.value, 0)));
      });
      hit.addEventListener("mouseleave", function () { if (bars[i]) bars[i].setAttribute("fill", C.series); tip.hide(); });
    });
  }

  // grouped columns: two series side by side per month, one shared axis, legend above
  function grouped(box, spec) {
    var plot = box.querySelector(".viz-plot"), tip = tipper(box);
    plot.innerHTML = "";
    var series = spec.series, k = series.length, data = spec.data, n = data.length;
    var W = Math.max(280, plot.clientWidth), H = 236, m = { l: 40, r: 12, t: 16, b: 28 };
    var all = [1];
    data.forEach(function (d) { all = all.concat(d.values); });
    var max = niceMax(Math.max.apply(null, all));
    var svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": spec.title });
    plot.appendChild(svg);
    var iw = W - m.l - m.r, ih = H - m.t - m.b, band = iw / n;
    var y = function (v) { return m.t + ih - (v / max) * ih; };
    for (var t = 0; t <= 4; t++) {
      var v = max * t / 4, yy = y(v);
      el("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, stroke: t === 0 ? C.axis : C.grid, "stroke-width": 1 }, svg);
      var lab = el("text", { x: m.l - 8, y: yy + 4, "text-anchor": "end", "font-size": 11, fill: C.ink2 }, svg);
      lab.textContent = v % 1 ? v.toFixed(1) : v;
    }
    var gw = Math.min(band * 0.7, 64), bw = Math.max(3, (gw - 2 * (k - 1)) / k);  // 2px gap between bars
    var marks = [];
    data.forEach(function (d, i) {
      var gx = m.l + i * band + (band - (bw * k + 2 * (k - 1))) / 2;
      marks.push(d.values.map(function (val, s) {
        if (val <= 0) return null;
        return el("path", { d: vbar(gx + s * (bw + 2), y(val), bw, y(0) - y(val)), fill: series[s].color }, svg);
      }));
      var xl = el("text", { x: m.l + i * band + band / 2, y: H - 9, "text-anchor": "middle", "font-size": 11, fill: C.ink2 }, svg);
      xl.textContent = d.short || d.label;
    });
    data.forEach(function (d, i) {
      var hit = el("rect", { x: m.l + i * band, y: m.t, width: band, height: ih, fill: "transparent" }, svg);
      hit.addEventListener("mouseenter", function () {
        var rows = series.map(function (s, si) {
          return '<div><span class="viz-key" style="background:' + s.color + '"></span>' + esc(s.name) + ": <b>" + d.values[si] + "</b></div>";
        }).join("");
        hit.setAttribute("fill", "rgba(37,125,224,.06)");
        tip.show("<b>" + esc(d.label) + "</b>" + rows + (d.note ? '<div class="viz-tip-sub">' + esc(d.note) + "</div>" : ""),
          m.l + i * band + band / 2, y(Math.max.apply(null, d.values.concat([0]))));
      });
      hit.addEventListener("mouseleave", function () { hit.setAttribute("fill", "transparent"); tip.hide(); });
    });
  }

  function horizontal(box, spec) {
    var plot = box.querySelector(".viz-plot"), tip = tipper(box);
    plot.innerHTML = "";
    var data = spec.data;
    if (!data.length) { plot.innerHTML = '<p class="viz-empty">' + esc(spec.empty || "No data yet.") + "</p>"; return; }
    var W = Math.max(280, plot.clientWidth), row = 36, top = spec.marks ? 22 : 6, H = top + data.length * row + 6;
    var labW = Math.min(170, Math.round(W * 0.38)), valW = 56, x0 = labW + 10, iw = W - x0 - valW;
    var max = spec.max || niceMax(Math.max.apply(null, data.map(function (d) { return d.value; }).concat([1])));
    var svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": spec.title });
    plot.appendChild(svg);
    var xs = function (v) { return x0 + (Math.min(v, max) / max) * iw; };
    (spec.marks || []).forEach(function (mk) {
      var mx = xs(mk.value);
      el("line", { x1: mx, x2: mx, y1: top - 4, y2: H - 4, stroke: C.mark, "stroke-width": 1.25, "stroke-dasharray": "4 4" }, svg);
      var t = el("text", { x: mx, y: 12, "text-anchor": "middle", "font-size": 10.5, "font-weight": 600, fill: C.ink2 }, svg);
      t.textContent = mk.label;
    });
    data.forEach(function (d, i) {
      var yy = top + i * row, bh = 16, by = yy + (row - bh) / 2;
      var g = d.href ? el("a", { href: d.href }, svg) : el("g", {}, svg);
      var name = el("text", { x: 0, y: by + 12, "font-size": 12.5, fill: C.ink }, g);
      var lbl = d.label.length > 24 ? d.label.slice(0, 23) + "…" : d.label;
      name.textContent = lbl;
      el("rect", { x: x0, y: by, width: iw, height: bh, rx: 4, fill: "#f1f4f9" }, g);
      var bar = d.value > 0 ? el("path", { d: hbar(x0, by, Math.max(3, xs(d.value) - x0), bh), fill: C.series }, g) : null;
      var val = el("text", { x: W - 4, y: by + 12, "text-anchor": "end", "font-size": 12.5, "font-weight": 700, fill: C.ink, "font-variant-numeric": "tabular-nums" }, g);
      val.textContent = fmt(d.value, spec) + (spec.max ? " / " + spec.max : "");
      var hit = el("rect", { x: 0, y: yy, width: W, height: row, fill: "transparent" }, g);
      hit.addEventListener("mouseenter", function () {
        if (bar) bar.setAttribute("fill", C.hover);
        tip.show("<b>" + esc(d.label) + "</b>" + (d.sub ? '<div class="viz-tip-sub">' + esc(d.sub) + "</div>" : "") +
          "<div>" + esc(fmt(d.value, spec) + " " + (spec.money ? "" : spec.unit)) + "</div>", xs(d.value), yy + 4);
      });
      hit.addEventListener("mouseleave", function () { if (bar) bar.setAttribute("fill", C.series); tip.hide(); });
    });
  }

  function renderAll() {
    document.querySelectorAll("[data-chart]").forEach(function (box) {
      var src = document.getElementById(box.getAttribute("data-chart"));
      if (!src) return;
      var spec = JSON.parse(src.textContent);
      try { (spec.kind === "hbar" ? horizontal : spec.kind === "group" ? grouped : column)(box, spec); } catch (e) { box.querySelector(".viz-plot").textContent = "Chart could not be drawn."; }
    });
  }
  var t;
  window.addEventListener("resize", function () { clearTimeout(t); t = setTimeout(renderAll, 150); });

  // live data: fetch fresh figures every 2 minutes while the page is visible
  function refresh() {
    if (document.hidden || !window.fetch) return;
    fetch(location.pathname + "?format=json", { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !j.charts) return;
        j.charts.forEach(function (spec) {
          var src = document.getElementById(spec.id);
          if (!src) return;
          src.textContent = JSON.stringify(spec);
          var box = document.querySelector('[data-chart="' + spec.id + '"]');
          var tot = box && box.querySelector(".viz-total b");
          if (tot) tot.textContent = spec.money ? "₹" + Number(spec.total).toLocaleString("en-IN") : Number(spec.total).toLocaleString("en-IN");
        });
        renderAll();
        var stamp = document.getElementById("charts-updated");
        if (stamp) stamp.textContent = "Updated " + new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
      }).catch(function () {});
  }
  if (document.querySelector("[data-chart]")) setInterval(refresh, 120000);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", renderAll); else renderAll();
})();
