"""The privacy policy: one text for the web page (/privacy-policy/) and the PDF, so they always say the same.

Each section is (heading, [blocks]); a block is a paragraph (str) or a list of bullet points (list of str).
{legal}, {address}, {email}, {phone} and {web} are filled in from Admin › Site settings.
"""
UPDATED = "30 November 2026"
# the same policy as a PDF (built by docs/make_guides.py, which also copies it here)
PDF = "website/docs/RedEye-Digi-Guard-Privacy-Policy.pdf"

PROMISE = ("Everything you give us through this website, the client portal or the staff portal stays with "
           "{legal}. We never sell, rent, trade or give away your personal data, we never use it for "
           "advertising, and we do not share it with anyone outside the company — except in the few cases in "
           "section 5, and then only what that case needs.")

SECTIONS = [
    ("1. Who we are", [
        "{legal} (“RedEye Digi Guard”, “we”, “us”) runs the website {web}, the client "
        "portal (/client/) and the staff portal (/erp/). This policy explains what personal data we collect "
        "there, why, who can see it and the choices you have.",
        "Address: {address}. Email: {email}. Phone: {phone}.",
    ]),
    ("2. What we collect", [
        [
            "<b>Website enquiries:</b> your name, phone number, email and message.",
            "<b>Subscription form (clients):</b> name, mobile number, email, emergency contact, the site address "
            "with landmark, PIN code, post office, police and fire station, property type, plan, number of cameras, "
            "installation date and time slot, payment details (type, date, transaction / UTR number), the payment "
            "proof files you upload, and the RedEye executive who helped you.",
            "<b>Client portal:</b> your login (mobile number and password — the password is stored only in coded "
            "form, so nobody, including us, can read it), the night messages our CCTV Observers send you, and when "
            "you watch the live view and for how long.",
            "<b>Job and distributor applications:</b> the details and documents you send us, such as your CV.",
            "<b>Our own staff:</b> HR records and documents (for example ID and police verification), attendance "
            "(check-in and check-out time with the phone’s location at that moment), field-visit photos with "
            "location, the hourly night-shift photos (the observer’s photo and a photo of the monitoring "
            "screen), and salary details.",
            "<b>Technical data:</b> our server keeps short technical logs (IP address, browser, time) to keep the "
            "service secure. We use only the cookies needed to log in and to protect forms. There are no "
            "advertising cookies, no tracking and no analytics services.",
        ],
    ]),
    ("3. Why we use it", [
        [
            "To give you the service: plan and install the system, watch your cameras at night and contact you "
            "(or the emergency services) when something is wrong.",
            "To check payments, keep accounts and send you bills and receipts.",
            "To run the client portal: your plan and status, the observers’ messages and the live view.",
            "To run the company: staff logins, attendance, salaries, recruitment, and to meet our legal duties.",
            "To keep the website and portals safe and working.",
        ],
        "We use your data only for these purposes. We do not build profiles of you and we do not send you "
        "marketing from other companies.",
    ]),
    ("4. Who inside RedEye Digi Guard can see it", [
        "Each member of staff sees only what their job needs, and every login is personal:",
        [
            "<b>Accounts</b> sees payment details and payment proofs, to check them.",
            "<b>The Manager</b> runs your job from payment to going live.",
            "<b>The Technical Head and System Administrator</b> see the site details needed for installation.",
            "<b>A CCTV Fitter</b> sees only their own installation jobs.",
            "<b>A CCTV Observer</b> sees only the clients and cameras given to them.",
            "<b>HR</b> sees staff records and applications — not client payments.",
        ],
        "Private files (payment proofs, CVs, staff documents, night-shift photos) are never public. They open "
        "only for logged-in staff whose role needs them.",
    ]),
    ("5. When data leaves RedEye Digi Guard — the only cases", [
        [
            "<b>Your installation partner:</b> if an outside vendor installs at your site, we give that vendor only "
            "your name, phone number, site address and the equipment list for the job — never your payment "
            "details or documents. The vendor may use them only for your installation.",
            "<b>The services that run our systems for us:</b> our servers (Amazon Web Services, in India) and our "
            "email (Google Workspace). They store or send data on our behalf, under confidentiality, and may not "
            "use it for anything else.",
            "<b>When the law requires it:</b> if a court, the police or another authority asks under Indian law, "
            "or when it is needed to protect someone’s life or safety (for example during an incident at your "
            "property).",
        ],
        "Apart from these cases we never share your data with anyone, and never for marketing.",
    ]),
    ("6. Live view and camera monitoring", [
        "The live view in the client portal shows our control room — the same picture for every client — and "
        "is open only from 10:30 PM to 6:30 AM. It never shows another client’s cameras and it is not "
        "recorded. We keep a list of who watched and for how long.",
        "Our CCTV Observers watch your cameras only to protect your property during the night shift. The "
        "hourly photos of the monitoring screen are kept privately and are seen only by our managers.",
    ]),
    ("7. How we protect it", [
        [
            "The website and portals work only over a secure, encrypted connection (HTTPS).",
            "Passwords are stored in coded form; each person sets their own password at the first login.",
            "Access depends on the role, and any login can be blocked or switched off at once.",
            "Private files are never published; Aadhaar numbers are hidden in exports.",
            "Our servers are in India and the database is backed up every day.",
        ],
    ]),
    ("8. How long we keep it", [
        "We keep your data while you are our client, and afterwards only as long as the law requires (for "
        "example for accounts and tax) or as needed to settle a dispute. Enquiries and applications that do not "
        "lead to work are deleted when they are no longer needed, or earlier if you ask.",
    ]),
    ("9. Your rights", [
        "Under India’s Digital Personal Data Protection Act, 2023 you can ask us to:",
        [
            "show you the personal data we hold about you;",
            "correct or update it;",
            "delete it when it is no longer needed (except what the law requires us to keep);",
            "stop using it for a purpose you agreed to (this may end the service);",
            "deal with a person you name, if you cannot act yourself.",
        ],
        "Write to {email} or call {phone}. We reply as soon as possible and within the time the law allows. If "
        "you are not satisfied with our answer, you can complain to the Data Protection Board of India.",
    ]),
    ("10. Children", [
        "Our services are meant for adults. We do not knowingly collect personal data of children.",
    ]),
    ("11. Changes to this policy", [
        "If we change this policy we will update this page and the date at the top. Important changes will also "
        "be shown on the website or sent to our clients.",
    ]),
    ("12. Contact and complaints", [
        "For any question or complaint about your personal data, contact our grievance officer: {legal}, "
        "{address}. Email {email}, phone {phone}.",
    ]),
]


def context(biz):
    """The policy with the company details filled in: {'updated', 'promise', 'sections': [(heading, blocks)]}."""
    from django.utils.html import escape

    values = {"legal": biz.get("legal") or "RedEye Digi Guard Pvt. Ltd.", "email": biz.get("email") or "",
              "phone": biz.get("phone") or "", "web": biz.get("web") or "www.redeyedigiguard.com",
              "address": ", ".join(x for x in (biz.get("addr1"), biz.get("addr2"), biz.get("addr3")) if x)}
    values = {k: escape(v) for k, v in values.items()}  # the text itself is ours; the settings are escaped

    def block(b):
        if isinstance(b, list):
            return {"list": True, "items": [x.format(**values) for x in b]}
        return {"list": False, "text": b.format(**values)}

    return {"updated": UPDATED, "promise": PROMISE.format(**values), "values": values,
            "sections": [(h, [block(b) for b in blocks]) for h, blocks in SECTIONS]}
