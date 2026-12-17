"""Builds the RedEye ERP user guides (one PDF for all roles + one PDF per role), the Technical Guide, the Roles and
Responsibilities guide, the START HERE sheet (docs/tech_docs.py) and the privacy policy PDF.

    python docs/make_guides.py "<output folder>" [--inventory <ui_inventory.txt>] [--privacy]

--privacy also rebuilds the privacy policy PDF (and its copy on the website) — only needed when its text changes.

Before writing anything it checks that every button / menu / heading / field named in the guide exists in the real
templates or code, and every quoted message exists in the code — so the guide matches the software.
"""
import datetime
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, PROJECT)

import guide_content as G  # noqa: E402

from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER, TA_LEFT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, KeepTogether, NextPageTemplate,  # noqa: E402
                                PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents  # noqa: E402

NAVY, BLUE, RED, INK, MUTED = (colors.HexColor(c) for c in ("#0b2a55", "#1558d6", "#e01b1b", "#0b1f3a", "#5b6b80"))
LINE, SOFT = colors.HexColor("#dfe6f1"), colors.HexColor("#f3f7fd")
TONES = {"tip": ("#e9f8ef", "#15803d", "Tip"), "info": ("#eaf1ff", "#1d4ed8", "Good to know"),
         "warn": ("#fff4e5", "#b45309", "Careful"), "promise": ("#eaf1ff", "#0b2a55", "Our promise")}
TODAY = datetime.date(2026, 12, 17)
VERSION = "Version 2.1 · %s" % TODAY.strftime("%d %B %Y")
LOGO = os.path.join(PROJECT, "website", "static", "website", "img", "logo-full.webp")


# ---------------------------------------------------------------------------
# 1. check the guide against the software
# ---------------------------------------------------------------------------

def _norm(s):
    s = html.unescape(s).replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return " ".join(s.split())


def corpus(inventory=None):
    texts = []
    for root in ("erp", "website", "redeye"):
        for dirpath, _dirs, files in os.walk(os.path.join(PROJECT, root)):
            if "migrations" in dirpath or "__pycache__" in dirpath or "vendor" in dirpath:
                continue
            for f in files:
                if f.endswith((".html", ".py", ".js", ".txt")) and not f.startswith("tests"):
                    texts.append(open(os.path.join(dirpath, f), encoding="utf-8", errors="ignore").read())
    if inventory and os.path.exists(inventory):
        texts.append(open(inventory, encoding="utf-8").read())
    raw = _norm("\n".join(texts))
    stripped = _norm(re.sub(r"<[^>]+>|\{%.*?%\}", " ", "\n".join(texts)))
    return raw, stripped


def verify(inventory=None):
    raw, stripped = corpus(inventory)
    bad = []
    for label in sorted(G.LABELS):
        n = _norm(label)
        if n not in raw and n not in stripped:
            bad.append("label: " + label)
    for msg in sorted(G.MESSAGES):
        n = _norm(msg)
        if n not in raw and n not in stripped:
            bad.append("message: " + msg)
    return bad


# ---------------------------------------------------------------------------
# 2. look
# ---------------------------------------------------------------------------

def fonts():
    base = r"C:\Windows\Fonts"
    for name, f in [("Seg", "segoeui.ttf"), ("Seg-B", "segoeuib.ttf"), ("Seg-I", "segoeuii.ttf"),
                    ("Seg-BI", "segoeuiz.ttf"), ("Seg-SB", "seguisb.ttf")]:
        pdfmetrics.registerFont(TTFont(name, os.path.join(base, f)))
    pdfmetrics.registerFontFamily("Seg", normal="Seg", bold="Seg-B", italic="Seg-I", boldItalic="Seg-BI")


def styles():
    s = {}
    s["body"] = ParagraphStyle("body", fontName="Seg", fontSize=10, leading=14.2, textColor=INK, spaceAfter=4)
    s["small"] = ParagraphStyle("small", parent=s["body"], fontSize=8.6, leading=11.5, textColor=MUTED)
    s["cell"] = ParagraphStyle("cell", parent=s["body"], fontSize=9.2, leading=12.6, spaceAfter=0)
    s["cellh"] = ParagraphStyle("cellh", parent=s["cell"], fontName="Seg-B", textColor=colors.white)
    s["chapter"] = ParagraphStyle("chapter", fontName="Seg-B", fontSize=19, leading=24, textColor=NAVY,
                                  spaceBefore=2, spaceAfter=8)
    s["task"] = ParagraphStyle("task", fontName="Seg-B", fontSize=12.5, leading=16, textColor=INK, spaceBefore=10,
                               spaceAfter=5, keepWithNext=1)
    s["stepn"] = ParagraphStyle("stepn", fontName="Seg-B", fontSize=9.5, leading=12, textColor=colors.white,
                                alignment=TA_CENTER)
    s["toc0"] = ParagraphStyle("toc0", fontName="Seg-SB", fontSize=11, leading=17, textColor=INK, leftIndent=0)
    s["toc1"] = ParagraphStyle("toc1", fontName="Seg", fontSize=9.5, leading=13.5, textColor=MUTED, leftIndent=14)
    s["lead"] = ParagraphStyle("lead", parent=s["body"], fontSize=11, leading=16, textColor=INK)
    return s


ST = None


class Chapter(Paragraph):
    """A chapter heading that goes into the table of contents."""
    toc_level = 0


class Task(Paragraph):
    toc_level = 1


class Doc(BaseDocTemplate):
    def __init__(self, path, title, subtitle, audience, **kw):
        super().__init__(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm,
                         bottomMargin=18 * mm, title=title, author="RedEye Digi Guard Pvt. Ltd.",
                         subject=subtitle, creator="RedEye Digi Guard ERP", **kw)
        self.cover_title, self.cover_sub, self.audience = title, subtitle, audience
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="f")
        self.addPageTemplates([PageTemplate(id="cover", frames=[frame], onPage=self.draw_cover),
                               PageTemplate(id="page", frames=[frame], onPage=self.draw_page)])
        self.toc_levels = (0, 1)

    def afterFlowable(self, f):
        level = getattr(f, "toc_level", None)
        if level is not None and level in self.toc_levels:
            self.notify("TOCEntry", (level, f.getPlainText(), self.page))

    def draw_cover(self, c, doc):
        w, h = A4
        c.saveState()
        c.setFillColor(NAVY)
        c.rect(0, h * 0.42, w, h * 0.58, stroke=0, fill=1)
        c.setFillColor(BLUE)
        c.rect(0, h * 0.42, w, 6, stroke=0, fill=1)
        c.setFillColor(RED)
        c.rect(0, h * 0.42 - 6, w * 0.35, 6, stroke=0, fill=1)
        try:
            img = ImageReader(LOGO)
            iw, ih = img.getSize()
            lw = 62 * mm
            lh = lw * ih / iw
            c.setFillColor(colors.white)
            c.roundRect(20 * mm - 5, h - 26 * mm - lh - 5, lw + 10, lh + 10, 8, stroke=0, fill=1)
            c.drawImage(img, 20 * mm, h - 26 * mm - lh, lw, lh, mask="auto")
        except Exception:
            pass
        c.setFillColor(colors.white)
        c.setFont("Seg-B", 30)
        c.drawString(20 * mm, h * 0.42 + 46 * mm, self.cover_title)
        c.setFont("Seg", 15)
        c.setFillColor(colors.HexColor("#c9dbff"))
        c.drawString(20 * mm, h * 0.42 + 34 * mm, self.cover_sub)
        c.setFillColor(INK)
        c.setFont("Seg-SB", 11)
        c.drawString(20 * mm, h * 0.42 - 24 * mm, self.audience)
        c.setFont("Seg", 10)
        c.setFillColor(MUTED)
        c.drawString(20 * mm, h * 0.42 - 31 * mm, VERSION)
        staff = "" if "clients" in self.audience else "Staff portal: %s   ·   " % G.STAFF_URL
        c.drawString(20 * mm, h * 0.42 - 38 * mm, staff + "Client portal: %s" % G.CLIENT_URL)
        c.setFont("Seg", 8.5)
        c.drawString(20 * mm, 14 * mm, "RedEye Digi Guard Pvt. Ltd. · %s" % G.SITE)
        c.restoreState()

    def draw_page(self, c, doc):
        w, h = A4
        c.saveState()
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        c.line(18 * mm, h - 13 * mm, w - 18 * mm, h - 13 * mm)
        c.setFont("Seg-SB", 8.5)
        c.setFillColor(NAVY)
        c.drawString(18 * mm, h - 11 * mm, "RedEye Digi Guard · " + self.cover_title)
        c.setFont("Seg", 8.5)
        c.setFillColor(MUTED)
        c.drawRightString(w - 18 * mm, h - 11 * mm, self.cover_sub)
        c.line(18 * mm, 12 * mm, w - 18 * mm, 12 * mm)
        c.drawString(18 * mm, 8 * mm, self.audience)
        c.drawRightString(w - 18 * mm, 8 * mm, "Page %d" % doc.page)
        c.restoreState()


# ---------------------------------------------------------------------------
# 3. building blocks
# ---------------------------------------------------------------------------

def P(text, style="body"):
    return Paragraph(text, ST[style])


def chapter(title, toc=True):
    return [CondPageBreak(60 * mm), Chapter(title, ST["chapter"]) if toc else P(title, "chapter")]


def note(kind, text):
    bg, fg, label = TONES[kind]
    t = Table([[P('<font name="Seg-B" color="%s">%s</font>&nbsp;&nbsp;%s' % (fg, label, text), "cell")]],
              colWidths=[174 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                           ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(fg)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    return [Spacer(1, 3), t, Spacer(1, 3)]


def steps(items):
    rows = [[P(str(i), "stepn"), P(text, "cell")] for i, text in enumerate(items, 1)]
    t = Table(rows, colWidths=[8 * mm, 166 * mm])
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
             ("LINEBELOW", (1, 0), (1, -2), 0.4, LINE)]
    for i in range(len(rows)):
        style += [("BACKGROUND", (0, i), (0, i), NAVY)]
    t.setStyle(TableStyle(style))
    return t


def table(head, rows, widths, zebra=True):
    data = [[P(h, "cellh") for h in head]] + [[P(c, "cell") for c in r] for r in rows]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("GRID", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 6),
             ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
    if zebra:
        style += [("BACKGROUND", (0, i), (-1, i), SOFT) for i in range(2, len(data), 2)]
    t.setStyle(TableStyle(style))
    return t


def bullets(items, style="body"):
    return [P("\u2022&nbsp;&nbsp;" + x, style) for x in items]


SHOT_DIR = os.path.join(HERE, "manual-screenshots")
# task title -> (screenshot, caption); phone screenshots are shown narrow
SHOTS = {
    "Log in to the staff portal": ("login", "The staff login page"),
    "Check in and check out (attendance)": ("dashboard-checkin", "Not checked in yet: the card at the top of the "
                                                                 "Dashboard"),
    "Notifications": ("notifications", "Notifications with their coloured tags"),
    "Reset a password, block or switch off a login": ("super-logins", "Logins & passwords (Super Admin)"),
    "Set working hours and check-in places": ("super-hours", "Working hours per role and work places"),
    "Create a staff login": ("hr-staff-new", "Create a staff login"),
    "Add or update a vendor": ("hr-vendor-new", "Add a vendor"),
    "The monthly salary sheet": ("hr-salary", "Salary sheets: choose the month"),
    "Check a new client's payment": ("acc-check-payment", "The payment check box on the client page"),
    "Pay a vendor": ("acc-vendor-payments", "Vendor payments"),
    "Start a job": ("mgr-start", "Start the job"),
    "Material from our stock + in-house fitter": ("mgr-stock-fitter", "Use our stock and an in-house CCTV Fitter"),
    "Material and installation by a vendor (proposal)": ("mgr-proposal", "The vendor proposal and its bill of "
                                                                         "material"),
    "Check the photos and onboard the client": ("mgr-onboard", "Check the details and onboard"),
    "Keep the stock correct": ("mgr-stock", "The Stock page"),
    "Review the night shift": ("mgr-shift-report", "Night-shift checks report"),
    "Observer leave / short time": ("mgr-cover", "Record leave / short time"),
    "Live stream: set up the rooms": ("live-rooms", "Live stream → Rooms: the rooms and who sends each one"),
    "Live stream: start, check and stop": ("live", "The Live stream page: on air, with every room below (example "
                                                   "pictures)"),
    "Send your room's picture (live stream)": ("live-send-phone", "Sending a room from a phone"),
    "Watch live": ("client-live", "Watching a room; tap another room to check it"),
    "Approve a vendor proposal (technical check)": ("tech-approvals", "Vendor approvals"),
    "Upload the installation photos": ("tech-photos", "Upload the installation photos"),
    "The hourly check (8 a night, from 10:30 PM)": ("obs-shift-phone", "Night shift checks on a phone"),
    "Record a visit": ("fme-visit-phone", "New visit on a phone"),
    "Bring in a client (and get your incentive)": ("fme-sales", "My sales"),
    "Log in for the first time": ("client-login", "The client login page"),
    "See where people are from (West Bengal map)": ("map", "The West Bengal map on the Dashboard (example records)"),
    "Set the salaries and the Field Marketing pay": ("super-pay-rules", "Pay rules"),
    "Change an offer after it was accepted": ("super-offer-change", "Change an accepted offer"),
    "Update the website (Admin panel)": ("super-site-settings", "Admin panel → Site settings"),
    "Employee records (HR Section)": ("hr-employees", "HR Section → Employees"),
    "Recruitment": ("hr-recruitment", "A job application with its recruitment steps"),
    "Attendance of all staff": ("hr-attendance", "Attendance (all staff)"),
    "Distributor applications": ("hr-distributor-step", "The next step of an application"),
    "The distributors' monthly commission": ("hr-commission", "A commission sheet"),
    "Follow the renewals": ("mgr-renewal-schedule", "Renewal schedule"),
    "Decide on a refund request": ("mgr-refund", "Approve or reject a refund"),
    "Check a renewal payment": ("acc-renewal", "A renewal payment to check"),
    "Pay a refund": ("acc-refund", "Record the refund"),
    "Approve and pay the distributors' commission": ("acc-commission", "The commission sheet for Accounts"),
    "Do an installation job": ("fit-jobs", "Your installation jobs"),
    "Pay for the next period (renewal)": ("web-renew-phone", "Renewal on the website"),
    "Ask for a refund": ("web-refund-phone", "Request a Refund on the website"),
    "Your page": ("client-home", "The client portal on a phone"),
}


# a second picture under the same task
MORE_SHOTS = {
    "Check in and check out (attendance)": ("checkout-off", "Checked in: the Check out button stays off until the duty "
                                                            "ends"),
}


def shot(title):
    return [x for shots in (SHOTS, MORE_SHOTS) if title in shots for x in picture(*shots[title])]


def picture(name, caption):
    from reportlab.platypus import Image
    path = os.path.join(SHOT_DIR, name + ".png")
    if not os.path.exists(path):
        return []
    iw, ih = ImageReader(path).getSize()
    phone = "phone" in name or name.startswith("client")
    w = (64 if phone else 168) * mm
    h = w * ih / iw
    cap = (125 if phone else 112) * mm
    if h > cap:
        w, h = w * cap / h, cap
    img = Image(path, width=w, height=h)
    t = Table([[img], [P(caption, "small")]], colWidths=[w + 4])
    t.setStyle(TableStyle([("BOX", (0, 0), (0, 0), 0.6, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    t.hAlign = "CENTER"
    return [Spacer(1, 4), KeepTogether([t]), Spacer(1, 4)]


def task_block(title, items, notes, toc=True):
    head = Task(title, ST["task"]) if toc else P(title, "task")
    out = [KeepTogether([head, steps(items)])]
    for kind, text in notes:
        out += note(kind, text)
    out += shot(title)
    return out


# ---------------------------------------------------------------------------
# 4. chapters
# ---------------------------------------------------------------------------

def role_intro(r):
    out = chapter(r["title"])
    out.append(P(r["who"], "lead"))
    if r["responsible"]:
        out.append(P("<b>You are responsible for</b>", "body"))
        out += bullets(r["responsible"])
    if r["menu"]:
        out.append(Spacer(1, 4))
        out.append(P("<b>Your menu</b> (left side of the staff portal; on a phone press the menu button at the top "
                      "left)", "body"))
        out.append(table(["Menu", "What it is"], [[G.M(m), d or "—"] for m, d in r["menu"]], [62, 112]))
    if r["daily"]:
        out.append(Spacer(1, 6))
        out.append(P("<b>Every day</b>", "body"))
        out += bullets(r["daily"])
    return out


def role_tasks(r, toc=True):
    out = []
    for title, items, notes in r["tasks"]:
        out += task_block(title, items, notes, toc)
    if r.get("key") in ("super", "mgr", "sys"):
        for title, items, notes in G.LIVE_TASKS:
            out += task_block(title, items, notes, toc)
    if r["alerts"]:
        out.append(P("Notifications you get", "task"))
        out.append(table(["Notification", "What it means", "What to do"], [list(a) for a in r["alerts"]],
                         [44, 70, 60]))
    if r["problems"]:
        out.append(P("If you see this", "task"))
        out.append(table(["Message", "What to do"], [list(p) for p in r["problems"]], [94, 80]))
    return out


def basics(toc=True):
    out = chapter("Staff portal basics")
    out.append(P("These steps are the same for every member of staff.", "lead"))
    for title, items, notes in G.common_staff():
        out += task_block(title, items, notes, toc)
    return out


def journey_chapter():
    out = chapter("How a client goes from the form to live")
    out.append(P("Each client moves through these steps. The status on the client page always says whose turn it "
                 "is, and that person gets a notification.", "lead"))
    out.append(table(["Step", "What happens", "Who", "Button"], [list(r) for r in G.journey()], [14, 70, 32, 58]))
    return out


MATRIX = [
    ("Approve / reject client payments", ["acc"]), ("Start a job", ["mgr"]),
    ("Use stock + in-house fitter", ["mgr"]), ("Send vendor proposals and work orders", ["mgr"]),
    ("Approve vendor proposals", ["tech", "sys"]), ("Pay vendors", ["acc"]), ("Install", ["fit"]),
    ("Upload installation photos", ["tech"]), ("Onboard clients to observers", ["mgr"]),
    ("Watch cameras, hourly checks, client messages", ["obs"]), ("Review night-shift checks", ["mgr"]),
    ("Record observer leave / cover", ["mgr", "tech", "sys", "obs"]),
    ("Live stream: rooms, start / stop", ["mgr", "sys"]),
    ("Send a room's picture (staff added to that room)", ["mgr", "sys", "obs"]),
    ("Approve / reject renewal payments", ["acc"]), ("Follow the renewal schedule", ["mgr", "acc"]),
    ("Decide on refund requests", ["mgr"]), ("Pay refunds", ["acc"]),
    ("Distributor applications and codes", ["hr", "mgr"]), ("Prepare the commission sheet", ["hr"]),
    ("Approve and pay commission", ["acc"]),
    ("Field visits and new clients", ["fme"]), ("Staff logins (most roles)", ["hr"]),
    ("HR records, recruitment, letters", ["hr"]), ("Vendor list", ["hr"]), ("Prepare + approve salary sheet", ["hr"]),
    ("Pay salaries", ["acc"]), ("Stock", ["mgr"]), ("West Bengal map on the dashboard", ["mgr"]),
]


def matrix_chapter():
    keys = ["hr", "mgr", "acc", "tech", "sys", "obs", "fit", "fme"]
    short = {"hr": "HR", "mgr": "Mgr", "acc": "Acc", "tech": "Tech", "sys": "Sys", "obs": "Obs", "fit": "Fitter",
             "fme": "FME"}
    out = chapter("Who is responsible for what")
    out.append(P("● = this role does it. The Super Admin can do everything. Only the Super Admin: roles, HR and Manager logins, "
                 "password resets, working hours and places, pay rules, changed offers, and the website content.", "lead"))
    rows = [[t] + ["●" if k in who else "" for k in keys] for t, who in MATRIX]
    t = table(["Task"] + [short[k] for k in keys], rows, [78] + [12] * 8)
    t.setStyle(TableStyle([("ALIGN", (1, 1), (-1, -1), "CENTER")]))
    out.append(t)
    return out


def problems_chapter():
    out = chapter("If something does not work")
    out.append(table(["Message", "What to do"], [list(p) for p in G.COMMON_PROBLEMS], [94, 80]))
    out += note("info", "Still stuck? Write down the exact message and the page, take a screenshot and send it to the "
                        "Super Admin.")
    return out


def toc():
    t = TableOfContents()
    t.levelStyles = [ST["toc0"], ST["toc1"]]
    t.dotsMinLevel = 0
    return t


# ---------------------------------------------------------------------------
# 5. documents
# ---------------------------------------------------------------------------

def build_full(path):
    doc = Doc(path, "ERP User Manual", "All roles — step by step", "For RedEye Digi Guard staff · Confidential")
    story = [NextPageTemplate("page"), PageBreak(), P("Contents", "chapter"), toc(), PageBreak()]
    story += chapter("How to use this guide")
    story.append(P("Find your role in the contents and follow its steps. Every button and menu name is printed in "
                   "<b>bold</b> exactly as it appears in the portal. Messages the portal shows are in "
                   "<i>“quotes”</i>.", "lead"))
    story += bullets(["Staff portal: <b>%s</b> (website → Login → Staff login)." % G.STAFF_URL,
                      "Client portal: <b>%s</b> (website → Login → Client login)." % G.CLIENT_URL,
                      "Works on phones and computers (Chrome, Edge, Safari or Firefox)."])
    story += basics()
    story += journey_chapter()
    story += matrix_chapter()
    for r in G.ROLES:
        story += role_intro(r)
        story += role_tasks(r)
    story += problems_chapter()
    doc.multiBuild(story)


def build_role(path, r):
    staff = r["key"] != "client"
    doc = Doc(path, "ERP User Manual" if staff else "Client Portal User Manual", r["title"],
              "For RedEye Digi Guard staff · Confidential" if staff else "For RedEye Digi Guard clients")
    doc.toc_levels = (0,)
    story = [NextPageTemplate("page"), PageBreak()]
    story += role_intro(r)
    if staff:
        story += basics(toc=False)
        if r["key"] in ("super", "mgr", "acc", "tech", "sys", "fme"):
            story += journey_chapter()
    story += chapter("Step by step")
    story += role_tasks(r, toc=False)
    if staff:
        story += problems_chapter()
    doc.multiBuild(story)


def build_privacy(path):
    from privacy_pdf import story as privacy_story
    doc = Doc(path, "Privacy Policy", "How we protect your data", "RedEye Digi Guard Pvt. Ltd.")
    doc.toc_levels = ()
    doc.multiBuild([NextPageTemplate("page"), PageBreak()] + privacy_story(ST, P, bullets, note))


def main():
    global ST
    out = sys.argv[1]
    inv = sys.argv[sys.argv.index("--inventory") + 1] if "--inventory" in sys.argv else None
    # build the text once so every label is registered, then check it
    G.common_staff(), G.journey()
    for r in G.ROLES:
        for m, _d in r["menu"]:
            G.M(m)
    bad = verify(inv)
    if bad:
        print("NOT BUILT — these do not match the software:")
        print("\n".join("  " + b for b in bad))
        sys.exit(1)
    print("checked %d labels and %d messages against the software: all found" % (len(G.LABELS), len(G.MESSAGES)))
    titles = {t for r in G.ROLES for t, _i, _n in r["tasks"]} | {t for t, _i, _n in G.common_staff()} | \
        {t for t, _i, _n in G.LIVE_TASKS}
    lost = [t for shots in (SHOTS, MORE_SHOTS) for t in shots
            if t not in titles or not os.path.exists(os.path.join(SHOT_DIR, shots[t][0] + ".png"))]
    if lost:
        print("NOT BUILT — screenshots without a matching step or file:", lost)
        sys.exit(1)
    print("%d screenshots placed" % (len(SHOTS) + len(MORE_SHOTS)))
    fonts()
    ST = styles()
    os.makedirs(out, exist_ok=True)
    made = []
    p = os.path.join(out, "RedEye ERP - User Manual (all roles).pdf")
    build_full(p)
    made.append(p)
    for r in G.ROLES:
        p = os.path.join(out, "RedEye ERP User Manual - %s.pdf" % r["file"])
        build_role(p, r)
        made.append(p)
    import tech_docs as T
    this = sys.modules[__name__]
    for name, build in (("00 START HERE", T.build_index), ("RedEye - Roles and Responsibilities", T.build_roles),
                        ("RedEye - Technical Guide", T.build_tech)):
        p = os.path.join(out, name + ".pdf")
        build(p, this)
        made.append(p)
    if "--privacy" in sys.argv:  # only when the policy text changed (website/privacy.py): it is also on the website
        p = os.path.join(out, "RedEye Digi Guard - Privacy Policy.pdf")
        build_privacy(p)
        made.append(p)
        # the website offers the same PDF on /privacy-policy/ ("Download PDF")
        import shutil
        from website import privacy
        web_copy = os.path.join(PROJECT, "website", "static", privacy.PDF)
        os.makedirs(os.path.dirname(web_copy), exist_ok=True)
        shutil.copyfile(p, web_copy)
        made.append(web_copy)
    for p in made:
        print("written:", os.path.basename(p))


if __name__ == "__main__":
    main()
