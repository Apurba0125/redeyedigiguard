"""
Monthly salary sheet: HR prepares and approves it, Accounts pays it.

Field Marketing pay (rules set by the Super Admin: ERP › Salary sheets › Field Marketing pay rules / PaySettings):
  * a successful client = payment approved by Accounts AND the cameras live (Manager onboarded, given to a CCTV
    Observer) — counted in the month the client went live (ClientJob.live_since), from the Subscription form /
    client job data with the executive's code; field visits are never counted;
  * successful clients >= target (15): the monthly salary + Rs. 250 × successful clients;
  * fewer than the target: Rs. 881 × successful clients only (no salary) — PaySettings.fme_below_rate.

Other employees: the Super Admin can set a monthly salary for each role (Pay rules › Monthly salary by role /
Role.monthly_salary). A draft sheet then uses it for everyone in that role (an HR record without a login: the role
named like their post) and HR cannot change it there; a role left at 0 keeps the old way — last month's salary, or
the offer letter, typed in by HR.

Vendor manpower (HR record › Payroll = vendor) is paid by the vendor and is never put on the company's sheet.
"""
import datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

from website.models import Employee, Subscription

from . import workflow
from .models import ClientJob, PaySettings, Recruitment, Role, SalaryLine, SalarySheet, StaffMember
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
# successful clients: payment approved by Accounts and live (given to a CCTV Observer) in the month
# ---------------------------------------------------------------------------

def closed_clients(code, month, staff=None):
    """Successful clients of this executive in this month: payment approved by Accounts and the cameras went live
    (Manager onboarded them and they were given to a CCTV Observer) in the month."""
    month = month_start(month)
    who = Q(subscription__executive_code=code)
    if staff is not None:
        who |= Q(executive=staff)
    return (ClientJob.objects.filter(who, payment_checked_at__isnull=False, live_since__gte=month,
                                     live_since__lt=next_month(month))
            .exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED])
            .select_related("subscription").order_by("live_since", "pk"))


def pay_rules():
    p = PaySettings.load()
    return {"salary": p.fme_salary, "target": p.fme_target, "rate": p.fme_incentive, "below": p.fme_below_rate}


# ---------------------------------------------------------------------------
# monthly salary by role (Super Admin)
# ---------------------------------------------------------------------------

def salary_roles():
    """Roles whose monthly salary the Super Admin sets on Pay rules (Field Marketing has its own rules)."""
    return [r for r in Role.objects.filter(is_active=True).order_by("order", "name") if not r.has("submit_visit")]


def _role_salaries():
    """{role id: salary} and {lower-case role name: salary} for roles with a salary set."""
    by_id, by_name = {}, {}
    for r in salary_roles():
        if r.monthly_salary:
            by_id[r.pk] = r.monthly_salary
            by_name[r.name.strip().lower()] = r.monthly_salary
    return by_id, by_name


def role_salary(staff, designation, table=None):
    """The Super Admin's salary for this person's role, or 0. A login: its role; an HR record without a login:
    the role with the same name as their post."""
    by_id, by_name = table or _role_salaries()
    if staff is not None:
        return by_id.get(staff.role_id, 0)
    return by_name.get((designation or "").strip().lower(), 0)


# ---------------------------------------------------------------------------
# who is on the sheet
# ---------------------------------------------------------------------------

def _people():
    """Active staff logins, plus active HR records without a login (one line per person). Vendor manpower is left
    out: the vendor pays them."""
    from website.models import PAYROLL_VENDOR

    out = []
    members = (StaffMember.objects.filter(user__is_active=True).select_related("role", "employee")
               .order_by("role__order", "full_name"))
    linked = set()
    for m in members:
        if m.employee_id:
            linked.add(m.employee_id)
            if m.employee.payroll == PAYROLL_VENDOR:
                continue
        out.append({"staff": m, "employee": m.employee, "code": m.code, "name": m.full_name,
                    "designation": m.role.name, "is_fme": m.role.has("submit_visit"), "email": m.email,
                    "order": m.role.order})
    for e in (Employee.objects.filter(is_active=True).exclude(pk__in=linked).exclude(payroll=PAYROLL_VENDOR)
              .select_related("post")):
        title = e.post.title if e.post_id else ""
        fme = "marketing" in title.lower() or Subscription.objects.filter(executive_code=e.code).exists()
        out.append({"staff": None, "employee": e, "code": e.code, "name": e.full_name,
                    "designation": title or "Employee", "is_fme": fme, "email": e.email, "order": 900})
    return out


def _default_salary(person, before):
    """The Super Admin's salary for the role, else last month's salary for this person (or the offer letter's, when
    the Super Admin changed it after that sheet was made), else the salary in their offer letter, else 0. Field Marketing: the Super Admin's Field Marketing salary (paid only at the target)."""
    if person["is_fme"]:
        return PaySettings.load().fme_salary
    fixed = role_salary(person["staff"], person["designation"])
    if fixed:
        return fixed
    q = SalaryLine.objects.filter(sheet__month__lt=before)
    if person["staff"] is not None:
        q = q.filter(Q(staff=person["staff"]) | Q(code=person["code"]))
    else:
        q = q.filter(Q(employee=person["employee"]) | Q(code=person["code"]))
    last = q.select_related("sheet").order_by("-sheet__month").first()
    rec = (Recruitment.objects.filter(application__email__iexact=person["email"], monthly_salary__isnull=False)
           .order_by("-updated_at").first()) if person["email"] else None
    if last and last.monthly_salary:
        changed = rec and rec.revisions.filter(salary_changed=True, at__gt=last.sheet.created_at).exists()
        return rec.monthly_salary if changed else last.monthly_salary
    return rec.monthly_salary if rec else 0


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
    # vendor manpower is never on the company's sheet (also when they became vendor manpower later)
    from website.models import PAYROLL_VENDOR
    sheet.lines.filter(Q(employee__payroll=PAYROLL_VENDOR) | Q(staff__employee__payroll=PAYROLL_VENDOR)).delete()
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
    """Successful clients and net pay for every line (draft sheets only). A draft follows the Super Admin's
    Field Marketing pay rules; an approved / paid sheet keeps the ones it was approved with."""
    if sheet.status != SalarySheet.DRAFT:
        return
    rules = pay_rules()
    now = (sheet.incentive_rate, sheet.fme_salary, sheet.fme_target, sheet.below_rate)
    if now != (rules["rate"], rules["salary"], rules["target"], rules["below"]):
        sheet.incentive_rate, sheet.fme_salary, sheet.fme_target, sheet.below_rate = (
            rules["rate"], rules["salary"], rules["target"], rules["below"])
        sheet.save(update_fields=["incentive_rate", "fme_salary", "fme_target", "below_rate", "updated_at"])
    days, rate, target, below = sheet.days, sheet.incentive_rate, sheet.fme_target, sheet.below_rate
    table = _role_salaries()
    for ln in sheet.lines.select_related("staff"):
        ln.clients_closed = closed_clients(ln.code, sheet.month, ln.staff).count() if ln.is_fme else 0
        if ln.is_fme:
            ln.monthly_salary, ln.salary_by_role = sheet.fme_salary, False
        else:
            fixed = role_salary(ln.staff, ln.designation, table)
            if fixed:
                ln.monthly_salary, ln.salary_by_role = fixed, True
            else:
                ln.salary_by_role = False  # no role salary: the figure stays and HR can change it
        ln.compute(rate=rate, days=days, target=target, below=below)
        ln.save(update_fields=["clients_closed", "monthly_salary", "salary_by_role", "target_met", "incentive",
                               "earned", "net_pay"])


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
    # the Field Marketing incentive and salary are the Super Admin's pay rules, not edited on the sheet
    sheet.note = (post.get("note") or "").strip()[:2000]
    sheet.save(update_fields=["note", "updated_at"])
    days = sheet.days
    for ln in sheet.lines.all():
        p = "l%d-" % ln.pk
        if post.get(p + "remove") == "1":
            ln.delete()
            continue
        if p + "days" not in post:
            continue
        if not ln.is_fme and not ln.salary_by_role:  # role salaries are the Super Admin's, not edited here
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
    missing = [ln.name for ln in sheet.lines.all() if not ln.is_fme and not ln.monthly_salary and not ln.incentive]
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
    """For a Field Marketing Executive's dashboard: successful clients this month, the incentive so far, and whether
    the salary is earned (target reached)."""
    month = month_start(month or timezone.localdate())
    sheet = SalarySheet.objects.filter(month=month).exclude(status=SalarySheet.DRAFT).first()
    rules = ({"rate": sheet.incentive_rate, "salary": sheet.fme_salary, "target": sheet.fme_target,
              "below": sheet.below_rate} if sheet else pay_rules())
    n = closed_clients(member.code, month, member).count()
    met = n >= rules["target"]
    per = rules["rate"] if met else rules["below"]
    return {"month": month, "clients": n, "rate": per, "at_rate": rules["rate"], "below": rules["below"],
            "amount": n * per, "target": rules["target"],
            "salary": rules["salary"], "met": met, "left": max(0, rules["target"] - n),
            "total": n * per + (rules["salary"] if met else 0),
            "pct": min(100, round(100 * n / rules["target"])) if rules["target"] else 100}
