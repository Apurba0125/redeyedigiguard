"""Text of the RedEye ERP user guides (one chapter per role). Built into PDFs by docs/make_guides.py.

Every button / menu / heading / field shown to the reader goes through B(), M(), H() or F(), and every message the
software prints goes through Q(): make_guides.py checks each one against the real templates and code, so the guide
never names a button that does not exist.
"""
from xml.sax.saxutils import escape

LABELS, MESSAGES = set(), set()


def _lab(text, kind):
    LABELS.add(text)
    return "<b>%s</b>" % escape(text)


def B(text):  # a button
    return _lab(text, "button")


def M(text):  # a menu item in the left sidebar
    return _lab(text, "menu")


def H(text):  # a heading / box on a page
    return _lab(text, "heading")


def F(text):  # a field on a form
    return _lab(text, "field")


def Q(text):  # a message the software shows (checked against the code)
    MESSAGES.add(text)
    return "<i>“%s”</i>" % escape(text)


SITE = "www.redeyedigiguard.com"
STAFF_URL = "www.redeyedigiguard.com/erp/"
CLIENT_URL = "www.redeyedigiguard.com/client/"


# ---------------------------------------------------------------------------
# shared chapters (every staff member)
# ---------------------------------------------------------------------------

def common_staff():
    return [
        ("Log in to the staff portal", [
            "Open %s on your phone or computer. Press %s at the top right, then %s. (Or type %s.)" % (
                SITE, "<b>Login</b>", "<b>Staff login</b>", STAFF_URL),
            "Type your %s (10 digits, the one HR registered) and your %s, then press %s." % (
                F("Mobile number"), F("Password"), B("Log in")),
            "First time only: use the first password from the email you got when your login was made. The portal then "
            "asks you to set your own password: type it in %s and %s and press %s. You can set it only once." % (
                F("New password"), F("Type it again"), B("Save password")),
        ], [
            ("tip", "A good password has at least 8 characters, is not only numbers and is not like your name or "
                    "mobile number. Never share it — every action is saved under your name."),
            ("warn", "Forgot your password? Only the Super Admin can reset it: it goes back to the first "
                     "password, the details are emailed, and you set your own at the next login."),
        ]),
        ("Check in and check out (attendance)", [
            "Go to your work place (if your role has one) and turn on the phone's location / GPS.",
            "On the %s (top card) or under %s press %s and allow the location when the phone asks." % (
                M("Dashboard"), M("My attendance"), B("Check in now")),
            "Wait for %s. The card turns green: %s." % (
                Q("Location found"), "<i>On duty — checked in at …</i>"),
            "Do your work. The %s button on the same card stays grey until your duty ends; then it switches on by "
            "itself. Press it when you leave. Your hours for the day are counted from check-in to check-out."
            % B("Check out"),
        ], [
            ("info", "Check-in opens 1 hour before your duty starts. After the start time plus 15 minutes it counts as "
                     "late and HR is told. Office roles: 10:00 AM – 6:00 PM. CCTV Observers: 10:30 PM – 6:30 AM. "
                     "(The Super Admin sets these times.)"),
            ("warn", "Until you check in (and after you check out) your pages are <b>view only</b>: you can see "
                     "everything, but nothing can be saved. A yellow bar says so at the top of each page."),
            ("info", "Must you leave before your duty ends? Ask HR or the Super Admin: they enter your check-out time."),
            ("tip", "Forgot to check out? You get a reminder 30 minutes after your duty ends. If you still do not check "
                    "out, the day is closed at the end of your duty and HR is told; HR can correct the time."),
        ]),
        ("Notifications", [
            "The bell at the top right shows how many new notifications you have. Press it to see the latest ones.",
            "Each notification has a coloured tag (for example %s) and opens the page where you can act." % (
                "<i>New client</i>, <i>Payment approved</i>, <i>Shift alert</i>"),
            "The %s page lists them all; tap a tag to filter, or press %s." % (M("Notifications"), B("Mark all as read")),
        ], [
            ("tip", "Opening the page a notification points to marks it as read. Check the bell at the start of every "
                    "duty and whenever you get a minute."),
        ]),
        SEND_ROOM,
    ]


# any staff member the Manager added to a live-stream room (Live stream → Rooms) sends that room's picture
SEND_ROOM = ("Send your room's picture (live stream)", [
    "Only if the Manager added you to a room: you then see %s in your menu, and you get a notification when the "
    "stream starts." % M("Live stream"),
    "Check in. Then, on the phone or computer in that room (Chrome, Edge or Safari), open %s." % M("Live stream"),
    "Choose your room in %s, the %s (on a phone the back camera is used) and the %s (Standard 480p is "
    "recommended). Leave %s off unless asked." % (F("This device is in"), F("Camera"), F("Picture"),
                                                  F("Send sound from the microphone")),
    "Press %s and allow the camera. The box turns red: <b>Sending</b> and your room's name." %
    B("Send from this device"),
    "Point the camera at the room (the observers at work) — never at a monitor with a client's cameras. Keep the "
    "page open all night: the screen stays on by itself and it reconnects if the internet drops.",
    "To stop sending: %s." % B("Stop sending from this device"),
], [
    ("info", "Several rooms send at the same time, each from its own phone or computer. If another device of your "
             "room presses Send from this device, it takes over and your page says “Another device now sends …”."),
    ("warn", "The Manager can stop your room; your page then says so. To send again, ask the Manager to press Turn "
             "back on."),
])


COMMON_PROBLEMS = [
    (Q("Mobile number or password is wrong."), "Check the 10-digit number. Still wrong? Ask the Super Admin to reset "
                                               "your password."),
    (Q("Too many wrong attempts. Please wait 15 minutes and try again."), "Wait 15 minutes, then try once more "
                                                                           "carefully."),
    (Q("This login is blocked by the Super Admin. Please contact the office."), "Call the office."),
    (Q("Nothing was saved: check in first to do any work."),
     "Press %s first (Dashboard or My attendance)." % B("Check in now")),
    (Q("Check-in opens at"), "It is too early — check-in opens 1 hour before your duty."),
    (Q("Check in at your work place."), "You are too far from the work place. Go there, then try again."),
    (Q("Your location is not accurate enough"), "Turn on GPS (high accuracy), go near a window or outside, try again."),
    (Q("Location is needed. Allow location access for this site, turn on GPS and try again."),
     "Allow location for the site in the browser (lock icon next to the address), turn on GPS, try again."),
    (Q("is over. Check-in is closed."), "Your duty for today has ended. Tell HR if you worked."),
    (Q("Check-out opens at"), "Your duty is not over yet. If you must leave early, ask HR to check you out."),
    (Q("Check-out for this duty has closed. Ask HR to correct it."), "Ask HR to enter your check-out time."),
    (Q("This page had expired"), "Reload the page (pull down / F5) and do it again."),
    (Q("This step was already done"), "Someone already did this step. Refresh the page to see the new status."),
    (Q("This browser is signed in to the client portal"),
     "One browser holds one login. Log in with your staff mobile number — or open the client portal in a private / "
     "incognito window."),
    (Q("You cannot send the picture of this room."), "Choose your own room in This device is in, or ask the Manager "
                                                     "to add you to the room."),
    (Q("Ask the Manager to turn it back on."), "The Manager stopped your room. Ask them to press Turn back on."),
]


# ---------------------------------------------------------------------------
# the client journey (shown in the overview and in each role that takes part)
# ---------------------------------------------------------------------------

def journey():
    return [
        ("1", "Client fills the Subscription form on the website. Under “Who helped you subscribe?” the code of the Field "
              "Marketing Executive or the distributor links the sale to them.", "Client / Field Marketing / "
              "Distributor", "—"),
        ("2", "Check the payment and the proof.", "Accounts",
         "%s or %s" % (B("Approve payment — tell the Manager"), B("Reject payment"))),
        ("3", "Start the job.", "Manager", B("Send to System Admin & Technical Head")),
        ("4", "Arrange the material and the installer: our stock + in-house fitter, or a vendor proposal.",
         "Manager", "%s or %s" % (B("Use stock & assign the fitter"), B("Send proposal to the vendor"))),
        ("4a", "Vendor proposal only: approve it (both checks needed).", "Technical Head + System Admin",
         "%s / %s" % (B("Approve"), B("Do not approve"))),
        ("4b", "Vendor proposal only: send the work order.", "Manager", B("Send work order & ask Accounts to pay")),
        ("4c", "Vendor proposal only: pay the vendor.", "Accounts", B("Record the payment")),
        ("5", "Install at the site.", "CCTV Fitter or vendor", "—"),
        ("6", "Upload the installation photos.", "Technical Head", B("Save photos — ask the Manager to onboard")),
        ("7", "Check and onboard: the cameras go to a CCTV Observer (20 cameras at most each).", "Manager",
         "%s or %s" % (B("Onboard client — send to CCTV Observer"), B("Send back"))),
        ("8", "Watch the cameras every night; hourly checks and messages to the client.", "CCTV Observer",
         "%s, %s" % (B("Send check"), B("Send to the ticked clients"))),
        ("9", "Pay the next period before the due date (reminders are sent from 7 days before).", "Client",
         "—"),
        ("10", "Check the renewal payment; the next payment date moves on by itself.", "Accounts",
         B("Approve — add") + " … months"),
    ]


# the map on the dashboard (Super Admin and Manager)
MAP_TASK = ("See where people are from (West Bengal map)", [
    "Open the %s and scroll to %s. Dark blue districts have the most records; each black dot is a village or town." % (
        M("Dashboard"), H("West Bengal map")),
    "Choose %s, %s, %s, %s or %s. The number is how many there are." % (
        B("All"), B("Employees"), B("Distributors"), B("Clients"), B("Vendors")),
    "Press a district: the map zooms in and the list shows its villages and towns with the names. %s goes back." %
    B("All West Bengal"),
    "Use %s to find a district, town, village, PIN code or name." % F("Search"),
    "%s gives the same numbers district by district." % B("Show as table"),
], [
    ("info", "A white dot means the exact town is not known, only the PIN code or the district. The list beside the "
             "map names those with no West Bengal address; “Not on the map” under the map shows them too."),
    ("tip", "The place comes from the record: employees from HR Section, distributors from Distributors, clients from "
            "the Subscription form, vendors from “Where the firm is from” on the vendor's page. Correct the record and "
            "the map follows."),
])


# ---------------------------------------------------------------------------
# the roles
# ---------------------------------------------------------------------------

ROLES = []


def role(**kw):
    ROLES.append(kw)
    return kw


role(
    key="super", file="01 Super Admin", title="Super Admin",
    who="The owner / director. Has every permission of every role, plus roles, logins, working hours and the admin "
        "panel. Does not need to check in.",
    responsible=[
        "Create roles and the HR / Manager logins; HR creates the other staff logins.",
        "Reset forgotten passwords, block or switch off logins (staff and clients).",
        "Set the working hours and the check-in places, the salary of each role and the Field Marketing pay rules.",
        "Change an offer after the applicant accepted it.",
        "Keep the website up to date in the Admin panel (prices, films, sectors, policies, brochures).",
        "Keep an eye on the whole company: dashboard, clients, payments, stock, attendance, night shift.",
        "Can set up the live-stream rooms, start / stop the live stream and do any role's step when needed.",
    ],
    menu=[("Dashboard", "company figures and charts"), ("Notifications", "everything that happens"),
          ("Attendance (all staff)", "who checked in, hours, settings"), ("Clients", "every client and its step"),
          ("Sales by executive", "sales per Field Marketing Executive"), ("Observer assignments", "who watches whom"),
          ("Night-shift checks", "the observers' hourly checks"), ("Leave & duty cover", "observer leave"),
          ("Live stream", "the rooms' live pictures for clients"), ("All visits", "field visits"),
          ("Stock", "the store"),
          ("Vendors", "vendor list"), ("Vendor proposals", "proposals and work orders"),
          ("Renewal payments", "next payments of live clients"), ("Refund requests", "clients who ask for a refund"),
          ("Staff logins", "create / edit staff"), ("HR Section", "HR records, jobs, letters"),
          ("Salary sheets", "monthly salaries"),
          ("Distributors", "applications, distributors, commission"), ("Roles", "what each role can do"),
          ("Pay rules (salaries)", "salary per role, Field Marketing pay"),
          ("Logins & passwords", "reset, block, deactivate"), ("Admin panel", "all data, technical settings")],
    daily=["Open the Dashboard: the boxes under “Waiting for you” show what is pending.",
           "Read new notifications (bell).",
           "Look at Attendance (all staff) for late / absent staff.",
           "Look at Night-shift checks for last night (missed hours are red)."],
    tasks=[
        ("Log in", [
            "Open %s → %s → %s. In %s type your admin user name, then your password → %s." % (
                SITE, "<b>Login</b>", "<b>Staff login</b>", F("Mobile number"), B("Log in")),
        ], [("info", "The Super Admin is never asked to check in: all pages can be used at any time.")]),
        ("Create or change a role", [
            "%s → %s." % (M("Roles"), B("+ Create a role")),
            "Type the name and a code of 2–6 capital letters (used in employee codes, e.g. FME). The code cannot be "
            "changed later.",
            "Tick %s (the permissions)." % F("What this role can do"),
            "Tick “HR can create logins for this role” only for roles without management permissions.",
            "Press %s." % B("Save role"),
        ], []),
        ("Create a login for HR or the Manager", [
            "%s → %s." % (M("Staff logins"), B("+ Create a staff login")),
            "Fill in %s, the %s, email and %s; link the HR record under %s if there is one." % (
                "<b>Full name</b>", F("Mobile number (used to log in)"), "<b>Role</b>", "<b>Employee</b>"),
            "Press %s. The employee code is made automatically (e.g. REDG-MGR-AMIT-105)." % B("Create login"),
            "The person gets an email with the user name (mobile number) and the first password, and sets their own "
            "password at the first login. Without an email address, tell them privately.",
        ], [("info", "HR can create logins for Accounts, Technical Head, System Administrator, CCTV Observer, CCTV "
                     "Fitter and Field Marketing Executive. Only the Super Admin creates HR and Manager logins.")]),
        ("Reset a password, block or switch off a login", [
            "%s. Search by name or mobile; filter by role or status." % M("Logins & passwords"),
            "%s: the password goes back to the first password and the login details are emailed. The person must set "
            "their own at the next login." %
            B("Reset password"),
            "%s: signs the person out at once and stops new logins; all their data stays. %s undoes it." % (
                B("Block login"), B("Unblock")),
            "%s / %s: switches the account off / on (for people who left or come back)." % (
                B("Deactivate"), B("Activate")),
            "%s: correct the name, mobile number or email." % B("Edit"),
        ], [("tip", "Client portal logins are in the same list. %s makes portal logins for all clients at once." %
                    B("Create them now"))]),
        ("Set working hours and check-in places", [
            "%s → %s." % (M("Attendance (all staff)"), B("Times & locations")),
            "New place first: in %s give it a name, stand there and press %s (or type the latitude / longitude), set "
            "the allowed distance in metres → %s." % (H("Add a work place"), B("Use my location"), B("Save place")),
            "%s: for each role set the start, end and “late after” minutes, tick the places it may check in at, and "
            "whether check-in is required → %s." % (H("Working hours per role"), B("Save working hours")),
            "A role with no place ticked can check in anywhere (the location is still recorded). %s turns a place "
            "off." % B("Switch off"),
        ], [("warn", "Use a distance big enough for phone GPS (at least 150–300 m); otherwise staff inside the "
                     "building may be refused.")]),
        MAP_TASK,
        ("Set the salaries and the Field Marketing pay", [
            "Open %s." % M("Pay rules (salaries)"),
            "%s: type the salary of each role → %s. New salary sheets use it, and HR cannot change the salary of a "
            "role you set here." % (H("Monthly salary by role"), B("Save the salaries")),
            "%s: the number of successful clients to reach, the amount per client at or above it, and the amount per "
            "client below it → %s." % (H("Field Marketing pay"), B("Save the rules")),
        ], [("info", "Now: 15 or more successful clients in the month = salary + ₹250 for each client. Fewer than 15 = "
                     "₹881 for each client and no salary. A client is successful when Accounts approved the payment "
                     "and the cameras went live in that month.")]),
        ("Change an offer after it was accepted", [
            "Open the application (%s → Job applications) and press %s — or press %s on the person's HR record." % (
                M("HR Section"), B("Change the accepted offer (Super Admin)"), B("Change the offer")),
            "Change what is needed (post, salary, joining date, …) and write the reason.",
            "%s to check the letter, then %s. The person gets the new letter by email." % (
                B("Preview PDF"), B("Save and send revised letter")),
        ], [("info", "The old letters are kept with the record. When an applicant accepts an offer, HR and the Super "
                     "Admin see a pop-up “Offer accepted” with a button to open the application.")]),
        ("Update the website (Admin panel)", [
            "Open %s. Only the Super Admin sees everything there. The home page shows the West Bengal map and every list." % M("Admin panel"),
            "%s: company name, phone, email, address, price per camera, asset price, UPI details, page title." %
            H("Site settings"),
            "%s: the films on the home page. %s, %s, %s: the cards on the home and Careers pages." % (
                H("Brand films / videos"), H("Sectors"), H("Service rules"), H("Why join us — points")),
            "%s: applications open or closed, commission text, dates and the brochures." %
            H("Distributor programme settings"),
            "Press Save. The website shows the change within a few minutes.",
        ], [("warn", "The Admin panel also holds live records (clients, payments, staff). Do the daily work in the staff "
                     "portal, and delete nothing here unless you are sure: it cannot be undone.")]),
        ("Everything else", [
            "You can do every other role's steps (see their chapters): approve payments, start jobs, approve "
            "proposals, record payments, onboard clients, prepare salary sheets, check renewals and refunds, handle "
            "distributors, start the live stream.",
            "%s shows all data in tables (for corrections and exports)." % M("Admin panel"),
        ], []),
    ],
    alerts=[("Everything", "You receive the important notifications of every role.", "Open and act, or check the "
             "role responsible has acted.")],
    problems=[],
)

role(
    key="hr", file="02 HR", title="HR",
    who="Looks after people: staff logins, HR records and documents, recruitment, the vendor list and the monthly "
        "salary sheet.",
    responsible=[
        "Create and manage staff logins (Accounts, Technical Head, System Admin, CCTV Observer, CCTV Fitter, Field "
        "Marketing).",
        "Keep every employee's HR record and documents up to date (police verification dates).",
        "Recruitment: job openings, applications, interview / offer / joining letters.",
        "Keep the vendor list correct (PAN, GST, areas served and email — the Manager emails proposals to it).",
        "Distributors: applications, meetings, approval, bank accounts and the monthly commission sheet.",
        "Prepare and approve the salary sheet every month; hire CCTV Observers when the system asks.",
        "Watch attendance; correct a missing check-out, and check out anyone who must leave before the duty ends.",
    ],
    menu=[("Dashboard", "pending work, staff counts"), ("Notifications", "late check-ins, applications…"),
          ("My attendance", "your own check-in"), ("Attendance (all staff)", "everyone's check-in and hours"),
          ("Vendors", "the vendor list"), ("Staff logins", "create / edit logins"),
          ("HR Section", "employees, job openings, applications, letters"), ("Salary sheets", "monthly salary"),
          ("Distributors", "applications, distributors, commission")],
    daily=["Check in.", "Read notifications: late check-ins, new job applications, hiring alerts.",
           "Look at Attendance (all staff) for today.", "Reply to new job and distributor applications."],
    tasks=[
        ("Create a staff login", [
            "%s → %s." % (M("Staff logins"), B("+ Create a staff login")),
            "Fill in %s, %s, email, %s and link the HR record under %s." % (
                "<b>Full name</b>", F("Mobile number (used to log in)"), "<b>Role</b>", "<b>Employee</b>"),
            "Press %s. The employee code is made automatically." % B("Create login"),
            "The person gets an email with the user name (mobile number) and the first password. Ask them to log in and "
            "set their own. Without an email address, tell them privately.",
        ], [("info", "Open a login to change it: %s, or %s / %s. Password resets are done by the Super Admin." % (
            B("Save changes"), B("Deactivate"), B("Activate again")))]),
        ("Add or update a vendor", [
            "%s → %s (or %s on an existing vendor)." % (M("Vendors"), B("Add vendor"), B("Edit")),
            "%s: firm name, mobile and %s. The email is needed: proposals, work orders and payment advice are "
            "emailed there." % (H("Firm & contact"), F("Email ID")),
            "%s: the district, the village / town and the PIN code. The West Bengal map on the dashboard uses it." %
            H("Where the firm is from"),
            "Type the PAN number and the GST number and upload both documents (required).",
            "%s: tick CCTV material, Installation, Manpower, Loudspeaker kit and/or Other." % H("What they supply"),
            "%s: add at least one police station, town, locality or PIN code (the Manager sees vendors near the "
            "client). %s ticks every district, %s removes the ticks." % (H("Areas served *"), B("All West Bengal"),
                                                                       B("Clear")),
            "Keep %s ticked and press %s." % ("<b>Active</b>", B("Save vendor")),
        ], []),
        ("Employee records (HR Section)", [
            "%s → %s tab → %s, fill in the details → %s." % (M("HR Section"), "<b>Employees</b>", B("Add employee"),
                                                             B("Save employee")),
            "Open a record to %s it, %s documents, and note the police verification date." % (B("Edit"), B("Upload")),
            "When someone leaves: %s (the record stays)." % B("Mark as left"),
        ], [("info", "HR records hold private documents (ID, police verification). They are seen only by HR and the "
                     "Super Admin. Aadhaar numbers are hidden in exports.")]),
        ("Recruitment", [
            "%s tab → %s: position, salary & timing, job details, optional PDF; tick “Show on the Careers page” → "
            "%s. It appears on the website Careers page." % ("<b>Job openings</b>", B("Add opening"), B("Add opening")),
            "%s tab: open an application, read it, set the status → %s." % ("<b>Job applications</b>", B("Save status")),
            "In the Recruitment box: %s → after the interview %s (use %s first) → the applicant accepts or declines "
            "from the email (or press %s / %s) → %s." % (
                B("Send interview email"), B("Send offer letter"), B("Preview PDF"), B("Mark accepted"),
                B("Mark declined"), B("Send joining letter")),
            "Not chosen? %s. Joined? %s." % (B("Not selected"), B("Create HR record")),
        ], [("tip", "Set the signature and company details once under %s → %s." % (
            "<b>Letters &amp; email</b>", B("Save settings")))]),
        ("The monthly salary sheet", [
            "%s → choose the %s → %s." % (M("Salary sheets"), F("Month"), B("Open / update sheet")),
            "For each person check the monthly salary and the days paid (half days allowed).",
            "The salary of a role is set by the Super Admin (Pay rules) and cannot be changed here. Field Marketing pay "
            "is worked out by itself: 15 or more successful clients = salary + ₹250 for each client; fewer = ₹881 for "
            "each client and no salary.",
            "Press %s; use %s if someone joined during the month." % (B("Save & recalculate"), B("Add new employees")),
            "When everything is right: %s. Accounts is told." % B("Approve sheet — ask Accounts to pay"),
            "Something wrong after approving (and not yet paid)? Open the sheet, fill %s → %s." % (
                F("What needs correcting"), B("Reopen the sheet")),
        ], [("info", "When Accounts pays, you and every employee get a “Salary paid” notification. Manpower sent by a "
                     "vendor is not on this sheet: the vendor pays them.")]),
        ("Distributor applications", [
            "%s → %s tab: open a new application and read it." % (M("Distributors"), "<b>Applications</b>"),
            "Suitable: press %s. Then fill in the date, time and place or online link → %s. The applicant gets an "
            "email. %s if the date moves." % (B("Shortlist"), B("Set the meeting — email the applicant"),
                                             B("Change the meeting")),
            "After the meeting: %s. The code (like REDG-DST-SOURAV-101) is made and emailed, and appears in the "
            "website's Subscription form." % B("Approve — make the distributor code"),
            "Not suitable: write the reason → %s. The reason is emailed." % B("Not moving forward"),
            "Open the distributor and fill in %s → %s." % (H("Bank account for commission"), B("Save")),
        ], [("info", "There is a limit of active distributors per police station (set by the Super Admin). The Manager "
                     "and the Super Admin can do these steps too.")]),
        ("The distributors' monthly commission", [
            "%s → %s tab → choose the %s → %s." % (M("Distributors"), "<b>Commission</b>", F("Month"),
                                                 B("Prepare / open sheet")),
            "Check the list: ₹500 for each new client (payment approved and cameras live in that month) and ₹200 for "
            "each approved renewal. %s reads the clients and renewals again." % B("Count again"),
            "Press %s. Accounts approves and pays; each distributor gets an email." % B("Send to Accounts"),
        ], [("info", "If Accounts sends it back, you get the reason. Correct it and send it again.")]),
        ("Attendance of all staff", [
            "%s: choose a day or a month and a role → %s; %s downloads it." % (M("Attendance (all staff)"), B("Show"),
                                                                              B("CSV")),
            "A missing check-out: in that person's row enter the correct check-out time and press %s." % B("Save"),
            "Someone must leave before the duty ends: their own button is still off, so open %s in their row, check the "
            "time, write the reason and press %s." % (B("Set check-out"), B("Save")),
        ], []),
    ],
    alerts=[("Late check-in / Not checked in / Missing check-out", "Someone is late, absent or forgot to check out.",
             "Call them; correct the check-out if needed."),
            ("Hire a CCTV Observer", "The observers are nearly full (20 cameras each).", "Start hiring an observer."),
            ("New job application", "Someone applied on the website.", "Open it in HR Section → Job applications."),
            ("Offer accepted / Offer declined", "An applicant answered the offer.", "Send the joining letter."),
            ("Distributor application", "Someone applied on the Distributor page.", "Open it under Distributors."),
            ("Commission", "Accounts sent back or paid a commission sheet.", "Correct it, or nothing to do."),
            ("Salary paid", "Accounts paid the salary sheet.", "Nothing — for your records.")],
    problems=[(Q("Another staff login already uses this mobile number."), "Each login needs its own mobile number."),
              (Q("Enter a valid 10-digit Indian mobile number."), "Type the 10 digits (no +91 needed)."),
              (Q("has no email address. HR can add it under Vendors."), "Add the vendor's email under Vendors.")],
)

role(
    key="mgr", file="03 Manager", title="Manager",
    who="Runs every client job from payment to going live, the stock, vendor proposals and the night-shift "
        "reviews. Sets up the live-stream rooms and starts / stops the live stream.",
    responsible=[
        "Start each job after Accounts approves the payment.",
        "Arrange material and installation: our stock + in-house fitter, or a vendor proposal.",
        "Send the work order once the proposal is approved.",
        "Check the installation photos and onboard the client to a CCTV Observer.",
        "Keep the stock correct; review the observers' night-shift checks and leave covers.",
        "Decide on refund requests; follow the renewals; help with distributor applications.",
        "Set up the live-stream rooms (and who sends each one); start / stop the live stream for clients.",
    ],
    menu=[("Dashboard", "company figures and charts"), ("Notifications", ""), ("My attendance", ""),
          ("Clients", "every client and its step"), ("Sales by executive", ""), ("Observer assignments", ""),
          ("Night-shift checks", "the observers' hourly checks"), ("Leave & duty cover", ""),
          ("Renewal payments", "who pays next, who is late"), ("Live stream", "rooms, start / stop"), ("All visits", "Field Marketing visits"), ("Stock", "the store"),
          ("Vendor proposals", "proposals, approvals, work orders"),
          ("Refund requests", "approve or reject"), ("Distributors", "applications, distributors, commission")],
    daily=["Check in.", "Dashboard → “Waiting for you”: jobs to start, material to arrange, clients to onboard.",
           "Night-shift checks for last night; act on any “Shift alert”.", "Stock: anything low?"],
    tasks=[
        ("Start a job", [
            "You get %s for a new client. Open %s → the client (status “Payment approved — Manager to start”)." % (
                "<i>Payment approved</i>", M("Clients")),
            "In %s press %s." % (H("Payment granted — start the job"), B("Send to System Admin & Technical Head")),
        ], []),
        ("Material from our stock + in-house fitter", [
            "Open the client (status “With System Admin & Technical Head — Manager to arrange material”).",
            "%s lists the kit counts from the Subscription form (IP cameras, PoE switch, speaker, wire)." % H("Material for this client"),
            "In %s check the quantities, choose the %s → %s." % (
                H("Use our stock and an in-house CCTV Fitter"), F("CCTV Fitter (in-house)"),
                B("Use stock & assign the fitter")),
            "The items are taken off the stock and the fitter is told.",
        ], [("warn", "If you see %s, update the stock first or use a vendor." % Q("Not enough stock"))]),
        ("Material and installation by a vendor (proposal)", [
            "On the client page, %s: choose the %s. Vendors near the client's area are listed (HR keeps this list)." % (
                H("Or: send a proposal to a vendor"), F("Vendor")),
            "%s: the prices come from this vendor's last prices — change them if needed. Fill %s, %s, %s, %s, %s "
            "and an optional message." % (
                H("Bill of material — prices for this vendor"), F("Installation charge (₹)"),
                F("Transport / other charges (₹)"), F("GST"), F("Supply & install by"), F("Vendor to reply by")),
            "%s to check it, then %s. The vendor gets an email with the bill PDF and a link." % (
                B("Preview bill PDF"), B("Send proposal to the vendor")),
            "The vendor accepts, declines, or sends their own prices. If they send new prices you see both: press "
            "%s, or %s and ask another vendor." % (B("Accept the vendor's prices"), B("Close proposal")),
            "Once accepted, the Technical Head and the System Admin must both approve it (you are told).",
            "When approved: %s. The vendor gets the work order; Accounts is asked to pay." % (
                B("Send work order & ask Accounts to pay")),
        ], [("info", "The work order gives the vendor the client's name, phone number, site address and the equipment "
                     "list — nothing else."),
            ("warn", "Only one proposal can be open per client: close it before asking another vendor.")]),
        ("Check the photos and onboard the client", [
            "You get %s after the Technical Head uploads the photos. Open the client." % "<i>Ready to onboard</i>",
            "In %s look at the photos and the details." % H("Check the details and onboard"),
            "All good: %s. The cameras go to a CCTV Observer (20 cameras at most each) and the client becomes Live." %
            B("Onboard client — send to CCTV Observer"),
            "Something wrong: write what must be fixed and press %s (goes back to the Technical Head)." % B("Send back"),
            "No observer free? The client waits (“Waiting for a free CCTV Observer”) and HR is asked to hire. When an "
            "observer is free press %s." % B("Try assigning now"),
        ], []),
        ("Keep the stock correct", [
            "%s: %s shows how many Type A sets the store can build for the cameras per client." % (
                M("Stock"), H("What the store can build now")),
            "%s: choose the item and what happened (received / purchased, returned, damaged / lost, physical count "
            "correction), the quantity, vendor and bill no. → %s." % (H("Update stock"), B("Save stock change")),
            "New item: %s → %s. Kit contents: %s → %s." % (H("Add a stock item"), B("Save item"), H("Kit recipe & prices"),
                                                           B("Save kit & prices")),
            "%s shows every change with who did it." % B("Stock history"),
        ], [("tip", "Every material taken for a job is subtracted automatically; low stock sends a "
                    "“Low stock” notification.")]),
        ("Review the night shift", [
            "%s: choose the %s (and an observer) → %s. Each hour shows on time, late, missed or covered." % (
                M("Night-shift checks"), F("Night of"), B("Show")),
            "The section %s shows which clients got fewer than 3 messages." % H("Messages to clients that night"),
            "%s for records." % B("Download CSV"),
        ], [("warn", "A “Shift alert” means an observer reported a problem or missed an hour. Call the observer.")]),
        ("Observer leave / short time", [
            "%s → %s: choose the %s and %s (another / standby observer)." % (
                M("Leave & duty cover"), H("Record leave / short time"), F("Observer going off duty"),
                F("Covered by (observer / standby observer)")),
            "Choose leave (whole nights: first and last night) or short time (night, from, back at); write the %s." %
            F("Reason"),
            "Press %s." % B("Save — tell the cover and the managers"),
        ], [("info", "The cover does the same duties for that time: the hourly checks and the absent observer's "
                     "cameras.")]),
        MAP_TASK,
        ("Follow the renewals", [
            "%s → %s tab: every live client with the next payment date. Late ones are first." % (
                M("Renewal payments"), "<b>Renewal schedule</b>"),
            "Call the clients who are late. The system already sends them reminders 7, 3 and 1 days before, on the day, "
            "and 1, 3 and 7 days after.",
            "The %s tab shows each payment and whether Accounts has checked it." % "<b>Renewal payments</b>",
        ], [("info", "Only Accounts and the Super Admin can approve or reject a renewal payment.")]),
        ("Decide on a refund request", [
            "You get %s. Open %s → the request." % ("<i>Refund request</i>", M("Refund requests")),
            "Check the client, the date the cameras went live and the amount the page works out: from 5 months after "
            "going live, up to 60% of the asset payment.",
            "Correct: %s. Not correct: write the reason → %s. The client gets an email." % (
                B("Approve — tell Accounts"), B("Reject")),
        ], []),
        ("Distributor applications", [
            "%s → %s tab: %s, then %s, then %s. The applicant gets an email about the meeting and the "
            "result." % (
                M("Distributors"), "<b>Applications</b>", B("Shortlist"), B("Set the meeting — email the applicant"),
                B("Approve — make the distributor code")),
            "Not suitable: write the reason → %s." % B("Not moving forward"),
        ], [("info", "HR can do these steps too. Agree who does what, so an applicant is not called twice.")]),
    ],
    alerts=[("Refund request", "A client asks for a refund.", "Approve or reject it."),
            ("Distributor application", "Someone applied on the Distributor page.", "Open it under Distributors."),
            ("Payment approved", "Accounts approved a new client's payment.", "Start the job."),
            ("Vendor accepted / New prices / Vendor declined", "The vendor answered your proposal.",
             "Accept prices or ask another vendor."),
            ("Proposal approved / Not approved", "Technical Head + System Admin decided.", "Send the work order."),
            ("Ready to onboard", "Installation photos are uploaded.", "Check and onboard."),
            ("Low stock", "An item reached its warning level.", "Order more."),
            ("Shift alert", "An observer reported a problem or missed a check.", "Call the observer.")],
    problems=[(Q("A proposal is already open for this client. Cancel it first to ask another vendor."),
               "Press %s on the open proposal first." % B("Close proposal")),
              (Q("has no email address. HR can add it under Vendors."), "Ask HR to add the vendor's email."),
              (Q("Enter the prices: the total is Rs. 0."), "Type the prices in the bill of material.")],
)

role(
    key="acc", file="04 Accounts", title="Accounts",
    who="Checks every client's payment and renewal, and pays the vendors, the refunds, the distributors' commission and "
        "the monthly salaries.",
    responsible=[
        "Check each new client's payment and proof, then approve or reject it.",
        "Pay vendors for approved work orders and record the payment.",
        "Check every renewal payment, then approve or reject it.",
        "Pay approved refunds; approve and pay the distributors' commission.",
        "Pay the salary sheet approved by HR and record it.",
    ],
    menu=[("Dashboard", "turnover and new clients"), ("Notifications", ""), ("My attendance", ""),
          ("Clients", "client details and payments"), ("Sales by executive", ""),
          ("Vendor payments", "work orders to pay"), ("Renewal payments", "next payments to check"),
          ("Refund requests", "approved refunds to pay"), ("Salary sheets", "approved sheets to pay"),
          ("Distributor commission", "commission to approve and pay")],
    daily=["Check in.", "Notifications: New client, Renewal to check, Vendor payment, Refund approved, Commission, Salary sheet.",
           "Clear every “New client” and “Renewal to check” on the same day."],
    tasks=[
        ("Check a new client's payment", [
            "You get %s. Open %s → the client (status “New client — Accounts to check the payment”)." % (
                "<i>New client</i>", M("Clients")),
            "Read %s and %s: amounts, payment type, transaction / UTR number; open the payment proof files." % (
                H("Client details (Subscription form)"), H("Payments")),
            "Correct: in %s add an optional note → %s. The Manager starts the job." % (
                H("Check the payment"), B("Approve payment — tell the Manager")),
            "Not correct: write the %s → %s. When the client fixes it, press %s and check again." % (
                F("Reason for rejecting *"), B("Reject payment"), B("Payment corrected — check again")),
        ], [("warn", "Check that the UTR / transaction number matches your bank statement before approving.")]),
        ("Pay a vendor", [
            "You get %s. Open %s → tab %s → the proposal." % ("<i>Vendor payment</i>", M("Vendor payments"),
                                                              "<b>To pay</b>"),
            "In %s fill %s, %s, %s, %s, an optional note and proof file, and check %s." % (
                H("Pay the vendor"), F("Amount paid (₹)"), F("Paid on"), F("Mode"), F("UTR / cheque / txn no."),
                F("Email the payment advice to")),
            "Press %s. The vendor gets the payment advice by email; the Manager is told." % B("Record the payment"),
        ], []),
        ("Pay the monthly salaries", [
            "You get %s. Open %s → the approved month." % ("<i>Salary sheet</i>", M("Salary sheets")),
            "Check the totals; %s gives the list for the bank." % B("Download CSV"),
            "After paying: fill %s, %s and %s → %s. HR and every employee are told." % (
                F("Paid on"), F("Mode"), F("Bank batch / reference"), B("Mark as paid")),
        ], [("info", "You cannot change a salary sheet. If something is wrong, ask HR to reopen it before you pay.")]),
        ("Check a renewal payment", [
            "You get %s. Open %s → the payment." % ("<i>Renewal to check</i>", M("Renewal payments")),
            "In %s compare the amount, date and UTR number with the bank statement and open the proof." %
            H("Check the payment"),
            "Correct: %s (the button shows the months). The client's next payment date moves on and the client gets an "
            "email. Not correct: write the reason → %s; it is emailed." % (B("Approve — add"), B("Reject")),
            "Paid at the office? Open the client and press %s (the button shows the months)." % B("Renewal paid — add"),
        ], [("info", "A payment made online through HDFC Bank is approved by itself after the bank confirms it. See the "
                     "tab <b>Online payments (HDFC)</b>. Online payment by HDFC is not switched on yet.")]),
        ("Pay a refund", [
            "You get %s when the Manager approved it. Open %s → the request." % ("<i>Refund approved</i>",
                                                                              M("Refund requests")),
            "Pay the amount shown into the client's bank account.",
            "In %s fill %s, %s and %s → %s. The client gets an email." % (
                H("Pay the refund"), F("Paid on"), F("Paid by"), F("UTR / reference"), B("Refund paid")),
        ], [("warn", "Check the account holder's name with the client before you send money.")]),
        ("Approve and pay the distributors' commission", [
            "You get %s when HR sends the sheet. Open %s → the month." % ("<i>Commission</i>",
                                                                         M("Distributor commission")),
            "Check the clients and renewals of each distributor. Correct: %s." % B("Approve"),
            "Not correct: write what HR must correct → %s." % B("Send back to HR"),
            "Pay each distributor, then %s. Each one gets an email." % B("Mark as paid"),
        ], []),
    ],
    alerts=[("New client", "A Subscription form arrived.", "Check the payment."),
            ("Vendor payment", "A work order was sent.", "Pay the vendor."),
            ("Renewal to check", "A client paid the next period.", "Check the payment."),
            ("Refund approved", "The Manager approved a refund.", "Pay it and record it."),
            ("Commission", "HR sent the commission sheet.", "Approve it, then pay."),
            ("Salary sheet", "HR approved the sheet.", "Pay the salaries.")],
    problems=[(Q("Write why the payment is rejected."), "Fill the reason before pressing Reject payment."),
              (Q("This vendor has already been paid."), "Nothing to do — it is recorded."),
              (Q("Only a sheet approved by HR can be paid."), "Wait for HR to approve the sheet.")],
)

role(
    key="tech", file="05 Technical Head", title="Technical Head",
    who="Checks the technical side of every installation: approves vendor proposals (technical check) and uploads the "
        "installation photos.",
    responsible=[
        "Approve or reject vendor proposals (right items and quantities for the client's kit and camera count).",
        "After installation, upload the installation photos so the Manager can onboard the client.",
        "Fix and re-upload when the Manager sends a job back.",
    ],
    menu=[("Dashboard", ""), ("Notifications", ""), ("My attendance", ""), ("Clients", "jobs sent to you"),
          ("Observer assignments", ""), ("Leave & duty cover", ""), ("Vendor approvals", "proposals to approve")],
    daily=["Check in.", "Vendor approvals → To approve.", "Upload photos for finished installations."],
    tasks=[
        ("Approve a vendor proposal (technical check)", [
            "You get %s. Open %s → tab %s → the proposal." % ("<i>To approve</i>", M("Vendor approvals"),
                                                              "<b>To approve</b>"),
            "Check the items, quantities and prices against the client's system and number of cameras.",
            "%s (optional note) or %s with the %s." % (B("Approve"), B("Do not approve"), F("Reason for not approving *")),
        ], [("info", "The System Admin also has to approve. When both have approved, the Manager sends the work "
                     "order.")]),
        ("Upload the installation photos", [
            "When the installation is finished, open %s → the client (status “Installation in progress”)." % M("Clients"),
            "In %s choose the photos (one or more) and add an optional note." % H("Upload the installation photos"),
            "Press %s. The Manager is told." % B("Save photos — ask the Manager to onboard"),
        ], [("warn", "If the Manager sends it back, you get a “Redo” notification with the reason: fix it and upload "
                     "again.")]),
        ("Observer leave", ["You can record observer leave too — see the Manager chapter, “Observer leave / short "
                            "time”."], []),
    ],
    alerts=[("Installation", "A job was sent to you / installation started.", "Prepare; upload photos when done."),
            ("To approve", "A vendor accepted a proposal.", "Approve or not."),
            ("Redo", "The Manager sent the job back.", "Fix and upload again.")],
    problems=[(Q("Add at least one installation photo."), "Choose at least one photo."),
              (Q("Write why the proposal is not approved."), "Fill the reason first.")],
)

role(
    key="sys", file="06 System Administrator", title="System Administrator",
    who="Looks after the control-room side: approves vendor proposals (system check), prepares new clients for "
        "monitoring and runs the live stream.",
    responsible=[
        "Approve or reject vendor proposals (system check).",
        "Prepare the control room for each new client sent by the Manager.",
        "Set up the live-stream rooms (and who sends each one); start / stop the live stream for clients.",
    ],
    menu=[("Dashboard", ""), ("Notifications", ""), ("My attendance", ""), ("Clients", "jobs sent to you"),
          ("Observer assignments", ""), ("Leave & duty cover", ""), ("Live stream", "rooms, start / stop"),
          ("Vendor approvals", "proposals to approve")],
    daily=["Check in.", "Vendor approvals → To approve.", "New clients from the Manager."],
    tasks=[
        ("Approve a vendor proposal (system check)", [
            "Open %s → tab %s → the proposal." % (M("Vendor approvals"), "<b>To approve</b>"),
            "Check it from the system side (equipment works with our control room).",
            "%s or %s with the %s." % (B("Approve"), B("Do not approve"), F("Reason for not approving *")),
        ], [("info", "The Technical Head also has to approve. When both have approved, the Manager sends the work "
                     "order.")]),
        ("New clients", ["When the Manager starts a job you are told and the client appears in %s. Open it to see the "
                         "site, system and cameras." % M("Clients")], []),
    ],
    alerts=[("New client", "The Manager started a job.", "Prepare the control room."),
            ("To approve", "A proposal waits for the system check.", "Approve or not."),
            ("Live stream", "Someone started / stopped the stream or a room, or a room's picture stopped.",
             "Check the Live stream page.")],
    problems=[],
)

role(
    key="obs", file="07 CCTV Observer", title="CCTV Observer",
    who="Watches the clients' cameras every night from the control room, sends the hourly checks and the "
        "“All okay” messages to clients.",
    responsible=[
        "Check in before 10:30 PM (opens 9:30 PM) and check out at the end of the shift (6:30 AM).",
        "Watch your cameras (20 at most) the whole night.",
        "Send the hourly check every hour: your photo, a photo of the screen and a remark.",
        "Send each client “All okay, we are watching” at least 3 times a night.",
        "Report anything wrong at once.",
    ],
    menu=[("Dashboard", "your cameras"), ("Notifications", "check due, shift alerts"), ("My attendance", ""),
          ("Clients", "your clients"), ("My cameras", "the cameras you watch"),
          ("Night shift checks", "hourly checks + client messages"), ("Leave & duty cover", "ask for leave")],
    daily=["Check in (from 9:30 PM).", "Open Night shift checks and keep it open.",
           "Every hour: send the check in the first 15 minutes.",
           "Send messages to every client (at least 3 a night, one per hour per client).",
           "Check out at 6:30 AM."],
    tasks=[
        ("The hourly check (8 a night, from 10:30 PM)", [
            "Open %s. When an hour starts the page shows %s with a countdown." % (M("Night shift checks"),
                                                                                   H("Check due now:")),
            "1. %s: take your photo with the front camera now." % F("1. Your photo"),
            "2. %s: take a photo of the screen with the cameras you are watching, now." % F(
                "2. The cameras you are watching"),
            "Choose %s or %s; for a problem write it in %s." % (F("All okay"), F("Something is wrong"), F("Remarks")),
            "Press %s. %s shows each hour: on time, late or missed." % (B("Send check"), H("Tonight's checks")),
        ], [("warn", "On time = within the first 15 minutes of the hour. The photos must be taken at that moment — an "
                     "old photo from the gallery is refused. A missed hour sends a “Shift alert” to the managers."),
            ("warn", "“Something is wrong” alerts the managers at once. Also follow the emergency procedure (call the "
                     "client / police / fire brigade as instructed).")]),
        ("Message your clients", [
            "In %s tick the clients (the number shows how many messages each got tonight, out of 3)." %
            H("Message your clients"),
            "Keep the default text “All okay, we are watching.” or write your own in %s." % F("Message"),
            "Press %s. The client sees it in the client portal." % B("Send to the ticked clients"),
        ], [("info", "At least 3 messages per client per night, at least 1 hour apart for the same client, only "
                     "during the shift. At 4:30 AM you are reminded about clients still below 3.")]),
        ("Ask for leave or a short break", [
            "%s → %s: choose who covers you in %s." % (M("Leave & duty cover"), H("Ask for leave / short time"),
                                                     F("Covered by (observer / standby observer)")),
            "Leave (whole nights: first and last night off) or short time (the night, off from, back at).",
            "Write the %s → %s. The cover and the managers are told." % (F("Reason"),
                                                                         B("Save — tell the cover and the managers")),
        ], [("info", "When you cover someone you get “You cover …”: do the hourly checks and watch their cameras too "
                     "(they show in “Cameras you are watching”).")]),
    ],
    alerts=[("Check due", "An hourly check is due and not sent yet.", "Send it now."),
            ("Client messages", "Some clients have fewer than 3 messages.", "Send them messages."),
            ("You cover / Duty cover", "You cover another observer.", "Watch their cameras and send the checks."),
            ("New customer", "New cameras were given to you.", "See My cameras."),
            ("Live stream", "The stream started (only if you are added to a room).", "Send your room's picture — "
             "see “Send your room's picture (live stream)”.")],
    problems=[(Q("not now. Take a new photo with the camera."), "Take both photos again with the camera, right now."),
              (Q("You already sent the check for"), "This hour is done; wait for the next one."),
              (Q("Write what is wrong in the remarks."), "Describe the problem in Remarks."),
              (Q("Messages to clients are sent during the night shift, 10:30 PM – 6:30 AM."),
               "Messages can be sent only during the shift."),
              (Q("Choose at least one of your clients."), "Tick at least one client.")],
)

role(
    key="fit", file="08 CCTV Fitter", title="CCTV Technician / CCTV Fitter",
    who="Installs the cameras at the client's site with material from our store.",
    responsible=["Collect the material for each job you are given.", "Install at the site on the planned date and "
                 "time.", "Tell the Technical Head when it is done (they upload the photos)."],
    menu=[("Dashboard", ""), ("Notifications", "your installation jobs"), ("My attendance", ""),
          ("Clients", "your installation jobs")],
    daily=["Check in (anywhere — your location is recorded).", "Notifications: “Installation job”.",
           "Open the job, collect the material, install."],
    tasks=[
        ("Do an installation job", [
            "You get %s. Open %s → the client." % ("<i>Installation job</i>", M("Clients")),
            "Read %s (address, landmark, phone, installation date and time) and %s (the material list)." % (
                H("Client details (Subscription form)"), H("Material & installation")),
            "Collect the material from the store, call the client and install.",
            "When it works, tell the Technical Head and give them the photos; they upload them in the portal.",
        ], [("info", "You see only your own jobs.")]),
    ],
    alerts=[("Installation job", "A job was given to you.", "Open it and plan the visit.")],
    problems=[],
)

role(
    key="fme", file="09 Field Marketing Executive", title="Field Marketing Executive",
    who="Visits shops and homes, explains the service and brings in new clients. The pay depends on the number of "
        "successful clients.",
    responsible=["Make your daily visits (target 6 a day) and record each one.",
                 "Help interested clients fill the Subscription form with YOUR executive code.",
                 "Follow your clients until they are live."],
    menu=[("Dashboard", "your visits and sales"), ("Notifications", "your clients' progress"),
          ("My attendance", ""), ("Clients", "your clients"), ("My sales", "clients you closed"),
          ("New visit", "record a visit"), ("My visits", "your visit list")],
    daily=["Check in (anywhere — your location is recorded).", "Record every visit with New visit.",
           "Check notifications for your clients."],
    tasks=[
        ("Record a visit", [
            "At the shop / house press %s (or %s on the Dashboard)." % (M("New visit"), B("Add a visit")),
            "Take the %s, type the %s and choose the %s." % (F("Photo of the shop / property *"), F("Owner name *"),
                                                          F("Shop / property type *")),
            "The location and time are filled in automatically (press %s if needed)." % B("Refresh location"),
            "Write the %s (what they said, follow-up) → %s." % (F("Remarks *"), B("Save visit")),
        ], [("info", "The counter “Today x / 6” shows your daily target.")]),
        ("Bring in a client (and get your incentive)", [
            "Ask the client to fill the Subscription form on %s (Plans → subscribe)." % SITE,
            "Under %s they choose “Field Marketing Executive” and then YOUR code (e.g. REDG-FME-PRIYA-106)." %
            F("Who helped you subscribe?"),
            "When Accounts approves the payment you get “Payment approved”; when the cameras go live, “Client live”.",
            "%s shows the clients you closed, and the Dashboard shows your pay so far this month." % M("My sales"),
            "Your pay: 15 or more successful clients in the month = your salary + ₹250 for each client. Fewer than 15 = "
            "₹881 for each client, without the salary. Successful = the payment is approved and the cameras went live "
            "in that month.",
        ], [("warn", "If the client chooses another code, a distributor or “No one”, the sale is not yours — check before they "
                     "submit.")]),
        ("Your visit list", ["%s: filter by dates or type; open a visit to see its photo and location." %
                             M("My visits")], []),
    ],
    alerts=[("Payment approved", "Your client's payment was approved.", "Tell the client the installation is being "
             "planned."), ("Client live", "Your client's cameras are live.", "Congratulate the client.")],
    problems=[(Q("Location not found yet. Allow location access and wait for it."),
               "Allow location, wait a few seconds or press Refresh location.")],
)


# ---------------------------------------------------------------------------
# the live stream (Manager, System Admin, Super Admin: rooms, start / stop) and the client portal
# ---------------------------------------------------------------------------

LIVE_TASKS = [
    ("Live stream: set up the rooms", [
        "Open %s → %s." % (M("Live stream"), B("Rooms")),
        "In %s type the %s (clients see it, e.g. “Control room 2”) and the %s (lower numbers are shown first). Keep "
        "%s ticked." % (H("Add a room"), F("Name"), F("Order"), F("On")),
        "Under %s tick the staff who will send this room's picture from their own phone or computer." %
        F("Staff who send from this room"),
        "Press %s. To change a room later press %s next to it, change it and press %s." % (
            B("Add room"), B("Edit"), B("Save room")),
    ], [("tip", "A new room allocated? Just add it here — nothing else is needed. If the stream is on, it joins at "
                "once."),
        ("info", "The Manager, the System Admin and the Super Admin can send from any room. Untick On to switch a "
                 "room off: clients no longer see it and its history stays.")]),
    ("Live stream: start, check and stop", [
        "Open %s (you must be checked in; the Super Admin always can) and press %s. Every room that is on opens and "
        "its staff get a notification." % (M("Live stream"), B("Start live")),
        "In each room the staff press Send from this device (see “Send your room's picture (live stream)”). You can "
        "send a room from your own device too: choose it in %s and press %s." % (F("This device is in"),
                                                                              B("Send from this device")),
        "%s shows every room — <b>On air</b>, <b>Waiting for the picture</b>, <b>Not sending</b> or <b>Stopped</b> — "
        "who sends it and how many clients watch it." % H("Rooms"),
        "Press %s on a room (or %s) to see exactly what clients see." % (B("Watch"), B("Check the picture")),
        "To stop one room only: %s on its card (the other rooms carry on). %s brings it back." % (
            B("Stop this room"), B("Turn back on")),
        "To end everything: %s (any of the three can, any time). At 6:30 AM it stops by itself." %
        B("Stop live for everyone"),
    ], [("warn", "Every client can see every room. Never point a camera at a monitor with a client's cameras."),
        ("info", "Clients with a live subscription see the rooms on their portal from 10:30 PM to 6:30 AM and check "
                 "them one by one. If a room's picture stops for 3 minutes, you and the person sending it get "
                 "“Live stream: no picture from … since …”.")]),
]

CLIENT = role(
    key="client", file="10 Client portal", title="Client (client portal)",
    who="For our clients. Here you see your plan, the installation status and the next payment, you pay the next period, "
        "and you see who watches your cameras, the observers' night messages "
        "and the live view of our control rooms.",
    responsible=["Keep your password private.", "Tell us if your phone number or email changes."],
    menu=[], daily=[],
    tasks=[
        ("Log in for the first time", [
            "Open %s → %s → %s (or %s)." % (SITE, "<b>Login</b>", "<b>Client login</b>", CLIENT_URL),
            "Type the %s you gave in the Subscription form and the first password from our email → %s. (We send the "
            "email when your cameras go live.)" % (
                F("Mobile number"), B("Log in")),
            "Set your own password (%s, %s) → %s. You can set it only once." % (F("New password"), F("Type it again"),
                                                                              B("Save password")),
        ], [("tip", "Forgot it later? On the login page press “Forgot your password?”, type your mobile number → %s. "
                    "The link in the email works for 3 days. Or call us and we reset it." % B("Email me a reset link"))]),
        ("Your page", [
            "Each subscription shows its status (for example “Live — your cameras are being watched”), plan, system "
            "(Type A), cameras, property, address and installation date, and counts down to the next payment.",
            "%s shows the CCTV Observers watching your cameras tonight." % H("Watching your cameras"),
            "%s shows the observers' messages (at least 3 every night, 10:30 PM – 6:30 AM)." % H("Tonight's messages"),
        ], []),
        ("Pay for the next period (renewal)", [
            "We email you 7, 3 and 1 days before the next payment, on the day, and after it if it is late. Your page "
            "shows the date too.",
            "On your page press %s — or open %s/subscribe and choose %s." % (B("Renew online (UPI)"), SITE,
                                                                          "<b>Renewal</b>"),
            "Type your mobile number → %s. Type the 6-digit code from the email." % B("Email me the code"),
            "Pay by UPI (scan the QR code) or another way, fill in the payment details, add the proof → %s." %
            B("Submit renewal payment"),
            "Our accounts team checks it. You get an email, and the next payment date moves on.",
        ], [("tip", "Monthly: no discount. Quarterly: 5% off. Yearly: pay for 11 months and get 12. GST of 18% is "
                    "added.")]),
        ("Ask for a refund", [
            "At the bottom of %s press %s." % (SITE, B("Request a Refund")),
            "Type your mobile number and the 6-digit code from the email.",
            "Fill in the reason and your bank account → %s. You get an email at every step." % B("Request refund"),
        ], [("info", "A refund of up to 60% of the asset payment can be asked for from 5 months after the cameras went "
                     "live. The full rules are on the Refund &amp; Cancellation page of the website.")]),
        ("Watch live", [
            "Between 10:30 PM and 6:30 AM, when our team has the live view on, the card %s shows a red %s button "
            "and %s: every room, with a red dot and <b>LIVE</b> when its picture is on." % (
                H("Live from our control room"), B("Watch live"), H("Rooms available")),
            "Tap a room to watch it (or %s for the first one). The picture starts in a few seconds (about 5 seconds "
            "behind)." % B("Watch live"),
            "Check the rooms one by one: tap another room, use the arrows on the picture, or swipe the picture left / "
            "right on a phone. %s shows each room in turn, 20 seconds each." % B("Auto-tour"),
            "Use the full-screen button to enlarge it, or the close button to stop.",
        ], [("info", "The live view shows our control rooms — the same pictures for every client — not your own "
                     "cameras. It is not recorded. A room marked “No picture” is not sending right now: try another "
                     "room.")]),
    ],
    alerts=[], problems=[(Q("Mobile number or password is wrong. Use the mobile number you gave in the Subscription "
                            "form."), "Use the same mobile number as in your Subscription form."),
                         (Q("This login is blocked. Please call"), "Call our office.")],
)
