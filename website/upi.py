"""
UPI payment QR for the Subscription form (new subscription and renewal).

The QR holds a standard UPI link — upi://pay?pa=<UPI ID>&pn=<payee>&am=<amount>&cu=INR&tn=<reference + note> —
so any UPI app (Google Pay, PhonePe, Paytm, BHIM, bank apps) opens with the exact amount filled in. The amount is
always worked out here on the server (never taken from the browser). Each QR gets its own reference, kept in the
visitor's session with the amount and the time it was shown; the form is accepted only with a reference this
browser was given, for the same amount, at least UPI_WAIT_SECONDS after the QR was shown.

Payments still go straight to the company's UPI ID: Accounts checks every payment (UTR, proof) in the ERP before
anything happens. Confirming payments automatically needs a payment gateway account (see the deploy notes).
"""
import re
import secrets
import time
from urllib.parse import quote

from django.utils import timezone

UPI_WAIT_SECONDS = 120  # "I have paid via UPI" opens 2 minutes after the QR is shown
SESSION_KEY = "upi_qr"
KEEP = 8  # references remembered per browser
_REF_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_reference(kind):
    """RDGS-261203-7KQ2MX (S = subscription, R = renewal)."""
    tail = "".join(secrets.choice(_REF_CHARS) for _ in range(6))
    return "RDG%s%s%s" % ("R" if kind == "renewal" else "S", timezone.localdate().strftime("%y%m%d"), tail)


def upi_uri(upi_id, payee, amount, reference, note, merchant=False, mcc=""):
    """A personal UPI ID gets the plain person-to-person link: the reference goes in the note (tn). "tr" (the
    transaction reference) and "mc" (the merchant category code) are only for merchant UPI IDs — sent to a
    personal one, banks hold or decline the payment ("the bank is taking longer than expected")."""
    note = re.sub(r"[^A-Za-z0-9 ]+", " ", "%s %s" % (reference, note)).strip()
    note = " ".join(note.split())[:50]
    params = [("pa", upi_id), ("pn", re.sub(r"[^A-Za-z0-9 .]+", " ", payee).strip()[:50])]
    if merchant and re.fullmatch(r"\d{4}", mcc or ""):
        params.append(("mc", mcc))
    params += [("am", "%d.00" % amount), ("cu", "INR")]
    if merchant:
        params.append(("tr", reference))
    params.append(("tn", note))
    return "upi://pay?" + "&".join("%s=%s" % (k, quote(str(v), safe="@.-_")) for k, v in params)


def qr_svg(text, scale=6, border=4):
    """The QR code of `text` as a small SVG (black squares on white), drawn with ReportLab's QR encoder."""
    from reportlab.graphics.barcode import qrencoder

    qr = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    qr.addData(text)
    qr.make()
    n = qr.getModuleCount()
    size = (n + 2 * border) * scale
    path = []
    for r in range(n):
        c = 0
        while c < n:
            if qr.isDark(r, c):
                start = c
                while c < n and qr.isDark(r, c):
                    c += 1
                path.append("M%d %dh%dv%dh-%dz" % ((start + border) * scale, (r + border) * scale,
                                                   (c - start) * scale, scale, (c - start) * scale))
            else:
                c += 1
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" role="img" '
            'aria-label="UPI payment QR code" shape-rendering="crispEdges"><rect width="100%%" height="100%%" '
            'fill="#fff"/><path fill="#000" d="%s"/></svg>' % (size, size, size, size, "".join(path)))


def issue(request, kind, amount, note, extra=None):
    """A new QR for this browser: {ref, uri, svg, amount, upi, payee, wait}. Raises ValueError without a UPI ID."""
    from .models import SiteSettings

    site = SiteSettings.load()
    if not site.upi_ready:
        raise ValueError("UPI payment is not set up yet. Please call us to pay.")
    ref = new_reference(kind)
    uri = upi_uri(site.upi_id, site.upi_name, amount, ref, note, merchant=site.upi_merchant,
                  mcc=site.upi_mcc)
    store = dict(request.session.get(SESSION_KEY) or {})
    store[ref] = dict(extra or {}, kind=kind, amount=amount, at=time.time())
    if len(store) > KEEP:  # keep only the newest
        for old in sorted(store, key=lambda k: store[k]["at"])[:-KEEP]:
            store.pop(old, None)
    request.session[SESSION_KEY] = store
    return {"ref": ref, "uri": uri, "svg": qr_svg(uri), "amount": amount, "upi": site.upi_id,
            "payee": site.upi_name, "wait": UPI_WAIT_SECONDS}


def check(request, kind, ref, amount, now=None):
    """'' if this browser was shown this QR (same kind and amount) long enough ago, else the reason."""
    item = (request.session.get(SESSION_KEY) or {}).get(ref or "")
    if not item or item.get("kind") != kind:
        return "Show the UPI QR again and pay with it."
    if int(item.get("amount") or 0) != int(amount):
        return "The amount has changed. Show the UPI QR again and pay the new amount."
    waited = (now or time.time()) - float(item.get("at") or 0)
    if waited < UPI_WAIT_SECONDS - 10:
        return "Please pay with the QR first — 'I have paid' opens %d minutes after the QR is shown." % (
            UPI_WAIT_SECONDS // 60)
    return ""


def used(request, ref):
    store = dict(request.session.get(SESSION_KEY) or {})
    if store.pop(ref, None) is not None:
        request.session[SESSION_KEY] = store
