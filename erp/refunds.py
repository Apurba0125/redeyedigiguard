"""
Refund requests (website footer form → ERP).

1. The client types the mobile number of their Subscription form. A 6-digit code is emailed to that form's email
   (10 minutes, 5 tries, at most 1 a minute / 5 an hour per number). Only after the code is right are the details
   shown: name, email, emergency number, asset, property address and the last payments.
2. A request can be sent from 5 months after the cameras went live (REFUND_MIN_MONTHS), one open request per
   subscription, with the bank account to pay into. Up to 60% of the asset (kit) payment (REFUND_MAX_PERCENT).
3. The Manager approves (with the amount) or rejects (with a reason); Accounts pays and records the UTR.
   The Manager, Accounts and the Super Admin are told at each step; the client gets an email.
"""
import datetime
import re
import secrets

from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from website.catalog import add_months

from .models import REFUND_MAX_PERCENT, REFUND_MIN_MONTHS, RefundCode, RefundRequest, normalize_mobile

CODE_MINUTES = 10
CODE_TRIES = 5
CODE_GAP_SECONDS = 60
CODES_PER_HOUR = 5
CODES_PER_IP_HOUR = 15
VERIFIED_MINUTES = 30
PAY_MODES = ["Bank Transfer", "NEFT", "IMPS", "UPI"]


class RefundError(ValueError):
    """Shown to the person; nothing was changed. `field` names the form field, when there is one."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


# ---------------------------------------------------------------------------
# who and what
# ---------------------------------------------------------------------------

def subscriptions(mobile):
    """Subscription forms of this mobile number whose payment Accounts has approved (newest first). A form that is
    still unchecked or was rejected never receives a code or shows details: anyone can send a form."""
    from .client_portal import approved_subscriptions
    return approved_subscriptions(mobile)


def mask_email(email):
    name, _, domain = (email or "").partition("@")
    return (name[:2] + "•" * max(1, len(name) - 2) + "@" + domain) if domain else ""


def max_refund(sub):
    return (sub.asset_amount or 0) * REFUND_MAX_PERCENT // 100


def eligible_from(sub):
    """The first day a refund can be asked for (None while the cameras have not gone live)."""
    job = getattr(sub, "erp_job", None)
    if job is None or not job.live_since:
        return None
    return add_months(job.live_since, REFUND_MIN_MONTHS)


def details(sub, today=None):
    """What the client sees after the code: their Subscription form (no proof files, no UTR numbers)."""
    today = today or timezone.localdate()
    job = getattr(sub, "erp_job", None)
    start = eligible_from(sub)
    open_req = sub.refund_requests.filter(status__in=[RefundRequest.NEW, RefundRequest.APPROVED]).first()
    address = ", ".join(x for x in [sub.address_line1, sub.address_line2, "Landmark: " + sub.landmark if sub.landmark
                                    else "", "PO " + sub.post_office, "PS " + sub.police_station,
                                    "PIN " + sub.pin_code] if x)
    d = lambda v: v.strftime("%d %b %Y") if v else ""  # noqa: E731
    if open_req:
        why = "You already have a refund request (#%d): %s. We will email you." % (
            open_req.pk, open_req.get_status_display())
    elif start is None:
        why = "A refund can be asked for %d months after your cameras go live." % REFUND_MIN_MONTHS
    elif today < start:
        why = "You can ask for a refund from %s (%d months after your cameras went live on %s)." % (
            d(start), REFUND_MIN_MONTHS, d(job.live_since))
    else:
        why = ""
    return {
        "id": sub.pk, "name": sub.name, "email": sub.email, "emergency": sub.emergency_contact,
        "asset": sub.kit_text or sub.asset_type, "assetType": sub.asset_type.split(" (")[0],
        "address": address, "property": sub.property_type, "plan": sub.plan, "cameras": sub.camera_count,
        "subPaid": sub.amount, "subPaidOn": d(sub.payment_date),
        "assetPaid": sub.asset_amount, "assetPaidOn": d(sub.asset_payment_date),
        "liveSince": d(job.live_since) if job else "", "nextDue": d(job.paid_until) if job else "",
        "eligibleFrom": d(start), "canRequest": not why, "why": why,
        "maxRefund": max_refund(sub), "percent": REFUND_MAX_PERCENT,
    }


# ---------------------------------------------------------------------------
# the email code
# ---------------------------------------------------------------------------

PURPOSES = {  # what the code opens: (email subject, the words in the email)
    "refund": ("Your RedEye refund request code: %s", "open your refund request"),
    "renewal": ("Your RedEye renewal payment code: %s", "pay your renewal"),
}


def _hash(mobile, code, purpose="refund"):
    salt = "erp.refund-code" if purpose == "refund" else "erp.%s-code" % purpose
    return salted_hmac(salt, "%s:%s" % (mobile, code)).hexdigest()


def send_code(raw_mobile, ip=None, now=None, purpose="refund"):
    """Emails a code to the Subscription form's email. Returns the masked email."""
    from .mailer import send_logged

    now = now or timezone.now()
    mobile = normalize_mobile(raw_mobile)
    if not mobile:
        raise RefundError("Enter the 10-digit mobile number of your Subscription form.", "phone")
    subs = subscriptions(mobile)
    if not subs:
        raise RefundError("We could not find a subscription with this mobile number. Please call us.", "phone")
    recent = RefundCode.objects.filter(mobile=mobile, purpose=purpose, sent_at__gte=now - datetime.timedelta(hours=1))
    last = recent.first()
    if last and (now - last.sent_at).total_seconds() < CODE_GAP_SECONDS:
        raise RefundError("A code was just sent. Please wait a minute before asking for a new one.", "phone")
    if recent.count() >= CODES_PER_HOUR or (ip and RefundCode.objects.filter(
            ip=ip, sent_at__gte=now - datetime.timedelta(hours=1)).count() >= CODES_PER_IP_HOUR):
        raise RefundError("Too many codes were asked for. Please try again in an hour or call us.", "phone")
    code = "%06d" % secrets.randbelow(1000000)
    RefundCode.objects.create(mobile=mobile, code_hash=_hash(mobile, code, purpose), sent_at=now, ip=ip,
                              purpose=purpose)
    sub = subs[0]
    subject, what = PURPOSES[purpose]
    # the code itself is never kept in the email log (staff who read the log must not be able to use it)
    send_logged(sub.email, "other", subject % code, "refund_code",
                {"name": sub.name, "code": code, "minutes": CODE_MINUTES, "what": what}, None,
                log_subject=subject % "••••••", redact=True)
    return mask_email(sub.email)


def check_code(raw_mobile, code, now=None, purpose="refund"):
    """True if the code is right (it can be used once)."""
    now = now or timezone.now()
    mobile = normalize_mobile(raw_mobile)
    code = re.sub(r"\D", "", code or "")
    rc = (RefundCode.objects.filter(mobile=mobile, purpose=purpose, used=False, sent_at__gte=now - datetime.timedelta(
        minutes=CODE_MINUTES)).first() if mobile else None)
    if rc is None:
        raise RefundError("The code has expired. Ask for a new code.", "code")
    if rc.tries >= CODE_TRIES:
        raise RefundError("Too many wrong tries. Ask for a new code.", "code")
    if len(code) != 6 or not constant_time_compare(rc.code_hash, _hash(mobile, code, purpose)):
        RefundCode.objects.filter(pk=rc.pk).update(tries=rc.tries + 1)
        left = CODE_TRIES - rc.tries - 1
        raise RefundError("This code is not right%s." % (" — %d tr%s left" % (left, "y" if left == 1 else "ies")
                                                          if left else ""), "code")
    RefundCode.objects.filter(mobile=mobile, purpose=purpose, used=False).update(used=True)
    return mobile


# ---------------------------------------------------------------------------
# the request
# ---------------------------------------------------------------------------

def _people(*caps):
    from .workflow import users_with
    users = {u.pk: u for cap in caps for u in users_with(cap)}
    for u in get_user_model().objects.filter(is_superuser=True, is_active=True):
        users[u.pk] = u
    return list(users.values())


def _notify(users, text, req):
    from .workflow import notify
    notify(users, text, reverse("erp:refund_detail", args=[req.pk]))


def _email(req, subject, lines, user=None):
    from .mailer import send_logged
    send_logged(req.email, "other", subject, "refund_update", {"req": req, "lines": lines}, user)


def clean_bank(data):
    """{account_holder, account_number, ifsc, bank_name, branch_name, branch_code} or RefundError."""
    holder = " ".join((data.get("holder") or "").split())[:100]
    number = re.sub(r"[\s-]", "", data.get("account") or "")
    again = re.sub(r"[\s-]", "", data.get("account2") or "")
    ifsc = re.sub(r"\s", "", data.get("ifsc") or "").upper()
    bank = " ".join((data.get("bank") or "").split())[:100]
    branch = " ".join((data.get("branch") or "").split())[:100]
    code = re.sub(r"\s", "", data.get("branchCode") or "")[:20]
    errors = {}
    if len(holder) < 3:
        errors["holder"] = "Enter the account holder's name as in the bank."
    if not re.fullmatch(r"\d{9,18}", number):
        errors["account"] = "Enter the account number (9–18 digits)."
    elif number != again:
        errors["account2"] = "The two account numbers do not match."
    if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
        errors["ifsc"] = "Enter the 11-character IFSC code, e.g. SBIN0001234."
    if len(bank) < 2:
        errors["bank"] = "Enter the bank name."
    if len(branch) < 2:
        errors["branch"] = "Enter the branch name."
    if code and not re.fullmatch(r"[A-Za-z0-9]{1,20}", code):
        errors["branchCode"] = "Use letters and digits only."
    return errors, {"account_holder": holder, "account_number": number, "ifsc": ifsc, "bank_name": bank,
                    "branch_name": branch, "branch_code": code}


@transaction.atomic
def submit(mobile, sub_id, data, ip=None, today=None):
    """Creates the request from a verified mobile number. Returns it, or raises RefundError with field errors."""
    from website.models import Subscription

    sub = next((s for s in subscriptions(mobile) if str(s.pk) == str(sub_id)), None)
    if sub is None:
        raise RefundError("Choose your subscription.", "sub")
    Subscription.objects.select_for_update().filter(pk=sub.pk).first()  # one request at a time per subscription
    info = details(sub, today)
    if not info["canRequest"]:
        raise RefundError(info["why"], "sub")
    errors, bank = clean_bank(data)
    if str(data.get("agree") or "") not in ("1", "true", "on"):
        errors["agree"] = "Tick the box to agree to the refund terms."
    if errors:
        e = RefundError("Please fix the highlighted fields above.")
        e.errors = errors
        raise e
    job = getattr(sub, "erp_job", None)
    req = RefundRequest.objects.create(
        subscription=sub, job=job, mobile=mobile, name=sub.name, email=sub.email,
        reason=" ".join((data.get("reason") or "").split())[:500], asset_paid=sub.asset_amount or 0,
        max_refund=max_refund(sub), agreed=True, ip=ip, **bank)
    _notify(_people("approve_refunds", "pay_refunds"),
            "Refund request: %s (Subscription #%d) — up to Rs. %s of the asset payment. Manager to check."
            % (req.name, sub.pk, _inr(req.max_refund)), req)
    _email(req, "We received your refund request (#%d)" % req.pk,
           ["We received your refund request for Subscription #%d." % sub.pk,
            "Our team will check it and email you the decision. Up to %d%% of the asset payment (Rs. %s) can be "
            "refunded, depending on the terms and conditions." % (REFUND_MAX_PERCENT, _inr(req.max_refund)),
            "The refund will be paid to the account ending %s (%s)." % (req.account_number[-4:], req.bank_name)])
    return req


def _locked(pk, status):
    req = RefundRequest.objects.select_for_update().select_related("subscription").get(pk=pk)
    if req.status != status:
        raise RefundError("This request is now: %s. Refresh the page." % req.get_status_display())
    return req


@transaction.atomic
def approve(pk, user, amount, note=""):
    req = _locked(pk, RefundRequest.NEW)
    try:
        amount = int(str(amount).replace(",", "").strip())
    except (TypeError, ValueError):
        raise RefundError("Enter the refund amount in whole rupees.", "amount")
    if not 1 <= amount <= req.max_refund:
        raise RefundError("The refund must be between Rs. 1 and Rs. %s (%d%% of the asset payment)."
                          % (_inr(req.max_refund), REFUND_MAX_PERCENT), "amount")
    req.status, req.approved_amount = RefundRequest.APPROVED, amount
    req.decided_by, req.decided_at, req.decision_note = user, timezone.now(), " ".join(note.split())[:300]
    req.save()
    _notify(_people("approve_refunds", "pay_refunds"),
            "Refund approved: %s — Rs. %s to pay to the account ending %s." % (req.name, _inr(amount),
                                                                              req.account_number[-4:]), req)
    _email(req, "Your refund request (#%d) is approved" % req.pk,
           ["Your refund request is approved: Rs. %s." % _inr(amount),
            "It will be paid to the account ending %s (%s). We will email you when it is paid."
            % (req.account_number[-4:], req.bank_name)] + ([req.decision_note] if req.decision_note else []), user)
    return req


@transaction.atomic
def reject(pk, user, note):
    req = _locked(pk, RefundRequest.NEW)
    note = " ".join((note or "").split())[:300]
    if len(note) < 4:
        raise RefundError("Write why the refund is not approved (the client is told).", "note")
    req.status, req.decided_by, req.decided_at, req.decision_note = RefundRequest.REJECTED, user, timezone.now(), note
    req.save()
    _notify(_people("approve_refunds", "pay_refunds"), "Refund rejected: %s — %s" % (req.name, note), req)
    _email(req, "About your refund request (#%d)" % req.pk,
           ["We could not approve your refund request.", "Reason: %s" % note,
            "If you have any question, please call us."], user)
    return req


@transaction.atomic
def mark_paid(pk, user, paid_on, mode, reference, today=None):
    req = _locked(pk, RefundRequest.APPROVED)
    today = today or timezone.localdate()
    if paid_on is None:
        raise RefundError("Enter the payment date.", "paid_on")
    if paid_on > today:
        raise RefundError("The payment date cannot be in the future.", "paid_on")
    if mode not in PAY_MODES:
        raise RefundError("Choose how the refund was paid.", "paid_mode")
    reference = re.sub(r"\s", "", reference or "").upper()[:40]
    if len(reference) < 4:
        raise RefundError("Enter the UTR / transaction reference.", "paid_reference")
    req.status, req.paid_by, req.paid_at = RefundRequest.PAID, user, timezone.now()
    req.paid_on, req.paid_mode, req.paid_reference = paid_on, mode, reference
    req.save()
    _notify(_people("approve_refunds", "pay_refunds"),
            "Refund paid: %s — Rs. %s, %s %s." % (req.name, _inr(req.approved_amount), mode, reference), req)
    _email(req, "Your refund (#%d) has been paid" % req.pk,
           ["We have paid your refund of Rs. %s on %s." % (_inr(req.approved_amount), paid_on.strftime("%d %b %Y")),
            "Paid by %s to the account ending %s — reference %s." % (mode, req.account_number[-4:], reference),
            "Thank you for being with RedEye Digi Guard."], user)
    return req


def _inr(n):
    from .templatetags.erp_money import inr
    return inr(n)


def todo(user):
    """Requests waiting for this person (sidebar count)."""
    from . import access
    n = 0
    if access.can(user, "approve_refunds"):
        n += RefundRequest.objects.filter(status=RefundRequest.NEW).count()
    if access.can(user, "pay_refunds"):
        n += RefundRequest.objects.filter(status=RefundRequest.APPROVED).count()
    return n
