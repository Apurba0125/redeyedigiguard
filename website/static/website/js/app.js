/* RedEye Digi Guard website. Content is managed in the Django admin and
   delivered as JSON in <script id="site-data"> (see website/views.py). */
const SITE = JSON.parse(document.getElementById("site-data").textContent);
const RATE = SITE.rate; // ₹ per camera ("one eye") per month — Admin › Site settings
const GST = SITE.gst || 0; // % added to the subscription and to the kit — Admin › Site settings
const gstOf = a => Math.round(a * GST / 100);
const withGst = a => a + gstOf(a);
/* the Type A kit sold with the subscription (ERP › Stock › Kit recipe & prices):
   [{item, unit, rate, per: camera|site|group, qty, group, fixed}] — fixed = follows the camera count */
const KIT = SITE.kit || [];
const kitSuggest = (r, cams) => cams <= 0 ? 0 : r.per === "camera" ? r.qty * cams : r.per === "group" ? r.qty * Math.ceil(cams / Math.max(1, r.group || 1)) : r.qty;

/* ---------- Addresses ----------
   The sections have real addresses: /services/, /sectors/, /plans/, /subscribe/, /contact/, /careers/,
   /careers/<job>/ and /distributor/ (see website/seo.py). Each shows only its own content, so Google can list
   them as separate pages (sitelinks), and the address bar always shows that real address — so the links people
   copy and share are the real ones too. Inside the site a place is a "route": "home", "plans", "how" (a part of
   the Services page → /services/#how), "careers/<job>", "quote-asset" (→ /#quote-asset) and so on. Old links
   such as /#plans still work and are shown as /plans/. */
const SECTION_PATH = /^\/(careers|distributor|services|sectors|plans|subscribe|contact)\/(?:([\w-]+)\/?)?$/;
const PATH_ROUTE = {
  subscribe: "quote"
}; // /subscribe/ is the subscription form
const PAGE_PATH = {
  services: "/services/",
  sectors: "/sectors/",
  plans: "/plans/",
  contact: "/contact/",
  careers: "/careers/",
  distributor: "/distributor/",
  quote: "/subscribe/"
};
/* Pages of their own and their parts: route -> page (#protection and #how are on the Services page, #rules on
   the Plans page). */
const SECTION_PAGE = {
  services: "services",
  protection: "services",
  how: "services",
  sectors: "sectors",
  plans: "plans",
  rules: "plans",
  contact: "contact"
};
const routeOf = (pathname, hash) => {
  hash = (hash || "").replace(/^#/, "");
  const m = pathname.match(SECTION_PATH);
  if (!m || m[2] && m[1] !== "careers") return hash;
  const base = (PATH_ROUTE[m[1]] || m[1]) + (m[2] ? "/" + m[2] : "");
  return hash && SECTION_PAGE[hash] && SECTION_PAGE[hash] === SECTION_PAGE[base] ? hash : base;
};
const currentRoute = () => routeOf(location.pathname, location.hash);
const urlForRoute = r => {
  if (!r || r === "home") return "/";
  if (PAGE_PATH[r]) return PAGE_PATH[r];
  if (r.startsWith("careers/")) return "/careers/" + r.slice(8) + "/";
  const page = SECTION_PAGE[r];
  return (page && PAGE_PATH[page] ? PAGE_PATH[page] : "/") + "#" + r;
};
const withSearch = url => {
  const i = url.indexOf("#");
  return i < 0 ? url + location.search : url.slice(0, i) + location.search + url.slice(i);
};
/* Go to a route without reloading the page (replace = do not add a Back step). */
function go(r, replace) {
  const url = withSearch(urlForRoute(r));
  if (url === location.pathname + location.search + location.hash) {
    // already here: to the top of the page, or to the part
    const el = r && r !== SECTION_PAGE[r] && r !== "home" && document.getElementById(r);
    if (el) el.scrollIntoView();else scrollTo(0, 0);
    return;
  }
  history[replace ? "replaceState" : "pushState"](null, "", url);
  dispatchEvent(new Event("rdg-route"));
}
// an old /#plans link (or /plans/#plans) is shown with its real address
(() => {
  const url = withSearch(urlForRoute(currentRoute()));
  if (url !== location.pathname + location.search + location.hash) history.replaceState(null, "", url);
})();
const navHref = id => urlForRoute(id);
// routes that are pages (or parts of the section pages); anything else is a place on the current page
const isRoute = r => r === "home" || !!PAGE_PATH[r] || !!SECTION_PAGE[r] || r.startsWith("quote") || r.startsWith("careers/");
// links inside the site switch the page without reloading it
document.addEventListener("click", e => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target === "_blank" || a.hasAttribute("download")) return;
  const raw = a.getAttribute("href");
  let r = null;
  if (raw.startsWith("#")) {
    r = raw.slice(1) || "home";
    // a jump inside this page (e.g. #apply on Careers, #promo on home): let the browser do it
    if (!isRoute(r) && document.getElementById(r)) return;
  } else {
    const u = new URL(a.href, location.href);
    if (u.origin !== location.origin) return;
    if (u.pathname === "/") r = u.hash.slice(1) || "home";else if (SECTION_PATH.test(u.pathname)) r = routeOf(u.pathname, u.hash);
  }
  if (r === null) return;
  e.preventDefault();
  /* One page for visitors: Services, Sectors, Plans, Contact (and their parts) are sections of the home page.
     On the home page the menu scrolls to them; from the other pages it goes to the home page at that section.
     Their own addresses (/plans/ …) are landing pages for search engines — the page of that address shows only
     that section, and inside it its parts (/services/#how) stay on the page. */
  const here = pageOfRoute(currentRoute());
  if (SECTION_PAGE[r] && SECTION_PAGE[r] !== here) {
    goHomeAt(r);
    return;
  }
  go(r);
});
const pageOfRoute = r => !r || r === "home" ? "home" : r.startsWith("quote") ? "quote" : r === "careers" || r.startsWith("careers/") ? "careers" : r === "distributor" ? "distributor" : SECTION_PAGE[r] || "home";
let pendingScroll = null; // the home-page section to show once the home page is there
function goHomeAt(r) {
  const el = pageOfRoute(currentRoute()) === "home" && document.getElementById(r);
  if (el) {
    el.scrollIntoView();
    if (location.hash) history.replaceState(null, "", withSearch("/"));
    return;
  }
  pendingScroll = r;
  history.pushState(null, "", withSearch("/"));
  dispatchEvent(new Event("rdg-route"));
}
const csrfToken = () => {
  const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
};
/* A chosen file is read at once and its copy is what gets sent. Phones often give a file from WhatsApp, Drive or
   iCloud that can no longer be opened when the form is sent, and the browser then fails as if there were no internet. */
const heldFiles = new WeakMap();
const holdFile = fl => {
  if (!heldFiles.has(fl)) {
    const copy = new Response(fl).arrayBuffer().then(b => new File([b], fl.name, { type: fl.type }));
    copy.catch(() => heldFiles.delete(fl)); // not readable now: tried once more when the form is sent
    heldFiles.set(fl, copy);
  }
  return heldFiles.get(fl);
};
document.addEventListener("change", e => {
  if (e.target.type === "file") Array.from(e.target.files || []).forEach(fl => fl.size <= 5 * 1024 * 1024 && holdFile(fl));
}, true);
const formError = msg => {
  const e = new Error(msg);
  e.errors = {};
  return e;
};
/* POST a form to the Django API. Resolves with the JSON reply, or rejects with
   an Error that carries field errors (err.errors) and a message (err.message). */
const postForm = (url, data) => {
  const picked = Object.keys(data).filter(k => data[k] instanceof File);
  if (!picked.length) return sendForm(url, data);
  return Promise.all(picked.map(k => holdFile(data[k]))).then(copies => {
    const ready = { ...data };
    picked.forEach((k, i) => { ready[k] = copies[i]; });
    return sendForm(url, ready);
  }, () => {
    throw formError("Your phone or computer could not open the file you chose. Save the file on your device first (for example in Downloads), choose it again here, and submit.");
  });
};
const sendForm = (url, data) => {
  const fd = new FormData();
  Object.entries(data).forEach(([k, v]) => {
    if (v !== undefined && v !== null) fd.append(k, v);
  });
  return fetch(url, {
    method: "POST",
    body: fd,
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfToken() }
  }).then(r => r.json().catch(() => ({})).then(j => {
    if (r.ok && j.ok) return j;
    const e = new Error(j.message || (r.status === 403 ? "Your session expired. Please reload the page and try again." : "Sorry, something went wrong. Please try again or call us."));
    e.errors = j.errors || {};
    throw e;
  }), () => {
    throw formError(navigator.onLine === false ? "No internet connection. Please check your connection and try again." : "The form could not be sent. Please check your connection, or change between Wi-Fi and mobile data, and try again.");
  });
};
const {
  useState,
  useEffect,
  useRef,
  useCallback
} = React;
const pad = n => String(n).padStart(2, "0");
const inr = n => n.toLocaleString("en-IN");

/* ---------- Icon set (line icons, 24px grid) ---------- */
// small helper for the sector icons: strings are paths, [tag, props] pairs are other shapes
const _ip = (...ds) => /*#__PURE__*/React.createElement(React.Fragment, null, ...ds.map((d, i) => typeof d === "string" ? /*#__PURE__*/React.createElement("path", {
  key: i,
  d: d
}) : /*#__PURE__*/React.createElement(d[0], {
  key: i,
  ...d[1]
})));
const P = {
  eye: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "3"
  })),
  bell: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M18 8a6 6 0 10-12 0c0 7-3 9-3 9h18s-3-2-3-9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M13.7 21a2 2 0 01-3.4 0"
  })),
  file: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M14 3v6h6M8 13h8M8 17h6"
  })),
  building: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "4",
    y: "3",
    width: "16",
    height: "18",
    rx: "1"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M9 7h1M14 7h1M9 11h1M14 11h1M9 15h1M14 15h1M10 21v-3h4v3"
  })),
  monitor: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "3",
    y: "4",
    width: "18",
    height: "12",
    rx: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M8 20h8M12 16v4"
  })),
  phone: /*#__PURE__*/React.createElement("path", {
    d: "M22 16.9v3a2 2 0 01-2.2 2 19.8 19.8 0 01-8.6-3.1 19.5 19.5 0 01-6-6A19.8 19.8 0 012.1 4.2 2 2 0 014.1 2h3a2 2 0 012 1.7c.1 1 .4 1.9.7 2.8a2 2 0 01-.5 2.1L8.1 9.9a16 16 0 006 6l1.3-1.3a2 2 0 012.1-.4c.9.3 1.8.6 2.8.7a2 2 0 011.7 2z"
  }),
  shield: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M12 2l8 3v6c0 5-3.5 9-8 11-4.5-2-8-6-8-11V5z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M8.5 12l2.5 2.5 4.5-5"
  })),
  lock: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "5",
    y: "11",
    width: "14",
    height: "10",
    rx: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M8 11V8a4 4 0 018 0v3"
  })),
  list: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M4 4h16v16H4z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M8 9h8M8 13h8M8 17h5"
  })),
  clock: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 7v5l3 2"
  })),
  wifi: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M5 12.5a10 10 0 0114 0M8.5 16a5 5 0 017 0M2 9a15 15 0 0120 0"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "19.5",
    r: ".6"
  })),
  card: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "2",
    y: "6",
    width: "20",
    height: "13",
    rx: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M2 10h20"
  })),
  undo: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M3 12a9 9 0 109-9 9 9 0 00-6.4 2.6L3 8"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M3 3v5h5"
  })),
  ban: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M5.6 5.6l12.8 12.8"
  })),
  key: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "8",
    cy: "15",
    r: "4"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M10.8 12.2L20 3M16 7l3 3M14 9l2 2"
  })),
  scan: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M3 7V5a2 2 0 012-2h2M17 3h2a2 2 0 012 2v2M21 17v2a2 2 0 01-2 2h-2M7 21H5a2 2 0 01-2-2v-2"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "3"
  })),
  check: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M8 12l3 3 5-6"
  })),
  send: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M22 2L11 13"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M22 2l-7 20-4-9-9-4z"
  })),
  chart: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M3 3v18h18"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M7 15l4-4 3 3 6-6"
  })),
  map: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M12 22s7-6.2 7-12a7 7 0 10-14 0c0 5.8 7 12 7 12z"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "10",
    r: "2.5"
  })),
  cpu: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "5",
    y: "5",
    width: "14",
    height: "14",
    rx: "2"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "9",
    y: "9",
    width: "6",
    height: "6"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"
  })),
  pen: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M12 20h9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"
  })),
  zap: /*#__PURE__*/React.createElement("path", {
    d: "M13 2L3 14h9l-1 8 10-12h-9z"
  }),
  arrowR: /*#__PURE__*/React.createElement("path", {
    d: "M5 12h14M13 6l6 6-6 6"
  }),
  arrowUp: /*#__PURE__*/React.createElement("path", {
    d: "M12 19V5M6 11l6-6 6 6"
  }),
  chevL: /*#__PURE__*/React.createElement("path", {
    d: "M15 18l-6-6 6-6"
  }),
  chevR: /*#__PURE__*/React.createElement("path", {
    d: "M9 18l6-6-6-6"
  }),
  chevD: /*#__PURE__*/React.createElement("path", {
    d: "M6 9l6 6 6-6"
  }),
  sound: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M11 5 6 9H2v6h4l5 4V5z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"
  })),
  play: /*#__PURE__*/React.createElement("path", {
    d: "M8 5v14l11-7z",
    fill: "currentColor",
    stroke: "none"
  }),
  ext: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M15 3h6v6M10 14L21 3"
  })),
  menu: /*#__PURE__*/React.createElement("path", {
    d: "M4 6h16M4 12h16M4 18h16"
  }),
  x: /*#__PURE__*/React.createElement("path", {
    d: "M6 6l12 12M18 6L6 18"
  }),
  user: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "8",
    r: "4"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M4 21a8 8 0 0116 0"
  })),
  mail: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: "3",
    y: "5",
    width: "18",
    height: "14",
    rx: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M3 7l9 6 9-6"
  })),
  camera: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M23 7l-7 5 7 5z"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "1",
    y: "5",
    width: "15",
    height: "14",
    rx: "2"
  })),
  msg: /*#__PURE__*/React.createElement("path", {
    d: "M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"
  }),
  star: /*#__PURE__*/React.createElement("path", {
    d: "M12 2l3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1z"
  }),
  moon: /*#__PURE__*/React.createElement("path", {
    d: "M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z"
  }),
  alert: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: "M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 9v4M12 17h.01"
  })),
  loader: /*#__PURE__*/React.createElement("path", {
    d: "M21 12a9 9 0 11-6.2-8.6"
  }),
  radar: /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "9"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "5"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 12l6-6"
  })),
  home: _ip("M3 11l9-7 9 7", "M5 10v10h14V10", "M10 20v-6h4v6"),
  school: _ip("M2 9l10-5 10 5-10 5z", "M6 11v5c0 1.5 3 3 6 3s6-1.5 6-3v-5", "M22 9v6"),
  hardhat: _ip("M3 18h18", "M5 18v-3a7 7 0 0114 0v3", "M10 9V5h4v4"),
  store: _ip("M4 9l1.5-5h13L20 9", "M4 9a2.7 2.7 0 005.3 0 2.7 2.7 0 005.4 0 2.7 2.7 0 005.3 0", "M5 11v9h14v-9", "M10 20v-5h4v5"),
  factory: _ip("M3 21V12l5 3v-3l5 3v-3l5 3V4h3v17z", "M7 18h2M12 18h2"),
  cart: _ip("M3 4h2l2.4 11h10.8l2-8H6.2", ["circle", { cx: "9.5", cy: "19.5", r: "1.5" }], ["circle", { cx: "17", cy: "19.5", r: "1.5" }]),
  parking: _ip(["rect", { x: "3", y: "3", width: "18", height: "18", rx: "4" }], "M9.5 17V7h3.5a3 3 0 010 6H9.5"),
  health: _ip(["rect", { x: "3", y: "3", width: "18", height: "18", rx: "4" }], "M12 8v8M8 12h8"),
  temple: _ip("M12 2v2", "M8 9a4 4 0 018 0", "M4 9h16", "M6 9v10M18 9v10M10 13v6M14 13v6", "M3 21h18"),
  bank: _ip("M3 9l9-5 9 5z", "M5.5 9v9M10 9v9M14 9v9M18.5 9v9", "M3 21h18"),
  gem: _ip("M6 3h12l4 6-10 12L2 9z", "M2 9h20", "M12 21L8 9l4-6 4 6z"),
  smartphone: _ip(["rect", { x: "6", y: "2", width: "12", height: "20", rx: "2.5" }], "M11 18h2"),
  search: _ip(["circle", { cx: "11", cy: "11", r: "7" }], "M20 20l-3.6-3.6"),
  car: _ip("M3 13l2-6h14l2 6v4H3z", "M3 13h18", ["circle", { cx: "7.5", cy: "17", r: "1.8" }], ["circle", { cx: "16.5", cy: "17", r: "1.8" }]),
  utensils: _ip("M5 3v5a2 2 0 004 0V3M7 10v11", "M17 21V3c-2 0-4 2.2-4 6.5S15 15 17 15"),
  share: _ip(["circle", { cx: "18", cy: "5", r: "2.6" }], ["circle", { cx: "6", cy: "12", r: "2.6" }], ["circle", { cx: "18", cy: "19", r: "2.6" }], "M8.3 13.3l7.4 4.4M15.7 6.3l-7.4 4.4"),
  link: _ip("M10 14a4.2 4.2 0 006 0l3-3a4.2 4.2 0 00-6-6l-1.2 1.2", "M14 10a4.2 4.2 0 00-6 0l-3 3a4.2 4.2 0 006 6l1.2-1.2"),
  wa: _ip("M3.6 20.4l1.3-4.3A8.6 8.6 0 1 1 8 19.3z", "M9.2 8.4c-.4 2.8 3.1 6.6 6.3 6.4l.9-1.3-1.9-1.1-.9.7c-.9-.4-1.8-1.3-2.3-2.3l.7-.9-1-1.9z")
};
const Icon = ({
  n,
  className = ""
}) => /*#__PURE__*/React.createElement("svg", {
  className: "ic " + className,
  viewBox: "0 0 24 24",
  "aria-hidden": "true"
}, P[n]);

/* ---------- hooks ---------- */
function useReveal(dep) {
  useEffect(() => {
    const els = [...document.querySelectorAll(".reveal")];
    const io = new IntersectionObserver(entries => entries.forEach(e => {
      const el = e.target;
      if (e.isIntersecting) {
        el.classList.add("in");
        el.classList.remove("pre");
        io.unobserve(el);
      } else if (!el.classList.contains("in")) el.classList.add("pre");
    }), {
      threshold: 0.12,
      rootMargin: "0px 0px -40px 0px"
    });
    els.forEach(el => io.observe(el));
    return () => io.disconnect();
  }, [dep]);
}
function useInView(ref, threshold = 0.3) {
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!ref.current) return;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        setSeen(true);
        io.disconnect();
      }
    }, {
      threshold
    });
    io.observe(ref.current);
    return () => io.disconnect();
  }, []);
  return seen;
}
function useNow() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return now;
}
function useTween(target, ms = 700) {
  const [v, setV] = useState(target);
  const from = useRef(target);
  useEffect(() => {
    const start = performance.now(),
      a = from.current;
    let raf;
    const step = t => {
      const k = Math.min(1, (t - start) / ms),
        e = 1 - Math.pow(1 - k, 3);
      const cur = Math.round(a + (target - a) * e);
      setV(cur);
      from.current = cur;
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target]);
  return v;
}

/* ---------- data ---------- */
/* The section pages (/services/, /sectors/, /plans/, /contact/ — see SECTION_PAGE at the top): a slim bar with
   "Back to home" and where you are; the page's own section follows, and its heading is the page's title (h1). */
const PAGE_NAMES = {
  services: "Our Services",
  sectors: "Sectors We Protect",
  plans: "Plans & Pricing",
  contact: "Contact Us"
};
// true inside the first section of a section page: its heading is the page title (h1 instead of h2)
const LeadContext = React.createContext(false);
function PageHead({
  page
}) {
  return /*#__PURE__*/React.createElement("div", {
    className: "pagebar wrap"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container pagebar-in"
  }, /*#__PURE__*/React.createElement("a", {
    href: "/",
    className: "qback"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  }), "Back to home"), /*#__PURE__*/React.createElement("nav", {
    className: "crumbs",
    "aria-label": "You are here"
  }, /*#__PURE__*/React.createElement("a", {
    href: "/"
  }, "Home"), /*#__PURE__*/React.createElement("span", {
    "aria-hidden": "true"
  }, "›"), /*#__PURE__*/React.createElement("span", {
    "aria-current": "page"
  }, PAGE_NAMES[page]))));
}
const lead = el => /*#__PURE__*/React.createElement(LeadContext.Provider, {
  value: true
}, el);
const NAV = [["services", "Services", "eye"], ["promo", "Video", "play"], ["sectors", "Sectors", "building"], ["protection", "Protection", "shield"], ["how", "Process", "list"], ["plans", "Plans", "card"], ["rules", "Rules", "file"], ["careers", "Careers", "user"], ["distributor", "Distributor", "star"], ["contact", "Contact", "phone"]].filter(([id]) => (id !== "promo" || SITE.films.length > 0) && (id !== "sectors" || SITE.sectors.length > 0));
const CAMS = [{
  label: "CAM 01 · MAIN ENTRANCE",
  note: "MOTION DETECTED · LOGGED",
  color: "#ff8a8a",
  icon: "alert"
}, {
  label: "CAM 02 · WAREHOUSE & LOADING BAY",
  note: "ZONE CLEAR · ARMED",
  color: "#34d399",
  icon: "shield"
}, {
  label: "CAM 03 · OFFICE CORRIDOR",
  note: "DOORS SECURED · NORMAL",
  color: "#34d399",
  icon: "lock"
}];
const SERVICES = [["eye", "Continuous CCTV Monitoring", "Specialized observers watch your camera feeds through the whole 11 PM to 6 AM night window."], ["scan", "Early Threat Detection", "Suspicious movement, open doors and other security threats are spotted early, before they turn into incidents."], ["bell", "Immediate Digital Alerts", "You get a digital alert as soon as something is detected, and the agreed actions follow right away."], ["shield", "Theft & Trespass Prevention", "Active watching helps prevent theft, trespassing and other unwanted incidents at your premises."], ["card", "Affordable & Reliable", "Dependable overnight security monitoring at a fraction of what full-time on-site staff would cost."], ["user", "No Physical Guards Needed", "Professional monitoring from our observer room, so you don't need to hire guards for the night."], ["moon", "“All OK, Tight Sleep” Update", "A whole-night status update to your nominated contact, so you know your property was safe."], ["camera", "Live Observer-Room Streaming", "Watch a live stream of our observer room through the night and see your site being monitored."]];
const LAYERS = [["scan", "L1", "Detect", "Operators watch agreed camera views and flag unusual movement and unexpected activity."], ["check", "L2", "Analyse", "Our team analyses every flagged event, checking the camera, time and activity to confirm a real threat before an alert is raised."], ["bell", "L3", "Alert", "Your nominated contacts are notified in the agreed order using the escalation workflow."], ["chart", "L4", "Report", "A summarised report will be provided by our concerned team."]];
// Sectors come from Admin › Sectors.
const SECTOR_IMG = Object.fromEntries(SITE.sectors.map(s => [s.key, s.image]));
const SECTORS = SITE.sectors.map(s => [s.icon, s.title, s.text, s.key]);
const STEPS = [["map", "Tell us about your site", "Share property type, location, camera count and the areas to monitor."], ["wifi", "Technical assessment", "Confirm camera compatibility, internet reliability and secure access arrangements."], ["pen", "Sign the contract", "Approve coverage window, price, exclusions, alert contacts, retention and escalation."], ["zap", "Activate your plan", "After payment and setup confirmation, the agreed monitoring schedule begins."]];
const SVC_SLIDES = [{
  art: "watch",
  tag: "CONTINUOUS MONITORING",
  icon: "eye",
  title: "Trained eyes on every camera, all night",
  text: "Specialized observers watch your CCTV feeds from 11 PM to 6 AM, screen by screen, without a break."
}, {
  art: "detect",
  tag: "EARLY THREAT DETECTION",
  icon: "scan",
  title: "Spot trouble before it becomes an incident",
  text: "Suspicious movement near gates, fences and doors is flagged early and checked straight away."
}, {
  art: "alert",
  tag: "IMMEDIATE DIGITAL ALERTS",
  icon: "bell",
  title: "Instant alerts, followed by real action",
  text: "The moment something looks wrong, your nominated contacts get a digital alert and the agreed steps begin."
}, {
  art: "protect",
  tag: "THEFT & TRESPASS PREVENTION",
  icon: "shield",
  title: "Shops, offices and warehouses protected after hours",
  text: "Active monitoring helps stop theft, trespassing and unwanted incidents, without hiring night guards."
}, {
  art: "afford",
  tag: "AFFORDABLE & RELIABLE",
  icon: "card",
  title: "Serious security at a sensible price",
  text: "Dependable overnight monitoring from \u20B9" + inr(RATE) + " per camera a month, a fraction of what full-time night staff would cost."
}, {
  art: "noguard",
  tag: "NO PHYSICAL GUARDS NEEDED",
  icon: "user",
  title: "Professional watch, without hiring a guard",
  text: "Our trained observers watch your site remotely from the observer room, so you don't need a guard sitting at the gate all night."
}, {
  art: "sleep",
  tag: "ALL OK, TIGHT SLEEP",
  icon: "moon",
  title: "Wake up to “All OK, tight sleep”",
  text: "We keep your contact updated through the night and send a final all-clear in the morning, so you know your property was safe."
}, {
  art: "live",
  tag: "LIVE OBSERVER-ROOM STREAM",
  icon: "camera",
  title: "Watch us watching, live",
  text: "Open the live stream of our observer room any time during the night and see your site being monitored."
}];
const FILM_POSTER = SITE.img.filmPoster;
// true = the brand film pops up when the home page opens (the enquiry form's automatic pop-up is off).
const FILM_POPUP = true;
/* ...on computers and phones, every time the home page opens — but not for search engines (Google saw only the
   dark film window instead of the page). */
const QUIET_VISIT = !!navigator.webdriver || /bot|crawl|spider|slurp|Google-InspectionTool|Lighthouse|HeadlessChrome/i.test(navigator.userAgent);
const PROMO = SITE.films.map(v => ({
  tag: v.tag,
  icon: "camera",
  title: v.title,
  text: v.text,
  file: v.file || undefined,
  stream: v.stream || undefined,
  popup: !!v.popup, // opens by itself on the home page (Admin › Brand films)
  // silent loop in the card: the preview clip, else the (short) video file
  loop: v.preview || v.file || undefined,
  length: v.length || "",
  video: v.youtube || undefined,
  poster: v.poster || FILM_POSTER,
  bg: "linear-gradient(135deg,#0b3a72,#06101e 70%)"
}));
const RULES = SITE.rules; // Admin › Service rules
const ytId = u => {
  const m = (u || "").match(/(?:youtu\.be\/|youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/|live\/))([\w-]{11})/);
  return m ? m[1] : null;
};

/* ---------- components ---------- */
/* ---------- business details ---------- */
const BIZ = SITE.biz; // Admin › Site settings + Contact persons
/* ---------- careers: Admin › Job openings ---------- */
const JOBS = SITE.jobs;
const PERKS = SITE.perks; // Admin › Why join us
const enquiryMail = (subject, rows) => BIZ.mail + "?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(rows.filter(([, v]) => v).map(([k, v]) => k + ": " + v).join("\r\n"));
const LOGO_ICON = SITE.img.logoIcon;
const LOGO_FULL = SITE.img.logoFull;
const LOGO_WORD = SITE.img.logoWord;
function Brand() {
  return /*#__PURE__*/React.createElement("a", {
    className: "brand",
    href: "#home",
    "aria-label": "RedEye Digi Guard home"
  }, /*#__PURE__*/React.createElement("img", {
    className: "brand-icon",
    src: LOGO_ICON,
    alt: "",
    width: "226",
    height: "134"
  }), /*#__PURE__*/React.createElement("img", {
    className: "wordmark-img",
    src: LOGO_WORD,
    alt: "",
    width: "332",
    height: "132"
  }));
}
function Shield({
  light
}) {
  const c = light ? "#8fc0ff" : "var(--blue)";
  return /*#__PURE__*/React.createElement("svg", {
    className: "shield",
    viewBox: "0 0 44 48",
    fill: "none",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M22 2L4 9v14c0 11 7.5 19 18 23 10.5-4 18-12 18-23V9z",
    fill: light ? "#123a73" : "var(--sky)",
    stroke: c,
    strokeWidth: "1.8"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "22",
    cy: "22",
    r: "8",
    stroke: c,
    strokeWidth: "1.6"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "22",
    cy: "22",
    r: "3.2",
    fill: "#e03b3b"
  }, /*#__PURE__*/React.createElement("animate", {
    attributeName: "opacity",
    values: "1;.4;1",
    dur: "2.4s",
    repeatCount: "indefinite"
  })), /*#__PURE__*/React.createElement("g", {
    className: "ring"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M10 22h4M30 22h4M22 10v4M22 30v4",
    stroke: c,
    strokeWidth: "1.4",
    strokeLinecap: "round",
    opacity: ".7"
  })));
}
function Topbar() {
  const now = useNow();
  const t = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  return /*#__PURE__*/React.createElement("div", {
    className: "topbar wrap"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement("span", {
    className: "tb-l"
  }, /*#__PURE__*/React.createElement("span", {
    className: "tb-status"
  }, /*#__PURE__*/React.createElement("i", {
    className: "dot"
  }), "SYSTEM STATUS: ", /*#__PURE__*/React.createElement("b", null, "OPERATIONAL"), /*#__PURE__*/React.createElement("span", {
    className: "lg"
  }, " \xB7 ENCRYPTED REMOTE ACCESS")), /*#__PURE__*/React.createElement("a", {
    className: "tb-link mob",
    href: BIZ.tel
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "phone"
  }), BIZ.phone)), /*#__PURE__*/React.createElement("span", {
    className: "tb-r"
  }, /*#__PURE__*/React.createElement("a", {
    className: "tb-link dsk",
    href: BIZ.tel
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "phone"
  }), BIZ.phone), /*#__PURE__*/React.createElement("a", {
    className: "tb-link lg",
    href: BIZ.mail
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "mail"
  }), BIZ.email), /*#__PURE__*/React.createElement("span", {
    className: "tb-win"
  }, /*#__PURE__*/React.createElement("span", {
    className: "lg"
  }, "NIGHT WATCH "), /*#__PURE__*/React.createElement("b", null, "23:00 \u2013 06:00 IST"), /*#__PURE__*/React.createElement("span", {
    className: "lg"
  }, " \xB7 ", t)))));
}
/* Login button in the top bar: a small menu with Client login (client portal) and Staff login (ERP) */
const LOGINS = [["/client/login/", "user", "Client login", "Your plan, cameras & night messages"], ["/erp/login/", "building", "Staff login", "RedEye team portal"]];
function LoginMenu() {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return;
    // keep the menu inside the screen (16px gutter) and point its arrow at the button
    const place = () => {
      const m = box.current && box.current.querySelector(".nav-login-menu");
      const b = box.current && box.current.querySelector("button");
      if (!m || !b) return;
      m.style.right = "0px";
      const r = m.getBoundingClientRect(), gap = 16;
      let shift = 0;
      if (r.right > innerWidth - gap) shift = r.right - (innerWidth - gap);
      if (r.left - shift < gap) shift = r.left - gap;
      m.style.right = shift + "px";
      const br = b.getBoundingClientRect(), mr = m.getBoundingClientRect();
      m.style.setProperty("--arrow", Math.max(14, Math.min(mr.width - 26, mr.right - (br.left + br.width / 2) - 6)) + "px");
    };
    place();
    window.addEventListener("resize", place);
    const out = e => {
      if (box.current && !box.current.contains(e.target)) setOpen(false);
    };
    const esc = e => {
      if (e.key === "Escape") {
        setOpen(false);
        const b = box.current && box.current.querySelector("button");
        if (b) b.focus();
      }
    };
    document.addEventListener("pointerdown", out);
    document.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("resize", place);
      document.removeEventListener("pointerdown", out);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return /*#__PURE__*/React.createElement("div", {
    className: "nav-login" + (open ? " open" : ""),
    ref: box
  }, /*#__PURE__*/React.createElement("button", {
    type: "button",
    className: "nav-staff",
    "aria-haspopup": "menu",
    "aria-expanded": open,
    "aria-label": "Login",
    title: "Client login or staff login",
    onClick: () => setOpen(o => !o)
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "lock"
  }), /*#__PURE__*/React.createElement("span", null, "Login"), /*#__PURE__*/React.createElement(Icon, {
    n: "chevD",
    className: "caret"
  })), open && /*#__PURE__*/React.createElement("div", {
    className: "nav-login-menu",
    role: "menu"
  }, LOGINS.map(([href, ic, label, sub]) => /*#__PURE__*/React.createElement("a", {
    key: href,
    href: href,
    role: "menuitem",
    rel: "nofollow",
    onClick: () => setOpen(false)
  }, /*#__PURE__*/React.createElement("span", {
    className: "nl-ic"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  })), /*#__PURE__*/React.createElement("span", {
    className: "nl-tx"
  }, /*#__PURE__*/React.createElement("b", null, label), /*#__PURE__*/React.createElement("small", null, sub)), /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "nl-go"
  })))));
}
function Navbar() {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState("");
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    document.body.classList.toggle("menu-open", open);
    if (!open) return;
    const k = e => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, [open]);
  useEffect(() => {
    const onScroll = () => {
      setScrolled(window.scrollY > 10);
      let cur = "";
      NAV.forEach(([id]) => {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top < 140) cur = id;
      });
      setActive(cur);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, {
      passive: true
    });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  return /*#__PURE__*/React.createElement("header", {
    className: "navbar wrap" + (scrolled ? " scrolled" : "")
  }, /*#__PURE__*/React.createElement("div", {
    className: "container navinner"
  }, /*#__PURE__*/React.createElement(Brand, null), /*#__PURE__*/React.createElement("nav", {
    className: "navlinks" + (open ? " open" : "")
  }, NAV.map(([id, l, ic]) => /*#__PURE__*/React.createElement("a", {
    key: id,
    href: navHref(id),
    className: active === id ? "active" : "",
    onClick: () => setOpen(false)
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  }), l)), /*#__PURE__*/React.createElement("div", {
    className: "menu-logins",
    role: "group",
    "aria-label": "Login"
  }, /*#__PURE__*/React.createElement("span", {
    className: "ml-head"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "lock"
  }), "Login"), LOGINS.map(([href, ic, label, sub]) => /*#__PURE__*/React.createElement("a", {
    key: href,
    href: href,
    rel: "nofollow",
    className: "ml-item",
    onClick: () => setOpen(false)
  }, /*#__PURE__*/React.createElement("span", {
    className: "nl-ic"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  })), /*#__PURE__*/React.createElement("span", {
    className: "nl-tx"
  }, /*#__PURE__*/React.createElement("b", null, label), /*#__PURE__*/React.createElement("small", null, sub))))), /*#__PURE__*/React.createElement("a", {
    className: "menu-cta",
    href: "#quote",
    onClick: () => setOpen(false)
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "send"
  }), "Request a Quote", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  }))), /*#__PURE__*/React.createElement("div", {
    className: "navright"
  }, /*#__PURE__*/React.createElement(LoginMenu, null), /*#__PURE__*/React.createElement("a", {
    className: "btn nav-cta",
    href: "#quote"
  }, "Request a Quote ", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  })), /*#__PURE__*/React.createElement("button", {
    className: "iconbtn menu",
    onClick: () => setOpen(o => !o),
    "aria-label": open ? "Close navigation" : "Open navigation",
    "aria-expanded": open
  }, /*#__PURE__*/React.createElement(Icon, {
    n: open ? "x" : "menu"
  })))));
}
function CamScene({
  i
}) {
  if (i === 0) return /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 700 420",
    preserveAspectRatio: "xMidYMid slice",
    role: "img",
    "aria-label": "Simulated main entrance camera view"
  }, /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("linearGradient", {
    id: "s1",
    x1: "0",
    y1: "0",
    x2: "0",
    y2: "1"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "#12364a"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "#050d17"
  })), /*#__PURE__*/React.createElement("radialGradient", {
    id: "lamp1"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "#bff3ff",
    stopOpacity: ".55"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "#bff3ff",
    stopOpacity: "0"
  }))), /*#__PURE__*/React.createElement("rect", {
    width: "700",
    height: "420",
    fill: "url(#s1)"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "590",
    cy: "70",
    r: "26",
    fill: "#d6eff7",
    opacity: ".6"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "130",
    width: "620",
    height: "230",
    fill: "#091a29"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "110",
    width: "620",
    height: "22",
    fill: "#0c2336"
  }), /*#__PURE__*/React.createElement("g", {
    fill: "#4fc4de",
    opacity: ".55"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "80",
    y: "165",
    width: "70",
    height: "60"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "170",
    y: "165",
    width: "70",
    height: "60"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "460",
    y: "165",
    width: "70",
    height: "60"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "550",
    y: "165",
    width: "70",
    height: "60"
  })), /*#__PURE__*/React.createElement("rect", {
    x: "285",
    y: "170",
    width: "130",
    height: "190",
    fill: "#06121e",
    stroke: "#2b5470",
    strokeWidth: "3"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M350 170v190",
    stroke: "#2b5470",
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "350",
    cy: "140",
    r: "90",
    fill: "url(#lamp1)"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "338",
    y: "128",
    width: "24",
    height: "8",
    rx: "3",
    fill: "#cdeff9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 360h700v60H0z",
    fill: "#07131f"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M270 420l50-60h60l50 60",
    fill: "#0e2434"
  }), /*#__PURE__*/React.createElement("g", {
    className: "intruder"
  }, /*#__PURE__*/React.createElement("g", {
    transform: "translate(470 250)"
  }, /*#__PURE__*/React.createElement("circle", {
    cy: "-30",
    r: "13",
    fill: "#030a12"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-17 60V0q0-18 17-18t17 18v60z",
    fill: "#030a12"
  })), /*#__PURE__*/React.createElement("rect", {
    x: "436",
    y: "204",
    width: "68",
    height: "120",
    fill: "none",
    stroke: "#ff6b6b",
    strokeWidth: "2",
    strokeDasharray: "6 4"
  }), /*#__PURE__*/React.createElement("text", {
    x: "440",
    y: "198",
    fontSize: "11",
    fill: "#ff8a8a",
    fontFamily: "monospace"
  }, "MOTION \xB7 PERSON")));
  if (i === 1) return /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 700 420",
    preserveAspectRatio: "xMidYMid slice",
    role: "img",
    "aria-label": "Simulated warehouse camera view"
  }, /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("linearGradient", {
    id: "s2",
    x1: "0",
    y1: "0",
    x2: "0",
    y2: "1"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "#0d2434"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "#050c15"
  }))), /*#__PURE__*/React.createElement("rect", {
    width: "700",
    height: "420",
    fill: "url(#s2)"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 0L250 150H450L700 0",
    fill: "#0a1b2a"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 420L250 250H450L700 420",
    fill: "#08141f"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "250",
    y: "150",
    width: "200",
    height: "100",
    fill: "#050e18"
  }), /*#__PURE__*/React.createElement("g", {
    stroke: "#1d3d56",
    strokeWidth: "2",
    fill: "none"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M250 150L0 0M450 150L700 0M250 250L0 420M450 250L700 420"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 120L250 170M0 300L250 230M700 120L450 170M700 300L450 230"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "#0f2b40",
    stroke: "#2a5370",
    strokeWidth: "2"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "30",
    y: "170",
    width: "95",
    height: "130"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "45",
    y: "190",
    width: "65",
    height: "40",
    fill: "#143650"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "45",
    y: "245",
    width: "65",
    height: "40",
    fill: "#143650"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "575",
    y: "170",
    width: "95",
    height: "130"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "590",
    y: "190",
    width: "65",
    height: "40",
    fill: "#143650"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "590",
    y: "245",
    width: "65",
    height: "40",
    fill: "#143650"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "#17405c",
    stroke: "#2e6384",
    strokeWidth: "2"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "290",
    y: "285",
    width: "60",
    height: "50"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "355",
    y: "270",
    width: "50",
    height: "65"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "#bff3ff",
    opacity: ".55"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "320",
    y: "28",
    width: "60",
    height: "6",
    rx: "3"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "170",
    y: "70",
    width: "40",
    height: "5",
    rx: "2"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "490",
    y: "70",
    width: "40",
    height: "5",
    rx: "2"
  })), /*#__PURE__*/React.createElement("rect", {
    x: "150",
    y: "150",
    width: "400",
    height: "200",
    fill: "none",
    stroke: "#34d399",
    strokeWidth: "2",
    strokeDasharray: "6 4"
  }, /*#__PURE__*/React.createElement("animate", {
    attributeName: "stroke-dashoffset",
    from: "0",
    to: "20",
    dur: "1s",
    repeatCount: "indefinite"
  })), /*#__PURE__*/React.createElement("text", {
    x: "156",
    y: "144",
    fontSize: "11",
    fill: "#6ee7b7",
    fontFamily: "monospace"
  }, "RESTRICTED ZONE \xB7 CLEAR"));
  return /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 700 420",
    preserveAspectRatio: "xMidYMid slice",
    role: "img",
    "aria-label": "Simulated office corridor camera view"
  }, /*#__PURE__*/React.createElement("rect", {
    width: "700",
    height: "420",
    fill: "#050d16"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 0L270 130V290L0 420Z",
    fill: "#0b1e2e"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M700 0L430 130V290L700 420Z",
    fill: "#0a1a29"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 0L700 0L430 130H270Z",
    fill: "#0d2336"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 420L700 420L430 290H270Z",
    fill: "#071522"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "270",
    y: "130",
    width: "160",
    height: "160",
    fill: "#030a12"
  }), /*#__PURE__*/React.createElement("g", {
    fill: "#bff3ff",
    opacity: ".6"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M320 6h60l-10 40h-40zM345 66h12l-3 14h-6z"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "#0f2f45",
    stroke: "#2a5370",
    strokeWidth: "2"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M60 110L170 150V270L60 330z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M640 110L530 150V270L640 330z"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "#34d399"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "105",
    cy: "210",
    r: "4"
  }, /*#__PURE__*/React.createElement("animate", {
    attributeName: "opacity",
    values: "1;.2;1",
    dur: "2s",
    repeatCount: "indefinite"
  })), /*#__PURE__*/React.createElement("circle", {
    cx: "595",
    cy: "210",
    r: "4"
  }, /*#__PURE__*/React.createElement("animate", {
    attributeName: "opacity",
    values: ".2;1;.2",
    dur: "2s",
    repeatCount: "indefinite"
  }))), /*#__PURE__*/React.createElement("path", {
    d: "M290 290L350 420L410 290",
    fill: "none",
    stroke: "#1f4560",
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("text", {
    x: "20",
    y: "400",
    fontSize: "11",
    fill: "#6f96b0",
    fontFamily: "monospace"
  }, "ACCESS CONTROL \xB7 DOORS SECURED"));
}
function Monitor() {
  const [idx, setIdx] = useState(0);
  const [cycle, setCycle] = useState(0);
  const now = useNow();
  const go = useCallback(i => {
    setIdx((i + CAMS.length) % CAMS.length);
    setCycle(c => c + 1);
  }, []);
  useEffect(() => {
    const t = setTimeout(() => go(idx + 1), 5000);
    return () => clearTimeout(t);
  }, [idx, cycle]);
  const cam = CAMS[idx];
  const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  return /*#__PURE__*/React.createElement("div", {
    className: "monitor"
  }, /*#__PURE__*/React.createElement("div", {
    className: "mon-head"
  }, /*#__PURE__*/React.createElement("span", null, /*#__PURE__*/React.createElement(Icon, {
    n: "camera"
  }), " SURVEILLANCE CONSOLE \xB7 DEMO"), /*#__PURE__*/React.createElement("span", {
    className: "rec"
  }, /*#__PURE__*/React.createElement("i", null), "REC")), /*#__PURE__*/React.createElement("div", {
    className: "viewport"
  }, CAMS.map((_, i) => /*#__PURE__*/React.createElement("div", {
    key: i,
    className: "scene" + (i === idx ? " active" : "")
  }, /*#__PURE__*/React.createElement(CamScene, {
    i: i
  }))), /*#__PURE__*/React.createElement("div", {
    className: "nv"
  }), /*#__PURE__*/React.createElement("div", {
    className: "lines"
  }), /*#__PURE__*/React.createElement("div", {
    className: "scan"
  }), /*#__PURE__*/React.createElement("div", {
    className: "vignette"
  }), /*#__PURE__*/React.createElement("span", {
    className: "corner c1"
  }), /*#__PURE__*/React.createElement("span", {
    className: "corner c2"
  }), /*#__PURE__*/React.createElement("span", {
    className: "corner c3"
  }), /*#__PURE__*/React.createElement("span", {
    className: "corner c4"
  }), /*#__PURE__*/React.createElement("div", {
    className: "hud tl"
  }, cam.label), /*#__PURE__*/React.createElement("div", {
    className: "hud tr"
  }, stamp), /*#__PURE__*/React.createElement("div", {
    className: "hud bl",
    style: {
      color: cam.color
    }
  }, /*#__PURE__*/React.createElement(Icon, {
    n: cam.icon
  }), cam.note), /*#__PURE__*/React.createElement("div", {
    className: "hud br"
  }, "IR \xB7 1080P")), /*#__PURE__*/React.createElement("div", {
    className: "progress"
  }, /*#__PURE__*/React.createElement("i", {
    key: cycle
  })), /*#__PURE__*/React.createElement("div", {
    className: "mon-foot"
  }, /*#__PURE__*/React.createElement("div", {
    className: "thumbs"
  }, CAMS.map((_, i) => /*#__PURE__*/React.createElement("button", {
    key: i,
    className: "thumb" + (i === idx ? " active" : ""),
    onClick: () => go(i)
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "camera"
  }), "CAM ", pad(i + 1)))), /*#__PURE__*/React.createElement("span", null, "ILLUSTRATIVE DEMO \xB7 NOT A LIVE FEED"), /*#__PURE__*/React.createElement("div", {
    className: "arrows"
  }, /*#__PURE__*/React.createElement("button", {
    onClick: () => go(idx - 1),
    "aria-label": "Previous camera"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  })), /*#__PURE__*/React.createElement("button", {
    onClick: () => go(idx + 1),
    "aria-label": "Next camera"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  })))));
}
function EyeO() {
  return /*#__PURE__*/React.createElement("svg", {
    className: "eyeo",
    viewBox: "0 0 100 64",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("radialGradient", {
    id: "iris",
    cx: "50%",
    cy: "45%",
    r: "55%"
  }, /*#__PURE__*/React.createElement("stop", {
    offset: "0",
    stopColor: "#ff6b6b"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: ".7",
    stopColor: "#d62828"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "#8a1010"
  })), /*#__PURE__*/React.createElement("clipPath", {
    id: "eyeclip"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M4 32C20 8 38 2 50 2s30 6 46 30C80 56 62 62 50 62S20 56 4 32z"
  }))), /*#__PURE__*/React.createElement("g", {
    className: "lid"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M4 32C20 8 38 2 50 2s30 6 46 30C80 56 62 62 50 62S20 56 4 32z",
    fill: "#fff",
    stroke: "var(--ink)",
    strokeWidth: "5"
  }), /*#__PURE__*/React.createElement("g", {
    clipPath: "url(#eyeclip)"
  }, /*#__PURE__*/React.createElement("g", {
    className: "look"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "50",
    cy: "32",
    r: "21",
    fill: "url(#iris)"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "50",
    cy: "32",
    r: "9",
    fill: "#0b1f3a"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "44",
    cy: "25",
    r: "4.5",
    fill: "#fff",
    opacity: ".9"
  })))));
}
function TaglineBand() {
  return /*#__PURE__*/React.createElement("section", {
    className: "tagband wrap",
    "aria-label": "Your CCTV is recording. But who is watching?"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement("p", {
    className: "tagline enter",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("span", {
    className: "l1"
  }, "Your CCTV is ", /*#__PURE__*/React.createElement("span", {
    className: "recword"
  }, /*#__PURE__*/React.createElement("i", null), "Recording")), /*#__PURE__*/React.createElement("span", {
    className: "l2"
  }, "But ", /*#__PURE__*/React.createElement("span", {
    className: "wh"
  }, "wh"), /*#__PURE__*/React.createElement(EyeO, null), " is ", /*#__PURE__*/React.createElement("em", null, "watching?")))));
}
function Counter({
  to,
  suffix = ""
}) {
  const [v, setV] = useState(0);
  useEffect(() => {
    let raf;
    const s = performance.now();
    const step = t => {
      const k = Math.min(1, (t - s) / 1400);
      setV(Math.round(to * (1 - Math.pow(1 - k, 3))));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    const d = setTimeout(() => raf = requestAnimationFrame(step), 600);
    return () => {
      clearTimeout(d);
      cancelAnimationFrame(raf);
    };
  }, []);
  return /*#__PURE__*/React.createElement(React.Fragment, null, v, suffix);
}
function Hero() {
  return /*#__PURE__*/React.createElement("section", {
    className: "hero wrap",
    id: "home"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container herotag",
    role: "heading",
    "aria-level": "2",
    "aria-label": "Your CCTV is recording. But who is watching?"
  }, /*#__PURE__*/React.createElement("p", {
    className: "tagline enter",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("span", {
    className: "l1"
  }, "Your CCTV is ", /*#__PURE__*/React.createElement("span", {
    className: "recword"
  }, /*#__PURE__*/React.createElement("i", null), "Recording")), /*#__PURE__*/React.createElement("span", {
    className: "l2"
  }, "But ", /*#__PURE__*/React.createElement("span", {
    className: "wh"
  }, "wh"), /*#__PURE__*/React.createElement(EyeO, null), " is ", /*#__PURE__*/React.createElement("em", null, "watching?")))), /*#__PURE__*/React.createElement("div", {
    className: "container hero-grid"
  }, /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("span", {
    className: "badge enter"
  }, /*#__PURE__*/React.createElement("i", {
    className: "dot",
    style: {
      margin: 0
    }
  }), "OVERNIGHT SURVEILLANCE \xB7 11 PM \u2013 6 AM"), /*#__PURE__*/React.createElement("h1", {
    className: "enter",
    style: {
      animationDelay: ".1s"
    }
  }, "Vigilance that never ", /*#__PURE__*/React.createElement("em", null, "sleeps"), " while you do."), /*#__PURE__*/React.createElement("p", {
    className: "lead enter",
    style: {
      animationDelay: ".2s"
    }
  }, "Professional remote CCTV monitoring for businesses and properties, 365 days a year from 11:00 PM to 6:00 AM. Trained eyes keep close watch on every camera point, detect threats early, document incidents, alert your nominated contacts and take the necessary steps when something needs attention. Every night, you receive a notification that ", /*#__PURE__*/React.createElement("strong", null, "all is well and we are watching"), "."),/*#__PURE__*/React.createElement("div", {
    className: "actions enter",
    style: {
      animationDelay: ".3s"
    }
  }, /*#__PURE__*/React.createElement("a", {
    className: "btn",
    href: "#plans"
  }, "Explore Plans ", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  })), /*#__PURE__*/React.createElement("a", {
    className: "btn ghost",
    href: "#contact"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "shield"
  }), " Book a Security Assessment")), /*#__PURE__*/React.createElement("div", {
    className: "stats enter",
    style: {
      animationDelay: ".4s"
    }
  }, /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("strong", null, "23:00\u201306:00"), /*#__PURE__*/React.createElement("span", null, /*#__PURE__*/React.createElement(Icon, {
    n: "moon"
  }), "NIGHTLY WINDOW")), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("strong", null, /*#__PURE__*/React.createElement(Counter, {
    to: 7
  }), " HRS"), /*#__PURE__*/React.createElement("span", null, /*#__PURE__*/React.createElement(Icon, {
    n: "clock"
  }), "COVERAGE PER NIGHT")), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("strong", null, /*#__PURE__*/React.createElement(Counter, {
    to: 12
  }), " MONTHS"), /*#__PURE__*/React.createElement("span", null, /*#__PURE__*/React.createElement(Icon, {
    n: "star"
  }), "ANNUAL OPTION")))), /*#__PURE__*/React.createElement("div", {
    className: "enter",
    style: {
      animationDelay: ".25s"
    }
  }, /*#__PURE__*/React.createElement(Monitor, null))));
}
function Trust() {
  const items = [["shield", "Access-Controlled", "Unique credentials, least privilege"], ["lock", "Confidential", "Footage handled under contract"], ["list", "Audit Trail", "Every incident logged and timed"], ["clock", "7 Hours Nightly", "11 PM – 6 AM, IST"]];
  return /*#__PURE__*/React.createElement("div", {
    className: "trust wrap"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, items.map(([ic, b, s], i) => /*#__PURE__*/React.createElement("div", {
    className: "trust-item reveal",
    style: {
      "--d": i * 90 + "ms"
    },
    key: b
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  }), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("b", null, b), /*#__PURE__*/React.createElement("span", null, s))))));
}
function SectionHead({
  kicker,
  title,
  children
}) {
  const isLead = React.useContext(LeadContext); // the page's own section on /services/, /plans/ …: its title
  return /*#__PURE__*/React.createElement("div", {
    className: "section-head reveal"
  }, /*#__PURE__*/React.createElement("div", {
    className: "kicker"
  }, kicker), /*#__PURE__*/React.createElement(isLead ? "h1" : "h2", null, title), children && /*#__PURE__*/React.createElement("p", null, children));
}

/* ---------- service illustrations (one per slide) ---------- */
const C = {
  navy: "#0d3b8c",
  blue: "#1558d6",
  sky: "#dbe8ff",
  pale: "#eef4ff",
  ink: "#0b1f3a",
  screen: "#0b1f3a",
  cyan: "#22d3ee",
  red: "#e03b3b",
  green: "#14935f",
  white: "#ffffff",
  line: "#bcd0ee"
};
function MiniScreen({
  x,
  y,
  w,
  h,
  v = 0,
  alert
}) {
  return /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: x,
    y: y,
    width: w,
    height: h,
    rx: "5",
    fill: C.screen
  }), v % 3 === 0 && /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: x + 8,
    y: y + h * .45,
    width: w * .35,
    height: h * .4,
    fill: "#16365a"
  }), /*#__PURE__*/React.createElement("rect", {
    x: x + w * .55,
    y: y + h * .3,
    width: w * .35,
    height: h * .55,
    fill: "#16365a"
  }), /*#__PURE__*/React.createElement("path", {
    d: `M${x + 4} ${y + h - 6}h${w - 8}`,
    stroke: "#2b5470",
    strokeWidth: "2"
  })), v % 3 === 1 && /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("path", {
    d: `M${x} ${y + h}L${x + w * .4} ${y + h * .45}H${x + w * .6}L${x + w} ${y + h}`,
    fill: "#122c46"
  }), /*#__PURE__*/React.createElement("rect", {
    x: x + w * .4,
    y: y + h * .2,
    width: w * .2,
    height: h * .25,
    fill: "#09192a"
  })), v % 3 === 2 && /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("rect", {
    x: x + w * .35,
    y: y + h * .25,
    width: w * .3,
    height: h * .65,
    fill: "#09192a",
    stroke: "#2b5470",
    strokeWidth: "1.5"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: x + w * .2,
    cy: y + h * .3,
    r: "3",
    fill: C.cyan,
    opacity: ".7"
  })), /*#__PURE__*/React.createElement("text", {
    x: x + 5,
    y: y + 11,
    fontSize: "7",
    fill: "#7fb2ff",
    fontFamily: "monospace"
  }, "CAM ", pad(v + 1)), alert && /*#__PURE__*/React.createElement("rect", {
    className: "art-blink",
    x: x + 1,
    y: y + 1,
    width: w - 2,
    height: h - 2,
    rx: "5",
    fill: "none",
    stroke: C.red,
    strokeWidth: "2.5"
  }), /*#__PURE__*/React.createElement("rect", {
    x: x,
    y: y,
    width: w,
    height: h,
    rx: "5",
    fill: "url(#glass)",
    opacity: ".5"
  }));
}
function ArtDefs() {
  return /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("linearGradient", {
    id: "glass",
    x1: "0",
    y1: "0",
    x2: "1",
    y2: "1"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "#fff",
    stopOpacity: ".18"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: ".5",
    stopColor: "#fff",
    stopOpacity: "0"
  })), /*#__PURE__*/React.createElement("radialGradient", {
    id: "glow",
    cx: "50%",
    cy: "50%",
    r: "50%"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "#bcd6ff",
    stopOpacity: ".9"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "#bcd6ff",
    stopOpacity: "0"
  })), /*#__PURE__*/React.createElement("linearGradient", {
    id: "cone",
    x1: "0",
    y1: "0",
    x2: "1",
    y2: "1"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: C.blue,
    stopOpacity: ".35"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: C.blue,
    stopOpacity: ".04"
  })));
}
function Backdrop() {
  return /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("circle", {
    cx: "240",
    cy: "190",
    r: "160",
    fill: "url(#glow)"
  }), /*#__PURE__*/React.createElement("g", {
    fill: C.blue,
    opacity: ".18"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "58",
    cy: "70",
    r: "3"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "420",
    cy: "300",
    r: "4"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "430",
    cy: "60",
    r: "2.5"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "40",
    cy: "290",
    r: "2"
  })));
}
// RedEye branded camera (same look as the floating patrol camera). Lens points to +x, centred on 0,0.
// flip: set when the camera is mirrored by its parent transform, so the REDEYE text stays readable.
function RedCam({
  flip
}) {
  return /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "-48",
    y: "-12",
    width: "10",
    height: "24",
    rx: "4",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-40",
    y: "-17",
    width: "66",
    height: "34",
    rx: "9",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-44",
    y: "-24",
    width: "78",
    height: "9",
    rx: "4.5",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "22",
    y: "-17",
    width: "14",
    height: "34",
    rx: "6",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "11",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "13",
    fill: "none",
    stroke: C.red,
    strokeWidth: "2",
    className: "art-ping"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "7",
    fill: C.red
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "2.6",
    fill: "#5c0b0b"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "29.4",
    cy: "-2.8",
    r: "1.8",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "-32",
    cy: "-8",
    r: "2.2",
    fill: "#4ade80",
    className: "art-blink"
  }), /*#__PURE__*/React.createElement("g", {
    transform: flip ? "matrix(-1 0 0 1 -14 0)" : undefined
  }, /*#__PURE__*/React.createElement("text", {
    x: "-7",
    y: "2",
    fontSize: "9.5",
    fill: "#fff",
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "REDEYE"), /*#__PURE__*/React.createElement("text", {
    x: "-7",
    y: "11.5",
    fontSize: "6.4",
    fill: C.sky,
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "DIGIGUARD")));
}
function Art({
  k
}) {
  let body = null;
  if (k === "watch") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "64",
    y: "40",
    width: "352",
    height: "200",
    rx: "16",
    fill: C.navy
  }), [0, 1, 2].map(i => [0, 1].map(j => /*#__PURE__*/React.createElement(MiniScreen, {
    key: i + "-" + j,
    x: 80 + i * 112,
    y: 54 + j * 90,
    w: 96,
    h: 78,
    v: i + j * 3,
    alert: i === 2 && j === 0
  }))), /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "276",
    width: "400",
    height: "16",
    rx: "8",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("rect", {
    x: "70",
    y: "292",
    width: "10",
    height: "44",
    rx: "3",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "400",
    y: "292",
    width: "10",
    height: "44",
    rx: "3",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("g", {
    className: "art-float"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M192 276q0-40 48-40t48 40z",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "240",
    cy: "214",
    r: "22",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("path", {
    d: "M216 212a24 24 0 0148 0",
    fill: "none",
    stroke: C.cyan,
    strokeWidth: "4",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "211",
    y: "208",
    width: "8",
    height: "14",
    rx: "3",
    fill: C.cyan
  }), /*#__PURE__*/React.createElement("rect", {
    x: "261",
    y: "208",
    width: "8",
    height: "14",
    rx: "3",
    fill: C.cyan
  })), /*#__PURE__*/React.createElement("rect", {
    x: "120",
    y: "262",
    width: "60",
    height: "10",
    rx: "3",
    fill: C.pale
  }), /*#__PURE__*/React.createElement("rect", {
    x: "300",
    y: "258",
    width: "44",
    height: "14",
    rx: "3",
    fill: C.pale
  }), /*#__PURE__*/React.createElement("g", {
    transform: "translate(330 8)"
  }, /*#__PURE__*/React.createElement("rect", {
    width: "128",
    height: "34",
    rx: "17",
    fill: "#fff",
    stroke: C.line
  }), /*#__PURE__*/React.createElement("path", {
    d: "M24 11a7 7 0 108 9 5.5 5.5 0 01-8-9z",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("text", {
    x: "42",
    y: "22",
    fontSize: "12",
    fill: C.ink,
    fontFamily: "monospace",
    fontWeight: "700"
  }, "02:47 AM")));
  if (k === "detect") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "20",
    y: "300",
    width: "440",
    height: "6",
    rx: "3",
    fill: C.line
  }), /*#__PURE__*/React.createElement("rect", {
    x: "300",
    y: "150",
    width: "150",
    height: "150",
    fill: C.pale,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "342",
    y: "210",
    width: "66",
    height: "90",
    fill: C.sky,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M290 150L375 105L460 150z",
    fill: C.sky,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("g", {
    stroke: C.navy,
    strokeWidth: "4",
    strokeLinecap: "round"
  }, [40, 80, 120, 160, 200, 240].map(x => /*#__PURE__*/React.createElement("path", {
    key: x,
    d: `M${x} 300V222`
  })), /*#__PURE__*/React.createElement("path", {
    d: "M30 236H252M30 270H252"
  })), /*#__PURE__*/React.createElement("path", {
    className: "art-sweep",
    d: "M88 74L300 300H150z",
    fill: "url(#cone)"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M34 24v20h34v6",
    fill: "none",
    stroke: C.navy,
    strokeWidth: "6",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }), /*#__PURE__*/React.createElement("g", {
    transform: "translate(65 62) rotate(28) scale(.8)"
  }, /*#__PURE__*/React.createElement(RedCam, null)), /*#__PURE__*/React.createElement("g", {
    className: "art-walk"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "215",
    cy: "226",
    r: "11",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("path", {
    d: "M202 300v-48q0-14 13-14t13 14v48z",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "190",
    y: "204",
    width: "50",
    height: "104",
    rx: "4",
    fill: "none",
    stroke: C.red,
    strokeWidth: "2.5",
    strokeDasharray: "7 5"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "186",
    y: "182",
    width: "86",
    height: "18",
    rx: "4",
    fill: C.red
  }), /*#__PURE__*/React.createElement("text", {
    x: "192",
    y: "195",
    fontSize: "10",
    fill: "#fff",
    fontFamily: "monospace",
    fontWeight: "700"
  }, "THREAT \xB7 94%"), /*#__PURE__*/React.createElement("circle", {
    cx: "215",
    cy: "256",
    r: "30",
    fill: "none",
    stroke: C.red,
    strokeWidth: "2",
    className: "art-ping"
  })));
  if (k === "alert") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("circle", {
    cx: "240",
    cy: "180",
    r: "120",
    fill: "none",
    stroke: C.blue,
    strokeOpacity: ".2",
    strokeWidth: "2",
    className: "art-ping"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "150",
    y: "22",
    width: "180",
    height: "320",
    rx: "30",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "160",
    y: "34",
    width: "160",
    height: "296",
    rx: "22",
    fill: C.pale
  }), /*#__PURE__*/React.createElement("rect", {
    x: "215",
    y: "40",
    width: "50",
    height: "8",
    rx: "4",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("text", {
    x: "240",
    y: "76",
    fontSize: "22",
    fill: C.ink,
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "02:14"), [["Calling emergency contact", "Step 1 of 4", "#fde2e2", C.red], ["Calling owner", "Step 2 of 4", C.sky, C.blue], ["Calling police", "Step 3 of 4", "#e3e8ff", "#3346b8"], ["Calling fire brigade", "Step 4 of 4", "#ffedd5", "#ea580c"]].map(([t, sub, bg, fg], i) => {
    const y = 92 + i * 46;
    return /*#__PURE__*/React.createElement("g", {
      key: t,
      className: "art-card art-ntf n" + (i + 1)
    }, /*#__PURE__*/React.createElement("rect", {
      x: "164",
      y: y,
      width: "152",
      height: "40",
      rx: "10",
      fill: "#fff",
      stroke: C.line
    }), /*#__PURE__*/React.createElement("rect", {
      x: "164",
      y: y,
      width: "4",
      height: "40",
      rx: "2",
      fill: fg
    }), /*#__PURE__*/React.createElement("circle", {
      cx: "181",
      cy: y + 20,
      r: "9",
      fill: bg
    }), /*#__PURE__*/React.createElement("g", {
      transform: `translate(181 ${y + 20})`
    }, /*#__PURE__*/React.createElement("g", {
      className: "art-ring"
    }, /*#__PURE__*/React.createElement("path", {
      d: "M-4 -4l3 3-2 2a8 8 0 004 4l2-2 3 3-2 2c-5 0-10-5-10-10z",
      fill: fg
    }))), /*#__PURE__*/React.createElement("text", {
      x: "195",
      y: y + 17,
      fontSize: "8.6",
      fontWeight: "700",
      fill: C.ink,
      fontFamily: "Inter,Arial"
    }, t), /*#__PURE__*/React.createElement("text", {
      x: "195",
      y: y + 30,
      fontSize: "7.8",
      fill: "#64788f",
      fontFamily: "Inter,Arial"
    }, sub));
  }), /*#__PURE__*/React.createElement("g", {
    className: "art-card art-ntf n5"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "164",
    y: "276",
    width: "152",
    height: "40",
    rx: "10",
    fill: "#fff",
    stroke: C.line
  }), /*#__PURE__*/React.createElement("rect", {
    x: "164",
    y: "276",
    width: "4",
    height: "40",
    rx: "2",
    fill: C.green
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "181",
    cy: "296",
    r: "9",
    fill: "#dcf5e9"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M176 296l3.5 3.5 6-6.5",
    fill: "none",
    stroke: C.green,
    strokeWidth: "2.4",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }), /*#__PURE__*/React.createElement("text", {
    x: "195",
    y: "293",
    fontSize: "8.6",
    fontWeight: "700",
    fill: C.ink,
    fontFamily: "Inter,Arial"
  }, "Action taken"), /*#__PURE__*/React.createElement("text", {
    x: "195",
    y: "306",
    fontSize: "7.8",
    fill: "#64788f",
    fontFamily: "Inter,Arial"
  }, "Logged 02:16 AM")), /*#__PURE__*/React.createElement("g", {
    className: "art-bell",
    transform: "translate(344 70)"
  }, /*#__PURE__*/React.createElement("circle", {
    r: "30",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-10 6q2-3 2-12a8 8 0 0116 0q0 9 2 12z",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cy: "10",
    r: "3",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "20",
    cy: "-20",
    r: "9",
    fill: C.red
  }), /*#__PURE__*/React.createElement("text", {
    x: "20",
    y: "-16.5",
    fontSize: "10",
    fill: "#fff",
    textAnchor: "middle",
    fontFamily: "Inter,Arial",
    fontWeight: "700"
  }, "1")));
  if (k === "protect") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("ellipse", {
    cx: "220",
    cy: "232",
    rx: "196",
    ry: "92",
    fill: "none",
    stroke: C.blue,
    strokeWidth: "2.5",
    strokeDasharray: "10 8",
    className: "art-dash"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "90",
    y: "150",
    width: "260",
    height: "140",
    fill: "#fff",
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M76 154L220 90L364 154z",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "126",
    y: "196",
    width: "100",
    height: "94",
    fill: C.sky,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("g", {
    stroke: C.line,
    strokeWidth: "2"
  }, [208, 220, 232, 244, 256, 268, 280].map(y => /*#__PURE__*/React.createElement("path", {
    key: y,
    d: `M126 ${y}h100`
  }))), /*#__PURE__*/React.createElement("rect", {
    x: "252",
    y: "196",
    width: "72",
    height: "50",
    fill: C.pale,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "166",
    y: "262",
    width: "22",
    height: "18",
    rx: "3",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("path", {
    d: "M170 262v-6a7 7 0 0114 0v6",
    fill: "none",
    stroke: C.navy,
    strokeWidth: "3"
  }), /*#__PURE__*/React.createElement("text", {
    x: "220",
    y: "140",
    fontSize: "11",
    fill: "#fff",
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "WAREHOUSE"), /*#__PURE__*/React.createElement("g", {
    className: "art-orbit"
  }, /*#__PURE__*/React.createElement("g", {
    className: "art-hover"
  }, /*#__PURE__*/React.createElement("g", {
    transform: "scale(.68)"
  }, /*#__PURE__*/React.createElement("g", {
    className: "art-aim"
  }, /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("linearGradient", {
    id: "camBeamGrad",
    gradientUnits: "userSpaceOnUse",
    x1: "42",
    y1: "0",
    x2: "180",
    y2: "0"
  }, /*#__PURE__*/React.createElement("stop", {
    offset: "0",
    stopColor: C.red,
    stopOpacity: ".4"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: ".8",
    stopColor: C.red,
    stopOpacity: ".16"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: C.red,
    stopOpacity: ".04"
  }))), /*#__PURE__*/React.createElement("path", {
    className: "art-beam",
    d: "M42 -6L180 -46L180 46L42 6z",
    fill: "url(#camBeamGrad)"
  }),/*#__PURE__*/React.createElement("rect", {
    x: "-48",
    y: "-12",
    width: "10",
    height: "24",
    rx: "4",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-40",
    y: "-17",
    width: "66",
    height: "34",
    rx: "9",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-44",
    y: "-24",
    width: "78",
    height: "9",
    rx: "4.5",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "22",
    y: "-17",
    width: "14",
    height: "34",
    rx: "6",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "11",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "13",
    fill: "none",
    stroke: C.red,
    strokeWidth: "2",
    className: "art-ping"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "7",
    fill: C.red
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "32",
    cy: "0",
    r: "2.6",
    fill: "#5c0b0b"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "29.4",
    cy: "-2.8",
    r: "1.8",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "-32",
    cy: "-8",
    r: "2.2",
    fill: "#4ade80",
    className: "art-blink"
  }), /*#__PURE__*/React.createElement("g", {
    className: "art-camtext"
  }, /*#__PURE__*/React.createElement("text", {
    x: "-7",
    y: "2",
    fontSize: "9.5",
    fill: "#fff",
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "REDEYE"), /*#__PURE__*/React.createElement("text", {
    x: "-7",
    y: "11.5",
    fontSize: "6.4",
    fill: C.sky,
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "DIGIGUARD")))))), /*#__PURE__*/React.createElement("g", {
    transform: "translate(436 268)",
    opacity: ".9"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "0",
    cy: "-26",
    r: "9",
    fill: "#64788f"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-11 22v-34q0-10 11-10t11 10v34z",
    fill: "#64788f"
  })), /*#__PURE__*/React.createElement("g", {
    transform: "translate(436 206)"
  }, /*#__PURE__*/React.createElement("circle", {
    r: "17",
    fill: "#fff",
    stroke: C.red,
    strokeWidth: "3"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-11 -11l22 22",
    stroke: C.red,
    strokeWidth: "3"
  })));
  if (k === "sleep") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("g", {
    fill: C.blue
  }, /*#__PURE__*/React.createElement("path", {
    className: "art-twinkle",
    d: "M70 50l3 8 8 3-8 3-3 8-3-8-8-3 8-3z"
  }), /*#__PURE__*/React.createElement("path", {
    className: "art-twinkle t2",
    d: "M160 30l2 6 6 2-6 2-2 6-2-6-6-2 6-2z"
  }), /*#__PURE__*/React.createElement("path", {
    className: "art-twinkle t3",
    d: "M120 110l2 5 5 2-5 2-2 5-2-5-5-2 5-2z"
  })), /*#__PURE__*/React.createElement("path", {
    d: "M40 74a30 30 0 1040-36 24 24 0 01-40 36z",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "30",
    y: "236",
    width: "230",
    height: "56",
    rx: "10",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "30",
    y: "196",
    width: "18",
    height: "110",
    rx: "6",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "54",
    y: "214",
    width: "56",
    height: "26",
    rx: "12",
    fill: "#fff",
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "92",
    cy: "208",
    r: "17",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("path", {
    d: "M96 222q40-24 90-10t66 20v12H96z",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("path", {
    d: "M118 232q40-14 70-4",
    fill: "none",
    stroke: "#fff",
    strokeOpacity: ".4",
    strokeWidth: "3",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("g", {
    fill: C.blue,
    fontFamily: "Fraunces,Georgia,serif",
    fontWeight: "700"
  }, /*#__PURE__*/React.createElement("text", {
    className: "art-z z1",
    x: "118",
    y: "186",
    fontSize: "22"
  }, "Z"), /*#__PURE__*/React.createElement("text", {
    className: "art-z z2",
    x: "140",
    y: "160",
    fontSize: "17"
  }, "z"), /*#__PURE__*/React.createElement("text", {
    className: "art-z z3",
    x: "158",
    y: "140",
    fontSize: "13"
  }, "z")), /*#__PURE__*/React.createElement("g", {
    className: "art-float"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "290",
    y: "40",
    width: "160",
    height: "290",
    rx: "26",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "299",
    y: "51",
    width: "142",
    height: "268",
    rx: "19",
    fill: C.pale
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "318",
    cy: "76",
    r: "11",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "318",
    cy: "76",
    r: "3.5",
    fill: C.red
  }), /*#__PURE__*/React.createElement("text", {
    x: "336",
    y: "74",
    fontSize: "9",
    fontWeight: "700",
    fill: C.ink,
    fontFamily: "Inter,Arial"
  }, "RedEye DigiGuard"), /*#__PURE__*/React.createElement("text", {
    x: "336",
    y: "86",
    fontSize: "7.5",
    fill: C.green,
    fontFamily: "Inter,Arial"
  }, "online"), /*#__PURE__*/React.createElement("rect", {
    x: "308",
    y: "104",
    width: "112",
    height: "38",
    rx: "10",
    fill: "#fff",
    stroke: C.line
  }), /*#__PURE__*/React.createElement("text", {
    x: "316",
    y: "120",
    fontSize: "8.5",
    fill: C.ink,
    fontFamily: "Inter,Arial"
  }, "01:00 \xB7 All quiet \u2713"), /*#__PURE__*/React.createElement("text", {
    x: "316",
    y: "133",
    fontSize: "8.5",
    fill: C.ink,
    fontFamily: "Inter,Arial"
  }, "03:30 \xB7 All quiet \u2713"), /*#__PURE__*/React.createElement("rect", {
    x: "308",
    y: "152",
    width: "124",
    height: "74",
    rx: "10",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("text", {
    x: "318",
    y: "170",
    fontSize: "8",
    fill: "#cfe0ff",
    fontFamily: "monospace"
  }, "06:00 AM"), /*#__PURE__*/React.createElement("text", {
    x: "318",
    y: "188",
    fontSize: "12",
    fontWeight: "700",
    fill: "#fff",
    fontFamily: "Inter,Arial"
  }, "All OK \u2713"), /*#__PURE__*/React.createElement("text", {
    x: "318",
    y: "205",
    fontSize: "10.5",
    fill: "#fff",
    fontFamily: "Inter,Arial"
  }, "Tight sleep!"), /*#__PURE__*/React.createElement("text", {
    x: "318",
    y: "219",
    fontSize: "7.5",
    fill: "#cfe0ff",
    fontFamily: "Inter,Arial"
  }, "Report: 0 incidents"), /*#__PURE__*/React.createElement("rect", {
    x: "308",
    y: "236",
    width: "70",
    height: "26",
    rx: "10",
    fill: "#fff",
    stroke: C.line
  }), /*#__PURE__*/React.createElement("text", {
    x: "318",
    y: "253",
    fontSize: "9",
    fill: C.ink,
    fontFamily: "Inter,Arial"
  }, "Thank you!")));
  if (k === "live") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "40",
    width: "320",
    height: "210",
    rx: "14",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "52",
    y: "52",
    width: "296",
    height: "186",
    rx: "6",
    fill: "#0f2b4f"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "70",
    y: "66",
    width: "260",
    height: "96",
    rx: "6",
    fill: C.navy
  }), [0, 1, 2, 3].map(i => /*#__PURE__*/React.createElement(MiniScreen, {
    key: i,
    x: 78 + i * 63,
    y: 74,
    w: 56,
    h: 38,
    v: i
  })), [0, 1, 2, 3].map(i => /*#__PURE__*/React.createElement(MiniScreen, {
    key: "b" + i,
    x: 78 + i * 63,
    y: 116,
    w: 56,
    h: 38,
    v: i + 2,
    alert: i === 1
  })), /*#__PURE__*/React.createElement("rect", {
    x: "62",
    y: "206",
    width: "276",
    height: "10",
    rx: "5",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("path", {
    d: "M150 206q0-30 34-30t34 30z",
    fill: "#06101e"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "184",
    cy: "160",
    r: "15",
    fill: "#06101e"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M232 206q0-26 28-26t28 26z",
    fill: "#06101e"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "260",
    cy: "166",
    r: "12",
    fill: "#06101e"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "62",
    y: "60",
    width: "54",
    height: "20",
    rx: "4",
    fill: C.red
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "73",
    cy: "70",
    r: "4",
    fill: "#fff",
    className: "art-blink"
  }), /*#__PURE__*/React.createElement("text", {
    x: "82",
    y: "74",
    fontSize: "10",
    fontWeight: "700",
    fill: "#fff",
    fontFamily: "monospace"
  }, "LIVE"), /*#__PURE__*/React.createElement("rect", {
    x: "62",
    y: "224",
    width: "276",
    height: "4",
    rx: "2",
    fill: "#24456e"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "62",
    y: "224",
    width: "200",
    height: "4",
    rx: "2",
    fill: C.cyan
  }), /*#__PURE__*/React.createElement("path", {
    d: "M20 250h360l-18 22H38z",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("rect", {
    x: "170",
    y: "252",
    width: "60",
    height: "6",
    rx: "3",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("g", {
    className: "art-float"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "364",
    y: "120",
    width: "96",
    height: "190",
    rx: "18",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "371",
    y: "130",
    width: "82",
    height: "170",
    rx: "12",
    fill: "#0f2b4f"
  }), /*#__PURE__*/React.createElement(MiniScreen, {
    x: 377,
    y: 160,
    w: 70,
    h: 52,
    v: 0
  }), /*#__PURE__*/React.createElement("rect", {
    x: "378",
    y: "138",
    width: "36",
    height: "14",
    rx: "3",
    fill: C.red
  }), /*#__PURE__*/React.createElement("text", {
    x: "383",
    y: "148",
    fontSize: "7.5",
    fontWeight: "700",
    fill: "#fff",
    fontFamily: "monospace"
  }, "\u25CF LIVE"), /*#__PURE__*/React.createElement("text", {
    x: "378",
    y: "232",
    fontSize: "8",
    fill: "#9bb3c9",
    fontFamily: "Inter,Arial"
  }, "Observer room"), /*#__PURE__*/React.createElement("text", {
    x: "378",
    y: "245",
    fontSize: "8",
    fill: C.cyan,
    fontFamily: "monospace"
  }, "02:47:12")), /*#__PURE__*/React.createElement("g", {
    fill: "none",
    stroke: C.blue,
    strokeWidth: "4",
    strokeLinecap: "round",
    className: "art-wifi"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M396 82a24 24 0 0132 0"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M386 70a38 38 0 0152 0"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "412",
    cy: "94",
    r: "2",
    fill: C.blue
  })));
  if (k === "afford") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "30",
    y: "300",
    width: "420",
    height: "4",
    rx: "2",
    fill: C.line
  }), /*#__PURE__*/React.createElement("text", {
    x: "34",
    y: "40",
    fontSize: "10.5",
    fill: "#64788f",
    fontFamily: "monospace",
    fontWeight: "700"
  }, "NIGHT SECURITY \xB7 PER MONTH"), /*#__PURE__*/React.createElement("g", {
    className: "art-bar b1"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "100",
    width: "96",
    height: "200",
    rx: "10",
    fill: "#c9d6ea"
  }), /*#__PURE__*/React.createElement("text", {
    x: "88",
    y: "90",
    fontSize: "12",
    fill: "#64788f",
    fontFamily: "Inter,Arial",
    fontWeight: "700",
    textAnchor: "middle"
  }, "On-site guard"), /*#__PURE__*/React.createElement("text", {
    x: "88",
    y: "208",
    fontSize: "19",
    fill: "#8a9bb3",
    fontFamily: "Inter,Arial",
    fontWeight: "700",
    textAnchor: "middle"
  }, "\u20B914,000")), /*#__PURE__*/React.createElement("g", {
    className: "art-bar b2"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "168",
    y: "214",
    width: "96",
    height: "86",
    rx: "10",
    fill: C.blue
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "216",
    cy: "244",
    r: "14",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "216",
    cy: "244",
    r: "5.5",
    fill: C.red
  }), /*#__PURE__*/React.createElement("text", {
    x: "216",
    y: "284",
    fontSize: "11",
    fill: "#fff",
    fontFamily: "Inter,Arial",
    fontWeight: "700",
    textAnchor: "middle"
  }, "RedEye")), /*#__PURE__*/React.createElement("path", {
    d: "M140 116q70 4 74 84",
    fill: "none",
    stroke: C.green,
    strokeWidth: "3",
    strokeDasharray: "6 6",
    className: "art-dash"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M206 192l8 10 8-12",
    fill: "none",
    stroke: C.green,
    strokeWidth: "3",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M302 158C288 168 272 190 258 218",
    fill: "none",
    stroke: "#9fb0c6",
    strokeWidth: "2",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "258",
    cy: "219",
    r: "3",
    fill: "#9fb0c6"
  }), /*#__PURE__*/React.createElement("g", {
    transform: "translate(282 98)"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M0 18L18 0h134a10 10 0 0110 10v100a10 10 0 01-10 10H18L0 102z",
    fill: "#fff",
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "20",
    cy: "60",
    r: "6",
    fill: C.pale,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("text", {
    x: "38",
    y: "34",
    fontSize: "9",
    fill: "#64788f",
    fontFamily: "monospace",
    fontWeight: "700"
  }, "FROM"), /*#__PURE__*/React.createElement("text", {
    x: "38",
    y: "66",
    fontSize: "28",
    fill: C.ink,
    fontFamily: "Fraunces,Georgia,serif",
    fontWeight: "700"
  }, "\u20B9" + inr(RATE)), /*#__PURE__*/React.createElement("text", {
    x: "38",
    y: "84",
    fontSize: "9",
    fill: "#64788f",
    fontFamily: "Inter,Arial"
  }, "per camera / month"), /*#__PURE__*/React.createElement("rect", {
    x: "38",
    y: "92",
    width: "88",
    height: "16",
    rx: "8",
    fill: "#dcf5e9"
  }), /*#__PURE__*/React.createElement("text", {
    x: "46",
    y: "103",
    fontSize: "8.5",
    fill: C.green,
    fontFamily: "monospace",
    fontWeight: "700"
  }, "1 MONTH FREE")), /*#__PURE__*/React.createElement("g", {
    transform: "translate(360 238)"
  }, [0, 1, 2, 3].map(i => /*#__PURE__*/React.createElement("g", {
    key: i,
    transform: `translate(0 ${-i * 12})`
  }, /*#__PURE__*/React.createElement("ellipse", {
    cx: "0",
    cy: "40",
    rx: "30",
    ry: "9",
    fill: "#e9b54c"
  }), /*#__PURE__*/React.createElement("ellipse", {
    cx: "0",
    cy: "36",
    rx: "30",
    ry: "9",
    fill: "#f6cf6e"
  }))), /*#__PURE__*/React.createElement("text", {
    x: "0",
    y: "3",
    fontSize: "13",
    fill: "#a86c12",
    fontFamily: "Inter,Arial",
    fontWeight: "700",
    textAnchor: "middle"
  }, "\u20B9"), /*#__PURE__*/React.createElement("g", {
    transform: "translate(48 20)"
  }, /*#__PURE__*/React.createElement("ellipse", {
    cx: "0",
    cy: "40",
    rx: "26",
    ry: "8",
    fill: "#e9b54c"
  }), /*#__PURE__*/React.createElement("ellipse", {
    cx: "0",
    cy: "36",
    rx: "26",
    ry: "8",
    fill: "#f6cf6e"
  }))));
  if (k === "noguard") body = /*#__PURE__*/React.createElement("g", null, /*#__PURE__*/React.createElement("rect", {
    x: "20",
    y: "300",
    width: "440",
    height: "5",
    rx: "2.5",
    fill: C.line
  }), /*#__PURE__*/React.createElement("g", {
    opacity: ".85"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "40",
    y: "170",
    width: "120",
    height: "130",
    fill: "#fff",
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M30 172h140l-14-26H44z",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("rect", {
    x: "56",
    y: "196",
    width: "88",
    height: "44",
    fill: C.pale,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("text", {
    x: "100",
    y: "164",
    fontSize: "10",
    fill: "#fff",
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "SECURITY"), /*#__PURE__*/React.createElement("rect", {
    x: "88",
    y: "252",
    width: "24",
    height: "48",
    fill: C.sky,
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M78 232h44",
    stroke: "#9fb0c6",
    strokeWidth: "4",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M86 232v-12M114 232v-12",
    stroke: "#9fb0c6",
    strokeWidth: "4",
    strokeLinecap: "round"
  })), /*#__PURE__*/React.createElement("g", {
    transform: "translate(200 300)"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M-12 -22v22M14 -22v22",
    stroke: "#9fb0c6",
    strokeWidth: "3.5",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-18",
    y: "-28",
    width: "38",
    height: "6",
    rx: "3",
    fill: "#9fb0c6"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-14 -42h34v38h-10v-26h-24z",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "16",
    y: "-6",
    width: "16",
    height: "6",
    rx: "3",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-18",
    y: "-80",
    width: "30",
    height: "44",
    rx: "11",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-12 -56q12 6 26 0",
    fill: "none",
    stroke: C.blue,
    strokeWidth: "8",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "2",
    cy: "-68",
    r: "3",
    fill: "#f6cf6e"
  }), /*#__PURE__*/React.createElement("g", {
    className: "art-nod"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "-4",
    y: "-86",
    width: "8",
    height: "8",
    fill: "#d79a72"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "0",
    cy: "-96",
    r: "12",
    fill: "#e8b48f"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-7 -96q2.5 2.5 5 0M3 -96q2.5 2.5 5 0",
    fill: "none",
    stroke: C.ink,
    strokeWidth: "1.6",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("ellipse", {
    className: "art-snore",
    cx: "1",
    cy: "-89",
    rx: "2.6",
    ry: "2.2",
    fill: "#5c0b0b"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-12 -101q0-14 12-14t12 14z",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-13 -101h28",
    stroke: C.ink,
    strokeWidth: "3.5",
    strokeLinecap: "round"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "0",
    cy: "-108",
    r: "2",
    fill: "#f6cf6e"
  })), /*#__PURE__*/React.createElement("g", {
    fill: C.blue,
    fontFamily: "Fraunces,Georgia,serif",
    fontWeight: "700"
  }, /*#__PURE__*/React.createElement("text", {
    className: "art-z z1",
    x: "16",
    y: "-104",
    fontSize: "18"
  }, "Z"), /*#__PURE__*/React.createElement("text", {
    className: "art-z z2",
    x: "32",
    y: "-114",
    fontSize: "14"
  }, "z"), /*#__PURE__*/React.createElement("text", {
    className: "art-z z3",
    x: "46",
    y: "-122",
    fontSize: "11"
  }, "z"))), /*#__PURE__*/React.createElement("rect", {
    x: "250",
    y: "130",
    width: "190",
    height: "170",
    fill: "#fff",
    stroke: C.line,
    strokeWidth: "2"
  }), /*#__PURE__*/React.createElement("g", {
    fill: C.sky,
    stroke: C.line,
    strokeWidth: "2"
  }, [0, 1, 2].map(i => /*#__PURE__*/React.createElement("rect", {
    key: i,
    x: 268 + i * 58,
    y: "152",
    width: "40",
    height: "34"
  })), [0, 1, 2].map(i => /*#__PURE__*/React.createElement("rect", {
    key: "b" + i,
    x: 268 + i * 58,
    y: "202",
    width: "40",
    height: "34"
  }))), /*#__PURE__*/React.createElement("rect", {
    x: "320",
    y: "250",
    width: "50",
    height: "50",
    fill: C.navy
  }), /*#__PURE__*/React.createElement("path", {
    d: "M440 112h-22v16",
    fill: "none",
    stroke: C.navy,
    strokeWidth: "5",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }), /*#__PURE__*/React.createElement("g", {
    transform: "translate(421 144) scale(-.6 .6) rotate(30)"
  }, /*#__PURE__*/React.createElement(RedCam, {
    flip: true
  })), /*#__PURE__*/React.createElement("g", {
    className: "art-sound",
    fill: "none",
    stroke: C.red,
    strokeWidth: "3",
    strokeLinecap: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M399.5 165.7A13 13 0 0 1 391.5 151.8"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M396.2 174.0A22 22 0 0 1 382.6 150.5"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M392.8 182.3A31 31 0 0 1 373.7 149.3"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "none",
    stroke: C.blue,
    strokeWidth: "3.5",
    strokeLinecap: "round",
    className: "art-wifi",
    transform: "translate(372 64)"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M-14 8a20 20 0 0128 0"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-24 -2a34 34 0 0148 0"
  })), /*#__PURE__*/React.createElement("path", {
    d: "M346 70Q250 20 196 78",
    fill: "none",
    stroke: C.blue,
    strokeWidth: "2.5",
    strokeDasharray: "6 6",
    className: "art-dash"
  }), /*#__PURE__*/React.createElement("g", {
    transform: "translate(196 92)"
  }, /*#__PURE__*/React.createElement("g", {
    className: "art-float"
  }, /*#__PURE__*/React.createElement("rect", {
    x: "-44",
    y: "-30",
    width: "88",
    height: "58",
    rx: "8",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-38",
    y: "-24",
    width: "76",
    height: "46",
    rx: "4",
    fill: "#0f2b4f"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M-24 -1c8-11 40-11 48 0-8 11-40 11-48 0z",
    fill: "#fff"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "0",
    cy: "-1",
    r: "8",
    fill: C.red
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "0",
    cy: "-1",
    r: "3",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-10",
    y: "28",
    width: "20",
    height: "10",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("rect", {
    x: "-24",
    y: "38",
    width: "48",
    height: "5",
    rx: "2.5",
    fill: C.ink
  }), /*#__PURE__*/React.createElement("text", {
    x: "0",
    y: "62",
    fontSize: "9",
    fill: C.blue,
    fontFamily: "monospace",
    fontWeight: "700",
    textAnchor: "middle"
  }, "REMOTE OBSERVER"))));
  return /*#__PURE__*/React.createElement("svg", {
    className: "pimg-svg",
    viewBox: "0 0 480 360",
    role: "img",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement(ArtDefs, null), /*#__PURE__*/React.createElement(Backdrop, null), body);
}
function VideoThumb({
  s,
  onPlay,
  active
}) {
  const id = ytId(s.video);
  const [failed, setFailed] = useState(false);
  const [thumbOk, setThumbOk] = useState(false);
  const [live, setLive] = useState(false);
  const vref = useRef(null);
  const calm = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches || navigator.connection && navigator.connection.saveData;
  // own film: play / pause the muted preview
  useEffect(() => {
    const v = vref.current;
    if (!v) return;
    if (active && !calm()) {
      const pr = v.play();
      if (pr && pr.catch) pr.catch(() => {});
    } else v.pause();
  }, [active]);
  // YouTube: fade the muted preview in once it has had time to start
  useEffect(() => {
    setLive(false);
    if (!active || !id || !thumbOk || calm()) return;
    const t = setTimeout(() => setLive(true), 1600);
    return () => clearTimeout(t);
  }, [active, id, thumbOk]);
  const showYT = active && id && thumbOk && !calm();
  const ytSrc = `https://www.youtube-nocookie.com/embed/${id}?autoplay=1&mute=1&loop=1&playlist=${id}&controls=0&rel=0&modestbranding=1&playsinline=1&disablekb=1&fs=0&iv_load_policy=3`;
  const open = () => onPlay(s);
  return /*#__PURE__*/React.createElement("div", {
    className: "pvid" + (s.loop || s.stream ? " is-film" : "") + (live ? " is-live" : ""),
    role: "button",
    onClick: open,
    onKeyDown: e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      }
    },
    tabIndex: active ? 0 : -1,
    "aria-label": "Play video: " + s.title
  }, s.loop && /*#__PURE__*/React.createElement("video", {
    ref: vref,
    src: s.loop,
    poster: s.poster,
    muted: true,
    loop: true,
    playsInline: true,
    preload: "metadata",
    "aria-hidden": "true"
  }), !s.loop && s.stream && /*#__PURE__*/React.createElement("img", {
    className: "pvid-poster",
    src: s.poster,
    alt: "",
    loading: "lazy"
  }), !s.loop && !s.stream && !failed && id && /*#__PURE__*/React.createElement("img", {
    src: `https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
    alt: "",
    loading: "lazy",
    onLoad: () => setThumbOk(true),
    onError: () => setFailed(true)
  }), !s.loop && !s.stream && (failed || !id) && /*#__PURE__*/React.createElement("span", {
    className: "pvid-fallback"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: s.icon
  })), showYT && /*#__PURE__*/React.createElement("iframe", {
    className: "pvid-yt",
    src: ytSrc,
    title: "",
    tabIndex: -1,
    "aria-hidden": "true",
    allow: "autoplay; encrypted-media; picture-in-picture",
    referrerPolicy: "strict-origin-when-cross-origin"
  }), /*#__PURE__*/React.createElement("span", {
    className: "pvid-shade"
  }), /*#__PURE__*/React.createElement("span", {
    className: "pvid-play"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "play"
  })), /*#__PURE__*/React.createElement("span", {
    className: "pvid-tag"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "camera"
  }), s.length ? "Play with sound · " + s.length : "Play with sound"));
}
function Promo({
  onPlay,
  hold
}) {
  const [pi, setPi] = useState(0);
  const [hover, setHover] = useState(false);
  const paused = hover || hold;
  const [cycle, setCycle] = useState(0);
  const tx = useRef(null);
  const go = i => {
    setPi((i + PROMO.length) % PROMO.length);
    setCycle(c => c + 1);
  };
  useEffect(() => {
    if (paused || PROMO.length < 2) return;
    const t = setTimeout(() => go(pi + 1), 8000);
    return () => clearTimeout(t);
  }, [pi, paused, cycle]);
  return /*#__PURE__*/React.createElement("section", {
    className: "section alt wrap promo" + (PROMO.length < 2 ? " single" : ""),
    id: "promo"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Watch & learn",
    title: "See RedEye DigiGuard in action"
  }, PROMO.length > 1 ? "Watch our films to see how overnight monitoring looks after your site." : "Watch our short film to see how overnight monitoring looks after your site."), /*#__PURE__*/React.createElement("div", {
    className: "promo-wrap reveal" + (paused ? " paused" : ""),
    "aria-roledescription": "carousel",
    "aria-label": "Promotional highlights",
    onMouseEnter: () => setHover(true),
    onMouseLeave: () => setHover(false),
    onTouchStart: e => tx.current = e.touches[0].clientX,
    onTouchEnd: e => {
      if (tx.current === null) return;
      const dx = e.changedTouches[0].clientX - tx.current;
      if (Math.abs(dx) > 50) go(pi + (dx < 0 ? 1 : -1));
      tx.current = null;
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: "ptrack",
    style: {
      transform: `translateX(-${pi * 100}%)`
    }
  }, PROMO.map((s, i) => /*#__PURE__*/React.createElement("div", {
    key: i,
    className: "pslide" + (i === pi ? " active" : ""),
    style: {
      background: s.bg
    },
    "aria-hidden": i !== pi
  }, /*#__PURE__*/React.createElement("svg", {
    className: "art",
    viewBox: "0 0 400 400",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("g", {
    fill: "none",
    stroke: "#7fb2ff",
    strokeOpacity: ".35"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "60"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "120"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "180"
  })), /*#__PURE__*/React.createElement("g", {
    className: "sweep"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M200 200L380 200A180 180 0 0 0 330 73z",
    fill: "#7fb2ff",
    fillOpacity: ".18",
    transform: "rotate(-45 200 200)"
  })), /*#__PURE__*/React.createElement("g", {
    transform: "translate(140 140) scale(5)",
    stroke: "#bcd6ff",
    strokeWidth: "1.2",
    fill: "none",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, P[s.icon])), /*#__PURE__*/React.createElement(VideoThumb, {
    s: s,
    onPlay: onPlay,
    active: i === pi && !hold
  }), /*#__PURE__*/React.createElement("div", {
    className: "pbody"
  }, /*#__PURE__*/React.createElement("div", {
    className: "ptag"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: s.icon
  }), s.tag), /*#__PURE__*/React.createElement("h3", null, s.title), /*#__PURE__*/React.createElement("p", null, s.text), /*#__PURE__*/React.createElement("div", {
    className: "pbtns"
  }, /*#__PURE__*/React.createElement("button", {
    className: "playbtn",
    onClick: () => onPlay(s),
    tabIndex: i === pi ? 0 : -1
  }, /*#__PURE__*/React.createElement("i", null, /*#__PURE__*/React.createElement(Icon, {
    n: "play"
  })), "Watch Video"), /*#__PURE__*/React.createElement("a", {
    className: "btn ghost",
    href: "#contact",
    tabIndex: i === pi ? 0 : -1,
    onClick: e => {
      e.preventDefault();
      openQuote();
    }
  }, "Request a Quote")))))), /*#__PURE__*/React.createElement("div", {
    className: "pdots"
  }, PROMO.map((_, i) => /*#__PURE__*/React.createElement("button", {
    key: i + "-" + (i === pi ? cycle : 0),
    className: i === pi ? "active" : "",
    onClick: () => go(i),
    "aria-label": "Go to slide " + (i + 1)
  }))), /*#__PURE__*/React.createElement("div", {
    className: "pnav"
  }, /*#__PURE__*/React.createElement("span", {
    className: "pcount"
  }, pad(pi + 1), " / ", pad(PROMO.length)), /*#__PURE__*/React.createElement("button", {
    className: "arr",
    onClick: () => go(pi - 1),
    "aria-label": "Previous slide"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  })), /*#__PURE__*/React.createElement("button", {
    className: "arr",
    onClick: () => go(pi + 1),
    "aria-label": "Next slide"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }))))));
}
function Services() {
  // Endless loop: the track holds [clone of last, ...slides, clone of first].
  // Moving past either end slides onto the clone, then silently snaps to the real slide.
  const N = SVC_SLIDES.length;
  const EXT = [SVC_SLIDES[N - 1], ...SVC_SLIDES, SVC_SLIDES[0]];
  const real = p => (p - 1 + N) % N;
  const [pos, setPos] = useState(1);
  const [anim, setAnim] = useState(true);
  const pi = real(pos);
  const [paused, setPaused] = useState(false);
  const [cycle, setCycle] = useState(0);
  const tx = useRef(null);
  const trackRef = useRef(null);
  const go = i => {
    if (pos === 0 || pos === N + 1) return; // finishing a wrap
    setAnim(true);
    setPos(i === pi + 1 || i === pi - 1 ? pos + (i - pi) : (i + N) % N + 1);
    setCycle(c => c + 1);
  };
  useEffect(() => {
    if (pos !== 0 && pos !== N + 1) return;
    const t = setTimeout(() => {
      setAnim(false);
      setPos(pos === 0 ? N : 1);
    }, 850);
    return () => clearTimeout(t);
  }, [pos]);
  React.useLayoutEffect(() => {
    if (anim) return;
    if (trackRef.current) void trackRef.current.offsetWidth; // apply the snap before re-enabling the slide transition
    setAnim(true);
  }, [anim]);
  useEffect(() => {
    if (paused) return;
    const t = setTimeout(() => go(pi + 1), 6000);
    return () => clearTimeout(t);
  }, [pi, paused, cycle]);
  return /*#__PURE__*/React.createElement("section", {
    className: "section wrap svc",
    id: "services"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "What we do",
    title: "Our overnight security services"
  }, "Trained observers, instant alerts and full transparency through the night, without the cost of physical guards."), /*#__PURE__*/React.createElement("div", {
    className: "promo-wrap reveal" + (paused ? " paused" : ""),
    "aria-roledescription": "carousel",
    "aria-label": "Our services",
    onMouseEnter: () => setPaused(true),
    onMouseLeave: () => setPaused(false),
    onTouchStart: e => tx.current = e.touches[0].clientX,
    onTouchEnd: e => {
      if (tx.current === null) return;
      const dx = e.changedTouches[0].clientX - tx.current;
      if (Math.abs(dx) > 50) go(pi + (dx < 0 ? 1 : -1));
      tx.current = null;
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: "ptrack",
    ref: trackRef,
    style: {
      transform: `translateX(-${pos * 100}%)`,
      transition: anim ? undefined : "none"
    }
  }, EXT.map((s, x) => {
    const i = real(x);
    const clone = x === 0 || x === N + 1;
    return [x, s, i, clone];
  }).map(([x, s, i, clone]) => /*#__PURE__*/React.createElement("div", {
    key: x,
    className: "pslide" + (i === pi ? " active" : ""),
    "aria-hidden": clone || i !== pi,
    "aria-roledescription": clone ? undefined : "slide",
    "aria-label": clone ? undefined : `${i + 1} of ${SVC_SLIDES.length}: ${s.title}`
  }, /*#__PURE__*/React.createElement("div", {
    className: "pimg"
  }, /*#__PURE__*/React.createElement(Art, {
    k: s.art
  })), /*#__PURE__*/React.createElement("div", {
    className: "pbody"
  }, /*#__PURE__*/React.createElement("div", {
    className: "ptag"
  }, /*#__PURE__*/React.createElement("span", {
    className: "pnum"
  }, pad(i + 1)), /*#__PURE__*/React.createElement(Icon, {
    n: s.icon
  }), s.tag), /*#__PURE__*/React.createElement("h3", null, s.title), /*#__PURE__*/React.createElement("p", null, s.text), /*#__PURE__*/React.createElement("div", {
    className: "pbtns"
  }, /*#__PURE__*/React.createElement("a", {
    className: "btn",
    href: "#plans",
    tabIndex: !clone && i === pi ? 0 : -1
  }, "View Plans ", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  })), /*#__PURE__*/React.createElement("a", {
    className: "btn ghost",
    href: "#contact",
    tabIndex: !clone && i === pi ? 0 : -1,
    onClick: e => {
      e.preventDefault();
      openQuote();
    }
  }, "Request a Quote")))))), /*#__PURE__*/React.createElement("div", {
    className: "pfoot"
  }, /*#__PURE__*/React.createElement("div", {
    className: "pdots"
  }, SVC_SLIDES.map((s, i) => /*#__PURE__*/React.createElement("button", {
    key: i + "-" + (i === pi ? cycle : 0),
    className: i === pi ? "active" : "",
    onClick: () => go(i),
    "aria-label": "Go to slide " + (i + 1) + ": " + s.title
  }))), /*#__PURE__*/React.createElement("div", {
    className: "pnav"
  }, /*#__PURE__*/React.createElement("span", {
    className: "pcount"
  }, pad(pi + 1), " / ", pad(SVC_SLIDES.length)), /*#__PURE__*/React.createElement("button", {
    className: "arr",
    onClick: () => go(pi - 1),
    "aria-label": "Previous slide"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  })), /*#__PURE__*/React.createElement("button", {
    className: "arr",
    onClick: () => go(pi + 1),
    "aria-label": "Next slide"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  })))))));
}
function Sectors() {
  // Endless slider: K cloned cards on each side; after sliding onto a clone it silently snaps to the real card.
  const N = SECTORS.length,
    K = 4;
  const EXT = [...SECTORS.slice(N - K), ...SECTORS, ...SECTORS.slice(0, K)];
  const [pos, setPos] = useState(K);
  const [anim, setAnim] = useState(true);
  const [paused, setPaused] = useState(false);
  const [cycle, setCycle] = useState(0);
  const tx = useRef(null);
  const trackRef = useRef(null);
  const busy = pos < K || pos >= N + K;
  const cur = (pos - K + N) % N;
  const go = d => {
    if (busy) return;
    setAnim(true);
    setPos(p => p + d);
    setCycle(c => c + 1);
  };
  useEffect(() => {
    if (!busy) return;
    const t = setTimeout(() => {
      setAnim(false);
      setPos(p => p < K ? p + N : p - N);
    }, 650);
    return () => clearTimeout(t);
  }, [pos]);
  React.useLayoutEffect(() => {
    if (anim) return;
    if (trackRef.current) void trackRef.current.offsetWidth;
    setAnim(true);
  }, [anim]);
  useEffect(() => {
    if (paused) return;
    const t = setTimeout(() => go(1), 3200);
    return () => clearTimeout(t);
  }, [pos, paused, cycle]);
  return /*#__PURE__*/React.createElement("section", {
    className: "section wrap sectors",
    id: "sectors"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Industries we serve",
    title: "Sectors we protect"
  }, "From apartments and campuses to banks, hospitals and showrooms, our observers keep watch over every kind of property through the night."), /*#__PURE__*/React.createElement("div", {
    className: "sx reveal",
    "aria-roledescription": "carousel",
    "aria-label": "Sectors we protect",
    onMouseEnter: () => setPaused(true),
    onMouseLeave: () => setPaused(false),
    onTouchStart: e => tx.current = e.touches[0].clientX,
    onTouchEnd: e => {
      if (tx.current === null) return;
      const dx = e.changedTouches[0].clientX - tx.current;
      if (Math.abs(dx) > 40) go(dx < 0 ? 1 : -1);
      tx.current = null;
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: "sx-view"
  }, /*#__PURE__*/React.createElement("div", {
    className: "sx-track",
    ref: trackRef,
    style: {
      transform: `translateX(calc(${-pos} * 100% / var(--per)))`,
      transition: anim ? undefined : "none"
    }
  }, EXT.map(([ic, h, txt, img], x) => {
    const clone = x < K || x >= N + K;
    return /*#__PURE__*/React.createElement("article", {
      key: x,
      className: "sx-card",
      "aria-hidden": clone ? "true" : undefined
    }, /*#__PURE__*/React.createElement("div", {
      className: "sx-in"
    }, /*#__PURE__*/React.createElement("div", {
      className: "sx-img"
    }, /*#__PURE__*/React.createElement("img", {
      src: SECTOR_IMG[img],
      alt: clone ? "" : h,
      width: "800",
      height: "500",
      loading: "lazy",
      decoding: "async"
    }), /*#__PURE__*/React.createElement("span", {
      className: "sx-badge"
    }, /*#__PURE__*/React.createElement(Icon, {
      n: ic
    }))), /*#__PURE__*/React.createElement("div", {
      className: "sx-body"
    }, /*#__PURE__*/React.createElement("h3", null, h), /*#__PURE__*/React.createElement("p", null, txt))));
  }))), /*#__PURE__*/React.createElement("div", {
    className: "sx-foot"
  }, /*#__PURE__*/React.createElement("span", {
    className: "sx-count"
  }, pad(cur + 1), " / ", pad(N)), /*#__PURE__*/React.createElement("div", {
    className: "sx-prog",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("span", {
    style: {
      width: (cur + 1) / N * 100 + "%"
    }
  })), /*#__PURE__*/React.createElement("div", {
    className: "sx-nav"
  }, /*#__PURE__*/React.createElement("button", {
    className: "sx-arr",
    onClick: () => go(-1),
    "aria-label": "Previous sector"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  })), /*#__PURE__*/React.createElement("button", {
    className: "sx-arr",
    onClick: () => go(1),
    "aria-label": "Next sector"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  })))))));
}
function Protection() {
  const [on, setOn] = useState(0);
  const [hold, setHold] = useState(false);
  useEffect(() => {
    if (hold) return;
    const t = setInterval(() => setOn(o => (o + 1) % 4), 2800);
    return () => clearInterval(t);
  }, [hold]);
  return /*#__PURE__*/React.createElement("section", {
    className: "section wrap",
    id: "protection"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container layers"
  }, /*#__PURE__*/React.createElement("div", {
    className: "reveal"
  }, /*#__PURE__*/React.createElement("div", {
    className: "kicker"
  }, "Layered protection"), /*#__PURE__*/React.createElement("h2", {
    style: {
      marginBottom: 26
    }
  }, "A disciplined approach to every night shift"), /*#__PURE__*/React.createElement("div", {
    className: "layer-list",
    onMouseLeave: () => setHold(false)
  }, LAYERS.map(([ic, tag, b, s], i) => /*#__PURE__*/React.createElement("button", {
    key: tag,
    className: "layer" + (on === i ? " on" : ""),
    onMouseEnter: () => {
      setOn(i);
      setHold(true);
    },
    onFocus: () => {
      setOn(i);
      setHold(true);
    },
    onClick: () => {
      setOn(i);
      setHold(true);
    }
  }, /*#__PURE__*/React.createElement("span", {
    className: "lic"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  })), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("b", null, b, " ", /*#__PURE__*/React.createElement("small", null, tag)), /*#__PURE__*/React.createElement("span", null, s)))))), /*#__PURE__*/React.createElement("div", {
    className: "reveal",
    style: {
      "--d": "150ms"
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: "radar"
  }, /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 400 400",
    role: "img",
    "aria-label": "Radar style illustration of perimeter monitoring"
  }, /*#__PURE__*/React.createElement("defs", null, /*#__PURE__*/React.createElement("linearGradient", {
    id: "sw",
    x1: "0",
    y1: "0",
    x2: "1",
    y2: "0"
  }, /*#__PURE__*/React.createElement("stop", {
    stopColor: "var(--blue)",
    stopOpacity: "0"
  }), /*#__PURE__*/React.createElement("stop", {
    offset: "1",
    stopColor: "var(--blue)",
    stopOpacity: ".4"
  }))), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "190",
    fill: "var(--sky)",
    opacity: ".6"
  }), /*#__PURE__*/React.createElement("g", {
    fill: "none",
    stroke: "var(--line2)",
    strokeWidth: "1"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "60"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "120"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "180"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M200 20v360M20 200h360M73 73l254 254M327 73L73 327",
    opacity: ".6"
  })), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "180",
    fill: "none",
    stroke: "var(--blue)",
    strokeWidth: "1.5",
    opacity: ".6"
  }), /*#__PURE__*/React.createElement("g", {
    className: "sweep"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M200 200L380 200A180 180 0 0 0 330 73z",
    fill: "url(#sw)",
    transform: "rotate(-45 200 200)"
  }), /*#__PURE__*/React.createElement("line", {
    x1: "200",
    y1: "200",
    x2: "380",
    y2: "200",
    stroke: "var(--blue)",
    strokeWidth: "1.5"
  })), /*#__PURE__*/React.createElement("circle", {
    cx: "200",
    cy: "200",
    r: "6",
    fill: "var(--blue)"
  }), /*#__PURE__*/React.createElement("circle", {
    className: "ripple",
    cx: "290",
    cy: "130",
    r: "10",
    fill: "none",
    stroke: "var(--red)",
    strokeWidth: "1.5"
  }), /*#__PURE__*/React.createElement("g", {
    className: "blip"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "290",
    cy: "130",
    r: "5",
    fill: "var(--red)"
  })), /*#__PURE__*/React.createElement("g", {
    fill: "var(--green)"
  }, /*#__PURE__*/React.createElement("circle", {
    cx: "120",
    cy: "260",
    r: "4"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "250",
    cy: "300",
    r: "4"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "150",
    cy: "120",
    r: "4"
  })), /*#__PURE__*/React.createElement("text", {
    className: "rtext",
    x: "300",
    y: "118",
    fill: "var(--red)"
  }, "ALERT"), /*#__PURE__*/React.createElement("text", {
    className: "rtext",
    x: "130",
    y: "276",
    fill: "var(--green)"
  }, "CAM 02"), /*#__PURE__*/React.createElement("text", {
    className: "rtext",
    x: "160",
    y: "114",
    fill: "var(--green)"
  }, "CAM 01"), /*#__PURE__*/React.createElement("text", {
    className: "rtext",
    x: "200",
    y: "388",
    fill: "var(--muted)",
    textAnchor: "middle"
  }, LAYERS[on][1], " \xB7 ", LAYERS[on][2].toUpperCase()))))));
}
function Steps() {
  const ref = useRef(null);
  const seen = useInView(ref, 0.4);
  return /*#__PURE__*/React.createElement("section", {
    className: "section alt wrap",
    id: "how"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Simple onboarding",
    title: "From site assessment to nightly monitoring"
  }, "A defined process sets clear expectations before your subscription begins."), /*#__PURE__*/React.createElement("div", {
    className: "steps" + (seen ? " go" : ""),
    ref: ref
  }, /*#__PURE__*/React.createElement("div", {
    className: "track"
  }, /*#__PURE__*/React.createElement("i", null)), STEPS.map(([ic, h, p], i) => /*#__PURE__*/React.createElement("article", {
    className: "step reveal",
    key: h,
    style: {
      "--d": i * 180 + "ms"
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: "bubble"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  }), /*#__PURE__*/React.createElement("small", null, pad(i + 1))), /*#__PURE__*/React.createElement("h3", null, h), /*#__PURE__*/React.createElement("p", null, p))))));
}
const PLANS = [{
  key: "monthly",
  tag: "PAY MONTHLY",
  name: "Monthly Plan",
  months: 1,
  off: 0,
  unit: "month",
  features: ["11:00 PM–6:00 AM continuous monitoring", "Immediate digital alerts", "“All OK, Tight Sleep” night update", "Live observer-room streaming", "Renews every month"]
}, {
  key: "quarterly",
  tag: "3-MONTH TERM",
  name: "Quarterly Plan",
  months: 3,
  off: 5,
  unit: "quarter",
  features: ["Everything in Monthly", "Early threat detection reports", "Priority onboarding", "Quarterly activity summary", "Save 5% vs monthly"]
}, {
  key: "yearly",
  tag: "12-MONTH TERM",
  name: "Yearly Plan",
  months: 12,
  paid: 11, // subscribe for 12 months, pay for 11
  off: 0,
  unit: "year",
  best: true,
  features: ["Everything in Quarterly", "Annual security review", "Highest priority support", "Monthly activity summary", "1 month free \u2013 pay for 11"]
}];
const planTotal = (p, cams) => Math.round(RATE * (p.paid || p.months) * cams * (1 - p.off / 100));
const planLabel = (p, cams) => `${p.name} — ₹${inr(planTotal(p, cams))} (${cams} camera${cams > 1 ? "s" : ""})`;
function PlanCard({
  p,
  cams,
  i,
  setPlan,
  show
}) {
  const total = useTween(planTotal(p, cams));
  const full = RATE * p.months * cams;
  const perMonth = Math.round(planTotal(p, cams) / p.months);
  return /*#__PURE__*/React.createElement("article", {
    className: "plan reveal" + (p.best ? " focus" : "") + (show ? " mshow" : ""),
    style: {
      "--d": i * 120 + "ms"
    }
  }, p.best && /*#__PURE__*/React.createElement("span", {
    className: "ribbon"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "star"
  }), "12 MONTHS \xB7 PAY FOR 11"), p.off === 5 && /*#__PURE__*/React.createElement("span", {
    className: "ribbon soft"
  }, "SAVE 5%"), /*#__PURE__*/React.createElement("span", {
    className: "tag"
  }, p.tag), /*#__PURE__*/React.createElement("h3", null, p.name), /*#__PURE__*/React.createElement("div", {
    className: "price"
  }, "\u20B9", inr(total), " ", /*#__PURE__*/React.createElement("span", null, "/ ", p.unit)), GST ? /*#__PURE__*/React.createElement("div", {
    className: "gst-note"
  }, "+ ", GST, "% GST \xB7 \u20B9", inr(withGst(planTotal(p, cams))), " in all") : null, /*#__PURE__*/React.createElement("div", {
    className: "annual-note",
    style: p.off || p.paid ? null : {
      color: "var(--muted)"
    }
  }, p.off || p.paid ? /*#__PURE__*/React.createElement(React.Fragment, null, "\u20B9", inr(perMonth), "/MONTH \xB7 SAVE \u20B9", inr(full - planTotal(p, cams))) : /*#__PURE__*/React.createElement(React.Fragment, null, "\u20B9" + inr(RATE) + " PER CAMERA / MONTH")), /*#__PURE__*/React.createElement("ul", {
    className: "checklist"
  }, p.features.map(x => /*#__PURE__*/React.createElement("li", {
    key: x
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "check"
  }), x))), /*#__PURE__*/React.createElement("a", {
    className: "btn" + (p.best ? "" : " ghost"),
    href: "#contact",
    onClick: e => {
      e.preventDefault();
      setPlan(planLabel(p, cams));
      openQuote("subscription");
    }
  }, "Choose ", p.name.split(" ")[0], " ", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  })));
}
function Plans({
  setPlan
}) {
  const [cams, setCams] = useState(1);
  const [mplan, setMplan] = useState("yearly");
  const clamp = n => Math.max(1, Math.min(64, n || 1));
  return /*#__PURE__*/React.createElement("section", {
    className: "section wrap",
    id: "plans"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Transparent pricing",
    title: "Choose your coverage plan"
  }, "\u20B9" + inr(RATE) + " per month for every camera we watch. Pick how long you want to commit, and save more on longer terms."), /*#__PURE__*/React.createElement("div", {
    className: "billing reveal"
  }, /*#__PURE__*/React.createElement("div", {
    className: "eyes"
  }, /*#__PURE__*/React.createElement("span", {
    className: "eyes-label"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "eye"
  }), "Cameras (\u201Ceyes\u201D) to monitor"), /*#__PURE__*/React.createElement("div", {
    className: "stepper"
  }, /*#__PURE__*/React.createElement("button", {
    onClick: () => setCams(c => clamp(c - 1)),
    "aria-label": "Fewer cameras",
    disabled: cams <= 1
  }, "\u2212"), /*#__PURE__*/React.createElement("input", {
    id: "camCount",
    type: "number",
    min: "1",
    max: "64",
    value: cams,
    onChange: e => setCams(clamp(parseInt(e.target.value, 10))),
    "aria-label": "Number of cameras"
  }), /*#__PURE__*/React.createElement("button", {
    onClick: () => setCams(c => clamp(c + 1)),
    "aria-label": "More cameras",
    disabled: cams >= 64
  }, "+")))), /*#__PURE__*/React.createElement("div", {
    className: "mtabs",
    role: "tablist",
    "aria-label": "Plan length"
  }, PLANS.map(p => /*#__PURE__*/React.createElement("button", {
    key: p.key,
    role: "tab",
    "aria-selected": mplan === p.key,
    className: mplan === p.key ? "sel" : "",
    onClick: () => setMplan(p.key)
  }, p.name.split(" ")[0], p.off ? /*#__PURE__*/React.createElement("em", null, "\u2212", p.off, "%") : null))), /*#__PURE__*/React.createElement("div", {
    className: "plans plans3"
  }, PLANS.map((p, i) => /*#__PURE__*/React.createElement(PlanCard, {
    key: p.key,
    p: p,
    cams: cams,
    i: i,
    setPlan: setPlan,
    show: mplan === p.key
  }))), /*#__PURE__*/React.createElement("p", {
    className: "fineprint reveal"
  }, "Pricing: \u20B9" + inr(RATE) + " per camera per month. Quarterly = 3 months less 5% (\u20B9" + inr(planTotal(PLANS[1], 1)) + " per camera). Yearly = subscribe for 12 months, pay for 11 (\u20B9" + inr(planTotal(PLANS[2], 1)) + " per camera). " + (GST ? GST + "% GST is added to these prices. " : "") + "The equipment kit (cameras, PoE switch, speaker, wire) is priced separately in the Subscription form. Additional storage and special response services are excluded unless explicitly listed in your written quotation.")));
}
function Rules() {
  const [open, setOpen] = useState(0);
  return /*#__PURE__*/React.createElement("section", {
    className: "section alt wrap",
    id: "rules"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Before you subscribe",
    title: "Service rules & customer responsibilities"
  }, "This is a summary of how the service works. Your signed service agreement sets out the final terms for your site."), /*#__PURE__*/React.createElement("div", {
    className: "rules"
  }, RULES.map(([ic, h, p], i) => /*#__PURE__*/React.createElement("article", {
    key: h,
    className: "rule reveal" + (open === i ? " open" : ""),
    style: {
      "--d": i % 4 * 70 + "ms"
    }
  }, /*#__PURE__*/React.createElement("button", {
    onClick: () => setOpen(open === i ? -1 : i),
    "aria-expanded": open === i,
    id: "rule-" + i
  }, /*#__PURE__*/React.createElement("span", {
    className: "ico"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: ic
  })), /*#__PURE__*/React.createElement("h3", null, i + 1, ". ", h), /*#__PURE__*/React.createElement(Icon, {
    n: "chevD",
    className: "chev"
  })), /*#__PURE__*/React.createElement("div", {
    className: "body",
    role: "region",
    "aria-labelledby": "rule-" + i
  }, /*#__PURE__*/React.createElement("div", null, String(p).split(/\n\s*\n/).map((t, j) => /*#__PURE__*/React.createElement("p", {
    key: j
  }, t)), /\brefund/i.test(p) && /*#__PURE__*/React.createElement("button", {
    type: "button",
    className: "btn ghost rule-refund",
    onClick: openRefund
  }, "Request a refund ", /*#__PURE__*/React.createElement(Icon, {
    n: "arrowR",
    className: "mv"
  })))))))));
}
function Field({
  id,
  label,
  icon,
  full,
  error,
  children
}) {
  return /*#__PURE__*/React.createElement("div", {
    className: "field" + (full ? " full" : "") + (error ? " err" : "")
  }, /*#__PURE__*/React.createElement("label", {
    htmlFor: id
  }, label), /*#__PURE__*/React.createElement("div", {
    className: "inp" + (id.endsWith("message") ? " ta" : "")
  }, /*#__PURE__*/React.createElement(Icon, {
    n: icon
  }), children), error && /*#__PURE__*/React.createElement("span", {
    className: "errmsg"
  }, error));
}
/* West Bengal places for the Subscription and job forms: District → police / fire stations (SITE.places),
   PIN code → post offices (fetched, there are thousands). Every list ends with "Not in the list — type it",
   and a field without a list is a plain text box, so nobody is ever stuck. */
const PLACES = SITE.places || [];
const placeOf = name => PLACES.find(d => d.name === name);
const PLACE_OTHER = "__other__";
const _poCache = {};
function usePostOffices(pin) {
  const ok = /^[1-9]\d{5}$/.test(pin || "");
  const [res, setRes] = useState(ok ? _poCache[pin] || null : null);
  useEffect(() => {
    if (!ok) {
      setRes(null);
      return undefined;
    }
    if (_poCache[pin]) {
      setRes(_poCache[pin]);
      return undefined;
    }
    let live = true;
    setRes(null);
    fetch(SITE.api.postOffices + "?pin=" + pin, {
      credentials: "same-origin"
    }).then(r => r.ok ? r.json() : null).then(j => {
      const v = j && j.ok ? j : {
        offices: [],
        district: ""
      };
      _poCache[pin] = v;
      if (live) setRes(v);
    }).catch(() => {
      if (live) setRes({
        offices: [],
        district: ""
      });
    });
    return () => {
      live = false;
    };
  }, [pin]);
  return res;
}
function PickOrType({
  id,
  name,
  label,
  icon,
  value,
  options,
  onChange,
  error,
  placeholder,
  typeHint,
  otherText,
  full
}) {
  const h = React.createElement;
  const listed = !!(options && options.length);
  const [typing, setTyping] = useState(listed && !!value && !options.includes(value));
  const key = listed ? options.join("|") : "";
  useEffect(() => {
    // a new list (another district / PIN): keep "type it" only if the typed name is not in it
    if (!listed) setTyping(false);else if (value && !options.includes(value)) setTyping(true);else if (value) setTyping(false);
  }, [key]);
  if (!listed) return h(Field, {
    id,
    label,
    icon,
    full,
    error
  }, h("input", {
    id,
    name,
    type: "text",
    value,
    maxLength: 80,
    placeholder: typeHint || placeholder,
    onChange: e => onChange(e.target.value),
    "aria-invalid": !!error
  }));
  return h(React.Fragment, null, h(Field, {
    id,
    label,
    icon,
    full,
    error: typing ? undefined : error
  }, h("select", {
    id,
    name: typing ? undefined : name,
    value: typing ? PLACE_OTHER : options.includes(value) ? value : "",
    onChange: e => {
      if (e.target.value === PLACE_OTHER) {
        setTyping(true);
        onChange("");
      } else {
        setTyping(false);
        onChange(e.target.value);
      }
    },
    "aria-invalid": !!error && !typing
  }, h("option", {
    value: "",
    disabled: true
  }, placeholder), options.map(o => h("option", {
    key: o,
    value: o
  }, o)), h("option", {
    value: PLACE_OTHER
  }, otherText || "Not in the list — type it"))), typing && h(Field, {
    id: id + "-type",
    label: label.replace(/ \*$/, "") + " (type it) *",
    icon,
    full,
    error
  }, h("input", {
    id: id + "-type",
    name,
    type: "text",
    value,
    maxLength: 80,
    autoFocus: true,
    placeholder: typeHint || "Type the name",
    onChange: e => onChange(e.target.value),
    "aria-invalid": !!error
  })));
}
/* The PIN code's post offices: picks the district (if empty) and the office (if there is only one). */
function usePlaceAutoFill(f, setF) {
  const po = usePostOffices(f.pincode);
  useEffect(() => {
    if (!po) return;
    setF(p => {
      const n = {
        ...p
      };
      if (!p.district && po.district) n.district = po.district;
      if (!p.postOffice && po.offices.length === 1) n.postOffice = po.offices[0];
      return n;
    });
  }, [po]);
  return po;
}
/* Choosing another district: police / fire stations that are not in its list are cleared. */
const pickDistrict = (setF, v) => setF(p => {
  const d = placeOf(v);
  return {
    ...p,
    district: v,
    police: d && p.police && !d.police.includes(p.police) ? "" : p.police,
    fire: d && p.fire && !d.fire.includes(p.fire) ? "" : p.fire
  };
});
function QuoteForm({
  plan,
  setPlan,
  px = ""
}) {
  const blank = {
    name: "",
    phone: "",
    email: "",
    location: "",
    source: "",
    agree: false
  };
  const [f, setF, kept] = useKept("rdg-keep-" + px + "quote", blank);
  const [errors, setErrors] = useState({});
  const [state, setState] = useState("idle");
  const [failMsg, setFailMsg] = useState("");
  const up = k => e => setF({
    ...f,
    [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value
  });
  /* phone: keep only digits, spaces and a leading + while typing */
  const upPhone = e => setF({
    ...f,
    phone: e.target.value.replace(/[^\d+\s]/g, "").replace(/(?!^)\+/g, "")
  });
  const phoneDigits = f.phone.replace(/\D/g, "");
  const submit = e => {
    e.preventDefault();
    const er = {};
    if (f.name.trim().length < 2) er.name = "Enter your name.";
    if (phoneDigits.length < 10 || phoneDigits.length > 13) er.phone = "Enter a valid phone number with at least 10 digits.";
    if (f.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(f.email.trim())) er.email = "Check the email format, e.g. you@example.com.";
    if (!f.location.trim()) er.location = "Enter your city and area.";
    if (!f.agree) er.agree = "Tick the box to let us contact you.";
    setErrors(er);
    if (Object.keys(er).length) return;
    setState("sending");
    setFailMsg("");
    postForm(SITE.api.enquiry, {
      name: f.name.trim(),
      phone: f.phone.trim(),
      email: f.email.trim(),
      location: f.location.trim(),
      source: f.source,
      plan: plan || "",
      agree: f.agree ? "1" : ""
    }).then(() => {
      setState("done");
      setF(blank);
      dropDraft("rdg-keep-plan");
    }).catch(err => {
      setErrors(err.errors || {});
      setFailMsg(err.message);
      setState("error");
    });
  };
  return /*#__PURE__*/React.createElement("form", {
    onSubmit: submit,
    noValidate: true
  }, kept && state !== "done" && /*#__PURE__*/React.createElement(KeptNote, {
    onClear: () => setF(blank)
  }), /*#__PURE__*/React.createElement(Field, {
    id: px + "name",
    label: "Name *",
    icon: "user",
    error: errors.name
  }, /*#__PURE__*/React.createElement("input", {
    id: px + "name",
    name: "name",
    type: "text",
    autoComplete: "name",
    autoCapitalize: "words",
    maxLength: 80,
    required: true,
    "aria-invalid": !!errors.name,
    value: f.name,
    onChange: up("name"),
    placeholder: "Your full name"
  })), /*#__PURE__*/React.createElement(Field, {
    id: px + "phone",
    label: "Phone number *",
    icon: "phone",
    error: errors.phone
  }, /*#__PURE__*/React.createElement("input", {
    id: px + "phone",
    name: "phone",
    type: "tel",
    inputMode: "tel",
    autoComplete: "tel",
    maxLength: 16,
    pattern: "\\+?[0-9 ]{10,16}",
    required: true,
    "aria-invalid": !!errors.phone,
    value: f.phone,
    onChange: upPhone,
    placeholder: "10-digit mobile number"
  })), /*#__PURE__*/React.createElement(Field, {
    id: px + "email",
    label: "Email ID",
    icon: "mail",
    error: errors.email
  }, /*#__PURE__*/React.createElement("input", {
    id: px + "email",
    name: "email",
    type: "email",
    inputMode: "email",
    autoComplete: "email",
    autoCapitalize: "off",
    spellCheck: false,
    maxLength: 120,
    "aria-invalid": !!errors.email,
    value: f.email,
    onChange: up("email"),
    placeholder: "you@example.com"
  })), /*#__PURE__*/React.createElement(Field, {
    id: px + "location",
    label: "Location *",
    icon: "map",
    error: errors.location
  }, /*#__PURE__*/React.createElement("input", {
    id: px + "location",
    name: "location",
    type: "text",
    autoComplete: "address-level2",
    maxLength: 120,
    required: true,
    "aria-invalid": !!errors.location,
    value: f.location,
    onChange: up("location"),
    placeholder: "City and area"
  })), /*#__PURE__*/React.createElement(Field, {
    id: px + "source",
    label: "Where did you hear about us?",
    icon: "radar",
    full: true
  }, /*#__PURE__*/React.createElement("select", {
    id: px + "source",
    name: "source",
    value: f.source,
    onChange: up("source")
  }, /*#__PURE__*/React.createElement("option", {
    value: ""
  }, "Select an option"), ["Google Search", "Facebook", "Instagram", "YouTube", "WhatsApp", "Friend / Family", "Existing Customer", "Newspaper / Flyer / Hoarding", "Other"].map(o => /*#__PURE__*/React.createElement("option", {
    key: o
  }, o)))), /*#__PURE__*/React.createElement("div", {
    className: "field full"
  }, /*#__PURE__*/React.createElement("label", {
    className: "agree",
    htmlFor: px + "agree",
    style: {
      fontFamily: "var(--sans)",
      textTransform: "none",
      letterSpacing: 0,
      fontWeight: 400,
      fontSize: ".82rem",
      color: "var(--muted)"
    }
  }, /*#__PURE__*/React.createElement("input", {
    id: px + "agree",
    type: "checkbox",
    checked: f.agree,
    onChange: up("agree")
  }), /*#__PURE__*/React.createElement("span", null, "I agree that the company may contact me about this enquiry. I understand this form is a request for a quotation, not a signed service contract.")), errors.agree && /*#__PURE__*/React.createElement("span", {
    className: "errmsg"
  }, errors.agree)), /*#__PURE__*/React.createElement("div", {
    className: "field full"
  }, /*#__PURE__*/React.createElement("button", {
    className: "btn",
    type: "submit",
    disabled: state === "sending",
    style: {
      justifySelf: "start",
      width: "fit-content"
    }
  }, state === "sending" ? /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement(Icon, {
    n: "loader",
    className: "spin"
  }), "Sending\u2026") : /*#__PURE__*/React.createElement(React.Fragment, null, "Send Enquiry ",/*#__PURE__*/React.createElement(Icon, {
    n: "send",
    className: "mv"
  }))), state === "error" && /*#__PURE__*/React.createElement("div", {
    className: "formmsg err",
    role: "alert"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "alert"
  }), /*#__PURE__*/React.createElement("span", null, failMsg)), state === "done" && /*#__PURE__*/React.createElement("div", {
    className: "formmsg",
    role: "status"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "check"
  }), /*#__PURE__*/React.createElement("span", null, "Thank you! Your enquiry has been received. Our team will call you back shortly."))));
}
function Contact({
  plan,
  setPlan
}) {
  return /*#__PURE__*/React.createElement("section", {
    className: "section wrap",
    id: "contact"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement(SectionHead, {
    kicker: "Start a conversation",
    title: "Request a security assessment"
  }, "Tell us about your property and we'll prepare a suitable surveillance proposal."), /*#__PURE__*/React.createElement("div", {
    className: "contact-layout"
  }, /*#__PURE__*/React.createElement("aside", {
    className: "contact-info reveal"
  }, /*#__PURE__*/React.createElement("h3", null, "Let's secure your nights."), /*#__PURE__*/React.createElement("a", {
    className: "cline",
    href: BIZ.tel
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "phone"
  }), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("small", null, "Call us"), BIZ.phone)), /*#__PURE__*/React.createElement("a", {
    className: "cline",
    href: BIZ.mail
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "mail"
  }), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("small", null, "Email"), BIZ.email)), BIZ.team.map(([label, em]) => /*#__PURE__*/React.createElement("a", {
    key: em,
    className: "cline",
    href: "mailto:" + em
  }, /*#__PURE__*/React.createElement(Icon, {
    n: label.startsWith("HR") ? "user" : "mail"
  }), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("small", null, label), em))), /*#__PURE__*/React.createElement("div", {
    className: "cline"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "map"
  }), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("small", null, "Office"), BIZ.addr1, ", ", BIZ.addr2, ", ", BIZ.addr3)), /*#__PURE__*/React.createElement("p", {
    className: "legal"
  }, BIZ.legal)), /*#__PURE__*/React.createElement("div", {
    className: "contact-card reveal",
    style: {
      "--d": "120ms"
    }
  }, /*#__PURE__*/React.createElement(QuoteForm, {
    plan: plan,
    setPlan: setPlan
  })))));
}
const openQuote = kind => {
  go(kind ? "quote-" + kind : "quote");
};
/* ---------- Careers page (#careers): intro, openings table, perks, apply form ---------- */
const goTo = id => {
  const el = document.getElementById(id);
  if (el) el.scrollIntoView({
    behavior: "smooth",
    block: "start"
  });
};
function Careers() {
  const h = React.createElement;
  const [q, setQ] = useState("");
  const [job, setJob] = useState(null);
  const [share, setShare] = useState(null); // null = closed, "all" = Careers page, or a job
  const [role, setRole] = useKeptText("rdg-keep-apply-role", "");
  // a shared link (/careers/<job>/) opens that job's details
  useEffect(() => {
    const open = ev => {
      const m = currentRoute().match(/^careers\/([\w-]+)/);
      const found = m && JOBS.find(j => j.slug === m[1]);
      if (found) setJob(found);
      else {
        if (m) history.replaceState(null, "", withSearch("/careers/")); // closed or renamed job → the list
        if (ev) setJob(null); // navigated away from a job link
      }
    };
    open();
    ["hashchange", "popstate", "rdg-route"].forEach(n => addEventListener(n, open));
    return () => ["hashchange", "popstate", "rdg-route"].forEach(n => removeEventListener(n, open));
  }, []);
  const closeJob = () => {
    setJob(null);
    if (currentRoute().startsWith("careers/")) history.replaceState(null, "", withSearch("/careers/"));
  };
  const t = q.trim().toLowerCase();
  const list = JOBS.filter(j => !t || j.title.toLowerCase().includes(t) || j.dept.toLowerCase().includes(t));
  const toApply = r => {
    if (r) setRole(r);
    closeJob();
    setTimeout(() => goTo("apply"), 60);
  };
  const pdfBtn = j => j.pdf ? h("a", {
    className: "jpdf",
    href: j.pdf,
    target: "_blank",
    rel: "noopener",
    "aria-label": "Job description PDF for " + j.title
  }, h(Icon, {
    n: "file"
  }), "View PDF") : h("span", {
    className: "jpdf off",
    title: "Job description PDF coming soon"
  }, "PDF soon");
  return h("section", {
    className: "qpage wrap"
  }, h("div", {
    className: "container"
  }, h("a", {
    href: "#home",
    className: "qback"
  }, h(Icon, {
    n: "chevL"
  }), "Back to home"), h("div", {
    className: "qp-head jhead enter"
  }, h("div", {
    className: "kicker"
  }, "Careers at Red Eye Digi Guard"), h("h1", null, "Join Our Team. Grow With Us. Secure Tomorrow."), h("p", null, "At Red Eye Digi Guard Pvt. Ltd., we are building the future of digital security through advanced CCTV monitoring, proactive surveillance and real-time incident response."), h("p", null, "We welcome energetic, dedicated and career-oriented individuals to join our growing team."), h("div", {
    className: "jcta"
  }, h("button", {
    type: "button",
    className: "btn",
    onClick: () => toApply()
  }, "Apply now ", h(Icon, {
    n: "arrowR",
    className: "mv"
  })), h("button", {
    type: "button",
    className: "btn ghost",
    onClick: () => goTo("openings")
  }, "View openings"), h("button", {
    type: "button",
    className: "btn ghost",
    onClick: () => setShare("all")
  }, h(Icon, {
    n: "share"
  }), " Share"))), h("div", {
    className: "qp-form jobs-card",
    id: "openings"
  }, h("div", {
    className: "qpf-head"
  }, h("span", {
    className: "qc-ico"
  }, h(Icon, {
    n: "user"
  })), h("div", null, h("h2", null, "Career opportunities"), h("p", null, JOBS.length, " open positions · Freshers and experienced professionals welcome"))), h("div", {
    className: "jobs-body"
  }, h("label", {
    className: "jobs-search"
  }, h(Icon, {
    n: "search"
  }), h("input", {
    type: "search",
    value: q,
    onChange: e => setQ(e.target.value),
    placeholder: "Search by position...",
    "aria-label": "Search openings by position or department"
  })), h("div", {
    className: "jobs-wrap"
  }, h("table", {
    className: "jobs"
  }, h("thead", null, h("tr", null, h("th", {
    className: "c"
  }, "No"), h("th", null, "Position"), h("th", null, "Department"), h("th", null, "Type"), h("th", null, "Freshers /", h("br", null), "Experienced"), h("th", null, "Date"), h("th", {
    className: "c"
  }, "Job", h("br", null), "Description"), h("th", {
    className: "c"
  }, "View"))), h("tbody", null, list.length ? list.map((j, i) => h("tr", {
    key: j.title
  }, h("td", {
    className: "no"
  }, i + 1), h("td", {
    className: "pos"
  }, j.title, j.about && h("small", {
    className: "jabout"
  }, j.about), (j.salary > 0 || j.shift) && h("small", {
    className: "jpay"
  }, [j.salary > 0 && "₹" + inr(j.salary) + "/month", j.shift].filter(Boolean).join(" · "))), h("td", {
    "data-l": "Department"
  }, j.dept), h("td", {
    "data-l": "Type"
  }, h("span", {
    className: "jtype" + ((j.type || "").includes(" / ") ? " multi" : "")
  }, (j.type || "").split(" / ").map((t, n) => h("span", {
    key: n
  }, t)))), h("td", {
    "data-l": "Freshers / Experienced"
  }, h("span", {
    className: "jlevel lv-" + (j.level || "Both").toLowerCase()
  }, j.level || "Both")), h("td", {
    className: "date",
    "data-l": "Posted"
  }, j.date), h("td", {
    className: "c act"
  }, pdfBtn(j)), h("td", {
    className: "c act"
  }, h("div", {
    className: "jbtns"
  }, h("button", {
    className: "btn jview",
    onClick: () => setJob(j),
    "aria-label": "View details for " + j.title
  }, "View"), h("button", {
    type: "button",
    className: "jshare",
    onClick: () => setShare(j),
    "aria-label": "Share " + j.title,
    title: "Share this job"
  }, h(Icon, {
    n: "share"
  })))))) : h("tr", null, h("td", {
    className: "jobs-empty",
    colSpan: 8
  }, JOBS.length ? "No openings match \u201C" + q.trim() + "\u201D." : "There are no open positions right now. Please check back soon."))))))), h("h2", {
    className: "jsec-title"
  }, "Why join us?"), h("div", {
    className: "perks"
  }, PERKS.map(([ic, tt, tx]) => h("div", {
    className: "perk",
    key: tt
  }, h("span", {
    className: "perk-ic"
  }, h(Icon, {
    n: ic
  })), h("h3", null, tt), h("p", null, tx)))), h("div", {
    className: "dp-banner"
  }, h("span", {
    className: "perk-ic"
  }, h(Icon, {
    n: "star"
  })), h("div", null, h("b", null, "Want to run your own business? Become an Authorized Area Distributor"), h("span", null, "No investment required — earn ₹", inr(SITE.distributor.newCommission), " on every new subscription and ₹", inr(SITE.distributor.renewalCommission), " on every monthly renewal.")), h("a", {
    className: "btn",
    href: "/distributor/"
  }, "Learn more ", h(Icon, {
    n: "arrowR",
    className: "mv"
  }))), h("div", {
    className: "qp-form jobs-card",
    id: "apply"
  }, h("div", {
    className: "qpf-head"
  }, h("span", {
    className: "qc-ico"
  }, h(Icon, {
    n: "pen"
  })), h("div", null, h("h2", null, "Apply now"), h("p", null, "A short form — fields marked * are required."))), h("div", {
    className: "qpf-body"
  }, h(ApplyForm, {
    role: role,
    setRole: setRole
  })))), job && h(JobModal, {
    job: job,
    pdfBtn: pdfBtn,
    onClose: closeJob,
    onApply: () => toApply(job.title),
    onShare: () => setShare(job)
  }), share && h(ShareSheet, {
    what: share === "all" ? "careers" : share,
    onClose: () => setShare(null)
  }));
}
function ApplyForm({
  role,
  setRole
}) {
  const h = React.createElement;
  const blank = {
    name: "",
    phone: "",
    email: "",
    exp: "",
    expYears: "",
    address: "",
    district: "",
    pincode: "",
    postOffice: "",
    police: "",
    refName: "",
    refPhone: "",
    clean: false
  };
  const [f, setF, kept] = useKept("rdg-keep-apply", blank);
  const [cv, setCv] = useState(null);
  const [errors, setErrors] = useState({});
  const [sent, setSent] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failMsg, setFailMsg] = useState("");
  const formRef = useRef(null);
  const cvRef = useRef(null);
  const CV_TYPES = /\.(pdf|doc|docx)$/i;
  const onCv = e => {
    const fl = e.target.files && e.target.files[0] || null;
    let msg;
    if (fl && !CV_TYPES.test(fl.name)) msg = "Upload your CV as a PDF or Word file.";else if (fl && fl.size > 5 * 1024 * 1024) msg = "The file must be 5 MB or smaller.";
    if (msg) {
      e.target.value = "";
      setCv(null);
    } else setCv(fl);
    setErrors(er => ({
      ...er,
      cv: msg
    }));
  };
  const set = (k, v) => setF(prev => ({
    ...prev,
    [k]: v
  }));
  const up = k => e => set(k, e.target.type === "checkbox" ? e.target.checked : e.target.value);
  const po = usePlaceAutoFill(f, setF);
  const place = placeOf(f.district);
  /* phone: keep only digits, spaces and a leading + while typing */
  const upTel = k => e => set(k, e.target.value.replace(/[^\d+\s]/g, "").replace(/(?!^)\+/g, ""));
  const digits = v => v.replace(/\D/g, "");
  const submit = e => {
    e.preventDefault();
    const er = {};
    const ph = digits(f.phone),
      rp = digits(f.refPhone);
    if (f.name.trim().length < 2) er.name = "Enter your full name.";
    if (ph.length < 10 || ph.length > 13) er.phone = "Enter a valid phone number with at least 10 digits.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(f.email.trim())) er.email = "Enter a valid email, e.g. you@example.com.";
    if (!role) er.role = "Choose the position you are applying for.";
    if (!cv) er.cv = errors.cv || "Upload your CV (PDF or Word, up to 5 MB).";
    if (!f.exp) er.exp = "Choose fresher or experienced.";else if (f.exp === "Experienced") {
      const y = parseFloat(f.expYears);
      if (!f.expYears || !(y > 0) || y > 60) er.expYears = "Enter your years of experience (e.g. 2 or 1.5).";
    }
    if (!f.address.trim()) er.address = "Enter your address.";
    if (!f.district.trim()) er.district = "Choose your district.";
    if (f.pincode && !/^[1-9]\d{5}$/.test(f.pincode)) er.pincode = "Enter a valid 6-digit PIN code.";
    if (!f.postOffice.trim()) er.postOffice = "Enter your post office.";
    if (!f.police.trim()) er.police = "Enter your police station.";
    if (f.refPhone.trim() && (rp.length < 10 || rp.length > 13)) er.refPhone = "Enter a valid phone number, or leave it blank.";
    if (!f.clean) er.clean = "Tick the declaration to continue.";
    setErrors(er);
    if (Object.keys(er).length) {
      setSent(null);
      setTimeout(() => {
        const bad = formRef.current && formRef.current.querySelector(".field.err");
        if (bad) {
          bad.scrollIntoView({
            behavior: "smooth",
            block: "center"
          });
          const inp = bad.querySelector("input,select,button");
          if (inp) inp.focus({
            preventScroll: true
          });
        }
      }, 30);
      return;
    }
    setBusy(true);
    setFailMsg("");
    setSent(null);
    postForm(SITE.api.apply, {
      position: role,
      name: f.name.trim(),
      phone: f.phone.trim(),
      email: f.email.trim(),
      exp: f.exp,
      expYears: f.exp === "Experienced" ? f.expYears : "",
      address: f.address.trim(),
      district: f.district.trim(),
      pincode: f.pincode,
      postOffice: f.postOffice.trim(),
      police: f.police.trim(),
      refName: f.refName.trim(),
      refPhone: f.refPhone.trim(),
      clean: f.clean ? "1" : "",
      cv: cv
    }).then(() => {
      setSent({
        name: f.name.trim(),
        role
      });
      setF(blank);
      setRole("");
      setCv(null);
      if (cvRef.current) cvRef.current.value = "";
    }).catch(err => {
      setErrors(err.errors || {});
      setFailMsg(err.message);
    }).then(() => setBusy(false));
  };
  const input = (k, label, icon, props = {}, full = false) => h(Field, {
    id: "ap-" + k,
    label: label,
    icon: icon,
    full: full,
    error: errors[k]
  }, h("input", {
    id: "ap-" + k,
    name: k,
    value: f[k],
    onChange: up(k),
    "aria-invalid": !!errors[k],
    ...props
  }));
  return h("form", {
    ref: formRef,
    onSubmit: submit,
    noValidate: true
  }, kept && !sent && h(KeptNote, {
    files: true,
    onClear: () => {
      setF(blank);
      setRole("");
    }
  }), input("name", "Full name *", "user", {
    type: "text",
    autoComplete: "name",
    autoCapitalize: "words",
    maxLength: 80,
    placeholder: "Your full name"
  }), input("phone", "Phone number *", "phone", {
    type: "tel",
    inputMode: "tel",
    autoComplete: "tel",
    maxLength: 16,
    placeholder: "10-digit mobile number",
    onChange: upTel("phone")
  }), input("email", "Email ID *", "mail", {
    type: "email",
    inputMode: "email",
    autoComplete: "email",
    autoCapitalize: "off",
    spellCheck: false,
    maxLength: 120,
    placeholder: "you@example.com"
  }), h(Field, {
    id: "ap-role",
    label: "Position applying for *",
    icon: "list",
    error: errors.role
  }, h("select", {
    id: "ap-role",
    name: "role",
    value: role,
    onChange: e => setRole(e.target.value),
    "aria-invalid": !!errors.role
  }, h("option", {
    value: ""
  }, "Select a position"), JOBS.map(j => h("option", {
    key: j.title
  }, j.title)))), h("div", {
    className: "field full" + (errors.exp ? " err" : "")
  }, h("span", {
    className: "flabel",
    id: "ap-exp-label"
  }, "Experience *"), h("div", {
    className: "seg",
    role: "radiogroup",
    "aria-labelledby": "ap-exp-label"
  }, ["Fresher", "Experienced"].map(o => h("button", {
    type: "button",
    key: o,
    role: "radio",
    "aria-checked": f.exp === o,
    className: f.exp === o ? "on" : "",
    onClick: () => {
      setF(prev => ({
        ...prev,
        exp: o,
        expYears: o === "Experienced" ? prev.expYears : ""
      }));
      setErrors(er => ({
        ...er,
        exp: undefined,
        expYears: o === "Fresher" ? undefined : er.expYears
      }));
    }
  }, o))), errors.exp && h("span", {
    className: "errmsg"
  }, errors.exp)), f.exp === "Experienced" && input("expYears", "Years of experience *", "clock", {
    type: "text",
    inputMode: "decimal",
    maxLength: 4,
    autoFocus: true,
    placeholder: "e.g. 2 or 1.5",
    onChange: e => set("expYears", e.target.value.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1").slice(0, 4))
  }), input("address", "Address *", "map", {
    type: "text",
    autoComplete: "street-address",
    maxLength: 200,
    placeholder: "House / flat, street, area, city"
  }, true), h(PickOrType, {
    id: "ap-district",
    name: "district",
    label: "District *",
    icon: "map",
    value: f.district,
    options: PLACES.map(d => d.name),
    onChange: v => pickDistrict(setF, v),
    error: errors.district,
    placeholder: "Select your district",
    otherText: "Outside West Bengal / not listed — type it",
    typeHint: "Your district"
  }), input("pincode", "PIN code", "map", {
    type: "text",
    inputMode: "numeric",
    autoComplete: "postal-code",
    maxLength: 6,
    placeholder: "6-digit PIN code (lists your post offices)",
    onChange: e => set("pincode", e.target.value.replace(/\D/g, "").slice(0, 6))
  }), h(PickOrType, {
    id: "ap-postOffice",
    name: "postOffice",
    label: "Post office *",
    icon: "send",
    value: f.postOffice,
    options: po ? po.offices : [],
    onChange: v => set("postOffice", v),
    error: errors.postOffice,
    placeholder: "Select your post office",
    typeHint: /^[1-9]\d{5}$/.test(f.pincode) ? po ? "Your post office" : "Finding the post offices…" : "Type it, or enter the PIN code above"
  }), h(PickOrType, {
    id: "ap-police",
    name: "police",
    label: "Police station *",
    icon: "shield",
    value: f.police,
    options: place ? place.police : [],
    onChange: v => set("police", v),
    error: errors.police,
    placeholder: "Select your police station",
    typeHint: f.district ? "Your police station" : "Choose the district first, or type it"
  }), h(Field, {
    id: "ap-cv",
    label: "Upload CV *",
    icon: "file",
    full: true,
    error: errors.cv
  }, h("input", {
    id: "ap-cv",
    name: "cv",
    type: "file",
    ref: cvRef,
    accept: ".pdf,.doc,.docx,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    onChange: onCv,
    "aria-invalid": !!errors.cv,
    "aria-describedby": "ap-cv-hint"
  })), !errors.cv && h("p", {
    className: "field full jhint",
    id: "ap-cv-hint"
  }, cv ? "Selected: " + cv.name : "PDF or Word file (.pdf, .doc, .docx), up to 5 MB."), h("div", {
    className: "field full fsec"
  }, h("span", null, "Reference"), h("small", null, "Optional — someone who can recommend you")), input("refName", "Reference name", "user", {
    type: "text",
    autoCapitalize: "words",
    maxLength: 80,
    placeholder: "Name (optional)"
  }), input("refPhone", "Reference phone", "phone", {
    type: "tel",
    inputMode: "tel",
    maxLength: 16,
    placeholder: "Phone number (optional)",
    onChange: upTel("refPhone")
  }), h("div", {
    className: "field full" + (errors.clean ? " err" : "")
  }, h("span", {
    className: "flabel"
  }, "No criminal record declaration *"), h("label", {
    className: "agree jdecl",
    htmlFor: "ap-clean"
  }, h("input", {
    id: "ap-clean",
    type: "checkbox",
    checked: f.clean,
    onChange: up("clean")
  }), h("span", null, "I declare that I have no criminal record and no criminal case is pending against me. I understand this may be verified if I am selected.")), errors.clean && h("span", {
    className: "errmsg"
  }, errors.clean)), h("div", {
    className: "field full"
  }, h("button", {
    className: "btn",
    type: "submit",
    style: {
      justifySelf: "start",
      width: "fit-content"
    },
    disabled: busy
  }, busy ? "Submitting\u2026 " : "Submit application ", h(Icon, {
    n: "send",
    className: "mv"
  })), Object.keys(errors).some(k => errors[k]) && h("span", {
    className: "errmsg"
  }, "Please fix the highlighted fields above."), failMsg && !Object.keys(errors).some(k => errors[k]) && h("div", {
    className: "formmsg err",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), h("span", null, failMsg)), sent && h("div", {
    className: "formmsg",
    role: "status"
  }, h(Icon, {
    n: "check"
  }), h("span", null, "Thank you, ", sent.name, "! Your application for ", h("b", null, sent.role), " has been submitted. Our HR team will contact you."))));
}
/* Share a job (or the whole Careers page). The links point to /careers/<job>/ on the
   server, which gives WhatsApp, Facebook, LinkedIn, X and Telegram a preview card with
   the logo, and sends visitors straight to #careers with the job's details open. */
const LEVEL_TEXT = {
  Both: "Freshers & experienced welcome",
  Freshers: "Freshers welcome",
  Experienced: "Experienced candidates"
};
// what = a job, "careers" (the Careers page) or "distributor" (the Distributor programme page)
const shareInfo = what => {
  const brand = SITE.biz.brand;
  if (what === "distributor") return {
    url: SITE.distributorShare,
    title: "Become an Authorized Area Distributor — " + brand,
    text: "Become an Authorized Area Distributor of " + brand + "! No investment required. Earn ₹" + inr(DIST.newCommission) + " on every new subscription and ₹" + inr(DIST.renewalCommission) + " on every monthly renewal.\nDetails & apply online:",
    kicker: "Share distributor programme",
    heading: "Authorized Area Distributor Programme",
    note: "Send it on WhatsApp or social media — the link opens our Distributor page."
  };
  const note = "Send it on WhatsApp or social media — the link opens our Careers page.";
  if (!what || what === "careers") return {
    url: SITE.careersShare,
    title: "Careers at " + brand,
    text: "We're hiring at " + brand + "! Freshers and experienced professionals welcome. See the open positions and apply online:",
    kicker: "Share careers",
    heading: "Careers at " + brand,
    note
  };
  return {
    url: what.share,
    title: what.title + " — " + brand,
    text: "We're hiring: " + what.title + " at " + brand + "\n" + [what.salary > 0 && "₹" + inr(what.salary) + "/month", what.type, what.shift && what.shift + (what.timing ? " (" + what.timing + ")" : ""), what.dept, LEVEL_TEXT[what.level] || LEVEL_TEXT.Both].filter(Boolean).join(" · ") + "\nApply online:",
    kicker: "Share this job",
    heading: what.title,
    note
  };
};
const copyText = t => navigator.clipboard && window.isSecureContext ? navigator.clipboard.writeText(t) : new Promise((ok, no) => {
  const ta = document.createElement("textarea");
  ta.value = t;
  ta.setAttribute("readonly", "");
  ta.style.cssText = "position:fixed;top:-1000px;opacity:0";
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand("copy") ? ok() : no();
  } catch (e) {
    no(e);
  }
  ta.remove();
});
function ShareSheet({
  what,
  onClose
}) {
  const h = React.createElement;
  const {
    url,
    title,
    text,
    kicker,
    heading,
    note
  } = shareInfo(what);
  const [copied, setCopied] = useState("");
  const e = encodeURIComponent;
  const flat = text.replace(/\n/g, " ");
  const targets = [["wa", "WhatsApp", "https://wa.me/?text=" + e(text + " " + url), {
    icon: "wa"
  }], ["fb", "Facebook", "https://www.facebook.com/sharer/sharer.php?u=" + e(url), {
    mark: "f"
  }], ["in", "LinkedIn", "https://www.linkedin.com/sharing/share-offsite/?url=" + e(url), {
    mark: "in"
  }], ["x", "X (Twitter)", "https://twitter.com/intent/tweet?text=" + e(flat) + "&url=" + e(url), {
    mark: "X"
  }], ["tg", "Telegram", "https://t.me/share/url?url=" + e(url) + "&text=" + e(text), {
    icon: "send"
  }], ["em", "Email", "mailto:?subject=" + e(title) + "&body=" + e(text + "\n" + url), {
    icon: "mail"
  }]];
  useEffect(() => {
    const k = ev => ev.key === "Escape" && onClose();
    document.addEventListener("keydown", k);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = prev;
    };
  }, []);
  const copy = () => copyText(url).then(() => setCopied("Link copied!"), () => setCopied("Press and hold the link above to copy it."));
  const native = () => navigator.share({
    title,
    text: flat,
    url
  }).catch(() => {});
  return h("div", {
    className: "qmodal share-modal",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "share-title",
    onClick: ev => ev.target === ev.currentTarget && onClose()
  }, h("div", {
    className: "qbox sbox"
  }, h("div", {
    className: "qhead"
  }, h("div", {
    className: "qhead-txt"
  }, h("div", {
    className: "kicker",
    style: {
      color: "#9fd8ff"
    }
  }, kicker), h("h3", {
    id: "share-title"
  }, heading), h("p", null, note)), h("button", {
    className: "qclose",
    onClick: onClose,
    "aria-label": "Close share options",
    autoFocus: true
  }, h(Icon, {
    n: "x"
  }))), h("div", {
    className: "qbody"
  }, h("div", {
    className: "share-grid"
  }, targets.map(([k, label, href, look]) => h("a", {
    key: k,
    className: "share-btn sh-" + k,
    href: href,
    target: k === "em" ? undefined : "_blank",
    rel: "noopener noreferrer"
  }, h("span", {
    className: "share-ic"
  }, look.icon ? h(Icon, {
    n: look.icon
  }) : h("b", null, look.mark)), label)), typeof navigator.share === "function" && h("button", {
    type: "button",
    className: "share-btn sh-more",
    onClick: native
  }, h("span", {
    className: "share-ic"
  }, h(Icon, {
    n: "share"
  })), "More apps")), h("div", {
    className: "share-link"
  }, h(Icon, {
    n: "link"
  }), h("input", {
    readOnly: true,
    value: url,
    "aria-label": "Link to share",
    onFocus: ev => ev.target.select()
  }), h("button", {
    type: "button",
    className: "btn",
    onClick: copy
  }, copied === "Link copied!" ? "Copied" : "Copy link")), copied && h("p", {
    className: "share-note",
    role: "status"
  }, copied))));
}
function JobModal({
  job,
  pdfBtn,
  onClose,
  onApply,
  onShare
}) {
  const h = React.createElement;
  useEffect(() => {
    // Escape closes the share window first when it is open on top of this one
    const k = e => e.key === "Escape" && !document.querySelector(".share-modal") && onClose();
    document.addEventListener("keydown", k);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = "";
    };
  }, []);
  return h("div", {
    className: "qmodal",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "jtitle",
    onClick: e => e.target === e.currentTarget && onClose()
  }, h("div", {
    className: "qbox jbox"
  }, h("div", {
    className: "qhead"
  }, h("div", {
    className: "qhead-txt"
  }, h("div", {
    className: "kicker",
    style: {
      color: "#9fd8ff"
    }
  }, "Careers · ", job.dept), h("h3", {
    id: "jtitle"
  }, job.title), h("p", null, job.type, " · Posted ", job.date)), h("button", {
    className: "qclose",
    onClick: onClose,
    "aria-label": "Close job details",
    autoFocus: true
  }, h(Icon, {
    n: "x"
  }))), h("div", {
    className: "qbody jbody"
  }, h("div", {
    className: "jmeta"
  }, h("div", null, h("small", null, "Department"), h("b", null, job.dept)), h("div", null, h("small", null, "Type"), h("b", null, job.type)), h("div", null, h("small", null, "Freshers / Experienced"), h("b", null, job.level === "Both" || !job.level ? "Freshers & Experienced" : job.level)), h("div", null, h("small", null, "Posted"), h("b", null, job.date)), job.salary > 0 && h("div", {
    className: "jsal"
  }, h("small", null, "Monthly salary"), h("b", null, "₹" + inr(job.salary))), job.timing && h("div", null, h("small", null, "Duty timing"), h("b", null, job.timing)), job.shift && h("div", null, h("small", null, "Shift"), h("b", null, job.shift))), job.about && h("p", null, job.about), job.duties && job.duties.length > 0 && h(React.Fragment, null, h("h4", {
    className: "jsub"
  }, "Responsibilities"), h("ul", null, job.duties.map(p => h("li", {
    key: p
  }, p)))), job.needs && job.needs.length > 0 && h(React.Fragment, null, h("h4", {
    className: "jsub"
  }, "Required qualities"), h("ul", null, job.needs.map(p => h("li", {
    key: p
  }, p)))), h("div", {
    className: "row"
  }, h("button", {
    type: "button",
    className: "btn",
    onClick: onApply
  }, "Apply now ", h(Icon, {
    n: "arrowR",
    className: "mv"
  })), h("button", {
    type: "button",
    className: "btn ghost",
    onClick: onShare
  }, h(Icon, {
    n: "share"
  }), " Share this job"), job.pdf && pdfBtn(job)))));
}
/* ---------- Distributor programme page (#distributor) — content from the distributor brochure,
   numbers/dates/brochures from Admin › Distributor programme settings ---------- */
const DIST = SITE.distributor;
const DIST_FACTS = [["user", "Position", "Authorized Area Distributor"], ["map", "Working area", "Assigned territory"], ["chart", "Business model", "Commission-based distributorship"], ["eye", "Services", "Remote CCTV monitoring and digital security surveillance services"]];
const DIST_ROLES = [["send", "Promote & sell", "Promote and sell Red Eye Digi Guard’s subscription services within the assigned territory."], ["chart", "Monthly target", "Collect a minimum of " + DIST.target + " new subscriptions every month."], ["user", "Build relationships", "Build good relationships with local business establishments and potential customers."], ["bell", "Explain the service", "Explain the benefits of remote CCTV monitoring and instant incident-related alerts to customers."], ["star", "Grow the business", "Play an active role in the company’s business development and customer retention."], ["file", "Report regularly", "Submit regular sales and work progress reports."]];
const DIST_REQUIREMENTS = [["zap", "Enthusiastic & self-motivated", "Enthusiastic, responsible, hardworking and self-motivated."], ["msg", "Good communicator", "Good communication and marketing skills, and the ability to explain things to customers."], ["map", "Knows the territory", "A good understanding of the assigned territory."], ["check", "Committed to targets", "Sincerely committed to achieving monthly sales targets and contributing to the company’s growth."], ["school", "Minimum qualification", "At least " + DIST.minEducation + " pass."]];
const DIST_STEPS = [["send", "Submit your application", "Send the required information below for preliminary selection."], ["search", "Profile review", "The company reviews each applicant’s personal profile, skills and suitability."], ["user", "Personal meeting", "Shortlisted applicants are invited for a personal meeting and discussion."], ["shield", "Final approval", "Distributorship is granted after final approval by the company’s authorized personnel."], ["school", "Training", "Distributor recruitment and training begin from " + DIST.trainingStart + "."]];
const DIST_CHECKLIST = ["Full name", "Age (18 years or above)", "Mobile and WhatsApp number", "Email address", "Current residential address", "Preferred territory (police station area)", "Preferred distributor area", "Educational qualification (minimum " + DIST.minEducation + ")", "Details of current occupation or business", "Previous sales or marketing experience (if any)", "Updated CV or brief personal introduction", "Recent passport-size photograph", "Consent to attend personal meeting and training", "Consent regarding fulfilment of monthly sales targets"];
const DIST_CUSTOMERS = [["gem", "Jewellery shops"], ["smartphone", "Mobile & electronics shops"], ["cart", "Supermarkets"], ["store", "Other shops"], ["home", "Residential complexes"], ["school", "Schools & colleges"], ["health", "Hospitals"], ["hardhat", "Construction sites"], ["factory", "Factories"], ["building", "Warehouses"], ["bank", "Banks & financial institutions"], ["utensils", "Restaurants"], ["car", "Car & bike showrooms"], ["parking", "Parking areas"], ["temple", "Religious institutions"]];
const distEarnings = perMonth => {
  const rows = [];
  for (let m = 1; m <= 12; m++) {
    const fresh = perMonth * DIST.newCommission;
    const renew = (m - 1) * perMonth * DIST.renewalCommission;
    rows.push([m, fresh, renew, fresh + renew]);
  }
  return rows;
};
const ordinal = n => n + (n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th");
function DistSection({
  icon,
  title,
  sub,
  id,
  children
}) {
  const h = React.createElement;
  return h("div", {
    className: "qp-form jobs-card dp-card",
    id: id
  }, h("div", {
    className: "qpf-head"
  }, h("span", {
    className: "qc-ico"
  }, h(Icon, {
    n: icon
  })), h("div", null, h("h2", null, title), sub && h("p", null, sub))), h("div", {
    className: "dp-body"
  }, children));
}
function DistList({
  items
}) {
  const h = React.createElement;
  return h("ul", {
    className: "dp-list"
  }, items.map(([ic, t, x]) => h("li", {
    key: t
  }, h("span", {
    className: "perk-ic"
  }, h(Icon, {
    n: ic
  })), h("div", null, h("b", null, t), h("span", null, x)))));
}
function Distributor() {
  const h = React.createElement;
  const [perMonth, setPerMonth] = useState(String(DIST.target));
  const [lang, setLang] = useState("en");
  const [applying, setApplying] = useKeptOpen("rdg-keep-dist-open");
  const [sharing, setSharing] = useState(false);
  const shareBtn = (cls = "btn ghost") => h("button", {
    type: "button",
    className: cls,
    onClick: () => setSharing(true)
  }, h(Icon, {
    n: "share"
  }), " Share");
  const n = Math.min(500, Math.max(0, parseInt(perMonth, 10) || 0));
  const rows = distEarnings(n);
  const totNew = rows.reduce((s, r) => s + r[1], 0);
  const totRenew = rows.reduce((s, r) => s + r[2], 0);
  const brochure = DIST.brochures[lang];
  const applyBtn = (cls = "btn") => h("button", {
    type: "button",
    className: cls,
    onClick: () => setApplying(true),
    disabled: !DIST.open
  }, DIST.open ? h(React.Fragment, null, "Apply now ", h(Icon, {
    n: "arrowR",
    className: "mv"
  })) : "Applications closed");
  return h("section", {
    className: "qpage wrap dp"
  }, h("div", {
    className: "container"
  }, h("a", {
    href: "#home",
    className: "qback"
  }, h(Icon, {
    n: "chevL"
  }), "Back to home"), h("div", {
    className: "qp-head jhead enter"
  }, h("div", {
    className: "kicker"
  }, BIZ.legal), h("h1", null, "A Golden Opportunity to Become a Distributor"), h("p", {
    className: "dp-lead"
  }, h("b", null, "No investment required to start a distributorship."), " Only hard work, dedication, and responsibility are required."), h("div", {
    className: "dp-badges"
  }, h("span", {
    className: "dp-badge" + (DIST.open ? " on" : "")
  }, h("i", null), DIST.open ? "Applications & enrollment open" : "Applications closed"), h("span", {
    className: "dp-badge"
  }, h(Icon, {
    n: "school"
  }), "Training from ", DIST.trainingStart), h("span", {
    className: "dp-badge"
  }, h(Icon, {
    n: "zap"
  }), "Service launch ", DIST.launchDate)), h("div", {
    className: "jcta"
  }, applyBtn(), h("button", {
    type: "button",
    className: "btn ghost",
    onClick: () => goTo("dp-brochure")
  }, h(Icon, {
    n: "file"
  }), " Read the brochure"), shareBtn())), h("div", {
    className: "dp-facts"
  }, DIST_FACTS.map(([ic, k, v]) => h("div", {
    className: "dp-fact",
    key: k
  }, h("span", {
    className: "perk-ic"
  }, h(Icon, {
    n: ic
  })), h("small", null, k), h("b", null, v)))), h(DistSection, {
    icon: "card",
    title: "Subscription & commission structure",
    sub: "What customers pay and what you earn on every sale"
  }, h("div", {
    className: "dp-stats"
  }, h("div", {
    className: "dp-stat"
  }, h("small", null, "Subscription price"), h("b", null, "₹", inr(RATE)), h("span", null, "per CCTV feed per month")), h("div", {
    className: "dp-stat hi"
  }, h("small", null, "New subscription commission"), h("b", null, "₹", inr(DIST.newCommission)), h("span", null, "for each successful sale")), h("div", {
    className: "dp-stat hi"
  }, h("small", null, "Renewal commission"), h("b", null, "₹", inr(DIST.renewalCommission)), h("span", null, "for each successful monthly renewal, from the second month onward"))), h("p", {
    className: "dp-note"
  }, h(Icon, {
    n: "alert"
  }), "Equipment and other materials required according to site requirements will be charged separately as applicable.")), h(DistSection, {
    icon: "chart",
    title: "Earning opportunities (example)",
    sub: "If you collect the same number of new subscriptions every month and all previous customers keep renewing"
  }, h("label", {
    className: "dp-calc"
  }, h("span", null, "New subscriptions per month"), h("input", {
    type: "number",
    inputMode: "numeric",
    min: 0,
    max: 500,
    value: perMonth,
    onChange: e => setPerMonth(e.target.value.replace(/\D/g, "").slice(0, 3)),
    "aria-label": "New subscriptions per month"
  }), n !== DIST.target && h("button", {
    type: "button",
    className: "dp-reset",
    onClick: () => setPerMonth(String(DIST.target))
  }, "Reset to ", DIST.target)), h("div", {
    className: "jobs-wrap dp-table"
  }, h("table", {
    className: "jobs"
  }, h("thead", null, h("tr", null, h("th", null, "Month"), h("th", {
    className: "num"
  }, "New subscription commission"), h("th", {
    className: "num"
  }, "Renewal commission"), h("th", {
    className: "num"
  }, "Total monthly commission"))), h("tbody", null, rows.map(([m, a, b, t]) => h("tr", {
    key: m
  }, h("td", {
    className: "pos"
  }, ordinal(m)), h("td", {
    className: "num",
    "data-l": "New subscriptions"
  }, "₹", inr(a)), h("td", {
    className: "num",
    "data-l": "Renewals"
  }, "₹", inr(b)), h("td", {
    className: "num dp-total",
    "data-l": "Total"
  }, "₹", inr(t))))))), h("div", {
    className: "dp-sum"
  }, h("div", null, h("small", null, "New subscriptions in the first year"), h("b", null, inr(n * 12))), h("div", null, h("small", null, "Commission from new subscriptions"), h("b", null, "₹", inr(totNew))), h("div", null, h("small", null, "Commission from renewals"), h("b", null, "₹", inr(totRenew))), h("div", {
    className: "hi"
  }, h("small", null, "Total potential commission in the first year"), h("b", null, "₹", inr(totNew + totRenew)))), h("p", {
    className: "dp-note"
  }, h(Icon, {
    n: "alert"
  }), "The above calculation is only an example. Actual commission will depend on successful sales and customers’ monthly subscription renewals. This is not a guaranteed fixed salary or guaranteed income promise.")), h("div", {
    className: "dp-two"
  }, h(DistSection, {
    icon: "list",
    title: "Roles & responsibilities"
  }, h(DistList, {
    items: DIST_ROLES
  })), h(DistSection, {
    icon: "user",
    title: "Candidate requirements"
  }, h(DistList, {
    items: DIST_REQUIREMENTS
  }))), h(DistSection, {
    icon: "map",
    title: "Territory allocation & selection process",
    sub: "Based on the area’s conditions and business potential, a maximum of " + (DIST.maxPerTerritory === 2 ? "two" : DIST.maxPerTerritory) + " distributor" + (DIST.maxPerTerritory === 1 ? "" : "s") + " will be appointed for each territory (police station area)."
  }, h("ol", {
    className: "dp-steps"
  }, DIST_STEPS.map(([ic, t, x], i) => h("li", {
    key: t
  }, h("span", {
    className: "dp-step-n"
  }, i + 1), h("div", null, h("b", null, t), h("span", null, x)))))), h(DistSection, {
    icon: "check",
    title: "Application checklist",
    sub: "Interested applicants must submit the following information"
  }, h("ul", {
    className: "dp-check"
  }, DIST_CHECKLIST.map(x => h("li", {
    key: x
  }, h(Icon, {
    n: "check"
  }), x))), h("p", {
    className: "dp-note"
  }, h(Icon, {
    n: "shield"
  }), "During final verification, the company may request identity proof and address proof through an authorized method. Submission of an application does not guarantee distributorship; final selection is based on company approval and availability of distributorship in the assigned territory.")), h("div", {
    className: "dp-policy"
  }, h("span", {
    className: "dp-policy-ic"
  }, h(Icon, {
    n: "alert"
  })), h("div", null, h("h3", null, "Strict performance policy"), h("p", null, "Negligence towards work, irresponsibility, or unsatisfactory performance will not be tolerated. If work performance does not improve satisfactorily even after two formal warning notices, the concerned distributor’s ID will be blocked."))), h(DistSection, {
    icon: "eye",
    title: "Our services & business opportunities",
    sub: "Who you will be selling to"
  }, h("p", {
    className: "dp-text"
  }, "Red Eye Digi Guard remotely monitors customers’ live CCTV camera footage. If any suspicious incident or sign of danger is observed, the customer or responsible person is promptly informed. Potential customers for this service may be found among:"), h("div", {
    className: "dp-chips"
  }, DIST_CUSTOMERS.map(([ic, t]) => h("span", {
    key: t
  }, h(Icon, {
    n: ic
  }), t)), h("span", {
    className: "more"
  }, "…and many more"))), h(DistSection, {
    id: "dp-brochure",
    icon: "file",
    title: "Read the brochure",
    sub: "The complete distributor brochure in English and Bengali"
  }, h("div", {
    className: "dp-tabs",
    role: "tablist"
  }, [["en", "English"], ["bn", "বাংলা (Bengali)"]].map(([k, t]) => h("button", {
    type: "button",
    key: k,
    role: "tab",
    "aria-selected": lang === k,
    className: lang === k ? "on" : "",
    onClick: () => setLang(k)
  }, t)), brochure && h("span", {
    className: "dp-tab-actions"
  }, h("a", {
    className: "btn ghost",
    href: brochure,
    target: "_blank",
    rel: "noopener"
  }, h(Icon, {
    n: "ext"
  }), " Open"), h("a", {
    className: "btn ghost",
    href: brochure + "?download=1"
  }, h(Icon, {
    n: "file"
  }), " Download"))), brochure ? h(React.Fragment, null, h("iframe", {
    key: lang,
    className: "dp-pdf",
    src: brochure + "#navpanes=0&view=FitH",
    title: lang === "en" ? "Distributor brochure (English)" : "Distributor brochure (Bengali)"
  }), h("p", {
    className: "dp-mobile-hint"
  }, "On a phone, tap ", h("b", null, "Open"), " to read the brochure.")) : h("p", {
    className: "jobs-empty"
  }, "This brochure is not available right now.")), h("div", {
    className: "dp-cta"
  }, h("h2", null, "Build a new business. Move forward with us. Earn commission."), h("p", null, "The opportunity to become a distributor is limited. Interested, hardworking and responsible individuals are encouraged to apply as soon as possible. Official service launch: ", h("b", null, DIST.launchDate), "."), h("div", {
    className: "jcta"
  }, applyBtn("btn dp-cta-btn"), shareBtn("btn dp-cta-share")), h("div", {
    className: "dp-contact"
  }, h("a", {
    href: BIZ.tel
  }, h(Icon, {
    n: "phone"
  }), BIZ.phone), h("span", null, h(Icon, {
    n: "clock"
  }), DIST.contactHours), h("a", {
    href: BIZ.mail
  }, h(Icon, {
    n: "mail"
  }), BIZ.email)), h("p", {
    className: "dp-tagline"
  }, "Digitally Present, Actively Protecting."))), applying && h(DistributorModal, {
    onClose: () => setApplying(false)
  }), sharing && h(ShareSheet, {
    what: "distributor",
    onClose: () => setSharing(false)
  }));
}
function DistributorModal({
  onClose
}) {
  const h = React.createElement;
  useEffect(() => {
    const k = e => e.key === "Escape" && onClose();
    document.addEventListener("keydown", k);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = "";
    };
  }, []);
  return h("div", {
    className: "qmodal",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "dtitle",
    onClick: e => e.target === e.currentTarget && onClose()
  }, h("div", {
    className: "qbox dbox"
  }, h("div", {
    className: "qhead"
  }, h("div", {
    className: "qhead-txt"
  }, h("div", {
    className: "kicker",
    style: {
      color: "#9fd8ff"
    }
  }, "Authorized Area Distributor"), h("h3", {
    id: "dtitle"
  }, "Apply to become a distributor"), h("p", null, "Fields marked * are required. No investment is needed.")), h("button", {
    className: "qclose",
    onClick: onClose,
    "aria-label": "Close application form",
    autoFocus: true
  }, h(Icon, {
    n: "x"
  }))), h("div", {
    className: "qbody"
  }, h(DistributorForm, {
    onClose: onClose
  }))));
}
function DistributorForm({
  onClose
}) {
  const h = React.createElement;
  const blank = {
    name: "",
    age: "",
    mobile: "",
    whatsapp: "",
    sameWa: true,
    email: "",
    address: "",
    district: "",
    psId: "",
    psOther: "",
    pincode: "",
    area: "",
    education: "",
    occupation: "",
    hasExp: "",
    experience: "",
    intro: "",
    consentInterview: false,
    consentTarget: false
  };
  const [f, setF, kept] = useKept("rdg-keep-dist", blank);
  const [cv, setCv] = useState(null);
  const [photo, setPhoto] = useState(null);
  const [photoUrl, setPhotoUrl] = useState("");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [failMsg, setFailMsg] = useState("");
  const [done, setDone] = useState(null);
  const formRef = useRef(null);
  useEffect(() => () => photoUrl && URL.revokeObjectURL(photoUrl), [photoUrl]);
  const set = (k, v) => setF(prev => ({
    ...prev,
    [k]: v
  }));
  const up = k => e => set(k, e.target.type === "checkbox" ? e.target.checked : e.target.value);
  const upTel = k => e => set(k, e.target.value.replace(/[^\d+\s]/g, "").replace(/(?!^)\+/g, ""));
  const digits = v => v.replace(/\D/g, "");
  const wa = f.sameWa ? f.mobile : f.whatsapp;
  const D0 = DIST.districts.find(d => d.name === f.district);
  const pick = (kind, setter) => e => {
    const fl = e.target.files && e.target.files[0] || null;
    const okType = kind === "photo" ? /\.(jpe?g|png|webp)$/i : /\.(pdf|docx?)$/i;
    let msg;
    if (fl && !okType.test(fl.name)) msg = kind === "photo" ? "Upload a JPG, PNG or WEBP photo." : "Upload your CV as a PDF or Word file.";else if (fl && fl.size > 5 * 1024 * 1024) msg = "The file must be 5 MB or smaller.";
    if (msg) {
      e.target.value = "";
      setter(null);
    } else setter(fl);
    if (kind === "photo") setPhotoUrl(fl && !msg ? URL.createObjectURL(fl) : "");
    setErrors(er => ({
      ...er,
      [kind]: msg,
      intro: kind === "cv" && fl && !msg ? undefined : er.intro
    }));
  };
  const submit = e => {
    e.preventDefault();
    const er = {};
    const age = parseInt(f.age, 10);
    if (f.name.trim().length < 2) er.name = "Enter your full name.";
    if (!f.age) er.age = "Enter your age.";else if (!(age >= 18)) er.age = "You must be 18 years or older.";else if (age > 99) er.age = "Enter a valid age.";
    const mob = digits(f.mobile).length;
    if (mob < 10 || mob > 13) er.mobile = "Enter a valid mobile number with at least 10 digits.";
    const w = digits(wa).length;
    if (!f.sameWa && (w < 10 || w > 13)) er.whatsapp = "Enter a valid WhatsApp number with at least 10 digits.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(f.email.trim())) er.email = "Enter a valid email, e.g. you@example.com.";
    if (f.address.trim().length < 5) er.address = "Enter your current residential address.";
    if (!D0) er.district = "Choose your district.";else if (!f.psId) er.territory = "Choose your police station.";else if (f.psId === "other" && f.psOther.trim().length < 2) er.psOther = "Type the name of your police station.";
    if (!/^7[0-4]\d{4}$/.test(f.pincode)) er.pincode = "Enter a valid 6-digit West Bengal PIN code (starts with 70–74).";
    if (f.area.trim().length < 2) er.area = "Enter your preferred distributor area.";
    if (!f.education) er.education = "Choose your educational qualification.";
    if (f.occupation.trim().length < 2) er.occupation = "Describe your current occupation or business.";
    if (!f.hasExp) er.hasExperience = "Choose Yes or No.";else if (f.hasExp === "yes" && f.experience.trim().length < 5) er.experience = "Describe your sales or marketing experience.";
    if (!cv && f.intro.trim().length < 20) er.intro = "Upload your CV, or write a brief introduction about yourself (at least 20 characters).";
    if (!photo) er.photo = errors.photo || "Upload a recent passport-size photo.";
    if (!f.consentInterview) er.consentInterview = "Please agree to attend the meeting and training.";
    if (!f.consentTarget) er.consentTarget = "Please agree to the monthly sales target.";
    setErrors(er);
    setFailMsg("");
    if (Object.keys(er).length) {
      setTimeout(() => {
        const bad = formRef.current && formRef.current.querySelector(".field.err");
        if (bad) {
          bad.scrollIntoView({
            behavior: "smooth",
            block: "center"
          });
          const inp = bad.querySelector("input,select,textarea");
          if (inp) inp.focus({
            preventScroll: true
          });
        }
      }, 30);
      return;
    }
    setBusy(true);
    postForm(SITE.api.distributor, {
      name: f.name.trim(),
      age: String(age),
      mobile: f.mobile.trim(),
      whatsapp: wa.trim(),
      email: f.email.trim(),
      address: f.address.trim(),
      district: f.district,
      psId: f.psId,
      psOther: f.psId === "other" ? f.psOther.trim() : "",
      pincode: f.pincode,
      area: f.area.trim(),
      education: f.education,
      occupation: f.occupation.trim(),
      hasExperience: f.hasExp,
      experience: f.hasExp === "yes" ? f.experience.trim() : "",
      intro: f.intro.trim(),
      consentInterview: "1",
      consentTarget: "1",
      cv: cv,
      photo: photo
    }).then(res => {
      dropDraft("rdg-keep-dist");
      dropDraft("rdg-keep-dist-open");
      setDone({
        id: res.id,
        name: f.name.trim()
      });
    }).catch(err => {
      setErrors(err.errors || {});
      setFailMsg(err.message);
    }).then(() => setBusy(false));
  };
  if (done) return h("div", {
    className: "dp-done",
    role: "status"
  }, h("span", {
    className: "dp-done-ic"
  }, h(Icon, {
    n: "check"
  })), h("h3", null, "Thank you, ", done.name, "!"), h("p", null, "Your distributor application has been received (reference #", done.id, "). Our team will review your profile and contact you for a personal meeting."), h("p", null, "Recruitment and training begin from ", h("b", null, DIST.trainingStart), ". Questions? Call ", h("a", {
    href: BIZ.tel
  }, BIZ.phone), " (", DIST.contactHours, ")."), h("button", {
    type: "button",
    className: "btn",
    onClick: onClose
  }, "Close"));
  const input = (k, label, icon, props = {}, full = false) => h(Field, {
    id: "d-" + k,
    label: label,
    icon: icon,
    full: full,
    error: errors[k]
  }, h("input", {
    id: "d-" + k,
    name: k,
    value: f[k],
    onChange: up(k),
    "aria-invalid": !!errors[k],
    ...props
  }));
  const area = (k, label, icon, props = {}) => h(Field, {
    id: "d-" + k + "-message",
    label: label,
    icon: icon,
    full: true,
    error: errors[k]
  }, h("textarea", {
    id: "d-" + k + "-message",
    name: k,
    rows: 3,
    value: f[k],
    onChange: up(k),
    "aria-invalid": !!errors[k],
    ...props
  }));
  const consent = (k, text) => h("div", {
    className: "field full" + (errors[k] ? " err" : "")
  }, h("label", {
    className: "agree jdecl",
    htmlFor: "d-" + k
  }, h("input", {
    id: "d-" + k,
    type: "checkbox",
    checked: f[k],
    onChange: up(k)
  }), h("span", null, text)), errors[k] && h("span", {
    className: "errmsg"
  }, errors[k]));
  const sec = (t, s) => h("div", {
    className: "field full fsec"
  }, h("span", null, t), s && h("small", null, s));
  return h("form", {
    ref: formRef,
    onSubmit: submit,
    noValidate: true
  }, kept && h(KeptNote, {
    files: true,
    onClear: () => setF(blank)
  }), sec("Personal details"), input("name", "Full name *", "user", {
    type: "text",
    autoComplete: "name",
    autoCapitalize: "words",
    maxLength: 80,
    placeholder: "Your full name"
  }), input("age", "Age *", "clock", {
    type: "number",
    inputMode: "numeric",
    min: 18,
    max: 99,
    placeholder: "18 years or above",
    onChange: e => set("age", e.target.value.replace(/\D/g, "").slice(0, 2))
  }), input("mobile", "Mobile number *", "phone", {
    type: "tel",
    inputMode: "tel",
    autoComplete: "tel",
    maxLength: 16,
    placeholder: "10-digit mobile number",
    onChange: upTel("mobile")
  }), h(Field, {
    id: "d-whatsapp",
    label: "WhatsApp number *",
    icon: "msg",
    error: errors.whatsapp
  }, h("input", {
    id: "d-whatsapp",
    name: "whatsapp",
    type: "tel",
    inputMode: "tel",
    maxLength: 16,
    value: wa,
    disabled: f.sameWa,
    onChange: upTel("whatsapp"),
    placeholder: "WhatsApp number",
    "aria-invalid": !!errors.whatsapp
  })), h("label", {
    className: "agree dp-same full",
    htmlFor: "d-sameWa"
  }, h("input", {
    id: "d-sameWa",
    type: "checkbox",
    checked: f.sameWa,
    onChange: e => setF(prev => ({
      ...prev,
      sameWa: e.target.checked,
      whatsapp: e.target.checked ? "" : prev.mobile
    }))
  }), h("span", null, "My WhatsApp number is the same as my mobile number")), input("email", "Email address *", "mail", {
    type: "email",
    inputMode: "email",
    autoComplete: "email",
    autoCapitalize: "off",
    spellCheck: false,
    maxLength: 120,
    placeholder: "you@example.com"
  }, true), input("address", "Current residential address *", "home", {
    type: "text",
    autoComplete: "street-address",
    maxLength: 300,
    placeholder: "House / flat, street, area, city, PIN"
  }, true), sec("Preferred territory", "Maximum " + DIST.maxPerTerritory + " distributor" + (DIST.maxPerTerritory === 1 ? "" : "s") + " per territory"), h(Field, {
    id: "d-district",
    label: "District *",
    icon: "map",
    error: errors.district
  }, h("select", {
    id: "d-district",
    name: "district",
    value: f.district,
    onChange: e => {
      const v = e.target.value;
      setF(prev => ({
        ...prev,
        district: v,
        psId: "",
        psOther: ""
      }));
      setErrors(er => ({
        ...er,
        district: undefined,
        territory: undefined,
        psOther: undefined
      }));
    },
    "aria-invalid": !!errors.district
  }, h("option", {
    value: "",
    disabled: true
  }, "Select your district"), DIST.districts.map(d => h("option", {
    key: d.name,
    value: d.name
  }, d.name)))), h(Field, {
    id: "d-ps",
    label: "Police station (থানা) *",
    icon: "shield",
    error: errors.territory
  }, h("select", {
    id: "d-ps",
    name: "psId",
    value: f.psId,
    disabled: !D0,
    onChange: e => {
      set("psId", e.target.value);
      setErrors(er => ({
        ...er,
        territory: undefined
      }));
    },
    "aria-invalid": !!errors.territory
  }, h("option", {
    value: "",
    disabled: true
  }, D0 ? "Select your police station" : "Choose a district first"), D0 && D0.units.map(u => h("optgroup", {
    key: u.unit,
    label: u.unit
  }, u.stations.map(([id, name]) => h("option", {
    key: id,
    value: String(id)
  }, name)))), D0 && h("option", {
    value: "other"
  }, "My police station is not in the list"))), f.psId === "other" && input("psOther", "Police station name *", "shield", {
    type: "text",
    maxLength: 120,
    autoFocus: true,
    placeholder: "Type your police station"
  }), input("pincode", "PIN code *", "map", {
    type: "text",
    inputMode: "numeric",
    autoComplete: "postal-code",
    maxLength: 6,
    placeholder: "6-digit PIN code",
    onChange: e => set("pincode", e.target.value.replace(/\D/g, "").slice(0, 6))
}), input("area", "Preferred distributor area *", "map", {
    type: "text",
    maxLength: 120,
    placeholder: "e.g. Kestopur, Teghoria"
  }), sec("Education & experience", "Minimum qualification: " + DIST.minEducation), h(Field, {
    id: "d-education",
    label: "Educational qualification *",
    icon: "school",
    error: errors.education
  }, h("select", {
    id: "d-education",
    name: "education",
    value: f.education,
    onChange: up("education"),
    "aria-invalid": !!errors.education
  }, h("option", {
    value: "",
    disabled: true
  }, "Select your qualification"), DIST.education.map(o => h("option", {
    key: o,
    value: o
  }, o)))), input("occupation", "Current occupation or business *", "store", {
    type: "text",
    maxLength: 300,
    placeholder: "e.g. Shop owner, student, sales executive"
  }), h("div", {
    className: "field full" + (errors.hasExperience ? " err" : "")
  }, h("span", {
    className: "flabel",
    id: "d-exp-label"
  }, "Do you have previous sales or marketing experience? *"), h("div", {
    className: "seg",
    role: "radiogroup",
    "aria-labelledby": "d-exp-label"
  }, [["yes", "Yes"], ["no", "No"]].map(([k, t]) => h("button", {
    type: "button",
    key: k,
    role: "radio",
    "aria-checked": f.hasExp === k,
    className: f.hasExp === k ? "on" : "",
    onClick: () => {
      set("hasExp", k);
      setErrors(er => ({
        ...er,
        hasExperience: undefined,
        experience: k === "no" ? undefined : er.experience
      }));
    }
  }, t))), errors.hasExperience && h("span", {
    className: "errmsg"
  }, errors.hasExperience)), f.hasExp === "yes" && area("experience", "Describe your sales or marketing experience *", "chart", {
    maxLength: 1500,
    autoFocus: true,
    placeholder: "Where you worked, for how long, and what you sold"
  }), sec("CV & photo", "Upload a CV, or write a brief introduction instead"), h(Field, {
    id: "d-cv",
    label: "Updated CV (PDF or Word)",
    icon: "file",
    full: true,
    error: errors.cv
  }, h("input", {
    id: "d-cv",
    name: "cv",
    type: "file",
    accept: ".pdf,.doc,.docx,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    onChange: pick("cv", setCv),
    "aria-invalid": !!errors.cv
  })), area("intro", cv ? "Brief personal introduction (optional)" : "Brief personal introduction" + " (required if no CV)", "pen", {
    maxLength: 1500,
    placeholder: "Tell us about yourself, your area and why you want to be a distributor"
  }), h(Field, {
    id: "d-photo",
    label: "Recent passport-size photograph *",
    icon: "camera",
    full: true,
    error: errors.photo
  }, h("input", {
    id: "d-photo",
    name: "photo",
    type: "file",
    accept: "image/jpeg,image/png,image/webp",
    onChange: pick("photo", setPhoto),
    "aria-invalid": !!errors.photo
  })), photoUrl && h("div", {
    className: "dp-photo full"
  }, h("img", {
    src: photoUrl,
    alt: "Selected photo"
  }), h("span", null, photo && photo.name)), sec("Consent"), consent("consentInterview", "I agree to attend the personal meeting and training."), consent("consentTarget", "I agree to fulfil the monthly sales target of at least " + DIST.target + " new subscriptions."), h("p", {
    className: "dp-small full"
  }, "The company may request identity and address proof during final verification. Submitting an application does not guarantee distributorship."), h("div", {
    className: "field full"
  }, h("button", {
    className: "btn",
    type: "submit",
    disabled: busy,
    style: {
      justifySelf: "start",
      width: "fit-content"
    }
  }, busy ? "Submitting… " : "Submit application ", h(Icon, {
    n: "send",
    className: "mv"
  })), Object.keys(errors).some(k => errors[k]) && h("span", {
    className: "errmsg"
  }, "Please fix the highlighted fields above."), failMsg && !Object.keys(errors).some(k => errors[k]) && h("div", {
    className: "formmsg err",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), h("span", null, failMsg))));
}
function QuotePopup({
  plan,
  setPlan
}) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    // TEMPORARILY OFF (Nov 2026): the enquiry form no longer opens by itself — the brand film pops up
    // instead (see FILM_POPUP). The form itself is kept; "Request a Quote" buttons go to the #quote page
    // as before. To bring the automatic form back, remove the /* */ below, delete "const t = null;"
    // and set FILM_POPUP to false.
    /*
    let shown = false;
    try {
      shown = sessionStorage.getItem("rdg-quote-shown") === "1";
    } catch (e) {}
    const t = shown ? null : setTimeout(() => {
      setOpen(true);
      try {
        sessionStorage.setItem("rdg-quote-shown", "1");
      } catch (e) {}
    }, 1800);
    */
    const t = null;
    const o = () => setOpen(true);
    window.addEventListener("openquote", o);
    return () => {
      clearTimeout(t);
      window.removeEventListener("openquote", o);
    };
  }, []);
  useEffect(() => {
    if (!open) return;
    const k = e => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", k);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = "";
    };
  }, [open]);
  if (!open) return null;
  return /*#__PURE__*/React.createElement("div", {
    className: "qmodal",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "qtitle",
    onClick: e => e.target === e.currentTarget && setOpen(false)
  }, /*#__PURE__*/React.createElement("div", {
    className: "qbox"
  }, /*#__PURE__*/React.createElement("div", {
    className: "qhead"
  }, /*#__PURE__*/React.createElement("div", {
    className: "qhead-txt"
  }, /*#__PURE__*/React.createElement("h3", {
    id: "qtitle"
  }, "Your CCTV is recording. ", /*#__PURE__*/React.createElement("span", null, "But ", /*#__PURE__*/React.createElement("span", {
    className: "wh"
  }, "wh"), /*#__PURE__*/React.createElement(EyeO, null), " is watching?")), /*#__PURE__*/React.createElement("p", null, "Tell us about your property and we'll call you back with a monitoring plan from \u20B9" + inr(RATE) + " per camera / month."), /*#__PURE__*/React.createElement("a", {
    className: "qcall",
    href: BIZ.tel
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "phone"
  }), "Prefer to talk? Call ", /*#__PURE__*/React.createElement("b", null, BIZ.phone))), /*#__PURE__*/React.createElement("button", {
    className: "qclose",
    onClick: () => setOpen(false),
    "aria-label": "Close enquiry form",
    autoFocus: true
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "x"
  }))), /*#__PURE__*/React.createElement("div", {
    className: "qbody"
  }, /*#__PURE__*/React.createElement(QuoteForm, {
    plan: plan,
    setPlan: setPlan,
    px: "q-"
  }))));
}
// Streaming (HLS) player for long films stored in S3 behind CloudFront.
// hls.js is loaded only when someone presses play; iPhones/iPads play HLS natively.
const HLS_JS = {
  src: "https://cdnjs.cloudflare.com/ajax/libs/hls.js/1.5.20/hls.light.min.js",
  integrity: "sha384-GMRZjjumhWPywgLYrubnh5qVhHY0BpD+pxIL57uwAenrOEYDLZ/z+8s/rFIjS+yO"
};
let hlsLoading = null;
function loadHls() {
  if (window.Hls) return Promise.resolve(window.Hls);
  if (!hlsLoading) hlsLoading = new Promise((ok, fail) => {
    const sc = document.createElement("script");
    sc.src = HLS_JS.src;
    sc.integrity = HLS_JS.integrity;
    sc.crossOrigin = "anonymous";
    sc.async = true;
    sc.onload = () => window.Hls ? ok(window.Hls) : fail(new Error("hls.js missing"));
    sc.onerror = () => {
      hlsLoading = null;
      fail(new Error("hls.js failed to load"));
    };
    document.head.appendChild(sc);
  });
  return hlsLoading;
}
function StreamVideo({
  src,
  fallback,
  poster
}) {
  const ref = useRef(null);
  const [failed, setFailed] = useState(false);
  const [muted, setMuted] = useState(false);
  useEffect(() => {
    const v = ref.current;
    if (!v) return;
    let hls = null,
      gone = false;
    const native = v.canPlayType("application/vnd.apple.mpegurl");
    // Browsers refuse sound until the visitor has clicked something (e.g. when the film pops up
    // by itself): then play muted and offer "Tap for sound".
    const start = () => {
      const p = v.play();
      if (p && p.catch) p.catch(() => {
        if (gone) return;
        v.muted = true;
        setMuted(true);
        const q = v.play();
        if (q && q.catch) q.catch(() => {});
      });
    };
    const onVol = () => !v.muted && setMuted(false);
    v.addEventListener("volumechange", onVol);
    const useFallback = () => {
      if (gone) return;
      if (fallback) {
        v.src = fallback;
        start();
      } else setFailed(true);
    };
    if (native && !window.MediaSource) {
      v.src = src; // iPhone / iPad
      start();
    } else {
      loadHls().then(Hls => {
        if (gone) return;
        if (!Hls.isSupported()) {
          if (native) {
            v.src = src;
            start();
          } else useFallback();
          return;
        }
        hls = new Hls({
          capLevelToPlayerSize: true,
          startLevel: -1
        });
        hls.on(Hls.Events.MANIFEST_PARSED, start);
        hls.on(Hls.Events.ERROR, (_e, d) => {
          if (!d.fatal) return;
          if (d.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();else {
            hls.destroy();
            hls = null;
            useFallback();
          }
        });
        hls.loadSource(src);
        hls.attachMedia(v);
      }).catch(() => {
        if (native) {
          v.src = src;
          start();
        } else useFallback();
      });
    }
    return () => {
      gone = true;
      v.removeEventListener("volumechange", onVol);
      if (hls) hls.destroy();
    };
  }, [src, fallback]);
  if (failed) return /*#__PURE__*/React.createElement("div", {
    className: "vloading"
  }, "Sorry, the video could not be played. Please try again later.");
  const unmute = () => {
    const v = ref.current;
    if (!v) return;
    v.muted = false;
    if (v.volume === 0) v.volume = 1;
    setMuted(false);
    const p = v.play();
    if (p && p.catch) p.catch(() => {});
  };
  return /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("video", {
    ref: ref,
    poster: poster,
    controls: true,
    playsInline: true
  }), muted && /*#__PURE__*/React.createElement("button", {
    className: "vunmute",
    onClick: unmute
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "sound"
  }), "Tap for sound"));
}
function VideoModal({
  slide,
  onClose,
  onPick
}) {
  useEffect(() => {
    if (!slide) return;
    const k = e => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") onPick(1);
      if (e.key === "ArrowLeft") onPick(-1);
    };
    document.addEventListener("keydown", k);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = "";
    };
  }, [slide]);
  if (!slide) return null;
  const id = ytId(slide.video);
  const idx = PROMO.indexOf(slide);
  const src = `https://www.youtube-nocookie.com/embed/${id}?autoplay=1&rel=0&modestbranding=1&playsinline=1`;
  return /*#__PURE__*/React.createElement("div", {
    className: "vmodal" + (PROMO.length < 2 ? " single" : ""),
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "vtitle",
    onClick: e => e.target === e.currentTarget && onClose()
  }, /*#__PURE__*/React.createElement("div", {
    className: "vbox"
  }, /*#__PURE__*/React.createElement("div", {
    className: "vhead"
  }, /*#__PURE__*/React.createElement("div", {
    className: "vhead-txt"
  }, /*#__PURE__*/React.createElement("span", {
    className: "vkick"
  }, /*#__PURE__*/React.createElement("i", {
    className: "rdot"
  }), "NOW PLAYING \xB7 ", pad(idx + 1), " / ", pad(PROMO.length)), /*#__PURE__*/React.createElement("h3", {
    id: "vtitle"
  }, slide.title)), /*#__PURE__*/React.createElement("button", {
    className: "vclose",
    onClick: onClose,
    "aria-label": "Close video",
    autoFocus: true
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "x"
  }))), /*#__PURE__*/React.createElement("div", {
    className: "vplayer"
  }, /*#__PURE__*/React.createElement("div", {
    className: "vloading"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "loader",
    className: "spin"
  }), "Loading video\u2026"), slide.stream ? /*#__PURE__*/React.createElement(StreamVideo, {
    key: slide.stream,
    src: slide.stream,
    fallback: slide.file,
    poster: slide.poster
  }) : slide.file ? /*#__PURE__*/React.createElement("video", {
    key: slide.file,
    src: slide.file,
    poster: slide.poster,
    controls: true,
    autoPlay: true,
    playsInline: true
  }) : /*#__PURE__*/React.createElement("iframe", {
    key: id,
    src: src,
    title: slide.title,
    allow: "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share",
    referrerPolicy: "strict-origin-when-cross-origin",
    allowFullScreen: true
  })), /*#__PURE__*/React.createElement("div", {
    className: "vfoot"
  }, /*#__PURE__*/React.createElement("div", {
    className: "vnav"
  }, /*#__PURE__*/React.createElement("button", {
    onClick: () => onPick(-1),
    "aria-label": "Previous video"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  }), "Prev"), /*#__PURE__*/React.createElement("button", {
    onClick: () => onPick(1),
    "aria-label": "Next video"
  }, "Next", /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }))), !slide.file && !slide.stream && /*#__PURE__*/React.createElement("a", {
    className: "vyt",
    href: "https://www.youtube.com/watch?v=" + id,
    target: "_blank",
    rel: "noopener"
  }, "Video not playing? Open on YouTube ", /*#__PURE__*/React.createElement(Icon, {
    n: "ext"
  })))));
}
/* ---------- Refund request (footer link and rule 8): mobile → email code → details → bank account ---------- */
const REFUND = SITE.refund || {
  minMonths: 5,
  percent: 60
};
const openRefund = () => window.dispatchEvent(new Event("rdg-refund"));
function RefundDialog({
  onClose
}) {
  const h = React.createElement;
  const [k0] = useState(() => keptSteps("rdg-keep-refund"));
  const stepAt = useRef(k0.stepAt || 0);
  const [step, setStep] = useState(k0.step || "phone"); // phone → code → form → done
  const [phone, setPhone] = useState(k0.phone || "");
  const [code, setCode] = useState("");
  const [masked, setMasked] = useState(k0.masked || "");
  const [subs, setSubs] = useState(k0.subs || []);
  const [subId, setSubId] = useState(k0.subId || null);
  const [b, setB] = useState(() => keptFields({
    holder: "",
    account: "",
    account2: "",
    ifsc: "",
    bank: "",
    branch: "",
    branchCode: "",
    reason: ""
  }, k0.b));
  const [agree, setAgree] = useState(!!k0.agree);
  const [errors, setErrors] = useState({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  useEffect(() => {
    const k = e => e.key === "Escape" && onClose();
    document.addEventListener("keydown", k);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", k);
      document.body.style.overflow = "";
    };
  }, []);
  useEffect(() => {
    // kept until sent — but never the bank account number
    if (step === "done") {
      dropDraft("rdg-keep-refund");
      dropDraft("rdg-keep-refund-open");
    } else if (phone) {
      const {
        account,
        account2,
        ...rest
      } = b;
      saveDraft("rdg-keep-refund", {
        step,
        stepAt: stepAt.current,
        phone,
        masked,
        subs,
        subId,
        b: rest,
        agree
      });
    } else dropDraft("rdg-keep-refund");
  }, [step, phone, masked, subs, subId, b, agree, busy]);
  const sub = subs.find(s => s.id === subId) || null;
  const call = (url, data, ok) => {
    setBusy(true);
    setMsg("");
    setErrors({});
    postForm(url, data).then(res => {
      setBusy(false);
      ok(res);
    }).catch(err => {
      setBusy(false);
      setErrors(err.errors || {});
      setMsg(err.message);
    });
  };
  const sendCode = e => {
    e && e.preventDefault();
    if (phone.replace(/\D/g, "").length < 10) {
      setErrors({
        phone: "Enter the 10-digit mobile number of your Subscription form."
      });
      return;
    }
    call(SITE.api.refundCode, {
      phone
    }, res => {
      stepAt.current = Date.now();
      setMasked(res.email);
      setCode("");
      setStep("code");
    });
  };
  const verify = e => {
    e.preventDefault();
    call(SITE.api.refundVerify, {
      phone,
      code
    }, res => {
      stepAt.current = Date.now();
      setSubs(res.subs || []);
      const first = (res.subs || []).find(s => s.canRequest) || (res.subs || [])[0];
      setSubId(first ? first.id : null);
      setStep("form");
    });
  };
  const submit = e => {
    e.preventDefault();
    const er = {};
    if (b.holder.trim().length < 3) er.holder = "Enter the account holder's name as in the bank.";
    if (!/^\d{9,18}$/.test(b.account.replace(/[\s-]/g, ""))) er.account = "Enter the account number (9–18 digits).";else if (b.account.replace(/[\s-]/g, "") !== b.account2.replace(/[\s-]/g, "")) er.account2 = "The two account numbers do not match.";
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(b.ifsc.trim().toUpperCase())) er.ifsc = "Enter the 11-character IFSC code, e.g. SBIN0001234.";
    if (b.bank.trim().length < 2) er.bank = "Enter the bank name.";
    if (b.branch.trim().length < 2) er.branch = "Enter the branch name.";
    if (!agree) er.agree = "Tick the box to agree to the refund terms.";
    if (Object.keys(er).length) {
      setErrors(er);
      setMsg("Please fix the highlighted fields.");
      return;
    }
    call(SITE.api.refundSubmit, {
      ...b,
      sub: subId,
      agree: agree ? "1" : ""
    }, res => {
      setDone(res);
      setStep("done");
    });
  };
  const setF = k => e => setB(p => ({
    ...p,
    [k]: k === "ifsc" ? e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 11) : k.startsWith("account") ? e.target.value.replace(/[^\d]/g, "").slice(0, 18) : e.target.value
  }));
  const inp = (k, label, icon, props = {}, full = false) => h(Field, {
    id: "rf-" + k,
    label,
    icon,
    full,
    error: errors[k]
  }, h("input", {
    id: "rf-" + k,
    type: "text",
    value: b[k],
    onChange: setF(k),
    "aria-invalid": !!errors[k],
    ...props
  }));
  const row = (label, value) => value ? h("div", null, h("small", null, label), h("b", null, value)) : null;
  return ReactDOM.createPortal(h("div", {
    className: "qmodal",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "rf-title",
    onClick: e => e.target === e.currentTarget && onClose()
  }, h("div", {
    className: "qbox rfbox"
  }, h("div", {
    className: "qhead"
  }, h("div", {
    className: "qhead-txt"
  }, h("div", {
    className: "kicker",
    style: {
      color: "#9fd8ff"
    }
  }, "Clients"), h("h3", {
    id: "rf-title"
  }, "Request a refund"), h("p", null, "Leaving after at least ", REFUND.minMonths, " months? Get up to ", REFUND.percent, "% of your asset payment back, depending on the terms and conditions.")), h("button", {
    className: "qclose",
    onClick: onClose,
    "aria-label": "Close refund request",
    autoFocus: true
  }, h(Icon, {
    n: "x"
  }))), h("div", {
    className: "qbody rfbody"
  }, h("ol", {
    className: "rfsteps",
    "aria-label": "Steps"
  }, [["phone", "Mobile"], ["code", "Email code"], ["form", "Bank details"], ["done", "Sent"]].map(([k, l], i) => h("li", {
    key: k,
    className: step === k ? "on" : ["phone", "code", "form", "done"].indexOf(step) > i ? "done" : ""
  }, h("b", null, i + 1), l))), step === "phone" && h("form", {
    className: "subform",
    onSubmit: sendCode,
    noValidate: true
  }, h(Field, {
    id: "rf-phone",
    label: "Mobile number of your Subscription form *",
    icon: "phone",
    full: true,
    error: errors.phone
  }, h("input", {
    id: "rf-phone",
    type: "tel",
    inputMode: "tel",
    autoComplete: "tel",
    maxLength: 16,
    value: phone,
    placeholder: "10-digit mobile number",
    onChange: e => setPhone(e.target.value.replace(/[^\d+\s]/g, "")),
    "aria-invalid": !!errors.phone
  })), h("p", {
    className: "fhint full"
  }, "We email a 6-digit code to the email address of your Subscription form. Your details are shown only after you enter it."), h("div", {
    className: "field full"
  }, h("button", {
    className: "btn",
    type: "submit",
    disabled: busy
  }, busy ? "Sending…" : "Send code ", h(Icon, {
    n: "send",
    className: "mv"
  })))), step === "code" && h("form", {
    className: "subform",
    onSubmit: verify,
    noValidate: true
  }, h("p", {
    className: "qsummary full"
  }, h(Icon, {
    n: "mail"
  }), h("span", null, "We sent a code to ", h("b", null, masked), ". It works for 10 minutes.")), h(Field, {
    id: "rf-code",
    label: "6-digit code *",
    icon: "key",
    full: true,
    error: errors.code
  }, h("input", {
    id: "rf-code",
    type: "text",
    inputMode: "numeric",
    autoComplete: "one-time-code",
    maxLength: 6,
    value: code,
    placeholder: "••••••",
    onChange: e => setCode(e.target.value.replace(/\D/g, "").slice(0, 6)),
    "aria-invalid": !!errors.code
  })), h("div", {
    className: "field full rfrow"
  }, h("button", {
    className: "btn",
    type: "submit",
    disabled: busy || code.length !== 6
  }, busy ? "Checking…" : "Confirm ", h(Icon, {
    n: "check",
    className: "mv"
  })), h("button", {
    className: "btn ghost",
    type: "button",
    onClick: () => {
      setStep("phone");
      setErrors({});
      setMsg("");
    }
  }, "Change number"), h("button", {
    className: "btn ghost",
    type: "button",
    onClick: sendCode,
    disabled: busy
  }, "Send a new code"))), step === "form" && h("form", {
    className: "subform",
    onSubmit: submit,
    noValidate: true
  }, subs.length > 1 && h(Field, {
    id: "rf-sub",
    label: "Subscription *",
    icon: "file",
    full: true,
    error: errors.sub
  }, h("select", {
    id: "rf-sub",
    value: subId || "",
    onChange: e => setSubId(parseInt(e.target.value, 10))
  }, subs.map(s => h("option", {
    key: s.id,
    value: s.id
  }, "#", s.id, " · ", s.address.split(",")[0], " · ", s.plan)))), sub && h("div", {
    className: "rfinfo full"
  }, row("Name", sub.name), row("Email", sub.email), row("Emergency contact number", sub.emergency), row("Type of asset", sub.assetType), row("Equipment", sub.asset), row("Property address", sub.address), row("Last subscription payment", "₹" + inr(sub.subPaid) + (sub.subPaidOn ? " · " + sub.subPaidOn : "")), row("Asset payment", "₹" + inr(sub.assetPaid) + (sub.assetPaidOn ? " · " + sub.assetPaidOn : "")), row("Live since", sub.liveSince), sub.canRequest && h("div", {
    className: "rfmax"
  }, h("small", null, "Refund up to (", sub.percent, "% of the asset payment)"), h("b", null, "₹" + inr(sub.maxRefund)))), sub && !sub.canRequest && h("div", {
    className: "formmsg err full",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), " ", sub.why), sub && sub.canRequest && h(React.Fragment, null, h("div", {
    className: "fgroup full"
  }, h(Icon, {
    n: "bank"
  }), "Bank account for the refund"), inp("holder", "Account holder name *", "user", {
    autoComplete: "name",
    maxLength: 100,
    placeholder: "As in the bank"
  }, true), inp("account", "Account number *", "card", {
    inputMode: "numeric",
    autoComplete: "off",
    placeholder: "9–18 digits"
  }), inp("account2", "Account number again *", "card", {
    inputMode: "numeric",
    autoComplete: "off",
    placeholder: "Type it again",
    onPaste: e => e.preventDefault()
  }), inp("ifsc", "IFSC code *", "key", {
    autoComplete: "off",
    autoCapitalize: "characters",
    placeholder: "e.g. SBIN0001234"
  }), inp("bank", "Bank name *", "bank", {
    maxLength: 100,
    placeholder: "e.g. State Bank of India"
  }), inp("branch", "Branch name *", "map", {
    maxLength: 100,
    placeholder: "e.g. Baguiati"
  }), inp("branchCode", "Branch code (optional)", "list", {
    maxLength: 20,
    placeholder: "If you know it"
  }), h(Field, {
    id: "rf-reason",
    label: "Reason for leaving (optional)",
    icon: "pen",
    full: true
  }, h("input", {
    id: "rf-reason",
    type: "text",
    maxLength: 500,
    value: b.reason,
    onChange: setF("reason"),
    placeholder: "Tell us why you are leaving"
  })), h("div", {
    className: "field full" + (errors.agree ? " err" : "")
  }, h("label", {
    className: "jdecl rfagree"
  }, h("input", {
    type: "checkbox",
    checked: agree,
    onChange: e => setAgree(e.target.checked)
  }), h("span", null, "I want to leave the subscription and I agree to the refund terms: up to ", REFUND.percent, "% of my asset payment, at least ", REFUND.minMonths, " months after going live, subject to the terms and conditions (Rule 8) and a check of the equipment.")), errors.agree && h("span", {
    className: "errmsg"
  }, errors.agree)), h("div", {
    className: "field full"
  }, h("button", {
    className: "btn",
    type: "submit",
    disabled: busy
  }, busy ? "Sending…" : "Request refund ", h(Icon, {
    n: "send",
    className: "mv"
  }))))), step === "done" && done && h("div", {
    className: "rfdone"
  }, h("span", {
    className: "rfok"
  }, h(Icon, {
    n: "check"
  })), h("h4", null, "Refund request #", done.id, " sent"), h("p", null, "We emailed you a copy. Our team checks it and emails you the decision; an approved refund (up to ₹", inr(done.maxRefund), ") is paid to the bank account you gave."), h("button", {
    className: "btn",
    type: "button",
    onClick: onClose
  }, "Close")), msg && step !== "done" && h("div", {
    className: "formmsg err",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), " ", msg)))), document.body);
}
function Footer() {
  const [refund, setRefund] = useKeptOpen("rdg-keep-refund-open");
  useEffect(() => {
    const o = () => setRefund(true);
    window.addEventListener("rdg-refund", o);
    if (/[?&]refund=1\b/.test(location.search)) setRefund(true);
    return () => window.removeEventListener("rdg-refund", o);
  }, []);
  return /*#__PURE__*/React.createElement("footer", {
    className: "footer wrap"
  }, refund && /*#__PURE__*/React.createElement(RefundDialog, {
    onClose: () => setRefund(false)
  }), /*#__PURE__*/React.createElement("svg", {
    className: "fwave",
    viewBox: "0 0 1440 70",
    preserveAspectRatio: "none",
    "aria-hidden": "true"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M0 0H1440V22C1180 64 900 6 620 30S180 58 0 26Z",
    fill: "var(--bg)"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 26C180 58 340 54 620 30S1180 64 1440 22",
    fill: "none",
    stroke: "#38b6ff",
    strokeWidth: "4"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M0 40C220 66 420 56 700 40S1200 70 1440 36",
    fill: "none",
    stroke: "#7fd0ff",
    strokeWidth: "2",
    opacity: ".6"
  })), /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement("div", {
    className: "footer-grid"
  }, /*#__PURE__*/React.createElement("div", {
    className: "fbrand"
  }, /*#__PURE__*/React.createElement("a", {
    className: "flogo",
    href: "#home",
    "aria-label": "RedEye Digi Guard home"
  }, /*#__PURE__*/React.createElement("img", {
    src: LOGO_FULL,
    alt: "RedEye Digi Guard",
    width: "480",
    height: "358"
  }))), /*#__PURE__*/React.createElement("p", {
    className: "fabout"
  }, "Overnight CCTV surveillance and security monitoring designed to give property owners better visibility after hours."), /*#__PURE__*/React.createElement("div", {
    className: "links fexplore"
  }, /*#__PURE__*/React.createElement("h3", null, "Explore"), /*#__PURE__*/React.createElement("a", {
    href: "/services/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Our Services"), /*#__PURE__*/React.createElement("a", {
    href: navHref("how")
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "How It Works"), SECTORS.length > 0 && /*#__PURE__*/React.createElement("a", {
    href: "/sectors/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Sectors We Protect"), /*#__PURE__*/React.createElement("a", {
    href: "/plans/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Plans & Pricing"), /*#__PURE__*/React.createElement("a", {
    href: "/subscribe/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Subscribe Online")), /*#__PURE__*/React.createElement("div", {
    className: "links fsupport"
  }, /*#__PURE__*/React.createElement("h3", null, "Support"), /*#__PURE__*/React.createElement("a", {
    href: "/contact/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Contact Us"), /*#__PURE__*/React.createElement("a", {
    href: "/careers/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Careers"), /*#__PURE__*/React.createElement("a", {
    href: "/distributor/"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Become a Distributor"), /*#__PURE__*/React.createElement("a", {
    href: "?refund=1",
    onClick: e => {
      e.preventDefault();
      openRefund();
    }
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Request a Refund"), /*#__PURE__*/React.createElement("a", {
    href: BIZ.tel,
    className: "fcontact"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "phone"
  }), BIZ.phone), /*#__PURE__*/React.createElement("a", {
    href: BIZ.mail,
    className: "fcontact"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "mail"
  }), BIZ.email)), /*#__PURE__*/React.createElement("div", {
    className: "links fhours"
  }, /*#__PURE__*/React.createElement("h3", null, "Service Hours"), /*#__PURE__*/React.createElement("p", null, "11:00 PM \u2013 6:00 AM IST", /*#__PURE__*/React.createElement("br", null), "As specified in the signed contract"), /*#__PURE__*/React.createElement("a", {
    href: "/privacy-policy/",
    className: "fprivacy"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), "Privacy Policy"), POLICY_LINKS.map(([href, label]) => /*#__PURE__*/React.createElement("a", {
    key: href,
    href: href,
    className: "fprivacy"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevR"
  }), label))), /*#__PURE__*/React.createElement("p", {
    className: "faddr"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "map"
  }), /*#__PURE__*/React.createElement("span", null, /*#__PURE__*/React.createElement("b", null, BIZ.legal), /*#__PURE__*/React.createElement("br", null), BIZ.addr1, ", ", BIZ.addr2, ",", /*#__PURE__*/React.createElement("br", null), BIZ.addr3))), /*#__PURE__*/React.createElement("div", {
    className: "copyright"
  }, /*#__PURE__*/React.createElement("span", null, "\xA9 ", new Date().getFullYear(), " ", BIZ.legal, ". All rights reserved."), /*#__PURE__*/React.createElement("span", null, "Remote monitoring supports security; it does not guarantee prevention of incidents."), /*#__PURE__*/React.createElement("span", {
    className: "flogins"
  }, /*#__PURE__*/React.createElement("a", {
    className: "fstaff",
    href: "/client/login/",
    rel: "nofollow"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "user"
  }), "Client login"), /*#__PURE__*/React.createElement("a", {
    className: "fstaff",
    href: "/erp/login/",
    rel: "nofollow"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "lock"
  }), "Staff login")))));
}

/* ---------- Request a Quote page (#quote): subscription form ---------- */
const PROPERTY_TYPES = ["Residential Apartment", "Independent House / Bungalow", "Educational Institute", "Construction Site", "Retail Shop", "Jewellery / Electronics / Mobile Shop", "Supermarket / General Retail", "Industrial / Factory", "Warehouse / Godown", "Office", "Parking Area", "Hospital / Clinic", "Religious Centre", "Bank / Financial Institution", "Car & Bike Showroom", "Restaurant", "Other"];
const ASSET_TYPES = [["A", "Type A", "Wired IP system", KIT.length ? KIT.map(r => r.item) : ["IP Camera", "PoE Switch", "External Speaker", "Wire"]]];
const PAY_TYPES = ["Cash", "UPI", "Bank Transfer"];
// Executive codes: Admin › Employees (only active employees are listed)
const EXEC_CODES = SITE.executives;
const NO_EXEC = "No executive (applied online)";
const DELIVERY_SLOTS = ["9:00 AM \u2013 12:00 PM", "12:00 PM \u2013 3:00 PM", "3:00 PM \u2013 6:00 PM", "6:00 PM \u2013 8:00 PM"];
const DELIVERY_GAP = 15; // delivery must be at least this many days after the date of purchase
const isoDay = d => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const addDays = (iso, n) => {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + n);
  return isoDay(d);
};
const niceDate = iso => iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric"
}) : "";
/* Subscription form, in steps: new client or renewal → details → subscription payment (UPI QR) → asset cost
   (cheque / cash) → delivery → who helped you. Everything is sent once, at the end (one record, checked again on
   the server). */
const ASSET_PAY = ["Cheque", "Cash"];
const UPI_ON = !!SITE.upi;
const DIST_CODES = SITE.distributors || [];
const REFERRALS = [["fme", "Field Marketing Executive", "user"], ["distributor", "Distributor", "star"], ["online", "No one — I applied online", "eye"]];
const SUB_STEPS = [["details", "Your details", "user"], ["pay", "Subscription payment", "card"], ["asset", "Asset cost payment", "camera"], ["delivery", "Delivery", "send"], ["referral", "Executive code", "star"]];
const STEP_FIELDS = {
  details: ["name", "phone", "email", "emergency", "addr1", "addr2", "landmark", "district", "pincode", "postOffice", "police", "fire", "property", "asset"],
  pay: ["planKey", "cams", "payType", "payDate", "txn", "utr", "file", "paidUpi", "upiRef", "payOrder"],
  asset: ["kit", "assetPayType", "assetPayDate", "chequeNo", "chequeBank", "assetFile"],
  delivery: ["delDate", "delTime"],
  referral: ["referral", "exec"]
};
const stepOfField = k => Math.max(0, SUB_STEPS.findIndex(([s]) => (STEP_FIELDS[s] || []).includes(k)));
const firstError = er => Object.keys(er).filter(k => er[k]);
const mmss = s => Math.floor(s / 60) + ":" + pad(s % 60);
const scrollToErr = root => setTimeout(() => {
  const bad = root && root.querySelector(".field.err:not([hidden]), .upi-box.err");
  if (bad) {
    bad.scrollIntoView({
      behavior: "smooth",
      block: "center"
    });
    const inp = bad.querySelector("input,select,textarea,button");
    if (inp) inp.focus({
      preventScroll: true
    });
  }
}, 30);

/* Opening the payment straight in a UPI app on the phone. Android: an intent for that app's package (if it is not
   installed, the Play Store opens); "Other UPI app" uses the plain upi:// link, so Android shows its app chooser.
   iPhone: each app's own link. On a computer only the QR is shown (scan it with the phone). */
const UPI_APPS = [
// [name, Android package, iPhone link prefix ("" = upi://)]
["Google Pay", "com.google.android.apps.nbu.paisa.user", "gpay://upi/"], ["PhonePe", "com.phonepe.app", "phonepe://"], ["Paytm", "net.one97.paytm", "paytmmp://"], ["super.money", "money.super.payments", ""], ["BHIM", "in.org.npci.upiapp", ""]];
const UA = typeof navigator === "undefined" ? "" : navigator.userAgent || "";
const IS_ANDROID = /Android/i.test(UA);
const IS_IOS = /iPhone|iPad|iPod/i.test(UA) || typeof navigator !== "undefined" && navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
const upiAppLink = (uri, app) => {
  const q = uri.slice(uri.indexOf("?"));
  if (IS_ANDROID) return "intent://pay" + q + "#Intent;scheme=upi;package=" + app[1] + ";end";
  if (IS_IOS && app[2]) return app[2] + "pay" + q;
  return uri;
};

/* The dynamic UPI QR: the server works out the amount and gives this browser a reference; "I have paid" opens
   SITE.upiWait seconds (2 minutes) after the QR is shown. */
function UpiBox({
  params,
  ready,
  missing,
  onChange,
  error,
  idp
}) {
  const h = React.createElement;
  const [qr, setQr] = useState(null);
  const [left, setLeft] = useState(0);
  const [paid, setPaid] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const key = JSON.stringify(params);
  const first = useRef(true);
  useEffect(() => {
    // the plan or camera count changed: the old QR is for another amount
    if (first.current) {
      first.current = false;
      return;
    }
    setQr(null);
    setPaid(false);
    setMsg("");
    onChange({
      ref: "",
      paid: false
    });
  }, [key]);
  useEffect(() => {
    if (!qr) return undefined;
    const end = qr.shownAt + qr.wait * 1000;
    const tick = () => setLeft(Math.max(0, Math.ceil((end - Date.now()) / 1000)));
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [qr]);
  const show = () => {
    setBusy(true);
    setMsg("");
    postForm(SITE.api.upiQr, params).then(res => {
      setBusy(false);
      setPaid(false);
      setQr({
        ...res,
        shownAt: Date.now()
      });
      onChange({
        ref: res.ref,
        paid: false
      });
    }).catch(err => {
      setBusy(false);
      setMsg(Object.values(err.errors || {}).filter(Boolean)[0] || err.message);
    });
  };
  const tick = e => {
    setPaid(e.target.checked);
    onChange({
      ref: qr.ref,
      paid: e.target.checked
    });
  };
  return h("div", {
    className: "upi-box full" + (error ? " err" : "")
  }, !qr ? h("div", {
    className: "upi-start"
  }, h("span", {
    className: "upi-ic"
  }, h(Icon, {
    n: "scan"
  })), h("div", null, h("b", null, "Pay with UPI"), h("p", null, missing || "Show the QR and pay with any UPI app — Google Pay, PhonePe, Paytm, BHIM or your bank's app. The amount is filled in for you.")), h("button", {
    type: "button",
    className: "btn",
    disabled: !ready || busy,
    onClick: show
  }, busy ? "Making the QR…" : "Show the UPI QR")) : h("div", {
    className: "upi-grid"
  }, h("img", {
    className: "upi-qr",
    src: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(qr.svg),
    alt: "UPI QR code to pay ₹" + inr(qr.amount) + " to " + qr.payee,
    width: 220,
    height: 220
  }), h("div", {
    className: "upi-info"
  }, h("div", {
    className: "upi-amt"
  }, h("small", null, "Amount to pay"), h("b", null, "₹", inr(qr.amount))), h("dl", null, h("dt", null, "Pay to"), h("dd", null, qr.payee), h("dt", null, "UPI ID"), h("dd", null, qr.upi), h("dt", null, "Reference"), h("dd", null, qr.ref)), (IS_ANDROID || IS_IOS) && h("div", {
    className: "upi-apps",
    role: "group",
    "aria-label": "Pay with an app on this phone"
  }, h("small", null, "Pay on this phone with"), h("div", null, UPI_APPS.filter(a => IS_ANDROID || a[2]).map(a => h("a", {
    key: a[0],
    className: "btn ghost upi-app",
    href: upiAppLink(qr.uri, a)
  }, a[0])), h("a", {
    className: "btn ghost upi-app",
    href: qr.uri
  }, IS_ANDROID ? "Other UPI app (choose)" : "Other UPI app"))), h("div", {
    className: "upi-acts"
  }, h("button", {
    type: "button",
    className: "btn ghost",
    onClick: show,
    disabled: busy
  }, "New QR")), h("p", {
    className: "fhint"
  }, IS_ANDROID || IS_IOS ? "Tap your UPI app above, or scan the QR from another phone. Do not change the amount." : "Scan the QR with any UPI app on your phone — Google Pay, PhonePe, Paytm, super.money, BHIM or your bank's app. Do not change the amount."))), qr && h("label", {
    className: "upi-paid" + (left ? " wait" : " ready") + (paid ? " on" : ""),
    htmlFor: idp + "-paid"
  }, h("input", {
    id: idp + "-paid",
    type: "checkbox",
    checked: paid,
    disabled: left > 0,
    onChange: tick
  }), h("span", null, left > 0 ? h(React.Fragment, null, "I have paid via UPI ", h("small", null, "— opens in ", h("b", {
    className: "mono"
  }, mmss(left)), " (pay with the QR now)")) : h(React.Fragment, null, "I have paid ", h("b", null, "₹", inr(qr.amount)), " via UPI"))), msg && h("span", {
    className: "errmsg",
    role: "alert"
  }, msg), error && h("span", {
    className: "errmsg"
  }, error));
}
/* Online payment through HDFC Bank SmartGateway (SITE.gateway). The server works out the amount and opens an HDFC
   payment page; the client pays there (UPI apps, card, net banking) and comes back to /subscribe/?paid=<order>.
   What was typed in the form waits in this tab's sessionStorage meanwhile. The payment counts only when the server
   has confirmed it with HDFC itself (SITE.api.payStatus). */
const GW_ON = !!SITE.gateway;
const POLICY_LINKS = [["/terms-and-conditions/", "Terms & Conditions"], ["/refund-policy/", "Refund & Cancellation"], ["/delivery-policy/", "Delivery & Installation"]];
const PayTerms = () => React.createElement("p", {
  className: "fhint gw-terms"
}, "By paying you agree to our ", React.createElement("a", {
  href: "/terms-and-conditions/",
  target: "_blank",
  rel: "noopener"
}, "Terms & Conditions"), ", ", React.createElement("a", {
  href: "/refund-policy/",
  target: "_blank",
  rel: "noopener"
}, "Refund & Cancellation"), " and ", React.createElement("a", {
  href: "/delivery-policy/",
  target: "_blank",
  rel: "noopener"
}, "Delivery & Installation"), " policies.");
const GW_TEST = SITE.gateway === "simulator";
const PAY_BACK = (() => {
  try {
    const q = new URLSearchParams(location.search);
    const o = (q.get("paid") || "").replace(/[^A-Z0-9]/g, "");
    return o ? {
      order: o,
      kind: q.get("k") === "renewal" ? "renewal" : "new"
    } : null;
  } catch (e) {
    return null;
  }
})();
/* the bank's answer came back changed or unsigned: no receipt is shown (website/views_pay.py) */
const PAY_ERR = /[?&]payerr=1\b/.test(location.search);
const DRAFT_HOURS = 3;
const saveDraft = (key, data) => {
  try {
    sessionStorage.setItem(key, JSON.stringify({
      at: Date.now(),
      data
    }));
  } catch (e) {}
};
const loadDraft = (key, hours = DRAFT_HOURS) => {
  try {
    const d = JSON.parse(sessionStorage.getItem(key) || "null");
    return d && Date.now() - d.at < hours * 3600 * 1000 ? d.data : null;
  } catch (e) {
    return null;
  }
};
const dropDraft = key => {
  try {
    sessionStorage.removeItem(key);
  } catch (e) {}
};

/* Every form keeps what was typed in this tab until it is sent, so a reload does not empty it. Never kept: files
   (a browser cannot), email codes and bank account numbers. Gone when the tab is closed, or after 12 hours. */
const KEEP_HOURS = 12;
const RELOADED = (() => {
  try {
    return performance.getEntriesByType("navigation")[0].type === "reload";
  } catch (e) {
    return false;
  }
})();
/* the kept values of the fields this form still has */
const keptFields = (start, d) => {
  const n = {
    ...start
  };
  Object.keys(start).forEach(k => {
    if (d && typeof d[k] === typeof start[k]) n[k] = d[k];
  });
  return n;
};
const sameData = (a, b) => JSON.stringify(a) === JSON.stringify(b);
/* useState for a form's fields, kept under this key; the third value says that something was brought back */
function useKept(key, start) {
  const first = useRef(start);
  const [v, setV] = useState(() => keptFields(start, loadDraft(key, KEEP_HOURS)));
  const [back] = useState(() => !sameData(v, start));
  useEffect(() => {
    if (sameData(v, first.current)) dropDraft(key);else saveDraft(key, v);
  }, [v]);
  return [v, setV, back];
}
/* useState for one text (a chosen job, plan or client type) */
function useKeptText(key, start) {
  const [v, setV] = useState(() => start || String(loadDraft(key, KEEP_HOURS) || ""));
  useEffect(() => {
    if (v) saveDraft(key, v);else dropDraft(key);
  }, [v]);
  return [v, setV];
}
/* a form in a window: open again after a reload, not after coming back to the site */
function useKeptOpen(key) {
  const [on, setOn] = useState(() => RELOADED && loadDraft(key, KEEP_HOURS) === true);
  useEffect(() => {
    if (on) saveDraft(key, true);else dropDraft(key);
  }, [on]);
  return [on, setOn];
}
/* Renewal and refund: after a reload go on at the same step while the server still accepts it (the emailed code
   works for 10 minutes, a confirmed mobile number for 30), else start again with the mobile number filled in. */
const keptSteps = key => {
  const d = loadDraft(key, KEEP_HOURS);
  if (!d || typeof d !== "object") return {};
  const mins = (Date.now() - (d.stepAt || 0)) / 60000;
  const on = d.step === "code" ? mins < 9 : (d.step === "pay" || d.step === "form") && mins < 25 && (d.subs || []).length > 0;
  return on ? d : {
    ...d,
    step: "phone",
    subs: [],
    subId: null
  };
};
function KeptNote({
  files,
  onClear
}) {
  const h = React.createElement;
  const [on, setOn] = useState(true);
  return on ? h("div", {
    className: "kept-note",
    role: "status"
  }, h("span", null, "What you typed before is back.", files ? " Please choose your files again." : ""), h("button", {
    type: "button",
    className: "linkbtn",
    onClick: () => {
      setOn(false);
      onClear();
    }
  }, "Clear and start again")) : null;
}

/* the payment's status, asked again every 3 s while the bank has not settled it (about 2 minutes) */
function usePayStatus(order) {
  const [st, setSt] = useState(null);
  const [checking, setChecking] = useState(false);
  const [round, setRound] = useState(0);
  useEffect(() => {
    if (!order) {
      setSt(null);
      return undefined;
    }
    let stop = false,
      tries = 0,
      timer = null;
    const ask = () => {
      setChecking(true);
      fetch(SITE.api.payStatus + "?order=" + encodeURIComponent(order), {
        credentials: "same-origin",
        headers: {
          Accept: "application/json"
        }
      }).then(r => r.json()).then(j => {
        if (stop) return;
        if (!j.ok) {
          setSt({
            status: "failed",
            message: j.message || "This payment could not be found."
          });
          setChecking(false);
          return;
        }
        setSt(j);
        const settled = j.status === "paid" || j.status === "failed";
        if (!settled && ++tries < 40) timer = setTimeout(ask, 3000);else setChecking(false);
      }).catch(() => {
        if (stop) return;
        if (++tries < 40) timer = setTimeout(ask, 3000);else setChecking(false);
      });
    };
    ask();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [order, round]);
  return [st, checking, () => setRound(r => r + 1)];
}
function GatewayBox({
  params,
  amount,
  ready,
  missing,
  status,
  checking,
  onRecheck,
  onGo,
  error
}) {
  const h = React.createElement;
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const go = () => {
    setBusy(true);
    setMsg("");
    postForm(SITE.api.payStart, params).then(res => {
      onGo(res.order);
      location.assign(res.url);
    }).catch(err => {
      setBusy(false);
      setMsg(Object.values(err.errors || {}).filter(Boolean)[0] || err.message);
    });
  };
  const paid = status && status.status === "paid";
  const waiting = status && !paid && status.status !== "failed";
  const test = GW_TEST && h("p", {
    className: "fhint gw-test"
  }, "Test mode on this computer — no real money moves.");
  if (paid) {
    return h("div", {
      className: "gw-box full paid",
      role: "status"
    }, h("span", {
      className: "upi-ic"
    }, h(Icon, {
      n: "check"
    })), h("div", null, h("b", null, "Paid ₹", inr(status.amount), " online — confirmed by HDFC Bank"), h("p", null, status.paidAt, status.method ? " \xB7 " + status.method : "", status.ref ? " \xB7 Ref " + status.ref : "", " \xB7 Order ", status.order)), test);
  }
  return h("div", {
    className: "gw-box full" + (error ? " err" : "")
  }, h("div", {
    className: "upi-start"
  }, h("span", {
    className: "upi-ic"
  }, h(Icon, {
    n: waiting ? "clock" : "card"
  })), h("div", null, h("b", null, waiting ? "Checking your payment with the bank…" : "Pay securely online — HDFC Bank"), h("p", null, waiting ? "This takes a few seconds. If the bank is still processing it, check again in a minute — you will not be charged twice." : missing || "Google Pay, PhonePe, Paytm, BHIM or any UPI app, a debit / credit card or net banking. You go to HDFC Bank's secure payment page and come back here.")), waiting ? h("button", {
    type: "button",
    className: "btn ghost",
    disabled: checking,
    onClick: onRecheck
  }, checking ? "Checking…" : "Check again") : h("button", {
    type: "button",
    className: "btn",
    disabled: !ready || busy,
    onClick: go
  }, busy ? "Opening the bank page…" : "Pay ₹" + inr(amount) + " online")), status && status.status === "failed" && h("span", {
    className: "errmsg",
    role: "alert"
  }, "Payment not completed", status.message ? ": " + status.message : ".", !status.check && " You can try again — nothing was charged for this attempt."), msg && h("span", {
    className: "errmsg",
    role: "alert"
  }, msg), error && !(status && status.status === "failed") && h("span", {
    className: "errmsg"
  }, error), !waiting && h(PayTerms), test);
}
function GatewaySoon({
  amount,
  ready
}) {
  const h = React.createElement;
  const [asked, setAsked] = useState(false);
  return h("div", {
    className: "gw-box full"
  }, h("div", {
    className: "upi-start"
  }, h("span", {
    className: "upi-ic"
  }, h(Icon, {
    n: "card"
  })), h("div", null, h("b", null, "Pay securely online — HDFC Bank"), h("p", null, "Google Pay, PhonePe, Paytm, BHIM or any UPI app, a debit / credit card or net banking, on HDFC Bank's secure payment page.")), h("button", {
    type: "button",
    className: "btn",
    disabled: !ready,
    onClick: () => setAsked(true)
  }, ready ? "Pay ₹" + inr(amount) + " now" : "Pay now")), asked && h("p", {
    className: "fhint gw-test",
    role: "status"
  }, "Online payment through HDFC Bank opens very soon. For now, please pay with one of the options below and upload the proof."), h(PayTerms));
}
function FilePick({
  id,
  label,
  file,
  onPick,
  error
}) {
  const h = React.createElement;
  return h(React.Fragment, null, h(Field, {
    id,
    label,
    icon: "file",
    error
  }, h("input", {
    id,
    name: id,
    type: "file",
    accept: "image/jpeg,image/png,image/webp,application/pdf",
    onChange: onPick,
    "aria-invalid": !!error,
    "aria-describedby": id + "-hint"
  })), h("p", {
    className: "fhint full",
    id: id + "-hint"
  }, file ? h(React.Fragment, null, h(Icon, {
    n: "check"
  }), " ", file.name, " \xB7 ", Math.max(1, Math.round(file.size / 1024)), " KB") : "JPG, PNG, WEBP or PDF, up to 5 MB."));
}
function KindPick({
  onPick
}) {
  const h = React.createElement;
  const card = (k, icon, title, text) => h("button", {
    type: "button",
    className: "kind-card",
    onClick: () => onPick(k)
  }, h("span", {
    className: "qc-ico"
  }, h(Icon, {
    n: icon
  })), h("b", null, title), h("span", null, text), h("span", {
    className: "kind-go"
  }, "Continue ", h(Icon, {
    n: "arrowR"
  })));
  return h("div", {
    className: "kind-pick"
  }, h("p", {
    className: "flabel"
  }, "Are you a new client, or renewing?"), h("div", {
    className: "kind-cards"
  }, card("new", "user", "New client", "Start overnight monitoring: your details, the subscription and asset payments, delivery."), card("renewal", "undo", "Renewal", "Already live with us? Pay the next period of your plan. We send a code to the email of your Subscription form.")));
}
function SubscribeForm({
  plan
}) {
  const h = React.createElement;
  const [kind, setKind] = useKeptText("rdg-keep-sub-kind", PAY_BACK ? PAY_BACK.kind : /[?&]renew=1\b/.test(location.search) ? "renewal" : "");
  useEffect(() => {
    // back from the bank: keep the address clean (a reload must not reuse the payment answer)
    if ((PAY_BACK || PAY_ERR) && window.history && history.replaceState) history.replaceState(null, "", location.pathname + location.hash);
  }, []);
  if (kind === "renewal") return h(RenewalForm, {
    onBack: () => setKind("")
  });
  const payErr = PAY_ERR && h("p", {
    className: "errmsg",
    role: "alert"
  }, "The bank's answer could not be verified, so this payment is not confirmed here. If money left your account, please do not pay again — call us and we will check it with HDFC Bank.");
  if (PAY_ERR || kind !== "new") return h(React.Fragment, null, payErr, h(KindPick, {
    onPick: setKind
  }));
  return h(NewClientForm, {
    plan,
    onBack: () => setKind("")
  });
}
function WizSteps({
  step,
  done
}) {
  const h = React.createElement;
  return h("ol", {
    className: "wiz-steps full",
    "aria-label": "Steps"
  }, SUB_STEPS.map(([k, label, icon], i) => h("li", {
    key: k,
    className: i === step ? "on" : i < step || done ? "done" : "",
    "aria-current": i === step ? "step" : undefined
  }, h("span", {
    className: "wiz-n"
  }, i < step || done ? h(Icon, {
    n: "check"
  }) : i + 1), h("span", {
    className: "wiz-l"
  }, label))));
}
function NewClientForm({
  plan,
  onBack
}) {
  const h = React.createElement;
  const today = isoDay(new Date());
  const back0 = PAY_BACK && PAY_BACK.kind === "new" ? loadDraft("rdg-sub-draft") : null;
  // typed before a reload; a plan chosen on the Plans page since then wins, unless this form is already paid for
  const [kept0] = useState(() => {
    const d = back0 ? null : loadDraft("rdg-keep-sub", KEEP_HOURS);
    return d && d.f ? d : null;
  });
  const start = {
    payOrder: "",
    name: "",
    phone: "",
    email: "",
    emergency: "",
    addr1: "",
    addr2: "",
    landmark: "",
    district: "",
    pincode: "",
    postOffice: "",
    police: "",
    fire: "",
    property: "",
    asset: "A",
    payType: "",
    payDate: UPI_ON ? today : "",
    txn: "",
    utr: "",
    upiRef: "",
    paidUpi: false,
    assetPayType: "",
    assetPayDate: today,
    chequeNo: "",
    chequeBank: "",
    referral: "",
    exec: "",
    delDate: "",
    delTime: "",
    planKey: (PLANS.find(x => plan && plan.startsWith(x.name)) || {}).key || "",
    cams: String(plan && (plan.match(/\((\d+) camera/) || [])[1] || 1)
  };
  const start0 = useRef(start);
  const [f, setF] = useState(() => {
    if (back0 && back0.f) return {
      ...back0.f,
      payOrder: PAY_BACK.order
    };
    if (!kept0) return start;
    const newPlan = plan && plan !== kept0.plan && !kept0.f.payOrder;
    return {
      ...keptFields(start, kept0.f),
      // the UPI QR itself is not kept: show it and tick "I have paid" again
      upiRef: "",
      paidUpi: false,
      ...(newPlan ? {
        planKey: start.planKey,
        cams: start.cams
      } : {})
    };
  });
  const [step, setStep] = useState(back0 ? 1 : kept0 ? Math.min(Math.max(0, kept0.step || 0), SUB_STEPS.length - 1) : 0);
  const [file, setFile] = useState(null);
  const [assetFile, setAssetFile] = useState(null);
  const [kitQty, setKitQty] = useState(back0 && back0.kitQty || kept0 && kept0.kitQty || {});
  const [payStatus, payChecking, payRecheck] = usePayStatus(GW_ON ? f.payOrder : "");
  const paidOnline = GW_ON && !!payStatus && payStatus.status === "paid" && payStatus.order === f.payOrder;
  const [errors, setErrors] = useState({});
  const [state, setState] = useState("idle");
  const [failMsg, setFailMsg] = useState("");
  const [done, setDone] = useState(null);
  const formRef = useRef(null);
  useEffect(() => {
    if (state === "done") return;
    if (step === 0 && sameData(f, start0.current) && !Object.keys(kitQty).length) dropDraft("rdg-keep-sub");else saveDraft("rdg-keep-sub", {
      f,
      kitQty,
      step,
      plan
    });
  }, [f, kitQty, step, state]);
  const set = (k, v) => setF(prev => ({
    ...prev,
    [k]: v
  }));
  const up = k => e => set(k, e.target.value);
  const po = usePlaceAutoFill(f, setF);
  const place = placeOf(f.district);
  const upTel = k => e => set(k, e.target.value.replace(/[^\d+\s]/g, "").replace(/(?!^)\+/g, ""));
  const digits = v => v.replace(/\D/g, "");
  const online = !UPI_ON && (f.payType === "UPI" || f.payType === "Bank Transfer");
  const camN = parseInt(f.cams, 10);
  const camOk = /^\d+$/.test(f.cams) && camN >= 1 && camN <= 64;
  const P0 = PLANS.find(x => x.key === f.planKey);
  const planAmount = P0 && camOk ? planTotal(P0, camN) : 0;
  const amount = withGst(planAmount);
  const purchase = UPI_ON || GW_ON ? today : f.payDate || today;
  const minDel = addDays(purchase, DELIVERY_GAP);
  const cheque = f.assetPayType === "Cheque";
  const A0 = ASSET_TYPES.find(a => a[0] === f.asset);
  const camsForKit = camOk ? camN : 0;
  const kitRows = KIT.map(r => {
    const typed = kitQty[r.item];
    const qty = r.fixed ? camsForKit : typed === undefined || typed === "" ? kitSuggest(r, camsForKit) : parseInt(typed, 10) || 0;
    return {
      ...r,
      qty,
      typed: r.fixed ? undefined : typed,
      total: qty * r.rate
    };
  });
  const INSTALL = SITE.installFee || 0;
  const kitAmount = kitRows.reduce((a, r) => a + r.total, 0) + INSTALL;
  const assetCost = withGst(kitAmount);
  const setKit = (item, v) => setKitQty(q => ({
    ...q,
    [item]: v.replace(/\D/g, "").slice(0, 3)
  }));
  const pickFile = (setter, key) => e => {
    const fl = e.target.files && e.target.files[0] || null;
    if (fl && fl.size > 5 * 1024 * 1024) {
      e.target.value = "";
      setter(null);
      setErrors(er => ({
        ...er,
        [key]: "The file must be 5 MB or smaller."
      }));
      return;
    }
    setter(fl);
    setErrors(er => ({
      ...er,
      [key]: undefined
    }));
  };

  /* checks for one step (the server checks everything again) */
  const check = s => {
    const er = {};
    if (s === "details") {
      const ph = digits(f.phone),
        em = digits(f.emergency);
      if (f.name.trim().length < 2) er.name = "Enter your full name.";
      if (ph.length < 10 || ph.length > 13) er.phone = "Enter a valid phone number with at least 10 digits.";
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(f.email.trim())) er.email = "Enter a valid email, e.g. you@example.com.";
      if (em.length < 10 || em.length > 13) er.emergency = "Enter a valid emergency number with at least 10 digits.";else if (em.slice(-10) === ph.slice(-10)) er.emergency = "Use a different number from your own phone.";
      if (!f.addr1.trim()) er.addr1 = "Enter address line 1.";
      if (!f.landmark.trim()) er.landmark = "Enter a nearby landmark.";
      if (!f.district.trim()) er.district = "Choose your district.";
      if (!/^[1-9]\d{5}$/.test(f.pincode)) er.pincode = "Enter a valid 6-digit PIN code.";
      if (!f.postOffice.trim()) er.postOffice = "Enter your post office.";
      if (!f.police.trim()) er.police = "Enter your nearest police station.";
      if (!f.fire.trim()) er.fire = "Enter your nearest fire station.";
      if (!f.property) er.property = "Choose the type of property.";
      if (!f.asset) er.asset = "Choose the type of asset.";
    } else if (s === "pay") {
      if (!f.planKey) er.planKey = "Choose a payment plan.";
      if (!camOk) er.cams = "Enter the number of cameras (1–64).";
      if (GW_ON) {
        if (!paidOnline) er.payOrder = payStatus && payStatus.status !== "failed" ? "Wait until the bank confirms your payment." : "Pay the subscription online first (HDFC Bank secure payment).";else if (payStatus.amount !== amount) er.payOrder = "You paid ₹" + inr(payStatus.amount) + ", but the plan and cameras now come to ₹" + inr(amount) + ". Choose the plan and cameras you paid for.";
      } else if (UPI_ON) {
        if (!f.upiRef || !f.paidUpi) er.paidUpi = "Pay with the UPI QR, then tick ‘I have paid via UPI’.";
        if (f.utr && !/^[A-Za-z0-9]{12,22}$/.test(f.utr)) er.utr = "The UPI transaction ID (UTR) is 12 digits — check it, or leave it empty.";
      } else {
        if (!f.payType) er.payType = "Choose how you paid.";
        if (!f.payDate) er.payDate = "Enter the payment date.";else if (f.payDate > today) er.payDate = "The payment date cannot be in the future.";
        if (online && f.txn.trim().length < 4) er.txn = "Enter the transaction number.";
        if (online && !/^[A-Za-z0-9]{12,22}$/.test(f.utr.trim())) er.utr = "Enter the UTR number (12–22 letters or digits).";
      }
      if (!file && !GW_ON) er.file = f.payType === "Cash" ? "Upload a photo of the cash receipt." : "Upload the payment screenshot or receipt.";
    } else if (s === "asset") {
      if (kitRows.some(r => r.qty > 500)) er.kit = "Each kit count must be 500 or less.";
      if (!ASSET_PAY.includes(f.assetPayType)) er.assetPayType = "Choose cheque or cash.";
      if (!f.assetPayDate) er.assetPayDate = "Enter the asset payment date.";else if (f.assetPayDate > today) er.assetPayDate = "The payment date cannot be in the future.";
      if (cheque && !/^\d{6}$/.test(f.chequeNo)) er.chequeNo = "Enter the 6-digit cheque number.";
      if (cheque && f.chequeBank.trim().length < 2) er.chequeBank = "Enter the bank of the cheque.";
      if (!assetFile) er.assetFile = cheque ? "Upload a photo of the cheque." : f.assetPayType === "Cash" ? "Upload a photo of the cash receipt." : "Upload the payment proof.";
    } else if (s === "delivery") {
      if (!f.delDate) er.delDate = "Choose a delivery date.";else if (f.delDate < minDel) er.delDate = "Choose " + niceDate(minDel) + " or later (at least " + DELIVERY_GAP + " days after the payment).";
      if (!f.delTime) er.delTime = "Choose a delivery time.";
    } else if (s === "referral") {
      if (!f.referral) er.referral = "Tell us who helped you.";else if (f.referral === "fme" && !EXEC_CODES.includes(f.exec)) er.exec = "Choose the Field Marketing Executive's code.";else if (f.referral === "distributor" && !DIST_CODES.includes(f.exec)) er.exec = "Choose the distributor's code.";
    }
    return er;
  };
  const top = () => formRef.current && formRef.current.scrollIntoView({
    behavior: "smooth",
    block: "start"
  });
  const next = () => {
    const er = check(SUB_STEPS[step][0]);
    setErrors(er);
    if (firstError(er).length) {
      scrollToErr(formRef.current);
      return;
    }
    if (SUB_STEPS[step][0] === "asset" && (!f.delDate || f.delDate < minDel)) set("delDate", minDel);
    setStep(step + 1);
    top();
  };
  const back = () => {
    setErrors({});
    setStep(Math.max(0, step - 1));
    top();
  };
  const submit = e => {
    e.preventDefault();
    if (step < SUB_STEPS.length - 1) {
      next();
      return;
    }
    let er = {};
    let at = -1;
    SUB_STEPS.forEach(([s], i) => {
      const x = check(s);
      if (at < 0 && firstError(x).length) at = i;
      er = {
        ...er,
        ...x
      };
    });
    setErrors(er);
    if (at >= 0) {
      setStep(at);
      scrollToErr(formRef.current);
      return;
    }
    setState("sending");
    setFailMsg("");
    postForm(SITE.api.subscription, {
      kind: "new",
      name: f.name.trim(),
      phone: f.phone.trim(),
      email: f.email.trim(),
      emergency: f.emergency.trim(),
      addr1: f.addr1.trim(),
      addr2: f.addr2.trim(),
      landmark: f.landmark.trim(),
      district: f.district.trim(),
      pincode: f.pincode,
      postOffice: f.postOffice.trim(),
      police: f.police.trim(),
      fire: f.fire.trim(),
      property: f.property,
      asset: f.asset,
      kit: JSON.stringify(Object.fromEntries(kitRows.map(r => [r.item, r.qty]))),
      planKey: f.planKey,
      cams: f.cams,
      payType: GW_ON ? "HDFC online" : UPI_ON ? "UPI" : f.payType,
      payDate: GW_ON || UPI_ON ? today : f.payDate,
      payOrder: GW_ON ? f.payOrder : "",
      upiRef: UPI_ON ? f.upiRef : "",
      paidUpi: UPI_ON && f.paidUpi ? "1" : "",
      txn: online ? f.txn.trim() : "",
      utr: UPI_ON || online ? f.utr.trim() : "",
      file: GW_ON ? null : file,
      assetPayType: f.assetPayType,
      assetPayDate: f.assetPayDate,
      chequeNo: cheque ? f.chequeNo : "",
      chequeBank: cheque ? f.chequeBank.trim() : "",
      assetFile: assetFile,
      referral: f.referral,
      exec: f.referral === "online" ? "" : f.exec,
      delDate: f.delDate,
      delTime: f.delTime
    }).then(res => {
      ["rdg-sub-draft", "rdg-keep-sub", "rdg-keep-sub-kind", "rdg-keep-plan"].forEach(dropDraft);
      setDone(res);
      setState("done");
      top();
    }).catch(err => {
      const er2 = err.errors || {};
      setErrors(er2);
      setFailMsg(err.message);
      setState("error");
      const bad = firstError(er2);
      if (bad.length) {
        setStep(Math.min(...bad.map(stepOfField)));
        scrollToErr(formRef.current);
      }
    });
  };
  const input = (k, label, icon, props = {}, full = false) => h(Field, {
    id: "sub-" + k,
    label,
    icon,
    full,
    error: errors[k]
  }, h("input", {
    id: "sub-" + k,
    name: k,
    type: "text",
    value: f[k],
    onChange: up(k),
    "aria-invalid": !!errors[k],
    ...props
  }));
  const select = (k, label, icon, opts, ph, full = false) => h(Field, {
    id: "sub-" + k,
    label,
    icon,
    full,
    error: errors[k]
  }, h("select", {
    id: "sub-" + k,
    name: k,
    required: true,
    value: f[k],
    onChange: up(k),
    "aria-invalid": !!errors[k]
  }, h("option", {
    value: "",
    disabled: true
  }, ph), opts.map(o => h("option", {
    key: o,
    value: o
  }, o))));
  const group = (icon, t) => h("div", {
    className: "fgroup full"
  }, h(Icon, {
    n: icon
  }), t);
  const tel = (k, auto) => ({
    type: "tel",
    inputMode: "tel",
    autoComplete: auto,
    maxLength: 16,
    required: true,
    onChange: upTel(k),
    placeholder: "10-digit mobile number"
  });
  const seg = (k, label, opts, onPick) => h("div", {
    className: "field full" + (errors[k] ? " err" : "")
  }, h("span", {
    className: "flabel",
    id: "sub-" + k + "-label"
  }, label), h("div", {
    className: "seg" + (opts.length === 3 ? " seg3" : ""),
    role: "radiogroup",
    "aria-labelledby": "sub-" + k + "-label"
  }, opts.map(([v, t]) => h("button", {
    type: "button",
    key: v,
    role: "radio",
    "aria-checked": f[k] === v,
    className: f[k] === v ? "on" : "",
    onClick: () => onPick ? onPick(v) : set(k, v)
  }, t))), errors[k] && h("span", {
    className: "errmsg"
  }, errors[k]));
  const pane = (i, ...kids) => h("div", {
    className: "wiz-pane",
    hidden: step !== i
  }, ...kids);
  if (state === "done" && done) {
    return h("div", {
      className: "wiz-done",
      ref: formRef,
      role: "status"
    }, h("span", {
      className: "qc-ico"
    }, h(Icon, {
      n: "check"
    })), h("h3", null, "Thank you! Your subscription form is received."), h("p", null, "Reference ", h("b", null, "#", done.id), ". Subscription ", h("b", null, "₹", inr(done.amount)), done.assetAmount ? h(React.Fragment, null, " \xB7 asset kit ", h("b", null, "₹", inr(done.assetAmount))) : null, "."), h("p", null, "Our Accounts team checks your payments, then we confirm the delivery on ", h("b", null, niceDate(f.delDate)), " (", f.delTime, "). For help, call ", h("a", {
      href: BIZ.tel
    }, BIZ.phone), "."));
  }
  const payParams = {
    kind: "new",
    planKey: f.planKey,
    cams: camOk ? String(camN) : ""
  };
  return h("form", {
    ref: formRef,
    onSubmit: submit,
    noValidate: true,
    className: "subform wiz"
  }, h("div", {
    className: "wiz-top full"
  }, h("button", {
    type: "button",
    className: "linkbtn",
    onClick: onBack
  }, h(Icon, {
    n: "chevL"
  }), " New client \xB7 change"), h("span", null, "Step ", step + 1, " of ", SUB_STEPS.length)), kept0 && h(KeptNote, {
    files: true,
    onClear: () => {
      // an online payment that is made, or still being checked by the bank, stays with the form
      const paying = f.payOrder && !(payStatus && payStatus.status === "failed");
      setF({
        ...start0.current,
        ...(paying ? {
          payOrder: f.payOrder,
          planKey: f.planKey,
          cams: f.cams
        } : {})
      });
      setKitQty({});
      setErrors({});
      setStep(0);
    }
  }), h(WizSteps, {
    step
  }),
  /* 1 — customer details */
  pane(0, group("user", "Customer details"), input("name", "Name *", "user", {
    autoComplete: "name",
    autoCapitalize: "words",
    maxLength: 80,
    placeholder: "Your full name"
  }), input("phone", "Phone number *", "phone", tel("phone", "tel")), input("email", "Email ID *", "mail", {
    type: "email",
    inputMode: "email",
    autoComplete: "email",
    maxLength: 120,
    placeholder: "you@example.com"
  }), input("emergency", "Emergency contact number *", "alert", {
    ...tel("emergency", "off"),
    placeholder: "Family member or caretaker"
  }), group("map", "Property address"), input("addr1", "Address line 1 *", "map", {
    autoComplete: "address-line1",
    maxLength: 150,
    placeholder: "Flat / house no., building, street"
  }, true), input("addr2", "Address line 2 (optional)", "map", {
    autoComplete: "address-line2",
    maxLength: 150,
    placeholder: "Area, locality"
  }, true), input("landmark", "Landmark *", "map", {
    maxLength: 100,
    placeholder: "Near a known place"
  }), h(PickOrType, {
    id: "sub-district",
    name: "district",
    label: "District *",
    icon: "map",
    value: f.district,
    options: PLACES.map(d => d.name),
    onChange: v => pickDistrict(setF, v),
    error: errors.district,
    placeholder: "Select your district",
    otherText: "Outside West Bengal / not listed — type it",
    typeHint: "Your district"
  }), input("pincode", "PIN code *", "map", {
    inputMode: "numeric",
    autoComplete: "postal-code",
    maxLength: 6,
    placeholder: "6-digit PIN code",
    onChange: e => set("pincode", digits(e.target.value).slice(0, 6))
  }), h(PickOrType, {
    id: "sub-postOffice",
    name: "postOffice",
    label: "Post office *",
    icon: "mail",
    value: f.postOffice,
    options: po ? po.offices : [],
    onChange: v => set("postOffice", v),
    error: errors.postOffice,
    placeholder: "Select your post office",
    typeHint: /^[1-9]\d{5}$/.test(f.pincode) ? po ? "Your post office" : "Finding the post offices…" : "Enter the PIN code first, or type it"
  }), h(PickOrType, {
    id: "sub-police",
    name: "police",
    label: "Police station *",
    icon: "shield",
    value: f.police,
    options: place ? place.police : [],
    onChange: v => set("police", v),
    error: errors.police,
    placeholder: "Select the nearest police station",
    typeHint: f.district ? "Nearest police station" : "Choose the district first, or type it"
  }), h(PickOrType, {
    id: "sub-fire",
    name: "fire",
    label: "Fire station *",
    icon: "zap",
    value: f.fire,
    options: place ? place.fire : [],
    onChange: v => set("fire", v),
    error: errors.fire,
    placeholder: "Select the nearest fire station",
    typeHint: f.district ? "Nearest fire station" : "Choose the district first, or type it"
  }), select("property", "Type of property *", "building", PROPERTY_TYPES, "Select property type")),
  /* 2 — subscription payment */
  pane(1, group("card", "Subscription payment"), h(Field, {
    id: "sub-planKey",
    label: "Payment plan *",
    icon: "card",
    error: errors.planKey
  }, h("select", {
    id: "sub-planKey",
    name: "plan",
    value: f.planKey,
    onChange: up("planKey"),
    disabled: paidOnline,
    title: paidOnline ? "Paid online for this plan" : undefined,
    "aria-invalid": !!errors.planKey
  }, h("option", {
    value: "",
    disabled: true
  }, "Select a plan"), PLANS.map((x, i) => h("option", {
    key: x.key,
    value: x.key
  }, i + 1, ". ", x.name)))), input("cams", "Camera count *", "camera", {
    type: "number",
    inputMode: "numeric",
    min: 1,
    max: 64,
    step: 1,
    placeholder: "Number of cameras",
    disabled: paidOnline,
    onChange: e => set("cams", e.target.value.replace(/\D/g, "").slice(0, 2))
  }), h("div", {
    className: "qsummary full"
  }, h(Icon, {
    n: "card"
  }), h("span", null, planAmount ? h(React.Fragment, null, h("b", null, "Amount payable: ₹", inr(amount)), GST ? " (₹" + inr(planAmount) + " + " + GST + "% GST ₹" + inr(gstOf(planAmount)) + ")" : null, " \xB7 ", P0.name, " \xB7 ", camN, " camera", camN > 1 ? "s" : "", " \xB7 ", P0.months, " month", P0.months > 1 ? "s" : "", " of monitoring", P0.paid ? " (pay for " + P0.paid + ")" : P0.off ? " (" + P0.off + "% off)" : "") : "Choose a payment plan and camera count to see the amount payable.")), !GW_ON && h(GatewaySoon, {
    amount,
    ready: !!planAmount
  }), GW_ON ? h(GatewayBox, {
    params: {
      ...payParams,
      name: f.name.trim(),
      phone: f.phone.trim(),
      email: f.email.trim()
    },
    amount,
    ready: !!planAmount,
    missing: planAmount ? "" : "Choose the payment plan and the camera count first.",
    status: payStatus && payStatus.order === f.payOrder ? payStatus : null,
    checking: payChecking,
    onRecheck: payRecheck,
    onGo: order => saveDraft("rdg-sub-draft", {
      f: {
        ...f,
        payOrder: order
      },
      kitQty
    }),
    error: errors.payOrder
  }) : UPI_ON ? h(React.Fragment, null, h(UpiBox, {
    idp: "sub-upi",
    params: payParams,
    ready: !!planAmount,
    missing: planAmount ? "" : "Choose the payment plan and the camera count first.",
    error: errors.paidUpi,
    onChange: ({
      ref,
      paid
    }) => setF(p => ({
      ...p,
      upiRef: ref,
      paidUpi: paid
    }))
  }), input("payDate", "Payment date", "clock", {
    type: "date",
    value: today,
    readOnly: true,
    disabled: true,
    title: "Filled in automatically: today"
  }), input("utr", "UPI transaction ID / UTR (optional)", "key", {
    maxLength: 22,
    autoComplete: "off",
    autoCapitalize: "characters",
    placeholder: "12-digit number from your UPI app",
    onChange: e => set("utr", e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 22))
  })) : h(React.Fragment, null, seg("payType", "Payment type *", PAY_TYPES.map(x => [x, x])), input("payDate", "Payment date *", "clock", {
    type: "date",
    max: today
  }), online && input("txn", "Transaction number *", "list", {
    maxLength: 40,
    autoComplete: "off",
    placeholder: "Transaction / reference ID"
  }), online && input("utr", "UTR number *", "key", {
    maxLength: 22,
    autoComplete: "off",
    autoCapitalize: "characters",
    placeholder: "12–22 character UTR",
    onChange: e => set("utr", e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 22))
  })), !GW_ON && h(FilePick, {
    id: "sub-file",
    label: f.payType === "Cash" && !UPI_ON ? "Payment proof (cash receipt photo) *" : "Payment proof (screenshot / receipt) *",
    file,
    onPick: pickFile(setFile, "file"),
    error: errors.file
  })),
  /* 3 — asset cost */
  pane(2, group("camera", "Asset cost payment"), h("div", {
    className: "qsummary full"
  }, h(Icon, {
    n: "camera"
  }), h("span", null, A0 && KIT.length ? h(React.Fragment, null, h("b", null, "Asset cost: ", camOk ? "₹" + inr(assetCost) : "enter the camera count"), camOk ? GST ? " incl. installation & " + GST + "% GST" : " incl. installation" : null, " \xB7 ", A0[1], " (", A0[2], ")") : "Asset cost: confirmed by our team.")), KIT.length ? h("div", {
    className: "kit-box full" + (errors.kit ? " err" : "")
  }, h("div", {
    className: "kit-table kit-counts",
    role: "table",
    "aria-label": "Kit items and counts"
  }, h("div", {
    className: "kit-row kit-th",
    role: "row"
  }, h("span", {
    role: "columnheader"
  }, "Kit item"), h("span", {
    role: "columnheader"
  }, "Count")), kitRows.map(r => h("div", {
    className: "kit-row",
    role: "row",
    key: r.item
  }, h("span", {
    role: "cell",
    className: "kit-item"
  }, r.item, r.fixed ? h("small", null, "= camera count") : null), h("span", {
    role: "cell",
    "data-l": "Count"
  }, r.fixed ? h("b", {
    className: "kit-fixed"
  }, r.qty) : h("input", {
    type: "text",
    inputMode: "numeric",
    "aria-label": "Count of " + r.item,
    value: r.typed === undefined ? String(r.qty) : r.typed,
    placeholder: String(kitSuggest(r, camsForKit)),
    onChange: e => setKit(r.item, e.target.value),
    onBlur: e => {
      if (e.target.value === "") setKit(r.item, String(kitSuggest(r, camsForKit)));
    }
  })))), h("div", {
    className: "kit-row kit-total",
    role: "row"
  }, h("span", {
    role: "cell"
  }, "Asset cost payable", h("small", null, "Kit" + (GST ? " incl. installation & " + GST + "% GST" : " incl. installation"))), h("span", {
    role: "cell",
    className: "kit-amt"
  }, camOk ? "₹" + inr(assetCost) : "—"))), h("p", {
    className: "fhint"
  }, "The counts are suggested from the camera count; change them to match the site. IP cameras always equal the camera count."), errors.kit && h("span", {
    className: "errmsg"
  }, errors.kit)) : null, planAmount && camOk ? h("div", {
    className: "final-pay full"
  }, h("div", null, h("span", null, "Subscription", GST ? " (incl. " + GST + "% GST)" : "", UPI_ON && f.paidUpi || paidOnline ? " — paid" : ""), h("b", null, "₹", inr(amount))), h("div", null, h("span", null, "Asset kit", GST ? " (incl. installation & " + GST + "% GST)" : " (incl. installation)"), h("b", null, "₹", inr(assetCost))), h("div", {
    className: "fp-total"
  }, h("span", null, "Final payment"), h("b", null, "₹", inr(amount + assetCost)))) : null, seg("assetPayType", "Asset payment by *", ASSET_PAY.map(x => [x, x === "Cheque" ? "Cheque" : "Cash"])), cheque && input("chequeNo", "Cheque number *", "list", {
    inputMode: "numeric",
    maxLength: 6,
    autoComplete: "off",
    placeholder: "6-digit cheque number",
    onChange: e => set("chequeNo", digits(e.target.value).slice(0, 6))
  }), cheque && input("chequeBank", "Bank of the cheque *", "bank", {
    maxLength: 80,
    placeholder: "e.g. State Bank of India"
  }), input("assetPayDate", cheque ? "Cheque date *" : "Asset payment date *", "clock", {
    type: "date",
    max: today
  }), h(FilePick, {
    id: "sub-assetFile",
    label: cheque ? "Asset payment proof (photo of the cheque) *" : "Asset payment proof (cash receipt photo) *",
    file: assetFile,
    onPick: pickFile(setAssetFile, "assetFile"),
    error: errors.assetFile
  })),
  /* 4 — delivery */
  pane(3, group("send", "Delivery"), input("delDate", "Suitable delivery date *", "clock", {
    type: "date",
    min: minDel
  }), select("delTime", "Suitable time for delivery *", "clock", DELIVERY_SLOTS, "Select a time slot"), h("p", {
    className: "fhint full"
  }, "The earliest delivery is ", h("b", null, niceDate(minDel)), ", ", DELIVERY_GAP, " days after your payment. You can choose a later date if it suits you better.")),
  /* 5 — who helped */
  pane(4, group("star", "RedEye executive code"), seg("referral", "Who helped you subscribe? *", REFERRALS.map(([v, t]) => [v, t]), v => setF(p => ({
    ...p,
    referral: v,
    exec: ""
  }))), f.referral === "fme" && select("exec", "Field Marketing Executive code *", "user", EXEC_CODES, EXEC_CODES.length ? "Select the executive's code" : "No executive code yet", true), f.referral === "distributor" && select("exec", "Distributor code *", "star", DIST_CODES, DIST_CODES.length ? "Select the distributor's code" : "No distributor yet", true), f.referral === "online" && h("p", {
    className: "fhint full"
  }, "Fine — no code needed.")), h("div", {
    className: "wiz-nav full"
  }, step > 0 ? h("button", {
    type: "button",
    className: "btn ghost",
    onClick: back,
    disabled: state === "sending"
  }, h(Icon, {
    n: "chevL"
  }), " Back") : h("span", null), step < SUB_STEPS.length - 1 ? h("button", {
    type: "submit",
    className: "btn"
  }, step === 1 ? GW_ON ? "Continue " : "Submit payment & continue " : step === 2 ? "Submit asset payment & continue " : "Continue ", h(Icon, {
    n: "arrowR"
  })) : h("button", {
    className: "btn",
    type: "submit",
    disabled: state === "sending"
  }, state === "sending" ? "Submitting… " : "Submit Subscription ", h(Icon, {
    n: "send",
    className: "mv"
  }))), firstError(errors).length > 0 && h("span", {
    className: "errmsg full"
  }, "Please fix the highlighted fields above."), state === "error" && !firstError(errors).length && h("div", {
    className: "formmsg err full",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), h("span", null, failMsg)));
}

/* Renewal: mobile → email code → your subscription → UPI QR → paid → proof → Accounts checks it. */
function RenewalForm({
  onBack
}) {
  const h = React.createElement;
  const back0 = PAY_BACK && PAY_BACK.kind === "renewal" ? loadDraft("rdg-rn-draft") || {} : null;
  const [k0] = useState(() => back0 || keptSteps("rdg-keep-rn"));
  const stepAt = useRef(k0.stepAt || 0);
  const [step, setStep] = useState(back0 ? "return" : k0.step || "phone"); // phone → code → pay → done (return: back from the bank)
  const [phone, setPhone] = useState(k0.phone || "");
  const [code, setCode] = useState("");
  const [masked, setMasked] = useState(k0.masked || "");
  const [subs, setSubs] = useState(k0.subs || []);
  const [subId, setSubId] = useState(k0.subId || null);
  const [payOrder] = useState(back0 ? PAY_BACK.order : "");
  const [payStatus, payChecking, payRecheck] = usePayStatus(GW_ON ? payOrder : "");
  const [pay, setPay] = useState({
    ref: "",
    paid: false
  });
  const [utr, setUtr] = useState(k0.utr || "");
  const [file, setFile] = useState(null);
  const [errors, setErrors] = useState({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const sub = subs.find(s => s.id === subId) || null;
  useEffect(() => {
    if (step === "return") return;
    if (step === "done") ["rdg-keep-rn", "rdg-keep-sub-kind"].forEach(dropDraft);else if (phone) saveDraft("rdg-keep-rn", {
      step,
      stepAt: stepAt.current,
      phone,
      masked,
      subs,
      subId,
      utr
    });else dropDraft("rdg-keep-rn");
  }, [step, phone, masked, subs, subId, utr, busy]);
  const leave = () => {
    dropDraft("rdg-keep-rn");
    onBack();
  };
  useEffect(() => {
    // back from the bank: paid → done (the renewal is approved by itself); failed → pay again
    if (step !== "return" || !payStatus) return;
    if (payStatus.status === "paid") {
      dropDraft("rdg-rn-draft");
      setDone({
        id: payStatus.renewal,
        amount: payStatus.amount,
        newDue: payStatus.newDue,
        online: true,
        ref: payStatus.ref,
        order: payStatus.order
      });
      setStep("done");
    } else if (payStatus.status === "failed") {
      setMsg("Payment not completed" + (payStatus.message ? ": " + payStatus.message : ".") + " You can try again.");
      setStep(subs.length ? "pay" : "phone");
    }
  }, [payStatus, step]);
  const call = (url, data, ok) => {
    setBusy(true);
    setMsg("");
    setErrors({});
    postForm(url, data).then(res => {
      setBusy(false);
      ok(res);
    }).catch(err => {
      setBusy(false);
      setErrors(err.errors || {});
      setMsg(err.message);
    });
  };
  const sendCode = e => {
    e && e.preventDefault();
    if (phone.replace(/\D/g, "").length < 10) {
      setErrors({
        phone: "Enter the 10-digit mobile number of your Subscription form."
      });
      return;
    }
    call(SITE.api.renewalCode, {
      phone
    }, res => {
      stepAt.current = Date.now();
      setMasked(res.email);
      setCode("");
      setStep("code");
    });
  };
  const verify = e => {
    e.preventDefault();
    call(SITE.api.renewalVerify, {
      phone,
      code
    }, res => {
      const list = res.subs || [];
      stepAt.current = Date.now();
      setSubs(list);
      const first = list.find(s => s.canPay) || list[0];
      setSubId(first ? first.id : null);
      setStep("pay");
    });
  };
  const submit = e => {
    e.preventDefault();
    const er = {};
    if (!pay.ref || !pay.paid) er.paidUpi = "Pay with the UPI QR, then tick ‘I have paid via UPI’.";
    if (utr && !/^[A-Z0-9]{12,22}$/.test(utr)) er.utr = "The UPI transaction ID (UTR) is 12 digits — check it, or leave it empty.";
    if (!file) er.file = "Upload the payment screenshot.";
    if (Object.keys(er).length) {
      setErrors(er);
      setMsg("Please fix the highlighted fields.");
      return;
    }
    call(SITE.api.renewalSubmit, {
      sub: subId,
      upiRef: pay.ref,
      paidUpi: "1",
      utr,
      file
    }, res => {
      setDone(res);
      setStep("done");
    });
  };
  const head = h("div", {
    className: "wiz-top full"
  }, h("button", {
    type: "button",
    className: "linkbtn",
    onClick: leave
  }, h(Icon, {
    n: "chevL"
  }), " Renewal \xB7 change"), h("span", null, step === "phone" ? "Step 1 of 3" : step === "code" ? "Step 2 of 3" : step === "pay" ? "Step 3 of 3" : ""));
  const alert = msg && !Object.keys(errors).some(k => errors[k]) ? h("div", {
    className: "formmsg err full",
    role: "alert"
  }, h(Icon, {
    n: "alert"
  }), h("span", null, msg)) : null;
  if (!UPI_ON && !GW_ON) {
    return h("div", {
      className: "subform wiz"
    }, head, h("div", {
      className: "qsummary full"
    }, h(Icon, {
      n: "phone"
    }), h("span", null, "Online renewal opens soon. To renew now, please call ", h("a", {
      href: BIZ.tel
    }, BIZ.phone), ".")));
  }
  if (step === "done") {
    return h("div", {
      className: "wiz-done",
      role: "status"
    }, h("span", {
      className: "qc-ico"
    }, h(Icon, {
      n: "check"
    })), h("h3", null, done.online ? "Renewal paid — thank you!" : "Renewal payment received"), done.online ? h(React.Fragment, null, h("p", null, h("b", null, "₹", inr(done.amount)), " paid online — confirmed by HDFC Bank", done.ref ? " (ref " + done.ref + ")" : "", ". Order ", done.order, "."), done.newDue ? h("p", null, "Your renewal is done: the next payment is now due on ", h("b", null, done.newDue), ". We have emailed you the receipt.") : h("p", null, "Our Accounts team will update your next payment date shortly and email you.")) : h("p", null, "Reference ", h("b", null, "#", done.id), " \xB7 ", h("b", null, "₹", inr(done.amount)), ". Our Accounts team checks the payment; once approved your next payment date moves to ", h("b", null, sub ? sub.newDue : ""), " and we email you."));
  }
  if (step === "return") {
    return h("div", {
      className: "subform wiz"
    }, head, h(GatewayBox, {
      params: {},
      amount: payStatus && payStatus.amount || 0,
      ready: false,
      status: payStatus || {
        status: "pending"
      },
      checking: payChecking,
      onRecheck: payRecheck,
      onGo: () => {}
    }));
  }
  if (step === "phone") {
    return h("form", {
      className: "subform wiz",
      onSubmit: sendCode,
      noValidate: true
    }, head, h("p", {
      className: "fhint full",
      style: {
        margin: 0
      }
    }, "Enter the mobile number of your Subscription form. We email a 6-digit code to the email address on that form."), h(Field, {
      id: "rn-phone",
      label: "Mobile number *",
      icon: "phone",
      error: errors.phone,
      full: true
    }, h("input", {
      id: "rn-phone",
      type: "tel",
      inputMode: "tel",
      autoComplete: "tel",
      maxLength: 16,
      value: phone,
      onChange: e => setPhone(e.target.value.replace(/[^\d+\s]/g, "")),
      placeholder: "10-digit mobile number"
    })), h("div", {
      className: "wiz-nav full"
    }, h("span", null), h("button", {
      className: "btn",
      type: "submit",
      disabled: busy
    }, busy ? "Sending…" : "Email me the code ", h(Icon, {
      n: "mail"
    }))), alert);
  }
  if (step === "code") {
    return h("form", {
      className: "subform wiz",
      onSubmit: verify,
      noValidate: true
    }, head, h("p", {
      className: "fhint full",
      style: {
        margin: 0
      }
    }, "We emailed a code to ", h("b", null, masked), ". It is valid for 10 minutes."), h(Field, {
      id: "rn-code",
      label: "6-digit code *",
      icon: "key",
      error: errors.code,
      full: true
    }, h("input", {
      id: "rn-code",
      inputMode: "numeric",
      autoComplete: "one-time-code",
      maxLength: 6,
      value: code,
      onChange: e => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))
    })), h("div", {
      className: "wiz-nav full"
    }, h("button", {
      type: "button",
      className: "btn ghost",
      onClick: () => sendCode(),
      disabled: busy
    }, "Send a new code"), h("button", {
      className: "btn",
      type: "submit",
      disabled: busy || code.length !== 6
    }, busy ? "Checking…" : "Continue ", h(Icon, {
      n: "arrowR"
    }))), alert);
  }
  return h("form", {
    className: "subform wiz",
    onSubmit: submit,
    noValidate: true
  }, head, subs.length > 1 && h("div", {
    className: "field full"
  }, h("span", {
    className: "flabel"
  }, "Your subscriptions"), h("div", {
    className: "rn-subs"
  }, subs.map(s => h("button", {
    type: "button",
    key: s.id,
    className: "rn-sub" + (s.id === subId ? " on" : ""),
    onClick: () => setSubId(s.id)
  }, h("b", null, "#", s.id, " \xB7 ", s.plan), h("span", null, s.cameras, " camera", s.cameras > 1 ? "s" : "", s.nextDue ? " \xB7 next payment " + s.nextDue : ""))))), sub && h("div", {
    className: "qsummary full"
  }, h(Icon, {
    n: "card"
  }), h("span", null, h("b", null, sub.name, " \xB7 ", sub.plan, " \xB7 ", sub.cameras, " camera", sub.cameras > 1 ? "s" : ""), h("br", null), sub.canPay ? h(React.Fragment, null, "Next payment due ", h("b", null, sub.nextDue), sub.state === "overdue" ? " (overdue)" : sub.daysLeft != null ? " (" + sub.daysLeft + " day" + (sub.daysLeft === 1 ? "" : "s") + " left)" : "", ". Renewing pays ", sub.months, " month", sub.months > 1 ? "s" : "", ": ", h("b", null, "₹", inr(sub.amount)), sub.gst ? " (₹" + inr(sub.base) + " + " + sub.percent + "% GST ₹" + inr(sub.gst) + ")" : "", ", up to ", h("b", null, sub.newDue), ".") : sub.why)), sub && sub.canPay && GW_ON && h(React.Fragment, null, h(GatewayBox, {
    key: sub.id,
    params: {
      kind: "renewal",
      sub: String(sub.id)
    },
    amount: sub.amount,
    ready: true,
    missing: "Pay ₹" + inr(sub.amount) + " securely through HDFC Bank — any UPI app, a debit / credit card or net banking. As soon as the bank confirms it, your renewal is done and your next payment date moves to " + sub.newDue + ".",
    status: null,
    onGo: () => saveDraft("rdg-rn-draft", {
      phone,
      subs,
      subId
    }),
    error: errors.sub
  })), sub && sub.canPay && !GW_ON && h(React.Fragment, null, h(UpiBox, {
    key: sub.id,
    idp: "rn-upi",
    params: {
      kind: "renewal",
      sub: String(sub.id)
    },
    ready: true,
    error: errors.paidUpi,
    onChange: setPay
  }), h(Field, {
    id: "rn-utr",
    label: "UPI transaction ID / UTR (optional)",
    icon: "key",
    error: errors.utr
  }, h("input", {
    id: "rn-utr",
    maxLength: 22,
    autoComplete: "off",
    value: utr,
    placeholder: "12-digit number from your UPI app",
    onChange: e => setUtr(e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 22))
  })), h(FilePick, {
    id: "rn-file",
    label: "Payment proof (screenshot) *",
    file,
    onPick: e => {
      const fl = e.target.files && e.target.files[0] || null;
      if (fl && fl.size > 5 * 1024 * 1024) {
        e.target.value = "";
        setFile(null);
        setErrors({
          file: "The file must be 5 MB or smaller."
        });
        return;
      }
      setFile(fl);
    },
    error: errors.file
  }), !GW_ON && h("div", {
    className: "wiz-nav full"
  }, h("span", null), h("button", {
    className: "btn",
    type: "submit",
    disabled: busy
  }, busy ? "Submitting…" : "Submit renewal payment ", h(Icon, {
    n: "send",
    className: "mv"
  })))), alert);
}
function QuotePage({
  plan
}) {
  return /*#__PURE__*/React.createElement("section", {
    className: "qpage wrap"
  }, /*#__PURE__*/React.createElement("div", {
    className: "container"
  }, /*#__PURE__*/React.createElement("a", {
    href: "#home",
    className: "qback"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "chevL"
  }), "Back to home"), /*#__PURE__*/React.createElement("div", {
    className: "qp-head enter"
  }, /*#__PURE__*/React.createElement("div", {
    className: "kicker"
  }, "Request a Quote"), /*#__PURE__*/React.createElement("h1", null, "Subscription form"), /*#__PURE__*/React.createElement("p", null, "Fill in your details to start overnight monitoring. All fields marked * are required. Need help? Call us on ", /*#__PURE__*/React.createElement("a", {
    className: "qp-tel",
    href: BIZ.tel
  }, BIZ.phone), ".")), /*#__PURE__*/React.createElement("div", {
    className: "qp-form"
  }, /*#__PURE__*/React.createElement("div", {
    className: "qpf-head"
  }, /*#__PURE__*/React.createElement("span", {
    className: "qc-ico"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "eye"
  })), /*#__PURE__*/React.createElement("div", null, /*#__PURE__*/React.createElement("h2", null, "Subscription details"), /*#__PURE__*/React.createElement("p", null, "Customer, property, equipment, payment and delivery details."))), /*#__PURE__*/React.createElement("div", {
    className: "qpf-body"
  }, /*#__PURE__*/React.createElement(SubscribeForm, {
    plan: plan
  })))));
}
function App() {
  const [plan, setPlan] = useKeptText("rdg-keep-plan", "");
  const [video, setVideo] = useState(null);
  // Brand film pops up by itself each time the home page opens, in place of the enquiry form.
  useEffect(() => {
    if (!FILM_POPUP || QUIET_VISIT || PROMO.length === 0 || readHash()) return;
    const t = setTimeout(() => {
      if (readHash()) return; // visitor already went to another page
      setVideo(v => v || PROMO.find(s => s.popup) || PROMO.find(s => s.stream) || PROMO[0]);
    }, 1800);
    return () => clearTimeout(t);
  }, []);
  const [prog, setProg] = useState(0);
  // the current route ("" = the home page; see "Addresses" at the top)
  const readHash = () => {
    const r = currentRoute();
    return r === "home" ? "" : r;
  };
  const [hash, setHash] = useState(readHash());
  const page = hash.startsWith("quote") ? "quote" : hash === "careers" || hash.startsWith("careers/") ? "careers" : hash === "distributor" ? "distributor" : SECTION_PAGE[hash] || "home";
  const kind = hash === "quote-subscription" ? "subscription" : hash === "quote-asset" ? "asset" : null;
  const prevPage = useRef(page);
  const prevHash = useRef(hash);
  useEffect(() => {
    const h = () => setHash(readHash());
    ["hashchange", "popstate", "rdg-route"].forEach(n => addEventListener(n, h));
    return () => ["hashchange", "popstate", "rdg-route"].forEach(n => removeEventListener(n, h));
  }, []);
  useEffect(() => {
    if (page !== prevPage.current || hash !== prevHash.current) {
      // a part of the page (e.g. #how on the Services page, #promo on home): go to it; else to the top
      const want = page === "home" && pendingScroll;
      pendingScroll = null;
      const el = want ? document.getElementById(want) : hash && hash !== page && document.getElementById(hash);
      if (el && (want || page === "home" || SECTION_PAGE[hash])) el.scrollIntoView();else if (page !== prevPage.current || hash === page || !hash) scrollTo(0, 0);
      prevPage.current = page;
      prevHash.current = hash;
    }
  }, [page, hash]);
  useReveal(page);
  useEffect(() => {
    const s = () => {
      const h = document.documentElement.scrollHeight - innerHeight;
      setProg(h > 0 ? scrollY / h : 0);
    };
    s();
    addEventListener("scroll", s, {
      passive: true
    });
    return () => removeEventListener("scroll", s);
  }, []);
  return /*#__PURE__*/React.createElement(React.Fragment, null, /*#__PURE__*/React.createElement("div", {
    className: "scrollbar",
    style: {
      transform: `scaleX(${prog})`
    }
  }), /*#__PURE__*/React.createElement(Topbar, null), /*#__PURE__*/React.createElement(Navbar, null), page === "quote" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(QuotePage, {
    kind: kind,
    plan: plan,
    setPlan: setPlan
  })) : page === "careers" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(Careers, null)) : page === "distributor" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(Distributor, null)) : page === "services" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(PageHead, {
    page: page
  }), lead(/*#__PURE__*/React.createElement(Services, null)), /*#__PURE__*/React.createElement(Protection, null), /*#__PURE__*/React.createElement(Steps, null)) : page === "sectors" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(PageHead, {
    page: page
  }), lead(/*#__PURE__*/React.createElement(Sectors, null))) : page === "plans" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(PageHead, {
    page: page
  }), lead(/*#__PURE__*/React.createElement(Plans, {
    setPlan: setPlan
  })), /*#__PURE__*/React.createElement(Rules, null)) : page === "contact" ? /*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(PageHead, {
    page: page
  }), lead(/*#__PURE__*/React.createElement(Contact, {
    plan: plan,
    setPlan: setPlan
  }))) :/*#__PURE__*/React.createElement("main", null, /*#__PURE__*/React.createElement(Hero, null), /*#__PURE__*/React.createElement(Trust, null), /*#__PURE__*/React.createElement(Services, null), PROMO.length > 0 && /*#__PURE__*/React.createElement(Promo, {
    onPlay: setVideo,
    hold: !!video
  }), SECTORS.length > 0 && /*#__PURE__*/React.createElement(Sectors, null), /*#__PURE__*/React.createElement(Protection, null), /*#__PURE__*/React.createElement(Steps, null), /*#__PURE__*/React.createElement(Plans, {
    setPlan: setPlan
  }), /*#__PURE__*/React.createElement(Rules, null), /*#__PURE__*/React.createElement(Contact, {
    plan: plan,
    setPlan: setPlan
  })), /*#__PURE__*/React.createElement(Footer, null), /*#__PURE__*/React.createElement(VideoModal, {
    slide: video,
    onClose: () => setVideo(null),
    onPick: d => setVideo(v => PROMO[(PROMO.indexOf(v) + d + PROMO.length) % PROMO.length])
  }), page === "home" && /*#__PURE__*/React.createElement(QuotePopup, {
    plan: plan,
    setPlan: setPlan
  }), /*#__PURE__*/React.createElement("nav", {
    className: "mbar",
    "aria-label": "Quick actions"
  }, /*#__PURE__*/React.createElement("a", {
    href: "#plans"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "card"
  }), "Plans"), /*#__PURE__*/React.createElement("a", {
    href: "#services"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "eye"
  }), "Services"), /*#__PURE__*/React.createElement("a", {
    href: "#quote",
    className: "go"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "send"
  }), "Request a Quote")), /*#__PURE__*/React.createElement("button", {
    className: "totop" + (prog > 0.08 ? "" : " hide"),
    onClick: () => scrollTo({
      top: 0,
      behavior: "smooth"
    }),
    "aria-label": "Back to top"
  }, /*#__PURE__*/React.createElement(Icon, {
    n: "arrowUp"
  })));
}
ReactDOM.createRoot(document.getElementById("root")).render( /*#__PURE__*/React.createElement(App, null));
