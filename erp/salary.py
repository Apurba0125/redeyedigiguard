"""
Monthly salary sheet: HR prepares and approves it, Accounts pays it.

Field Marketing incentive: Rs. 250 (SalarySheet.incentive_rate; Rs. 500 until December 2026) for every client of the executive whose
payment Accounts APPROVED in that month. It is counted from the Subscription form / client job data
(ClientJob.payment_checked_at, executive code) — field visits are never counted, and a client whose
payment was rejected or is not yet checked does not count.
"""
import datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

from website.models import Employee, Subscription

from . import workflow
from .models import ClientJob, Recruitment, SalaryLine, SalarySheet, StaffMember
from .recruitment import inr


class SalaryError(ValueError):
    """Shown to the user; nothing was changed."""


def month_start(day):
    return datetime.date(day.year, day.month, 1)


def next_month(month):
    return datetime.date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def month_range(month):
    from .views import _day_start
    return _day_start(month), _day_start(next_month(month))


# ---------------------------------------------------------------------------
# incentive: clients closed (payment approved by Accounts) in the month
# ---------------------------------------------------------------------------

def closed_clients(code, month, staff=None):
    """Client jobs of this executive whose payment Accounts approved in this month."""
    start, end = month_range(month)
    who = Q(subscription__executive_code=code)
    if staff is not None:
        who |= Q(executive=staff)
    return (ClientJob.objects.filter(who, payment_checked_at__gte=start, payment_checked_at__lt=end)
            .exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED])
            .select_related("subscription").order_by("payment_checked_at"))


# ---------------------------------------------------------------------------
# who is on the sheet
# ---------------------------------------------------------------------------

def _people():
    """Active staff logins, plus active HR records without a login (one line per person)."""
    out = []
    members = (StaffMember.objects.filter(user__is_active=True).select_related("role", "employee")
               .order_by("role__order", "full_name"))
    linked = set()
    for m in members:
        if m.employee_id:
            linked.add(m.employee_id)
        out.append({"staff": m, "employee": m.employee, "code": m.code, "name": m.full_name,
                    "designation": m.role.name, "is_fme": m.role.has("submit_visit"), "email": m.email,
                    "order": m.role.order})
    for e in Employee.objects.filter(is_active=True).exclude(pk__in=linked).select_related("post"):
        title = e.post.title if e.post_id else ""
        fme = "marketing" in title.lower() or Subscription.objects.filter(executive_code=e.code).exists()
        out.append({"staff": None, "employee": e, "code": e.code, "name": e.full_name,
                    "designation": title or "Employee", "is_fme": fme, "email": e.email, "order": 900})
    return out


def _default_salary(person, before):
    """Last month's salary for this person, else the salary in their offer letter, else 0."""
    q = SalaryLine.objects.filter(sheet__month__lt=before)
    if person["staff"] is not None:
        q = q.filter(Q(staff=person["staff"]) | Q(code=person["code"]))
    else:
        q = q.filter(Q(employee=person["employee"]) | Q(code=person["code"]))
    last = q.order_by("-sheet__month").first()
    if last and last.monthly_salary:
        return last.monthly_salary
    if person["email"]:
        rec = (Recruitment.objects.filter(application__email__iexact=person["email"], monthly_salary__isnull=False)
               .order_by("-updated_at").first())
        if rec:
            return rec.monthly_salary
    return 0


def _has(sheet, person):
    if person["staff"] is not None:
        return sheet.lines.filter(Q(staff=person["staff"]) | Q(code=person["code"])).exists()
    return sheet.lines.filter(Q(employee=person["employee"]) | Q(code=person["code"])).exists()


@transaction.atomic
def prepare(month, user):
    """The sheet for a month (created if new); adds anyone missing and recounts the incentives."""
    month = month_start(month)
    sheet, created = SalarySheet.objects.get_or_create(month=month, defaults={"prepared_by": user})
    if sheet.status != SalarySheet.DRAFT:
        return sheet, 0
    added = 0
    for n, person in enumerate(_people()):
        if _has(sheet, person):
            continue
        SalaryLine.objects.create(
            sheet=sheet, staff=person["staff"], employee=person["employee"], code=person["code"],
            name=person["name"], designation=person["designation"], is_fme=person["is_fme"],
            monthly_salary=_default_salary(person, month), paid_days=sheet.days, order=person["order"] * 1000 + n)
        added += 1
    recount(sheet)
    return sheet, added


def recount(sheet):
    """Clients closed and net pay for every line (draft sheets only)."""
    if sheet.status != SalarySheet.DRAFT:
        return
    days, rate = sheet.days, sheet.incentive_rate
    for ln in sheet.lines.select_related("staff"):
        ln.clients_closed = closed_clients(ln.code, sheet.month, ln.staff).count() if ln.is_fme else 0
        ln.compute(rate=rate, days=days)
        ln.save(update_fields=["clients_closed", "incentive", "earned", "net_pay"])


def totals(sheet):
    t = sheet.lines.aggregate(earned=Sum("earned"), incentive=Sum("incentive"), allowance=Sum("other_allowance"),
                              deduction=Sum("deduction"), net=Sum("net_pay"), clients=Sum("clients_closed"))
    t = {k: v or 0 for k, v in t.items()}
    t["people"] = sheet.lines.count()
    return t


# ---------------------------------------------------------------------------
# HR edits the lines
# ---------------------------------------------------------------------------

def _whole(raw, label, name):
    raw = (raw or "0").strip().replace(",", "")
    if not raw.isdigit():
        raise SalaryError("%s for %s must be a whole number of rupees." % (label, name))
    return int(raw)


@transaction.atomic
def save_lines(sheet, post):
    sheet = SalarySheet.objects.select_for_update().get(pk=sheet.pk)
    if sheet.status != SalarySheet.DRAFT:
        raise SalaryError("This sheet is approved; reopen it to make changes.")
    rate = post.get("incentive_rate", str(sheet.incentive_rate))
    sheet.incentive_rate = _whole(rate, "The incentive per client", "the sheet")
    sheet.note = (post.get("note") or "").strip()[:2000]
    sheet.save(update_fields=["incentive_rate", "note", "updated_at"])
    days = sheet.days
    for ln in sheet.lines.all():
        p = "l%d-" % ln.pk
        if post.get(p + "remove") == "1":
            ln.delete()
            continue
        if p + "salary" not in post:
            continue
        ln.monthly_salary = _whole(post.get(p + "salary"), "The monthly salary", ln.name)
        ln.other_allowance = _whole(post.get(p + "allowance"), "The allowance", ln.name)
        ln.deduction = _whole(post.get(p + "deduction"), "The deduction", ln.name)
        ln.deduction_note = (post.get(p + "deduction_note") or "").strip()[:120]
        try:
            pd = Decimal((post.get(p + "days") or "0").strip())
        except InvalidOperation:
            raise SalaryError("Days paid for %s must be a number, e.g. 30 or 28.5." % ln.name)
        if pd < 0 or pd > days or (pd * 2) % 1:
            raise SalaryError("Days paid for %s must be between 0 and %d (half days allowed)." % (ln.name, days))
        ln.paid_days = pd
        ln.save()
    recount(sheet)
    return sheet


@transaction.atomic
def approve(sheet_pk, user):
    sheet = SalarySheet.objects.select_for_update().get(pk=sheet_pk)
    if sheet.status != SalarySheet.DRAFT:
        raise SalaryError("This sheet is already %s." % sheet.get_status_display().lower())
    recount(sheet)
    missing = [ln.name for ln in sheet.lines.all() if not ln.monthly_salary and not ln.incentive]
    if missing:
        raise SalaryError("Enter the monthly salary for: %s (or remove them from this sheet)." % ", ".join(missing))
    if not sheet.lines.exists():
        raise SalaryError("The sheet has nobody on it.")
    sheet.status, sheet.approved_by, sheet.approved_at = SalarySheet.APPROVED, user, timezone.now()
    sheet.save()
    t = totals(sheet)
    workflow.notify(workflow.users_with("pay_salary"),
                    "Salary sheet approved: %s — Rs. %s net for %d employee(s) (incentive Rs. %s). Please pay." % (
                        sheet.label, inr(t["net"]), t["people"], inr(t["incentive"])),
                    reverse("erp:salary_sheet", args=[sheet.pk]))
    return sheet


@transaction.atomic
def reopen(sheet_pk, user, note=""):
    sheet = SalarySheet.objects.select_for_update().get(pk=sheet_pk)
    if sheet.status != SalarySheet.APPROVED:
        raise SalaryError("Only an approved, unpaid sheet can be reopened.")
    sheet.status, sheet.approved_by, sheet.approved_at = SalarySheet.DRAFT, None, None
    sheet.save()
    workflow.notify(workflow.users_with("pay_salary"),
                    "Salary sheet reopened: %s — HR is correcting it; do not pay yet.%s" % (
                        sheet.label, (" " + note.strip()) if note.strip() else ""),
                    reverse("erp:salary_list"))
    return sheet


@transaction.atomic
def mark_paid(sheet_pk, user, data):
    sheet = SalarySheet.objects.select_for_update().get(pk=sheet_pk)
    if sheet.status != SalarySheet.APPROVED:
        raise SalaryError("Only a sheet approved by HR can be paid.")
    sheet.status, sheet.paid_by, sheet.paid_at = SalarySheet.PAID, user, timezone.now()
    sheet.paid_on, sheet.paid_mode = data["paid_on"], data["paid_mode"]
    sheet.paid_reference, sheet.paid_note = data.get("paid_reference", ""), data.get("paid_note", "")
    sheet.save()
    t = totals(sheet)
    link = reverse("erp:salary_sheet", args=[sheet.pk])
    workflow.notify(workflow.users_with("manage_salary"),
                    "Salary paid: %s — Rs. %s for %d employee(s) on %s." % (
                        sheet.label, inr(t["net"]), t["people"], data["paid_on"].strftime("%d %b %Y")), link)
    # each person with a login hears about their own pay only
    for ln in sheet.lines.select_related("staff__user"):
        if ln.staff_id and ln.staff.user.is_active:
            extra = " incl. Rs. %s incentive for %d client(s)" % (inr(ln.incentive), ln.clients_closed) \
                if ln.incentive else ""
            workflow.notify([ln.staff.user], "Salary paid: %s — Rs. %s%s." % (sheet.label, inr(ln.net_pay), extra),
                            reverse("erp:dashboard"))
    return sheet


def my_incentive(member, month=None):
    """For a Field Marketing Executive's dashboard: clients closed this month and the incentive so far."""
    month = month_start(month or timezone.localdate())
    sheet = SalarySheet.objects.filter(month=month).first()
    rate = sheet.incentive_rate if sheet else SalarySheet._meta.get_field("incentive_rate").default
    n = closed_clients(member.code, month, member).count()
    return {"month": month, "clients": n, "rate": rate, "amount": n * rate}
