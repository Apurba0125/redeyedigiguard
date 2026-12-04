"""The customer policies the payment gateway (HDFC Bank) asks for, each with its own page and linked in the footer:
Terms & Conditions, Refund & Cancellation, Delivery & Installation. The Privacy Policy is in website/privacy.py.

Each policy: title, intro (the short summary in the blue box) and sections of (heading, [blocks]); a block is a
paragraph (str) or a list of bullet points (list of str). {legal}, {address}, {email}, {phone}, {web}, {rate},
{gst}, {months} (refund: months live first), {percent} (refund: share of the asset payment) and {gap} (days
from payment to the earliest delivery) are filled in from Admin › Site settings and the ERP rules.
"""
UPDATED = "4 December 2026"

TERMS = {
    "title": "Terms & Conditions",
    "intro": "These terms apply when you subscribe to {legal}’s overnight CCTV monitoring, buy the equipment kit "
             "from us, or pay us through this website. By sending the Subscription form or paying online you "
             "agree to them, together with our Refund & Cancellation, Delivery & Installation and Privacy "
             "policies.",
    "sections": [
        ("1. Who we are", [
            "{legal} (“RedEye Digi Guard”, “we”, “us”) runs the website {web} and provides remote, overnight "
            "CCTV monitoring for shops, offices, banks, homes and other properties. Address: {address}. "
            "Email: {email}. Phone: {phone}.",
        ]),
        ("2. The service", [
            [
                "<b>Monitoring hours:</b> our CCTV Observers watch your cameras from 11:00 PM to 6:00 AM (India "
                "Standard Time), on the days stated in your agreement. Monitoring outside these hours needs a "
                "separate written quote.",
                "<b>Alerts:</b> when something needs attention we contact the people you named in the form, and "
                "connect them with the police, fire brigade or medical emergency services. We act as a bridge to "
                "these services; we do not replace them or an on-site guard.",
                "<b>No guarantee:</b> remote monitoring supports your security, but it cannot guarantee that "
                "crime, fire or loss will be prevented, or that the police or another service will respond.",
                "<b>Client portal:</b> you get a login (user ID: your mobile number) to see your plan, the next "
                "payment date, our observers’ night messages and the live view of our control room.",
            ],
        ]),
        ("3. What you need to provide", [
            [
                "Correct details in the Subscription form, and the right to monitor the premises (including "
                "telling people there, where the law requires it).",
                "Power, a working internet connection and remote access to the cameras. Power cuts, network "
                "outages, camera faults or blocked views interrupt monitoring and are not our fault.",
                "Safe access to the site for installation on the date and time slot you chose.",
                "Keeping your portal password private, and telling us at once if you think someone else knows it.",
            ],
        ]),
        ("4. Prices and taxes", [
            "Monitoring costs ₹{rate} per camera per month, plus GST at {gst}%. The plans are: Monthly (1 month), "
            "Quarterly (3 months, 5% off) and Yearly (12 months for the price of 11). The equipment kit (cameras, "
            "PoE switch, speaker, wire) and installation are priced separately in the Subscription form, plus "
            "GST. The amount shown in the form is the amount you pay; there are no hidden charges.",
            "We may change our prices for future periods. Any change is told to you in writing (email or the "
            "website) before your next payment; the period you have already paid for does not change.",
        ]),
        ("5. Payments", [
            [
                "<b>Subscription and renewals</b> are paid online through HDFC Bank’s secure payment gateway (UPI, "
                "debit / credit card or net banking), or with the UPI QR shown in the form. The gateway handles "
                "your card and bank details; we never see or store them.",
                "<b>The equipment (asset) cost</b> is paid by cash or cheque, as shown in the form. A cheque must "
                "be cleared before the equipment is installed.",
                "Each payment is confirmed with the bank before it counts. You get an email when it is received.",
            ],
        ]),
        ("6. Renewals and late payment", [
            "Your plan renews for the same period (1, 3 or 12 months) when you pay the renewal. You can pay it "
            "online: Subscription form → Renewal → your mobile number → the code we email you. We remind you by "
            "email 7, 3 and 1 day(s) before the due date and on the day.",
            "If a renewal is not paid by the due date, monitoring may be paused until it is paid. A paused service "
            "starts again as soon as the payment is confirmed; the next payment date then counts from the "
            "previous due date.",
        ]),
        ("7. Equipment", [
            "The equipment kit you pay for becomes yours once it is fully paid. Manufacturers’ warranties pass to "
            "you as stated on the invoice. Footage is stored on your own recorder or hard disk; we can share "
            "incident footage only from equipment we supplied, and only with you or as the law requires.",
        ]),
        ("8. Cancellation and refunds", [
            "Cancelling the service and refunds follow our Refund & Cancellation Policy "
            "(<a href=\"/refund-policy/\">/refund-policy/</a>).",
        ]),
        ("9. Ending the service", [
            "You can stop the service at any time by not renewing it, or by telling us in writing. We may end or "
            "pause the service if payments are not made, if the details given are false, or if the service is "
            "misused (for example for unlawful monitoring). Please remove our remote access from your cameras "
            "when the service ends.",
        ]),
        ("10. Our responsibility", [
            "We provide the service with reasonable care and skill. As far as the law allows, we are not "
            "responsible for loss or damage caused by theft, fire or other events at the property, by the "
            "failure of power, internet, cameras or third-party services, or by events outside our control. Our "
            "total responsibility for any claim is limited to the subscription fees you paid for the period in "
            "which the event happened.",
        ]),
        ("11. Privacy", [
            "We use your details only to provide the service, as explained in our Privacy Policy "
            "(<a href=\"/privacy-policy/\">/privacy-policy/</a>).",
        ]),
        ("12. Law and disputes", [
            "These terms are governed by the laws of India. Any dispute is first to be raised with us (section "
            "13); if it cannot be settled, the courts at Kolkata, West Bengal, have jurisdiction.",
        ]),
        ("13. Contact and complaints", [
            "{legal}, {address}. Email {email}, phone {phone}. We reply to complaints as soon as possible, "
            "normally within 7 working days.",
        ]),
    ],
}

REFUND = {
    "title": "Refund & Cancellation Policy",
    "intro": "Cancel before installation and you get your money back. After your cameras go live, the monitoring "
             "period you paid for is not refunded, but if you leave after at least {months} months you can get "
             "up to {percent}% of the equipment (asset) payment back. Refunds are paid within 7 working days of "
             "approval.",
    "sections": [
        ("1. Cancelling before installation", [
            [
                "<b>Before the equipment is delivered:</b> write to {email} or call {phone}. We refund the "
                "subscription payment and the equipment (asset) payment in full.",
                "<b>Equipment delivered but not yet installed or live:</b> the subscription payment is refunded "
                "in full; the equipment payment is refunded after the unused kit is returned to us in its "
                "original condition.",
            ],
        ]),
        ("2. After the cameras go live", [
            [
                "Monitoring is a service that starts the night your cameras go live, so the subscription or "
                "renewal amount for a period that has started is not refunded.",
                "You can stop at any time by not paying the next renewal; nothing more is charged.",
            ],
        ]),
        ("3. Refund of the equipment (asset) payment when you leave", [
            [
                "If you leave the subscription after at least {months} months of service (counted from the day "
                "your cameras go live), you can ask for a refund of up to {percent}% of the asset (equipment) "
                "payment.",
                "Use the “Request a refund” form at the bottom of this website: enter the mobile number of your "
                "Subscription form, the code we email you, and the bank account for the refund.",
                "The amount depends on a check of the equipment. Our Manager approves it (with the amount) or "
                "tells you the reason if it cannot be approved. You get an email at each step.",
            ],
        ]),
        ("4. Payment problems", [
            [
                "<b>Failed online payment but money debited:</b> the bank usually reverses it by itself within "
                "5–7 working days. If not, write to us with the order number and we will check it with HDFC Bank "
                "and refund it.",
                "<b>Paid twice by mistake:</b> the extra payment is refunded in full.",
                "<b>Wrong amount charged:</b> the difference is refunded in full.",
            ],
        ]),
        ("5. How and when refunds are paid", [
            [
                "Approved refunds are paid within 7 working days of approval.",
                "Payments made online (HDFC Bank gateway) are refunded to the same card, UPI or bank account they "
                "came from; the bank may take a few more days to show it.",
                "Cash and cheque payments are refunded to the bank account you give us (NEFT, IMPS or UPI). We "
                "email you the transaction reference.",
            ],
        ]),
        ("6. Contact", [
            "For cancellations and refunds: {legal}, {address}. Email {email}, phone {phone}.",
        ]),
    ],
}

DELIVERY = {
    "title": "Delivery & Installation Policy",
    "intro": "We do not ship by courier. Our own team or our installation partner brings the equipment to your "
             "property in West Bengal and installs it, on the date and time slot you choose — at the earliest "
             "{gap} days after your payment. Monitoring starts the night your cameras go live.",
    "sections": [
        ("1. Where we deliver", [
            "We deliver and install at the property address given in the Subscription form, in West Bengal. For "
            "other places, please call us first.",
        ]),
        ("2. When", [
            [
                "In the Subscription form you choose the delivery date and a time slot (9 AM – 12 PM, 12 – 3 PM, "
                "3 – 6 PM or 6 – 8 PM). The earliest date is {gap} days after your payment, so that we can check "
                "the payments and prepare the equipment.",
                "We confirm the date by phone or email. If we cannot come on that date (for example because of "
                "stock, weather or access), we tell you in advance and agree a new date with you.",
                "To change the date, call {phone} or write to {email} at least 2 days before.",
            ],
        ]),
        ("3. Delivery and installation charges", [
            "The installation fee is shown in the Subscription form, as part of the asset cost, before you pay. "
            "There is no separate delivery charge within our service area.",
        ]),
        ("4. Installation and going live", [
            [
                "Our technician (or installation partner) fits the cameras and kit, connects them to your internet "
                "and checks the picture with our control room.",
                "Please make sure someone is at the site, with power and a working internet connection.",
                "When everything works, your cameras go live: monitoring starts that night and we email you the "
                "client portal login.",
            ],
        ]),
        ("5. Online service and renewals", [
            "Monitoring is delivered remotely every night during the monitoring hours. A renewal paid online is "
            "applied as soon as the bank confirms it: your next payment date moves on at once and you get an "
            "email receipt.",
        ]),
        ("6. Problems at delivery", [
            "If any item is missing or damaged at delivery, tell the technician or call us the same day; we replace "
            "it at no cost.",
        ]),
        ("7. Contact", [
            "{legal}, {address}. Email {email}, phone {phone}.",
        ]),
    ],
}

POLICIES = {"terms": TERMS, "refund": REFUND, "delivery": DELIVERY}
# (key, URL name, footer label) — the order of the links at the bottom of each policy page and in the footer
LINKS = [("terms", "terms", "Terms & Conditions"), ("refund", "refund-policy", "Refund & Cancellation"),
         ("delivery", "delivery-policy", "Delivery & Installation"), ("privacy", "privacy-policy", "Privacy Policy")]


def values(site):
    from django.utils.html import escape

    from . import catalog

    try:
        from erp.models import REFUND_MAX_PERCENT, REFUND_MIN_MONTHS
    except ImportError:  # pragma: no cover
        REFUND_MIN_MONTHS, REFUND_MAX_PERCENT = 5, 60
    v = {"legal": site.legal_name or "RedEye Digi Guard Pvt. Ltd.", "email": site.email or "",
         "phone": site.phone or "", "web": site.website_display or "www.redeyedigiguard.com",
         "address": ", ".join(x for x in (site.address_line1, site.address_line2, site.address_line3) if x),
         "rate": "{:,}".format(site.monthly_rate), "gst": str(site.gst_percent), "months": str(REFUND_MIN_MONTHS),
         "percent": str(REFUND_MAX_PERCENT), "gap": str(catalog.DELIVERY_GAP_DAYS)}
    return {k: escape(x) for k, x in v.items()}  # the text itself is ours; the settings are escaped


def context(key, site):
    p = POLICIES[key]
    vals = values(site)

    def block(b):
        if isinstance(b, list):
            return {"list": True, "items": [x.format(**vals) for x in b]}
        return {"list": False, "text": b.format(**vals)}

    return {"title": p["title"], "updated": UPDATED, "promise": p["intro"].format(**vals), "values": vals,
            "sections": [(h, [block(b) for b in blocks]) for h, blocks in p["sections"]]}
