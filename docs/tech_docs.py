"""The Technical Guide, the Roles and Responsibilities guide and the START HERE sheet (built by docs/make_guides.py).

The technical guide names no address, key, password or folder of the live server: those are in the private server notes.
"""
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, PageBreak, Spacer

import guide_content as G

NAVY, BLUE, INK, MUTED, LINE, SOFT = (colors.HexColor(c) for c in
                                      ("#0b2a55", "#1558d6", "#0b1f3a", "#5b6b80", "#b9c6da", "#f3f7fd"))


def architecture():
    """Who talks to what, top to bottom."""
    w, h = 174 * mm, 118 * mm
    d = Drawing(w, h)

    def box(x, y, bw, bh, title, lines, strong=False):
        x, y, bw, bh = x * mm, y * mm, bw * mm, bh * mm
        d.add(Rect(x, y, bw, bh, rx=5, ry=5, fillColor=NAVY if strong else SOFT, strokeColor=NAVY, strokeWidth=0.8))
        d.add(String(x + bw / 2, y + bh - 12, title, fontName="Seg-B", fontSize=9, textAnchor="middle",
                     fillColor=colors.white if strong else INK))
        for i, line in enumerate(lines):
            d.add(String(x + bw / 2, y + bh - 23 - i * 10, line, fontName="Seg", fontSize=7.6, textAnchor="middle",
                         fillColor=colors.HexColor("#c9dbff") if strong else MUTED))

    def arrow(x1, y1, x2, y2, text="", side=1):
        x1, y1, x2, y2 = x1 * mm, y1 * mm, x2 * mm, y2 * mm
        d.add(Line(x1, y1, x2, y2, strokeColor=BLUE, strokeWidth=1.1))
        if x1 == x2:
            s = 1 if y2 > y1 else -1
            d.add(Polygon([x2, y2, x2 - 3, y2 - 6 * s, x2 + 3, y2 - 6 * s], fillColor=BLUE, strokeColor=BLUE))
        else:
            s = 1 if x2 > x1 else -1
            d.add(Polygon([x2, y2, x2 - 6 * s, y2 - 3, x2 - 6 * s, y2 + 3], fillColor=BLUE, strokeColor=BLUE))
        if text:
            d.add(String((x1 + x2) / 2 + (4 if x1 == x2 else 0), (y1 + y2) / 2 + (-3 if x1 == x2 else 4), text,
                         fontName="Seg", fontSize=7.4, fillColor=MUTED, textAnchor="start" if x1 == x2 else "middle"))

    box(0, 98, 174, 18, "Visitors, clients and staff", ["Phone or computer with Chrome, Edge, Safari or Firefox"])
    box(0, 70, 112, 18, "Amazon CloudFront", ["One front door for the website, the ERP and the client portal (HTTPS)"])
    box(124, 70, 50, 18, "Amazon S3", ["Website films (HLS video)"])
    box(0, 2, 112, 58, "", [])
    d.add(String(4 * mm, 55.5 * mm, "One Ubuntu server (Amazon EC2)", fontName="Seg-B", fontSize=9, fillColor=INK))
    box(4, 38, 104, 14, "nginx", ["HTTPS, static files, limits, hand-over to the app"], True)
    box(4, 18, 50, 14, "gunicorn + Django", ["website · ERP · client portal · admin"], True)
    box(58, 18, 50, 14, "MediaMTX", ["live pictures of the control rooms"], True)
    box(4, 4, 32, 10, "MySQL 8", [], True)
    box(39, 4, 33, 10, "Private files", [], True)
    box(75, 4, 33, 10, "Timers (cron)", [], True)
    box(124, 40, 50, 14, "Google mail", ["emails to staff, clients, vendors"])
    box(124, 22, 50, 14, "HDFC SmartGateway", ["online payments (bank test now)"])
    box(124, 4, 50, 14, "OpenStreetMap", ["address from a visit's location"])
    arrow(56, 98, 56, 88, "HTTPS")
    arrow(112, 79, 124, 79)
    arrow(56, 70, 56, 60, "HTTPS, only from CloudFront addresses")
    arrow(29, 38, 29, 32)
    arrow(83, 38, 83, 32)
    arrow(20, 18, 20, 14)
    for y in (47, 29, 11):
        arrow(112, y, 124, y)
    return d


def build_tech(path, M):
    P, table, chapter, bullets, note, steps = M.P, M.table, M.chapter, M.bullets, M.note, M.steps
    doc = M.Doc(path, "Technical Guide", "Technology, structure and operation",
                "For developers and IT support · Confidential")
    doc.toc_levels = (0,)

    def h(text):
        return M.P(text, "task")
    s = [NextPageTemplate("page"), PageBreak(), P("Contents", "chapter"), M.toc(), PageBreak()]

    s += chapter("The system in one page")
    s.append(P("RedEye Digi Guard runs one web application with four parts: the public website, the staff portal (ERP), "
               "the client portal and the admin panel. All four share one code base, one database and one server.", "lead"))
    s.append(table(["Part", "Address", "Who uses it"], [
        ["Website", G.SITE, "Everyone: services, plans, Subscription form, renewal, refund, careers, distributor page"],
        ["Staff portal (ERP)", G.STAFF_URL, "Staff, by role"],
        ["Client portal", G.CLIENT_URL, "Clients: plan, status, night messages, live view"],
        ["Admin panel", G.SITE + "/admin/", "Super Admin. HR sees only the HR records there"],
        ["Bank test site", "uat.redeyedigiguard.com", "HDFC Bank's testers. A separate copy with its own database and no "
                                                     "real clients. It sends no email."],
    ], [36, 58, 80]))
    s.append(Spacer(1, 8))
    s.append(KeepTogether([P("<b>How the parts connect</b>"), architecture()]))

    s += chapter("Technical stack")
    s.append(table(["Layer", "Technology", "Version", "Used for"], [
        ["Language", "Python", "3.12 (server)", "All server code. Works from 3.9, so it also runs on the office PC"],
        ["Framework", "Django", "4.2 LTS", "Pages, forms, database access, logins, admin panel"],
        ["App server", "gunicorn", "27.0", "3 workers with 4 threads each"],
        ["Web server", "nginx", "1.24", "HTTPS, static files, request limits"],
        ["Database", "MySQL", "8.0", "Live site. The office PC uses SQLite"],
        ["Operating system", "Ubuntu Server", "24.04 LTS", "2 CPUs, 2 GB memory + 2 GB swap, 19 GB disk"],
        ["Hosting", "Amazon EC2, CloudFront, S3", "—", "Server, front door / cache, film storage (Mumbai)"],
        ["Front end", "React, plain JavaScript and CSS", "—", "The website page is React, kept inside the project. The "
                                                             "ERP is server-made HTML with small scripts. No build step"],
        ["Charts and map", "Own SVG scripts", "—", "Dashboard charts and the West Bengal map; no outside library"],
        ["Live video", "MediaMTX; WebRTC in, HLS out; hls.js", "1.21", "Control-room pictures to clients"],
        ["PDF files", "ReportLab", "5.1", "Offer and joining letters, bills of material, these manuals"],
        ["Pictures", "Pillow", "13.0", "Checks and shrinks uploaded photos"],
        ["Static files", "WhiteNoise", "6.12", "File names with a content hash, so browsers load a changed file at once"],
        ["Email", "Google mail (SMTP)", "—", "All automatic emails"],
        ["Certificates", "Let's Encrypt (certbot)", "—", "Renew by themselves"],
        ["Payments", "UPI QR code; HDFC SmartGateway", "—", "UPI is in use. HDFC is under the bank's test"],
        ["Source code", "Git, GitHub", "—", "Branch main is the live code"],
    ], [28, 46, 24, 76]))

    s += chapter("How the code is organised")
    s.append(P("The project has three Python packages. <b>redeye</b> holds the settings and the main addresses, "
               "<b>website</b> the public site, and <b>erp</b> the staff and client portals. Each business rule lives in "
               "one file; the views files only show pages and call those rules."))
    s.append(table(["File", "What it does"], [
        ["redeye/settings.py", "All settings. Values come from environment variables or the .env file"],
        ["website/views.py, models.py", "Home page data, Subscription form, enquiries, careers, distributor form"],
        ["website/catalog.py", "Fixed lists and plans. Keep in step with the same lists in static/website/js/app.js"],
        ["website/gateway.py, views_pay.py", "HDFC SmartGateway: start, signature check, webhook, order status, amount check"],
        ["website/upi.py", "The UPI QR code with the exact amount and reference"],
        ["website/validators.py, security.py", "Upload checks, visitor address, hourly limits of the public forms"],
        ["website/seo.py, policies.py, privacy.py", "Search engine data, customer policies, privacy policy"],
        ["erp/access.py", "Who may do what. Every page asks this file"],
        ["erp/workflow.py", "The client's path from payment to live"],
        ["erp/purchase.py, stock.py", "Vendor proposals, work orders, payments; stock and kits"],
        ["erp/renewals.py, refunds.py, distributors.py", "Renewals, refunds, distributors and commission"],
        ["erp/salary.py", "Salary sheets and Field Marketing pay"],
        ["erp/recruitment.py", "Interview, offer, changed offer, joining letter (PDF and email)"],
        ["erp/attendance.py, shift.py, cover.py", "Check-in by location, check-out from the end of the duty, night-shift checks, observer cover"],
        ["erp/live.py", "Live stream rooms, permissions to send and watch, viewer records"],
        ["erp/geo.py", "The West Bengal map: finds the district and town of each record"],
        ["erp/alerts.py", "Automatic reminders and alerts"],
        ["erp/client_portal.py, logins.py", "Client logins; password resets and blocks"],
        ["deploy/", "Server set-up, update, backup and test-site scripts, nginx and service files"],
        ["docs/", "The source of these manuals and of the map data"],
    ], [66, 108]))

    s += chapter("The database")
    s.append(P("Django creates and changes the tables with migrations (numbered files in each package). The main tables:"))
    s.append(table(["Area", "Tables"], [
        ["Website content", "Site settings, Contact persons, Sectors, Brand films, Service rules, Job openings, Perks, "
                            "Distributor programme settings"],
        ["West Bengal places", "Districts, Police stations, Post offices, Fire stations"],
        ["Forms received", "Enquiries, Subscriptions, Job applications, Distributor applications"],
        ["Client work", "Client jobs, Job events (history), Installation photos, Observer assignments, Client portal "
                        "logins, Messages to clients"],
        ["Money from clients", "Subscriptions, Renewal payments, Online payments (HDFC), Refund requests, Refund codes"],
        ["Vendors and stock", "Vendors (with the place the firm is from), Vendor proposals and payments, Stock items, "
                              "Kit parts, Stock movements"],
        ["Staff", "Roles, Staff logins, HR records, Recruitment, Offer changes, Letter settings"],
        ["Attendance and shifts", "Work locations, Attendance rules, Attendance, Night-shift checks, Duty covers, Field "
                                  "visits"],
        ["Pay", "Pay rules, Salary sheets and lines, Distributors, Commission sheets and lines"],
        ["Live stream", "Sessions, Rooms, Room pictures, Viewers"],
        ["Messages", "Notifications, Emails sent, Automatic alerts sent"],
    ], [42, 132]))
    s += note("info", "Two kinds of uploaded files: public ones (films, brochures, job PDFs) are served directly; private "
                      "ones (payment proofs, CVs, HR documents, shift photos) are outside the public folder and open "
                      "only through a page that checks the login and the role.")

    s += chapter("Logins, roles and permissions")
    s += bullets([
        "One user table. Staff log in with a mobile number, clients with the mobile number of their Subscription form. The "
        "Super Admin is a Django superuser.",
        "Each role has a list of permissions (capabilities) such as approve_payments or manage_vendors. Pages check the "
        "permission, not the role name, so a new role needs no new code.",
        "A new login gets the first password set in ERP_DEFAULT_PASSWORD. It is emailed with the user name, and the person "
        "must choose their own at the first login.",
        "Staff must check in at their work place before they can save anything. The Super Admin does not.",
        "The West Bengal map on the dashboard is shown to the Super Admin and the Manager. The Manager sees names, codes and "
        "towns, but no phone numbers or addresses of employees.",
    ])
    s.append(Spacer(1, 4))

    s += chapter("Security")
    s.append(table(["Subject", "What is in place"], [
        ["Connection", "HTTPS everywhere, HSTS for one year, secure cookies, login ends after 12 hours"],
        ["Login", "Wrong passwords: 15 minutes wait after several tries, per person and per address. Passwords are stored "
                  "as hashes only"],
        ["Forms", "CSRF protection, hourly limits per visitor, checks on the server for every field"],
        ["Uploads", "Type, content and size are checked (5 MB); files never run on the server"],
        ["Browser rules", "Content Security Policy: scripts only from our own site"],
        ["Payments", "The amount is worked out on the server. HDFC answers are checked by signature and then confirmed with "
                     "the bank's order status. Card data never reaches our server"],
        ["Private data", "Aadhaar numbers are hidden in exports. HR documents: only HR and the Super Admin"],
        ["Links by email", "Offer, vendor proposal and password links use long random codes"],
        ["Server", "Ubuntu security updates install by themselves. Server login by key only, from the office network"],
        ["Secrets", "Only in the server's .env file. Never in the code, on GitHub, in a chat or in these documents"],
    ], [34, 140]))

    s += chapter("Automatic work")
    s.append(table(["When", "What"], [
        ["Every 5 minutes", "Alerts: late check-in, missing check-out, hourly check due or missed, clients with fewer than 3 "
                            "messages, live picture lost, renewal reminders (between 9 AM and 8 PM)"],
        ["2:30 AM every day", "Database backup on the server, kept for 14 days"],
        ["6:30 AM", "The live stream closes"],
        ["End of each duty", "The Check out button switches on (the server checks the time too). A check-out still missing "
                             "12 hours later is closed at the end of the duty and HR is told"],
        ["On events", "Emails and notifications when a step is done, for example a payment approved"],
        ["Twice a day", "Certificate renewal check"],
    ], [38, 136]))
    s += note("warn", "The backups are on the same server as the database. Download a copy regularly and keep it in a safe "
                      "place outside the server.")

    s += chapter("Live stream")
    s += steps_list(steps, [
        "The Manager, the System Admin or the Super Admin starts the stream. Every room that is on gets a secret sending key.",
        "The phone or computer in the room sends its picture with WebRTC to MediaMTX. MediaMTX asks Django if this key may "
        "send.",
        "Clients receive HLS video from our own address. Django checks each client before the first picture.",
        "Nothing is recorded. The database keeps only who watched and for how long.",
    ])

    s += chapter("Payments")
    s += bullets([
        "<b>Subscription and renewal by UPI:</b> the page shows a QR code with the amount and a reference. The client fills in "
        "the UTR number and the proof; Accounts checks it against the bank statement.",
        "<b>HDFC SmartGateway:</b> ready in the code and switched off on the live site. The bank tests it on the test site. It "
        "starts on the live site when the live key is in the server's .env file and the mode is set to live.",
        "<b>Asset cost:</b> cash or cheque, checked by Accounts.",
        "Plans: Monthly, Quarterly (5% off), Yearly (pay for 11 months, get 12). GST is 18%.",
    ])
    s.append(Spacer(1, 4))

    s += chapter("Work on the code")
    s.append(KeepTogether([h("Start it on an office PC (Windows)"), steps([
        "Install Python 3.9 or newer and Git. Get the code from GitHub.",
        "In the project folder: <b>pip install -r requirements.txt</b>",
        "Copy <b>.env.example</b> to <b>.env</b>, set DJANGO_DEBUG=1 and choose your own ERP_DEFAULT_PASSWORD.",
        "<b>python manage.py migrate</b>, then <b>python manage.py seed_site</b>, then <b>python manage.py "
        "createsuperuser</b>.",
        "<b>python manage.py runserver</b> and open http://127.0.0.1:8000/",
    ])]))
    s.append(KeepTogether([h("Before every update of the live site"), steps([
        "Run all the tests: <b>python manage.py test</b>. There are more than 330 and they take about 30 minutes. All must "
        "pass.",
        "Look at the changed pages on a computer and on a phone size.",
        "Make a backup of the live database and of the settings.",
        "Pack the code without .env, the database and private files, and check the bundle for secrets.",
        "Copy the bundle to the server and run the <b>deploy/server-setup.sh</b> that is inside this bundle, not the older "
        "copy on the server. The site keeps answering during the update.",
        "Check the pages, the services and the error log. Then commit and push to GitHub.",
    ])]))
    s += note("warn", "An update never overwrites the live database, uploaded files or .env. Do not change them by hand "
                      "without a backup.")

    s += chapter("Settings (names only)")
    s.append(P("The values are in the server's .env file. The list with explanations is in .env.example."))
    s.append(table(["Group", "Names"], [
        ["Django", "DJANGO_SECRET_KEY, DJANGO_DEBUG, DJANGO_ALLOWED_HOSTS, DJANGO_CSRF_TRUSTED_ORIGINS, "
                   "DJANGO_CANONICAL_HOST, DJANGO_SESSION_SECONDS, DJANGO_HSTS_SECONDS, SITE_URL"],
        ["Database", "DJANGO_DB_ENGINE, DJANGO_DB_NAME, DJANGO_DB_USER, DJANGO_DB_PASSWORD, DJANGO_DB_HOST, DJANGO_DB_PORT"],
        ["Files", "DJANGO_MEDIA_ROOT, DJANGO_PRIVATE_MEDIA_ROOT, DJANGO_CACHE_DIR"],
        ["Email", "EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL, EMAIL_REPLY_TO, "
                  "CLIENT_EMAIL_RESET"],
        ["ERP", "ERP_DEFAULT_PASSWORD, ERP_ATTENDANCE_GATE, ERP_AUTO_ALERTS, ERP_DAILY_VISIT_TARGET, FORM_LIMIT_TIMES"],
        ["HDFC Bank", "HDFC_SG_MODE (off, uat, live), HDFC_SG_MERCHANT_ID, HDFC_SG_CLIENT_ID, HDFC_SG_API_KEY, "
                      "HDFC_SG_RESPONSE_KEY, HDFC_SG_BASE_URL, HDFC_SG_WEBHOOK_USER, HDFC_SG_WEBHOOK_PASSWORD"],
        ["Live stream", "LIVE_ENABLED, LIVE_HLS_URL, LIVE_WEBRTC_URL, LIVE_API_URL, LIVE_AUTH_SECRET, LIVE_ANY_TIME"],
    ], [28, 146]))

    s += chapter("If something goes wrong")
    s.append(table(["What you see", "Where to look"], [
        ["The site does not open", "The services redeye (app), nginx and mysql on the server; then CloudFront"],
        ["Error page 500", "The log of the redeye service. The exact error is there"],
        ["A change is not visible", "Website content: wait a few minutes (cache). Code: check that the update finished"],
        ["No emails", "ERP → Admin panel → Emails sent: the status shows sent, saved or failed. Google blocks mail when the "
                      "app password changed"],
        ["Someone cannot send a form with a file", "The message on their screen. “Could not open the file”: save the file on "
                                                   "the phone and choose it again. Nothing in the nginx log means the form "
                                                   "never left the phone"],
        ["Live picture missing", "The service redeye-live (MediaMTX); then the room's phone or computer"],
        ["Online payment not confirmed", "Renewal payments → Online payments (HDFC) → Check"],
        ["Dot at the wrong place on the map", "The district, town or PIN code of that record. The place files are in erp/data"],
    ], [54, 120]))

    s += chapter("Data from outside and licences")
    s.append(table(["Data", "Source", "Licence"], [
        ["District borders of the map", "geoBoundaries (India, level 2)", "ODbL 1.0"],
        ["Towns and villages of the map", "OpenStreetMap contributors; GeoNames", "ODbL 1.0; CC BY 4.0"],
        ["Address from a visit's location", "OpenStreetMap (Nominatim)", "ODbL 1.0"],
        ["React, hls.js, Django, MediaMTX and the other packages", "Their projects", "Open source (MIT, BSD, Apache)"],
    ], [66, 66, 42]))
    s.append(P("The credit line under the map must stay: the licences ask for it.", "small"))
    doc.multiBuild(s)


def steps_list(steps, items):
    return [steps(items), Spacer(1, 4)]


def build_roles(path, M):
    """Who does what, with whom: one short section per role."""
    doc = M.Doc(path, "Roles and Responsibilities", "Who does what at RedEye Digi Guard",
                "For RedEye Digi Guard staff · Confidential")
    doc.toc_levels = (0,)
    s = [NextPageTemplate("page"), PageBreak(), M.P("Contents", "chapter"), M.toc(), PageBreak()]
    s += M.matrix_chapter()
    s += M.journey_chapter()
    s += M.chapter("Other work that passes between roles")
    s.append(M.table(["Work", "Order"], [
        ["Check-in and check-out", "Everyone checks in and out on their own → Check out opens when the duty ends → to leave "
                                   "earlier: HR or the Super Admin enters the check-out"],
        ["Monthly salary", "Super Admin sets the pay rules → HR prepares and approves the sheet → Accounts pays → every "
                           "employee is told"],
        ["Renewal", "Client pays → Accounts checks and approves → the next payment date moves on"],
        ["Refund", "Client asks on the website → Manager approves → Accounts pays"],
        ["Distributor", "Applicant fills the form → HR or Manager: shortlist, meeting, approve → code by email"],
        ["Distributor commission", "HR prepares the sheet → Accounts approves and pays → each distributor is told"],
        ["New employee", "Application → HR: interview, offer → applicant accepts → joining letter → HR record → login"],
        ["Changed offer", "Super Admin changes the accepted offer → the person gets the new letter"],
        ["Vendor", "HR adds the vendor with PAN, GST and place → Manager sends a proposal → Technical Head and System Admin "
                   "approve → work order → Accounts pays"],
        ["Observer leave", "Observer asks or Manager records it → the cover is told and takes over the cameras"],
    ], [42, 132]))
    for r in G.ROLES:
        if r["key"] == "client":
            continue
        s += M.chapter(r["title"])
        s.append(M.P(r["who"], "lead"))
        s.append(M.P("<b>Responsible for</b>"))
        s += M.bullets(r["responsible"])
        s.append(M.P("<b>Every day</b>"))
        s += M.bullets(r["daily"])
        s.append(M.P("The steps are in “RedEye ERP User Manual - %s”." % r["file"], "small"))
    doc.multiBuild(s)


def build_index(path, M):
    doc = M.Doc(path, "Start Here", "Which document is for whom", "For RedEye Digi Guard staff · Confidential")
    s = [NextPageTemplate("page"), PageBreak()]
    s += M.chapter("Which document do I need?")
    s.append(M.table(["You are", "Open this"], [
        [r["title"], "RedEye ERP User Manual - %s" % r["file"]] for r in G.ROLES if r["key"] != "client"] + [
        ["A client", "RedEye ERP User Manual - 10 Client portal. This is the only one to give to clients, with the "
                     "privacy policy"],
        ["Owner or trainer", "RedEye ERP - User Manual (all roles): everything in one file"],
        ["Anyone who asks “who does this?”", "RedEye - Roles and Responsibilities"],
        ["Developer or IT support", "RedEye - Technical Guide"],
        ["Anyone who asks about personal data", "RedEye-Digi-Guard-Privacy-Policy"]], [62, 112]))
    s.append(Spacer(1, 8))
    s.append(M.P("New in version 2.1 (17 December 2026)", "task"))
    s += M.bullets([
        "Check out opens only when your duty ends. To leave earlier, ask HR or the Super Admin",
        "HR and the Super Admin: “Set check-out” in Attendance (all staff) starts with the current time",
        "Website forms: a CV or photo chosen from WhatsApp, Drive or iCloud is sent more reliably, with a clear message if "
        "the file cannot be opened",
        "West Bengal map: it also finds a vendor by the address typed under the areas served, and names who is missing",
    ])
    s.append(M.P("New in version 2.0", "task"))
    s += M.bullets([
        "West Bengal map on the dashboard of the Super Admin and the Manager, and in the Admin panel",
        "Distributors: applications, meetings, codes and monthly commission",
        "Renewals on the website, with reminders and the check by Accounts",
        "Refund requests",
        "Pay rules set by the Super Admin; Field Marketing pay by the number of successful clients",
        "An accepted offer can be changed, with a revised letter",
        "Vendors: PAN, GST and the place the firm is from",
        "The first password now comes by email",
    ])
    s += M.note("warn", "Give each person only their own manual. The Technical Guide and the manual for all roles are not for "
                        "clients, vendors or distributors.")
    doc.multiBuild(s)
