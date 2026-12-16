"""Screenshots for the user manual, taken from a local copy of the site with demo data (never the live site).

    python docs/take_screenshots.py <site, e.g. http://127.0.0.1:8010> <out folder> <state.json>

state.json holds the temporary Super Admin / client passwords and the demo records to open:
{"admin_pw": ..., "client_mobile": ..., "client_pw": ..., "ids": {"app_new": 5, "comm": 1, ...}} ("{app_new}" in an address below).
Demo staff log in with the local demo password (DEMO_PW). List pages are filtered to demo entries only.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

SITE, OUT, STATE = sys.argv[1].rstrip("/"), sys.argv[2], json.load(open(sys.argv[3]))
DEMO_PW = os.environ.get("DEMO_PW", "Demo-Pass-2026")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ONLY = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else set()  # just these files
DESK = {"width": 1280, "height": 760}
PHONE = {"width": 390, "height": 844}
os.makedirs(OUT, exist_ok=True)

STAFF = {"hr": "7894561230", "mgr": "9100000002", "acc": "9100000006", "tech": "9100000007", "sys": "9100000011",
         "obs": "9100000009", "fit": "9100000008", "fme": "9100000003"}

# (file, who, url, what: "page" | heading text of the box to capture, viewport)
SHOTS = [
    ("login", None, "/erp/login/", "page", DESK),
    ("dashboard-checkin", "acc", "/erp/", "page", DESK),
    ("checkin-phone", "fme", "/erp/attendance/", "page", PHONE),
    ("notifications", "mgr", "/erp/notifications/", "page", DESK),
    ("super-logins", "super", "/erp/logins/?q=Demo", "page", DESK),
    ("super-hours", "super", "/erp/attendance/settings/", "page", DESK),
    ("hr-staff-new", "hr", "/erp/staff/new/", "page", DESK),
    ("hr-vendor-new", "hr", "/erp/vendors/new/", "page", DESK),
    ("hr-salary", "hr", "/erp/salary/", "page", DESK),
    ("acc-check-payment", "acc", "/erp/clients/4/", "Check the payment", DESK),
    ("acc-vendor-payments", "acc", "/erp/proposals/", "page", DESK),
    ("mgr-start", "mgr", "/erp/clients/33/", "Payment granted — start the job", DESK),
    ("mgr-stock-fitter", "mgr", "/erp/clients/24/", "Use our stock and an in-house CCTV Fitter", DESK),
    ("mgr-proposal", "mgr", "/erp/clients/24/", "Or: send a proposal to a vendor", DESK),
    ("mgr-onboard", "mgr", "/erp/clients/32/", "Check the details and onboard", DESK),
    ("mgr-stock", "mgr", "/erp/stock/", "page", DESK),
    ("mgr-shift-report", "mgr", "/erp/shift/report/?observer=11", "page", DESK),
    ("mgr-cover", "mgr", "/erp/cover/", "Record leave / short time", DESK),
    ("live", "mgr", "/erp/live/", "page", DESK),
    ("tech-photos", "tech", "/erp/clients/21/", "Upload the installation photos", DESK),
    ("tech-approvals", "tech", "/erp/proposals/", "page", DESK),
    ("obs-shift", "obs", "/erp/shift/", "page", DESK),
    ("obs-shift-phone", "obs", "/erp/shift/", "page", PHONE),
    ("fme-visit-phone", "fme", "/erp/visits/new/", "page", PHONE),
    ("fme-sales", "fme", "/erp/sales/", "page", DESK),
    ("super-dashboard", "super", "/erp/", "page", DESK),
    ("map", "super", "/erp/", "#wb-map", DESK),
    ("super-pay-rules", "super", "/erp/salary/pay-rules/", "page", DESK),
    ("super-offer-change", "super", "/erp/hr/applications/{jobapp}/?change=offer", "#change-offer", DESK),
    ("super-admin-panel", "super", "/admin/", "page", DESK),
    ("super-site-settings", "super", "/admin/website/sitesettings/1/change/", "page", DESK),
    ("hr-offer-popup", "hr", "/erp/", "page", DESK),
    ("hr-recruitment", "hr", "/erp/hr/applications/{jobapp}/", "page", DESK),
    ("hr-employees", "hr", "/erp/hr/", "page", DESK),
    ("hr-distributors", "hr", "/erp/distributors/applications/?tab=all", "page", DESK),
    ("hr-distributor-step", "hr", "/erp/distributors/applications/{app_new}/", "Next step", DESK),
    ("hr-commission", "hr", "/erp/distributors/commission/{comm}/", "page", DESK),
    ("hr-attendance", "hr", "/erp/attendance/all/", "page", DESK),
    ("acc-commission", "acc", "/erp/distributors/commission/{comm}/", "page", DESK),
    ("acc-renewal", "acc", "/erp/renewals/{ren}/", "page", DESK),
    ("acc-refund", "acc", "/erp/refunds/{refund_pay}/", "Pay the refund", DESK),
    ("mgr-renewal-schedule", "mgr", "/erp/renewals/schedule/", "page", DESK),
    ("mgr-refund", "mgr", "/erp/refunds/{refund}/", "Approve the refund?", DESK),
    ("mgr-clients", "mgr", "/erp/clients/?q=Demo", "page", DESK),
    ("sys-observers", "sys", "/erp/observers/", "page", DESK),
    ("fit-jobs", "fit", "/erp/clients/", "page", DESK),
    ("web-subscribe-phone", None, "/subscribe/", "page", PHONE),
    ("web-renew-phone", None, "/subscribe/?renew=1", "page", PHONE),
    ("web-refund-phone", None, "/?refund=1", "page", PHONE),
    ("client-login", None, "/client/login/", "page", PHONE),
    ("client-home", "client", "/client/", "page", PHONE),
]

BOX_JS = """(title) => {
  window.scrollTo(0, 0);
  if (title.startsWith('#')) {  // an element by its id instead of a heading
    const e = document.querySelector(title).getBoundingClientRect();
    return {x: Math.max(0, e.left - 6), y: Math.max(0, e.top - 6), w: e.width + 12, h: Math.min(e.height, 900) + 12};
  }
  const hs = [...document.querySelectorAll('main h1, main h2, main h3')];
  const h = hs.find(e => e.textContent.replace(/\\s+/g, ' ').trim().includes(title));
  if (!h) return null;
  const box = h.closest('section, form.card, .card') || h.parentElement;
  const r = box.getBoundingClientRect();
  return {x: Math.max(0, r.left - 6), y: Math.max(0, r.top - 6), w: r.width + 12, h: Math.min(r.height, 900) + 12};
}"""

# never show a password (or the temporary admin's name) in a screenshot: replaced in the page before capturing
HIDE = {t: "••••••••" for t in os.environ.get("HIDE_TEXT", "").split("|") if t}
HIDE["livetest-tmp"] = "admin"
HIDE_JS = """(pairs) => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { for (const [a, b] of pairs) if (n.nodeValue.includes(a)) n.nodeValue = n.nodeValue.split(a).join(b); }
  document.querySelectorAll('input').forEach(i => { for (const [a, b] of pairs) if (i.value.includes(a)) i.value = b; });
}"""


def login(ctx, who):
    page = ctx.new_page()
    if who is None:
        return page
    if who == "client":
        page.goto(SITE + "/client/login/")
        page.fill("input[name=mobile]", STATE["client_mobile"])
        page.fill("input[name=password]", STATE["client_pw"])
    else:
        page.goto(SITE + "/erp/login/")
        page.fill("input[name=mobile]", "livetest-tmp" if who == "super" else STAFF[who])
        page.fill("input[name=password]", STATE["admin_pw"] if who == "super" else DEMO_PW)
    page.press("input[name=password]", "Enter")
    page.wait_for_load_state("load")
    return page


def main():
    made = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=EDGE, headless=True)
        pages = {}
        for name, who, url, what, vp in SHOTS:
            if ONLY and name not in ONLY:
                continue
            url = url.format(**STATE.get("ids", {}))
            key = (who, vp["width"])
            if key not in pages:
                ctx = b.new_context(viewport=vp, device_scale_factor=2, is_mobile=vp is PHONE, has_touch=vp is PHONE,
                                    geolocation={"latitude": 22.5726, "longitude": 88.3639},
                                    permissions=["geolocation"])
                pages[key] = login(ctx, who)
            page = pages[key]
            page.goto(SITE + url)
            page.wait_for_load_state("load")
            page.wait_for_timeout(900)
            page.evaluate(HIDE_JS, list(HIDE.items()))
            path = os.path.join(OUT, name + ".png")
            if what == "page":
                page.screenshot(path=path)
            else:
                box = page.evaluate(BOX_JS, what)
                if not box:
                    print("MISSING box", what, "on", url)
                    continue
                page.screenshot(path=path, full_page=True, clip={"x": box["x"], "y": box["y"],
                                                                  "width": box["w"], "height": box["h"]})
            made.append(name)
        b.close()
    print("screenshots:", len(made), "/", len(SHOTS))


main()
