/* Keep what is typed in a form until it is sent: a reload (F5), a wrong click or an expired login no longer empties it.
   Works on every POST form of the ERP, the client portal, the public offer / proposal pages and the admin panel.

   - Kept in this tab only (sessionStorage): gone when the tab is closed, on logout, after 12 hours, or when another
     person signs in.
   - Never kept: passwords, codes, Aadhaar, voter, passport and bank account numbers, and files (a browser cannot keep a chosen file).
   - Only what the person changed is kept, with the value the page had before. If the record was changed meanwhile,
     the newer value wins.
   - Sent and saved -> forgotten. Sent but refused (an error, an expired page, a lost connection) -> kept.

   Must load before the page's own form scripts (tags.js, hr.js, proposal.js): they then see the kept values as if
   the server had sent them. A form can opt out with data-nokeep; data-keep="x" separates forms that share a page. */
(function () {
  "use strict";
  var PRE = "rdg-keep-erp:", HOURS = 12;
  var SECRET = /pass|otp|csrf|token|captcha|aadhaar|aadhar|voter_number|passport_number|account_number|^code$/i;
  var SKIP = /^(hidden|submit|button|reset|image|file|password)$/;
  var me = document.currentScript || document.querySelector('script[src*="form_keep.js"]');
  var user = (me && me.getAttribute("data-user")) || "public";
  var posted = !!(me && me.hasAttribute("data-post"));   // this page is the answer to a POST: the form was not accepted
  var hold = !!(me && me.hasAttribute("data-hold"));     // login / "page expired" / "no access" page: nothing was saved
  var store, forms = [];
  try { store = window.sessionStorage; store.getItem(PRE); } catch (e) { return; }

  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function read(key) { try { return JSON.parse(store.getItem(key) || "null"); } catch (e) { return null; } }
  function write(key, d) { try { store.setItem(key, JSON.stringify(d)); } catch (e) { /* storage full or off */ } }
  function drop(key) { try { store.removeItem(key); } catch (e) { /* nothing to do */ } }
  function keys() {
    var out = [];
    for (var i = 0; i < store.length; i++) { var k = store.key(i); if (k && k.indexOf(PRE) === 0) out.push(k); }
    return out;
  }
  function hash(s) { var h = 5381; for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); }

  /* ---- drafts left by the page before this one ---- */
  function tidy() {
    var nav = (window.performance && performance.getEntriesByType && performance.getEntriesByType("navigation")[0]) || {};
    var good = document.querySelector(".msg.success, .messagelist .success");
    var bad = document.querySelector(".msg.error, .messagelist .error, .errornote");
    var refused = hold || posted || (bad && !good) || nav.type === "back_forward" || (nav.type === "reload" && !good);
    keys().forEach(function (k) {
      var d = read(k), owner = k.slice(PRE.length).split("|")[0];
      if (!d || Date.now() - d.at > HOURS * 3600000) return drop(k);
      if (user !== "public" && owner !== user && owner !== "public") return drop(k);   // another person signed in
      if (!d.sent) return;
      if (refused) { d.sent = 0; write(k, d); } else drop(k);                           // saved: forget it
    });
  }

  /* ---- the fields of a form: {key: {def, get, set, els}} ---- */
  function fieldsOf(form) {
    var out = {}, count = {};
    each(form.elements, function (el) {
      var name = el.name, type = (el.type || "").toLowerCase();
      if (!name || !/^(input|select|textarea)$/i.test(el.tagName) || SKIP.test(type) || SECRET.test(name) ||
          el.classList.contains("pw-input") || el.hasAttribute("data-nokeep")) return;
      if (type === "radio") {
        var r = out["r:" + name];
        if (!r) {
          r = out["r:" + name] = { def: "", els: [], get: function () {
            var v = ""; r.els.forEach(function (x) { if (x.checked) v = x.value; }); return v;
          }, set: function (v) { r.els.forEach(function (x) { x.checked = x.value === v; }); } };
        }
        r.els.push(el);
        if (el.defaultChecked) r.def = el.value;
      } else if (type === "checkbox") {
        out["c:" + name + "=" + el.value] = { def: el.defaultChecked ? "1" : "", els: [el],
          get: function () { return el.checked ? "1" : ""; }, set: function (v) { el.checked = v === "1"; } };
      } else if (type === "select-multiple") {
        out["m:" + name] = { def: picked(el.options, "defaultSelected"), els: [el], get: function () {
          // the admin's two-box picker moves the chosen ones to a second list that takes over the name
          var to = form.querySelector('select[name="' + name + '"]');
          return to && to !== el ? picked(to.options) : picked(el.options, "selected");
        }, set: function (v) { var on = JSON.parse(v); each(el.options, function (o) { o.selected = on.indexOf(o.value) >= 0; }); } };
      } else {
        var n = count[name] = (count[name] || 0) + 1, single = type === "select-one";
        out["v:" + name + (n > 1 ? "#" + n : "")] = { def: single ? firstOf(el) : el.defaultValue, els: [el], single: single,
          get: function () { return el.value; },
          text: function () { var o = el.options[el.selectedIndex]; return o ? o.text : ""; },
          set: function (v, label) {
            if (single && !has(el, v)) {
              if (!label || !el.classList.contains("admin-autocomplete")) return;       // the choice is gone
              el.add(new Option(label, v));                                              // search box: holds only its own choice
            }
            el.value = v;
          } };
      }
    });
    return out;
  }
  function picked(options, prop) {
    var v = [];
    each(options, function (o) { if (!prop || o[prop]) v.push(o.value); });
    return JSON.stringify(v.sort());
  }
  function firstOf(sel) {
    for (var i = 0; i < sel.options.length; i++) if (sel.options[i].defaultSelected) return sel.options[i].value;
    for (i = 0; i < sel.options.length; i++) if (!sel.options[i].disabled) return sel.options[i].value;
    return "";
  }
  function has(sel, v) { return Array.prototype.some.call(sel.options, function (o) { return o.value === v; }); }

  /* ---- save: only what differs from the page's own values ---- */
  function save(f, sent) {
    if (f.off) return;
    var v = {}, any = false;
    Object.keys(f.fields).forEach(function (k) {
      var fd = f.fields[k], now = fd.get();
      if (now === f.base[k]) return;
      any = true;
      v[k] = [f.base[k], now, sent ? now : f.sentVals[k], fd.single ? fd.text() : undefined];
      if (sent) f.sentVals[k] = now;
    });
    if (any) write(f.key, { at: Date.now(), sent: sent ? 1 : 0, v: v }); else drop(f.key);
  }

  function restore(f) {
    var d = read(f.key), back = [], skipped = false;
    if (!d || !d.v) return;
    Object.keys(d.v).forEach(function (k) {
      var fd = f.fields[k], was = d.v[k];
      if (!fd) return;
      if (fd.def !== was[0] && fd.def !== was[2]) {
        if (posted) f.base[k] = was[0];      // the refused form shows its own (tidied) values: keep those
        else skipped = true;                 // changed on the server meanwhile: the newer value wins
        return;
      }
      f.base[k] = was[0];
      if (was[2] !== undefined && was[2] !== null) f.sentVals[k] = was[2];
      if (fd.def !== was[1]) back.push([fd, was]);
    });
    f.touched = true;
    if (back.length) {
      var focused = document.activeElement;
      var put = function () { back.forEach(function (b) { b[0].set(b[1][1], b[1][3]); }); };
      put();
      // let the page's own small scripts show / hide the boxes that go with a choice
      back.forEach(function (b) {
        if (b[0].els[0].type !== "text" && b[0].els[0].tagName !== "TEXTAREA") b[0].els[0].dispatchEvent(new Event("change", { bubbles: true }));
      });
      put();
      if (document.activeElement && document.activeElement !== focused && document.activeElement.blur) document.activeElement.blur();
      var fold = f.form.closest && f.form.closest("details");
      if (fold) fold.open = true;
      if (Object.keys(f.fields).length > 1) note(f);
    } else if (skipped) save(f);
  }

  /* ---- "your details are back" line, with a way to start again ---- */
  function note(f) {
    var bar = document.createElement("div"), text = document.createElement("span"), b = document.createElement("button");
    bar.className = "rdg-kept";
    bar.setAttribute("role", "status");
    bar.style.cssText = "display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;flex:1 0 100%;grid-column:1/-1;box-sizing:border-box;" +
      "margin:0 0 12px;padding:9px 13px;border:1px solid #bfdbfe;border-radius:9px;background:#eff6ff;color:#1e3a8a;font-size:13px;line-height:1.45";
    text.textContent = "What you typed before is back." + (f.form.querySelector("input[type=file]") ? " Please choose photos and files again." : "");
    bar.appendChild(text);
    if (!posted) {
      b.type = "button";
      b.textContent = "Clear and start again";
      b.style.cssText = "border:0;background:none;padding:2px 0;margin:0;color:#1d4ed8;font:inherit;font-weight:700;text-decoration:underline;cursor:pointer;width:auto;min-height:0";
      b.addEventListener("click", function () {
        f.off = true;
        drop(f.key);
        location.assign(location.pathname + location.search);
      });
      bar.appendChild(b);
    }
    f.form.insertBefore(bar, f.form.firstChild);
  }

  function watch(f) {
    var timer;
    function later(e) {
      if (e && e.target && e.target.closest && e.target.closest(".rdg-kept")) return;
      f.touched = true; f.sent = false;
      clearTimeout(timer);
      timer = setTimeout(function () { if (!f.sent) save(f); }, 250);
    }
    ["input", "change", "click", "drop"].forEach(function (n) { f.form.addEventListener(n, later); });
  }

  function setup() {
    var seen = {};
    each(document.querySelectorAll("form"), function (form) {
      if ((form.getAttribute("method") || "").toLowerCase() !== "post" || form.hasAttribute("data-nokeep") ||
          form.id === "changelist-form" || /\/logout\/?$/.test(form.getAttribute("action") || "")) return;
      if (user === "public" && form.querySelector("input[type=password]")) return;       // a login form
      var fields = fieldsOf(form), names = Object.keys(fields);
      if (!names.length) return;
      var kinds = {};
      names.forEach(function (k) { kinds[k.replace(/=.*$/, "").replace(/\d+/g, "#")] = 1; });
      var id = [user, form.getAttribute("action") || location.pathname + location.search, form.getAttribute("data-keep") || "",
                hash(Object.keys(kinds).sort().join(","))].join("|");
      seen[id] = (seen[id] || 0) + 1;
      var f = { form: form, key: PRE + id + "|" + seen[id], fields: fields, base: {}, sentVals: {}, touched: false, sent: false, off: false };
      names.forEach(function (k) { f.base[k] = fields[k].def; });
      restore(f);
      watch(f);
      forms.push(f);
    });
  }

  tidy();
  setup();

  // last listener of all: a "Cancel" in a confirm box or a failed check has already stopped the event
  window.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form || !form.getAttribute) return;
    if (/\/logout\/?$/.test(form.getAttribute("action") || "")) {
      forms.forEach(function (f) { f.off = true; });
      keys().forEach(drop);
      return;
    }
    var by = e.submitter;
    if (form.target === "_blank" || (by && by.getAttribute("formtarget") === "_blank")) return;   // a preview: not sent yet
    forms.forEach(function (f) { if (f.form === form) { save(f, true); f.sent = true; } });
  });
  window.addEventListener("pagehide", function () {
    forms.forEach(function (f) { if (f.touched && !f.sent) save(f); });
  });
  window.addEventListener("pageshow", function (e) {   // Back button brought the same page back, as it was left
    if (!e.persisted) return;
    forms.forEach(function (f) {
      f.sent = f.touched = false;                      // kept again only if it is changed again
    });
  });

  // for a page that sends its form with fetch: RDGKeep.sent(form) once the server has it
  window.RDGKeep = { sent: function (form) { forms.forEach(function (f) { if (f.form === form) { f.off = true; drop(f.key); } }); } };
})();
