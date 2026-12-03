"""
Renewals: a live client pays the next period of their plan.

1. Website Subscription form → "Renewal": the client types the mobile number of their Subscription form; a 6-digit
   code goes to that form's email (same rules as the refund form). Only then are the plan, cameras, next due date
   and the amount shown.
2. The amount is the plan's subscription amount with GST — the same as the first payment (Subscription.renewal_amount).
   The client pays it with the UPI QR, ticks "I have paid via UPI" and uploads the proof.
3. Accounts checks it in the ERP (Renewal payments). Approving moves the next payment date on by the plan's months
   at once ("the next renewal is marked directly") — nobody has to change the date by hand. Rejecting tells the
   client why. A renewal Accounts records on the client page ("Renewal paid — add N months") is kept the same way.
4. Every approved renewal of a client a distributor brought earns that distributor the renewal commission
   (erp/distributors.py).
"""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from website.catalog import add_months

from . import refunds as RF
from .models import ClientJob, RenewalPayment

PURPOSE = "renewal"


class RenewalError(ValueError):
    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field
        self.errors = {}


def _d(v):
    return v.strftime("%d %b %Y") if v else ""


def _inr(n):
    from .templatetags.erp_money import inr
    return inr(n)


def pending(sub):
    return sub.renewals.filter(status=RenewalPayment.NEW).first()


def details(sub):
    """What the client sees after the code (no files, no UTR numbers, no address)."""
    job = getattr(sub, "erp_job", None)
    amt = sub.renewal_amount
    wait = pending(sub)
    if job is None or job.status != ClientJob.LIVE or not job.paid_until:
        why = "Renewal opens when your cameras are live. For help, please call us."
    elif wait:
        why = "Your renewal payment of Rs. %s (sent %s) is being checked. We will email you." % (
            _inr(wait.amount), _d(timezone.localtime(wait.created_at).date()))
    elif not amt["total"]:
        why = "Please call us to renew."
    else:
        why = ""
    nxt = add_months(job.paid_until, job.plan_months) if job and job.paid_until else None
    return {
        "id": sub.pk, "name": sub.name, "plan": sub.plan, "cameras": sub.camera_count,
        "months": job.plan_months if job else 0, "liveSince": _d(job.live_since) if job else "",
        "nextDue": _d(job.paid_until) if job else "", "newDue": _d(nxt),
        "renewal": job.renewal() if job and job.paid_until else None,
        "amount": amt["total"], "base": amt["base"], "gst": amt["gst"], "percent": amt["percent"],
        "canPay": not why, "why": why,
    }


def details_json(sub):
    d = details(sub)
    r = d.pop("renewal")
    d["state"] = r["state"] if r else ""
    d["daysLeft"] = r["days"] if r else None
    return d


def subscriptions(mobile):
    return RF.subscriptions(mobile)


def send_code(raw_mobile, ip=None):
    try:
        return RF.send_code(raw_mobile, ip, purpose=PURPOSE)
    except RF.RefundError as e:
        raise RenewalError(str(e).replace("refund", "renewal"), e.field)


def check_code(raw_mobile, code):
    try:
        return RF.check_code(raw_mobile, code, purpose=PURPOSE)
    except RF.RefundError as e:
        raise RenewalError(str(e), e.field)


def _people():
    from .workflow import users_with
    users = {u.pk: u for cap in ("approve_payments", "manage_clients") for u in users_with(cap)}
    for u in get_user_model().objects.filter(is_superuser=True, is_active=True):
        users[u.pk] = u
    return list(users.values())


def _notify(users, text, rp):
    from .workflow import notify
    notify(users, text, reverse("erp:renewal_detail", args=[rp.pk]))


def _email(rp, subject, lines, user=None):
    from .mailer import send_logged
    send_logged(rp.subscription.email, "other", subject, "refund_update", {"req": rp, "lines": lines, "label": "Renewal payment",
                                                                           "name": rp.subscription.name}, user)


@transaction.atomic
def submit(mobile, sub_id, data, proof, ip=None):
    """A renewal payment from a verified mobile number (website). Raises RenewalError with .errors."""
    from website.models import Subscription

    sub = next((s for s in subscriptions(mobile) if str(s.pk) == str(sub_id)), None)
    if sub is None:
        raise RenewalError("Choose your subscription.", "sub")
    Subscription.objects.select_for_update().filter(pk=sub.pk).first()  # one renewal at a time per subscription
    info = details(sub)
    if not info["canPay"]:
        raise RenewalError(info["why"], "sub")
    job = sub.erp_job
    amt = sub.renewal_amount
    rp = RenewalPayment.objects.create(
        job=job, subscription=sub, source=RenewalPayment.WEBSITE, plan=sub.plan, months=job.plan_months,
        cameras=sub.camera_count, amount_before_gst=amt["base"], gst_percent=amt["percent"], amount=amt["total"],
        pay_mode="UPI", paid_on=timezone.localdate(), upi_reference=data.get("ref", "")[:24],
        utr=data.get("utr", "")[:22], mobile=mobile, ip=ip, due_before=job.paid_until)
    rp.proof = proof
    rp.save(update_fields=["proof"])
    _notify(_people(), "Renewal payment: %s paid Rs. %s by UPI for %s (%d month%s) — Accounts to check." % (
        sub.name, _inr(rp.amount), sub.plan, rp.months, "" if rp.months == 1 else "s"), rp)
    _email(rp, "We received your renewal payment (#%d)" % rp.pk,
           ["We received your renewal payment of Rs. %s for %s (%d camera%s)." % (
               _inr(rp.amount), sub.plan, sub.camera_count, "" if sub.camera_count == 1 else "s"),
            "Our Accounts team will check it. When it is approved, your next payment date moves to %s." % info["newDue"],
            "UPI reference: %s." % (rp.upi_reference or "—")])
    return rp


def _locked(pk):
    rp = RenewalPayment.objects.select_for_update().select_related("subscription", "job").get(pk=pk)
    if rp.status != RenewalPayment.NEW:
        raise RenewalError("This renewal is already %s. Refresh the page." % rp.get_status_display().lower())
    return rp


def _extend(job, user, text):
    from .workflow import _event
    job = ClientJob.objects.select_for_update().get(pk=job.pk)
    if job.paid_until is None:
        raise RenewalError("The first paid period starts when the cameras go live.")
    before = job.paid_until
    job.paid_until = add_months(before, job.plan_months)
    job.save(update_fields=["paid_until", "updated_at"])
    _event(job, user, text % job.paid_until.strftime("%d %b %Y"))
    return before, job.paid_until


@transaction.atomic
def approve(pk, user, note=""):
    rp = _locked(pk)
    note = " ".join((note or "").split())[:300]
    rp.due_before, rp.due_after = _extend(rp.job, user, "Renewal payment #%d approved by Accounts — next payment "
                                                        "due %%s." % rp.pk)
    rp.status, rp.checked_by, rp.checked_at, rp.note = RenewalPayment.APPROVED, user, timezone.now(), note
    rp.save()
    s = rp.subscription
    _notify(_people(), "Renewal approved: %s — Rs. %s; next payment due %s." % (
        s.name, _inr(rp.amount), rp.due_after.strftime("%d %b %Y")), rp)
    _email(rp, "Your renewal payment (#%d) is approved" % rp.pk,
           ["Thank you — your renewal payment of Rs. %s is approved." % _inr(rp.amount),
            "Your next payment is due on %s. The client portal shows the new date." % rp.due_after.strftime("%d %b %Y")]
           + ([note] if note else []), user)
    return rp


@transaction.atomic
def reject(pk, user, note):
    rp = _locked(pk)
    note = " ".join((note or "").split())[:300]
    if len(note) < 4:
        raise RenewalError("Write why the payment is rejected (the client is emailed it).", "note")
    rp.status, rp.checked_by, rp.checked_at, rp.note = RenewalPayment.REJECTED, user, timezone.now(), note
    rp.save()
    from .workflow import _event
    _event(rp.job, user, "Renewal payment #%d rejected by Accounts: %s" % (rp.pk, note))
    _notify(_people(), "Renewal rejected: %s — %s" % (rp.subscription.name, note), rp)
    _email(rp, "About your renewal payment (#%d)" % rp.pk,
           ["We could not approve your renewal payment of Rs. %s." % _inr(rp.amount), "Reason: %s" % note,
            "Please pay again from our website or call us."], user)
    return rp


@transaction.atomic
def record_office(job_pk, user, note=""):
    """Accounts on the client page: the client paid the renewal at the office / by bank — one more period."""
    job = ClientJob.objects.select_for_update().select_related("subscription").get(pk=job_pk)
    if job.status != ClientJob.LIVE:
        raise RenewalError("Only a live client can be renewed.")
    sub = job.subscription
    amt = sub.renewal_amount
    note = " ".join((note or "").split())[:150]
    before, after = _extend(job, user, "Renewal paid (recorded by Accounts) — next payment due %s." +
                            (" Note: " + note.replace("%", "%%") if note else ""))
    return RenewalPayment.objects.create(
        job=job, subscription=sub, source=RenewalPayment.OFFICE, status=RenewalPayment.APPROVED, plan=sub.plan,
        months=job.plan_months, cameras=sub.camera_count, amount_before_gst=amt["base"], gst_percent=amt["percent"],
        amount=amt["total"], pay_mode="Office", paid_on=timezone.localdate(), checked_by=user,
        checked_at=timezone.now(), note=note, due_before=before, due_after=after)


def todo(user):
    from . import access
    if access.can(user, "approve_payments"):
        return RenewalPayment.objects.filter(status=RenewalPayment.NEW).count()
    return 0


def recent_for(job, n=10):
    return list(job.renewals.select_related("checked_by").order_by("-created_at")[:n])
