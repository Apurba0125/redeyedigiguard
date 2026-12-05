"""Salary sheets: HR prepares, checks and approves the month's sheet (with the Field Marketing incentive);
Accounts sees only approved sheets and records the payment."""
import csv
import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import access, salary as SA
from .models import PaySettings, SalarySheet, VendorProposal
from .views import _ctx
from website.security import csv_writer


def _who(request):
    hr = access.can(request.user, "manage_salary")
    pay = access.can(request.user, "pay_salary")
    if not (hr or pay):
        raise PermissionDenied("Your role cannot open salary sheets.")
    return hr, pay


def _sheets(request):
    hr, _ = _who(request)
    qs = SalarySheet.objects.all()
    return qs if hr else qs.exclude(status=SalarySheet.DRAFT)  # Accounts: only sheets HR has approved


def _c(request, **extra):
    hr, pay = _who(request)
    tabs = None
    if hr:
        from .views_jobs import hr_tabs
        tabs = hr_tabs("salary")
    return _ctx(request, nav_on="erp:salary_list", hr=hr, pay=pay, tabs=tabs, **extra)


@never_cache
@access.portal_login_required
def salary_list(request):
    hr, pay = _who(request)
    sheets = list(_sheets(request).prefetch_related("lines"))
    for s in sheets:
        s.t = SA.totals(s)
    this_month = SA.month_start(timezone.localdate())
    return render(request, "erp/salary_list.html", _c(
        request, sheets=sheets, this_month=this_month.strftime("%Y-%m"),
        has_this_month=any(s.month == this_month for s in sheets), rules=SA.pay_rules(),
        incentive_rate=SA.pay_rules()["rate"]))


@access.portal_login_required
@require_POST
def salary_prepare(request):
    hr, _ = _who(request)
    if not hr:
        raise PermissionDenied
    try:
        y, m = (int(x) for x in request.POST.get("month", "").split("-"))
        month = datetime.date(y, m, 1)
    except (ValueError, TypeError):
        messages.error(request, "Choose the month.")
        return redirect("erp:salary_list")
    if month > SA.month_start(timezone.localdate()):
        messages.error(request, "A salary sheet can only be made for this month or an earlier one.")
        return redirect("erp:salary_list")
    sheet, added = SA.prepare(month, request.user)
    if sheet.status != SalarySheet.DRAFT:
        messages.info(request, "The %s sheet is already %s." % (sheet.label, sheet.get_status_display().lower()))
    elif added:
        messages.success(request, "%d employee(s) added to the %s sheet. Check the salaries and days, then approve."
                         % (added, sheet.label))
    else:
        messages.info(request, "Everyone is already on the %s sheet. Incentives recounted." % sheet.label)
    return redirect("erp:salary_sheet", pk=sheet.pk)


@never_cache
@access.portal_login_required
@require_http_methods(["GET", "POST"])
def salary_sheet(request, pk):
    hr, pay = _who(request)
    sheet = get_object_or_404(_sheets(request), pk=pk)
    if request.method == "POST":
        do = request.POST.get("do", "")
        try:
            if do in ("save", "approve") and hr:
                SA.save_lines(sheet, request.POST)
                if do == "approve":
                    SA.approve(sheet.pk, request.user)
                    messages.success(request, "%s approved. Accounts has been asked to pay." % sheet.label)
                else:
                    messages.success(request, "Saved. Incentives and net pay recalculated.")
            elif do == "refresh" and hr:
                SA.save_lines(sheet, request.POST)  # keep what was typed
                _, added = SA.prepare(sheet.month, request.user)
                messages.success(request, "%d new employee(s) added; incentives recounted." % added)
            elif do == "reopen" and hr:
                SA.reopen(sheet.pk, request.user, request.POST.get("note", ""))
                messages.success(request, "Reopened for changes. Accounts has been told not to pay yet.")
            elif do == "paid" and pay:
                data = _paid(request)
                SA.mark_paid(sheet.pk, request.user, data)
                messages.success(request, "%s marked as paid. HR and each employee have been told." % sheet.label)
            else:
                raise PermissionDenied
        except SA.SalaryError as e:
            messages.error(request, str(e))
        return redirect("erp:salary_sheet", pk=sheet.pk)
    if sheet.status == SalarySheet.DRAFT:
        SA.recount(sheet)  # clients closed can change until the sheet is approved
    lines = list(sheet.lines.select_related("staff"))
    for ln in lines:
        ln.clients = list(SA.closed_clients(ln.code, sheet.month, ln.staff)) if ln.is_fme and ln.clients_closed else []
    return render(request, "erp/salary_sheet.html", _c(
        request, sheet=sheet, lines=lines, t=SA.totals(sheet), editable=hr and sheet.status == SalarySheet.DRAFT,
        pay_modes=VendorProposal.PAY_MODES, today=timezone.localdate()))


def _paid(request):
    try:
        paid_on = datetime.date.fromisoformat(request.POST.get("paid_on", ""))
    except ValueError:
        raise SA.SalaryError("Choose the payment date.")
    if paid_on > timezone.localdate():
        raise SA.SalaryError("The payment date cannot be in the future.")
    mode = request.POST.get("paid_mode", "")
    if mode not in VendorProposal.PAY_MODES:
        raise SA.SalaryError("Choose how the salaries were paid.")
    ref = request.POST.get("paid_reference", "").strip()[:60]
    if mode != "Cash" and not ref:
        raise SA.SalaryError("Enter the bank batch / reference number.")
    return {"paid_on": paid_on, "paid_mode": mode, "paid_reference": ref,
            "paid_note": request.POST.get("paid_note", "").strip()[:300]}


@never_cache
@access.portal_login_required
def salary_csv(request, pk):
    sheet = get_object_or_404(_sheets(request), pk=pk)
    if sheet.status == SalarySheet.DRAFT:
        SA.recount(sheet)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="salary-sheet-%s.csv"' % sheet.month.strftime("%Y-%m")
    resp.write("﻿")
    w = csv_writer(resp)
    w.writerow(["Salary sheet", sheet.label, sheet.get_status_display()])
    w.writerow(["Employee code", "Name", "Designation", "Monthly salary", "Days in month", "Days paid",
                "Salary for days paid", "Clients closed (payment approved)", "Incentive", "Other allowance",
                "Deductions", "Deduction for", "Net pay"])
    for ln in sheet.lines.all():
        w.writerow([ln.code, ln.name, ln.designation, ln.monthly_salary, sheet.days, ln.paid_days, ln.earned,
                    ln.clients_closed if ln.is_fme else "", ln.incentive, ln.other_allowance, ln.deduction,
                    ln.deduction_note, ln.net_pay])
    t = SA.totals(sheet)
    w.writerow(["", "Total", "", "", "", "", t["earned"], t["clients"], t["incentive"], t["allowance"], t["deduction"],
                "", t["net"]])
    return resp


def dashboard_tiles(user):
    """(label, count, url name) for the dashboard."""
    out = []
    if access.can(user, "manage_salary"):
        month = SA.month_start(timezone.localdate())
        s = SalarySheet.objects.filter(month=month).first()
        out.append(("Salary sheet %s: %s" % (month.strftime("%b %Y"), s.get_status_display().split(" —")[0]
                                              if s else "not prepared"),
                    SalarySheet.objects.filter(status=SalarySheet.DRAFT).count(), "erp:salary_list"))
    if access.can(user, "pay_salary"):
        out.append(("Salary sheets to pay", SalarySheet.objects.filter(status=SalarySheet.APPROVED).count(),
                    "erp:salary_list"))
    return out


# ---------------------------------------------------------------------------
# Pay rules (Super Admin only): Field Marketing pay and the monthly salary of every other role
# ---------------------------------------------------------------------------

class PayRulesForm(forms.ModelForm):
    class Meta:
        model = PaySettings
        fields = ["fme_salary", "fme_target", "fme_incentive", "fme_below_rate"]

    def clean_fme_target(self):
        n = self.cleaned_data["fme_target"]
        if n < 1:
            raise forms.ValidationError("The target must be at least 1 client.")
        return n


MAX_ROLE_SALARY = 10_00_000  # Rs. 10 lakh a month: anything above is a typing mistake


def _recount_drafts():
    n = 0
    for sheet in SalarySheet.objects.filter(status=SalarySheet.DRAFT):
        SA.recount(sheet)  # drafts follow the rules; approved / paid sheets keep theirs
        n += 1
    return " %d draft salary sheet(s) recalculated." % n if n else ""


def _role_rows(roles, post=None):
    """[(role, value shown, error)] for the salary-by-role form; with post, also checks the numbers."""
    rows, clean = [], {}
    for r in roles:
        if post is None:
            rows.append((r, r.monthly_salary, ""))
            continue
        raw = (post.get("role-%d" % r.pk) or "0").strip().replace(",", "")
        err = ""
        if not raw.isdigit():
            err = "Enter a whole number of rupees (0 = not set)."
        elif int(raw) > MAX_ROLE_SALARY:
            err = "Too large — enter the salary per month."
        else:
            clean[r.pk] = int(raw)
        rows.append((r, raw, err))
    return rows, clean


@never_cache
@access.super_admin_only
@require_http_methods(["GET", "POST"])
def pay_rules(request):
    obj = PaySettings.load()
    roles = SA.salary_roles()
    from django.db.models import Count, Q
    from .models import Role
    people = dict(Role.objects.annotate(n=Count("members", filter=Q(members__user__is_active=True)))
                  .values_list("pk", "n"))
    for r in roles:
        r.people = people.get(r.pk, 0)
    which = request.POST.get("rules") if request.method == "POST" else None
    form = PayRulesForm(request.POST if which != "roles" and request.method == "POST" else None, instance=obj)
    rows, clean = _role_rows(roles, request.POST if which == "roles" else None)
    if which == "roles":
        if all(not err for _, _, err in rows):
            changed = [r for r in roles if r.monthly_salary != clean[r.pk]]
            for r in changed:
                r.monthly_salary = clean[r.pk]
                r.save(update_fields=["monthly_salary"])
            messages.success(request, "Monthly salary by role saved (%d changed).%s" % (len(changed), _recount_drafts()))
            return redirect("erp:pay_rules")
        messages.error(request, "Please correct the salaries marked below.")
    elif request.method == "POST" and form.is_valid():
        rules = form.save(commit=False)
        rules.updated_by = request.user
        rules.save()
        messages.success(request, "Field Marketing pay rules saved.%s" % _recount_drafts())
        return redirect("erp:pay_rules")
    month = SA.month_start(timezone.localdate())
    from .models import StaffMember
    fmes = [m for m in StaffMember.objects.filter(user__is_active=True).select_related("role").order_by("full_name")
            if m.role.has("submit_visit")]
    progress = [{"m": m, **SA.my_incentive(m, month)} for m in fmes]
    return render(request, "erp/pay_rules.html", _ctx(request, nav_on="erp:salary_list", form=form, obj=obj,
                                                      month=month, progress=progress, role_rows=rows))
