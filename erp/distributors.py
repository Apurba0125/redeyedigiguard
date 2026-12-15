"""
Distributors.

Applications (website Distributor page → "Apply now") are handled in the ERP by HR, the Manager and the Super Admin
(capability manage_distributors): shortlist → meeting → approve (a distributor code like REDG-DST-RAHUL-101 is
made and the applicant is emailed it) or reject. At most DistributorProgram.max_per_territory active distributors per
police station.

Clients choose "Distributor" and the code in the Subscription form. Commission (rates from the Distributor programme
settings, Admin panel):
  * new client: Rs. 500 (new_commission) in the month the client becomes successful — payment approved by Accounts
    and the cameras live (Manager onboarded, given to a CCTV Observer);
  * renewal: Rs. 200 (renewal_commission) for every renewal payment of that client Accounts approves.
Each month HR prepares the commission sheet and sends it to Accounts; Accounts approves it and records the payment.
"""
import datetime

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

from website.models import Distributor, DistributorApplication, DistributorProgram, Subscription

from .models import ClientJob, CommissionLine, CommissionSheet, RenewalPayment


class DistributorError(ValueError):
    """Shown to the user; nothing was changed."""


def _inr(n):
    from .templatetags.erp_money import inr
    return inr(n)


def _people(*caps):
    from .workflow import users_with
    users = {u.pk: u for cap in caps for u in users_with(cap)}
    for u in get_user_model().objects.filter(is_superuser=True, is_active=True):
        users[u.pk] = u
    return list(users.values())


def _notify(users, text, link):
    from .workflow import notify
    notify(users, text, link)


def _email(to, subject, name, lines, user=None, footer=""):
    from .mailer import send_logged
    if to:
        send_logged(to, "other", subject, "notice", {"name": name, "lines": lines, "footer": footer}, user)


# ---------------------------------------------------------------------------
# applications
# ---------------------------------------------------------------------------

def application_received(app):
    """Website form saved → HR, Manager and Super Admin are told (never breaks the applicant's form)."""
    _notify(_people("manage_distributors"),
            "Distributor application: %s — %s, %s · %s" % (app.name, app.territory, app.district, app.mobile),
            reverse("erp:distributor_application", args=[app.pk]))


def _locked(pk, allowed):
    app = DistributorApplication.objects.select_for_update().get(pk=pk)
    if app.status not in allowed:
        raise DistributorError("This application is now: %s. Refresh the page." % app.get_status_display())
    return app


def _done(app, user, status, note=""):
    app.status, app.handled_by, app.handled_at = status, user, timezone.now()
    if note:
        app.decision_note = " ".join(note.split())[:300]
    app.save()


@transaction.atomic
def shortlist(pk, user, note=""):
    app = _locked(pk, {"new"})
    _done(app, user, "shortlisted", note)
    return app


@transaction.atomic
def interview(pk, user, at, note=""):
    app = _locked(pk, {"new", "shortlisted", "interview"})
    if at is None:
        raise DistributorError("Choose the meeting date and time.")
    if at < timezone.now():
        raise DistributorError("The meeting time must be in the future.")
    app.interview_at = at
    _done(app, user, "interview", note)
    when = timezone.localtime(at).strftime("%d %b %Y, %I:%M %p")
    _email(app.email, "Distributor meeting — %s" % when, app.name,
           ["Thank you for applying to become a RedEye Digi Guard distributor (%s, %s)." % (app.territory, app.district),
            "We would like to meet you and discuss the distributorship on %s at our office." % when]
           + ([app.decision_note] if note else []) + ["Please bring a photo ID. Call us if the time does not suit you."],
           user, footer="Distributor application #%d" % app.pk)
    return app


def territory_count(app, exclude=None):
    qs = Distributor.objects.filter(is_active=True, territory__iexact=app.territory, district__iexact=app.district)
    if exclude:
        qs = qs.exclude(pk=exclude)
    return qs.count()


@transaction.atomic
def approve(pk, user, note=""):
    """Makes the distributor (with its code) from the application."""
    app = _locked(pk, {"new", "shortlisted", "interview"})
    limit = DistributorProgram.load().max_per_territory
    if territory_count(app) >= limit:
        raise DistributorError("%s already has %d active distributor%s (the most per police station). Deactivate one "
                               "or raise the limit in the Distributor programme settings." % (
                                   app.territory, limit, "" if limit == 1 else "s"))
    d = Distributor(application=app, name=app.name, mobile=app.mobile, whatsapp=app.whatsapp, email=app.email,
                    district=app.district, territory=app.territory, area=app.area, pin_code=app.pin_code,
                    created_by=user)
    d.full_clean(exclude=["account_number", "ifsc"])
    d.save()
    _done(app, user, "approved", note)
    p = DistributorProgram.load()
    _notify(_people("manage_distributors"),
            "New distributor: %s — %s (%s, %s). The code is in the Subscription form now." % (
                d.code, d.name, d.territory, d.district), reverse("erp:distributor_detail", args=[d.pk]))
    _email(d.email, "Welcome — your RedEye distributor code %s" % d.code, d.name,
           ["Congratulations! You are now an authorised RedEye Digi Guard distributor for %s, %s." % (
               d.territory, d.district),
            "Your distributor code is %s. When a client you bring fills in our Subscription form, they choose "
            "'Distributor' and your code." % d.code,
            "Commission: Rs. %s for each new client when their cameras go live, and Rs. %s for every renewal "
            "payment of your clients. It is paid monthly." % (_inr(p.new_commission), _inr(p.renewal_commission)),
            "Please send your bank account details to our office for the commission payments."],
           user, footer="Distributor %s" % d.code)
    return d


@transaction.atomic
def reject(pk, user, note):
    note = " ".join((note or "").split())
    if len(note) < 4:
        raise DistributorError("Write why the application is not moving forward.")
    app = _locked(pk, {"new", "shortlisted", "interview"})
    _done(app, user, "rejected", note)
    _email(app.email, "Your RedEye distributor application", app.name,
           ["Thank you for applying to become a RedEye Digi Guard distributor.",
            "We are not able to take your application forward at this time.", "Note: %s" % app.decision_note],
           user, footer="Distributor application #%d" % app.pk)
    return app


def todo(user):
    from . import access
    if not access.can(user, "manage_distributors"):
        return 0
    return DistributorApplication.objects.filter(status__in=["new", "shortlisted"]).count()


# ---------------------------------------------------------------------------
# what each distributor brought
# ---------------------------------------------------------------------------

def month_start(day):
    return datetime.date(day.year, day.month, 1)


def next_month(month):
    return datetime.date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def _bounds(month):
    from .views import _day_start
    return _day_start(month), _day_start(next_month(month))


def new_clients(distributor, month):
    """Subscriptions of this distributor that became successful (payment approved + live) in this month."""
    return (Subscription.objects.filter(distributor=distributor, erp_job__live_since__gte=month,
                                        erp_job__live_since__lt=next_month(month),
                                        erp_job__payment_checked_at__isnull=False)
            .select_related("erp_job").order_by("erp_job__live_since"))


def renewals(distributor, month):
    start, end = _bounds(month)
    return (RenewalPayment.objects.filter(subscription__distributor=distributor, status=RenewalPayment.APPROVED,
                                          checked_at__gte=start, checked_at__lt=end)
            .select_related("subscription").order_by("checked_at"))


def summary(distributor):
    """All-time figures for the distributor page."""
    subs = Subscription.objects.filter(distributor=distributor).select_related("erp_job")
    live = subs.filter(erp_job__status=ClientJob.LIVE).count()
    ren = RenewalPayment.objects.filter(subscription__distributor=distributor, status=RenewalPayment.APPROVED)
    paid = CommissionLine.objects.filter(distributor=distributor, sheet__status=CommissionSheet.PAID).aggregate(
        t=Sum("total"))["t"] or 0
    return {"forms": subs.count(), "live": live, "renewals": ren.count(), "paid": paid}


# ---------------------------------------------------------------------------
# the monthly commission sheet
# ---------------------------------------------------------------------------

@transaction.atomic
def prepare(month, user):
    month = month_start(month)
    p = DistributorProgram.load()
    sheet, _ = CommissionSheet.objects.get_or_create(month=month, defaults={
        "prepared_by": user, "new_rate": p.new_commission, "renewal_rate": p.renewal_commission})
    if sheet.status != CommissionSheet.DRAFT:
        return sheet
    sheet.new_rate, sheet.renewal_rate = p.new_commission, p.renewal_commission
    sheet.save(update_fields=["new_rate", "renewal_rate", "updated_at"])
    recount(sheet)
    return sheet


def recount(sheet):
    """One line per distributor who is active or earned something this month (draft sheets only)."""
    if sheet.status != CommissionSheet.DRAFT:
        return
    have = {ln.distributor_id: ln for ln in sheet.lines.all()}
    start, end = _bounds(sheet.month)
    earning = set(Subscription.objects.filter(
        distributor__isnull=False, erp_job__live_since__gte=sheet.month, erp_job__live_since__lt=next_month(sheet.month))
        .values_list("distributor_id", flat=True)) | set(RenewalPayment.objects.filter(
            subscription__distributor__isnull=False, status=RenewalPayment.APPROVED, checked_at__gte=start,
            checked_at__lt=end).values_list("subscription__distributor_id", flat=True))
    for d in Distributor.objects.filter(Q(is_active=True) | Q(pk__in=earning)):
        ln = have.pop(d.pk, None) or CommissionLine(sheet=sheet, distributor=d)
        ln.code, ln.name = d.code, d.name
        ln.new_clients = new_clients(d, sheet.month).count()
        ln.renewals = renewals(d, sheet.month).count()
        ln.new_amount = ln.new_clients * sheet.new_rate
        ln.renewal_amount = ln.renewals * sheet.renewal_rate
        ln.total = ln.new_amount + ln.renewal_amount
        ln.save()
    for ln in have.values():  # a distributor deactivated with nothing earned
        if ln.distributor_id is None or not (ln.new_clients or ln.renewals):
            ln.delete()


def totals(sheet):
    t = sheet.lines.aggregate(new=Sum("new_clients"), ren=Sum("renewals"), new_amt=Sum("new_amount"),
                              ren_amt=Sum("renewal_amount"), total=Sum("total"))
    t = {k: v or 0 for k, v in t.items()}
    t["people"] = sheet.lines.filter(total__gt=0).count()
    return t


def _sheet_locked(pk, status):
    sheet = CommissionSheet.objects.select_for_update().get(pk=pk)
    if sheet.status != status:
        raise DistributorError("This sheet is now: %s. Refresh the page." % sheet.get_status_display())
    return sheet


@transaction.atomic
def send(pk, user, note=""):
    sheet = _sheet_locked(pk, CommissionSheet.DRAFT)
    recount(sheet)
    t = totals(sheet)
    if not sheet.lines.exists():
        raise DistributorError("There are no distributors on this sheet.")
    sheet.status, sheet.sent_at = CommissionSheet.SENT, timezone.now()
    sheet.prepared_by = user
    sheet.note = " ".join((note or sheet.note or "").split())[:500]
    sheet.save()
    _notify(_people("pay_salary"), "Distributor commission: %s — Rs. %s for %d distributor(s) (%d new client(s), %d "
            "renewal(s)). Accounts to approve." % (sheet.label, _inr(t["total"]), t["people"], t["new"], t["ren"]),
            reverse("erp:commission_sheet", args=[sheet.pk]))
    return sheet


@transaction.atomic
def send_back(pk, user, note):
    note = " ".join((note or "").split())
    if len(note) < 4:
        raise DistributorError("Write what HR must correct.")
    sheet = _sheet_locked(pk, CommissionSheet.SENT)
    sheet.status, sheet.sent_at, sheet.note = CommissionSheet.DRAFT, None, note[:500]
    sheet.save()
    _notify(_people("manage_salary"), "Distributor commission: %s sent back by Accounts — %s" % (sheet.label, note),
            reverse("erp:commission_sheet", args=[sheet.pk]))
    return sheet


@transaction.atomic
def approve_sheet(pk, user):
    """Accounts approves the commission sheet HR sent (not the same as approve(), which approves an application)."""
    sheet = _sheet_locked(pk, CommissionSheet.SENT)
    sheet.status, sheet.approved_by, sheet.approved_at = CommissionSheet.APPROVED, user, timezone.now()
    sheet.save()
    return sheet


@transaction.atomic
def mark_paid(pk, user, data):
    sheet = _sheet_locked(pk, CommissionSheet.APPROVED)
    sheet.status, sheet.paid_by, sheet.paid_at = CommissionSheet.PAID, user, timezone.now()
    sheet.paid_on, sheet.paid_mode, sheet.paid_reference = data["paid_on"], data["paid_mode"], data["paid_reference"]
    sheet.save()
    t = totals(sheet)
    _notify(_people("manage_salary", "manage_distributors"),
            "Distributor commission: %s paid — Rs. %s on %s." % (sheet.label, _inr(t["total"]),
                                                                 data["paid_on"].strftime("%d %b %Y")),
            reverse("erp:commission_sheet", args=[sheet.pk]))
    for ln in sheet.lines.select_related("distributor").filter(total__gt=0):
        d = ln.distributor
        if d and d.email:
            _email(d.email, "Your RedEye commission for %s" % sheet.label, d.name,
                   ["Your commission for %s: Rs. %s." % (sheet.label, _inr(ln.total)),
                    "%d new client(s) × Rs. %s and %d renewal(s) × Rs. %s." % (
                        ln.new_clients, _inr(sheet.new_rate), ln.renewals, _inr(sheet.renewal_rate)),
                    "Paid on %s (%s%s)." % (data["paid_on"].strftime("%d %b %Y"), data["paid_mode"],
                                            ", ref " + data["paid_reference"] if data["paid_reference"] else "")],
                   user, footer="Distributor %s" % d.code)
    return sheet


def sheet_todo(user):
    from . import access
    n = 0
    if access.can(user, "pay_salary"):
        n += CommissionSheet.objects.filter(status__in=[CommissionSheet.SENT, CommissionSheet.APPROVED]).count()
    return n
