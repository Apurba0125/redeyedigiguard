"""Distributors in the ERP: applications (HR, Manager, Super Admin), the distributor list, and the monthly commission
sheet (HR prepares and sends it, Accounts approves and pays it)."""
import csv
import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.filepreview import INLINE_EXTS
from website.models import DISTRIBUTOR_STATUS_CHOICES, Distributor, DistributorApplication, DistributorProgram
from website.security import csv_safe

from . import access, distributors as DS
from .models import CommissionLine, CommissionSheet, VendorProposal
from .views import PAGE_SIZE, _ctx


def _who(user):
    return {"manage": access.can(user, "manage_distributors"), "hr": access.can(user, "manage_salary"),
            "acc": access.can(user, "pay_salary")}


def _page(need):
    """need: 'manage' (applications, distributors) or 'commission' (HR, Accounts, or manage to view)."""
    def deco(view):
        @access.portal_login_required
        def wrapper(request, *args, **kwargs):
            w = _who(request.user)
            ok = w["manage"] if need == "manage" else (w["manage"] or w["hr"] or w["acc"])
            if not ok:
                raise PermissionDenied("Your role cannot open this page.")
            request.dist_who = w
            return view(request, *args, **kwargs)
        wrapper.__name__ = view.__name__
        return wrapper
    return deco


def _c(request, section, **extra):
    w = request.dist_who
    tabs = {"active": section, "manage": w["manage"], "commission": w["manage"] or w["hr"] or w["acc"],
            "apps": DistributorApplication.objects.filter(status__in=["new", "shortlisted", "interview"]).count(),
            "active_n": Distributor.objects.filter(is_active=True).count(),
            "sheets": CommissionSheet.objects.filter(status__in=[CommissionSheet.SENT, CommissionSheet.APPROVED]).count()}
    nav = "erp:distributor_applications" if w["manage"] else "erp:commission_list"
    return _ctx(request, nav_on=nav, dtabs=tabs, who=w, **extra)


# ---------------------------------------------------------------------------
# applications
# ---------------------------------------------------------------------------

STATUS_TONE = {"new": "violet", "shortlisted": "blue", "interview": "amber", "approved": "green", "rejected": "red"}


@never_cache
@_page("manage")
def applications(request):
    tabs = [("open", "To handle"), ("new", "New"), ("shortlisted", "Shortlisted"), ("interview", "Meeting"),
            ("approved", "Approved"), ("rejected", "Not moving forward"), ("all", "All")]
    tab = request.GET.get("tab") or "open"
    if tab not in dict(tabs):
        tab = "open"
    qs = DistributorApplication.objects.all()
    if tab == "open":
        qs = qs.filter(status__in=["new", "shortlisted", "interview"])
    elif tab != "all":
        qs = qs.filter(status=tab)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(mobile__icontains=q) | Q(email__icontains=q)
                       | Q(territory__icontains=q) | Q(district__icontains=q) | Q(area__icontains=q))
    counts = {s: DistributorApplication.objects.filter(status=s).count() for s, _ in DISTRIBUTOR_STATUS_CHOICES}
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/distributor_apps.html", _c(request, "apps", page=page, tabs=tabs, tab=tab, q=q,
                                                           counts=counts, tone=STATUS_TONE))


@never_cache
@_page("manage")
@require_http_methods(["GET", "POST"])
def application(request, pk):
    app = get_object_or_404(DistributorApplication, pk=pk)
    if request.method == "POST":
        action, note = request.POST.get("action", ""), request.POST.get("note", "")
        try:
            if action == "shortlist":
                DS.shortlist(app.pk, request.user, note)
                messages.success(request, "Shortlisted.")
            elif action == "interview":
                raw = request.POST.get("at", "").strip()
                try:
                    at = timezone.make_aware(datetime.datetime.fromisoformat(raw)) if raw else None
                except ValueError:
                    at = None
                DS.interview(app.pk, request.user, at, note)
                messages.success(request, "Meeting set. The applicant has been emailed the time.")
            elif action == "approve":
                d = DS.approve(app.pk, request.user, note)
                messages.success(request, "Approved: distributor code %s. It is in the Subscription form now; the "
                                          "distributor has been emailed." % d.code)
                return redirect("erp:distributor_detail", pk=d.pk)
            elif action == "reject":
                DS.reject(app.pk, request.user, note)
                messages.success(request, "Marked as not moving forward. The applicant has been emailed.")
            else:
                raise PermissionDenied
        except DS.DistributorError as e:
            messages.error(request, str(e))
        return redirect("erp:distributor_application", pk=app.pk)
    same = DS.territory_count(app)
    return render(request, "erp/distributor_app.html", _c(
        request, "apps", app=app, tone=STATUS_TONE, same=same, limit=DistributorProgram.load().max_per_territory,
        open=app.status in ("new", "shortlisted", "interview"),
        distributor=getattr(app, "distributor", None) if app.status == "approved" else None,
        min_at=timezone.localtime().strftime("%Y-%m-%dT%H:%M")))


@never_cache
@_page("manage")
def application_file(request, pk, which):
    app = get_object_or_404(DistributorApplication, pk=pk)
    if which not in ("cv", "photo"):
        raise Http404
    f = getattr(app, which)
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    ext = ("." + f.name.rsplit(".", 1)[-1].lower()) if "." in f.name else ""
    inline = ext in INLINE_EXTS and request.GET.get("download") != "1"
    resp = FileResponse(fh, as_attachment=not inline, filename="distributor-%d-%s%s" % (app.pk, which, ext))
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    return resp


# ---------------------------------------------------------------------------
# distributors
# ---------------------------------------------------------------------------

class DistributorForm(forms.ModelForm):
    account_number2 = forms.CharField(label="Account number again", required=False, max_length=18)

    class Meta:
        model = Distributor
        fields = ["name", "mobile", "whatsapp", "email", "district", "territory", "area", "pin_code",
                  "account_holder", "account_number", "account_number2", "ifsc", "bank_name", "notes", "is_active"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3}),
                   "ifsc": forms.TextInput(attrs={"style": "text-transform:uppercase", "placeholder": "SBIN0001234"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("account_number2", self.instance.account_number)

    def clean_ifsc(self):
        return (self.cleaned_data.get("ifsc") or "").replace(" ", "").upper()

    def clean_account_number(self):
        return (self.cleaned_data.get("account_number") or "").replace(" ", "").replace("-", "")

    def clean(self):
        data = super().clean()
        a, b = data.get("account_number") or "", (data.get("account_number2") or "").replace(" ", "").replace("-", "")
        if a and a != b:
            self.add_error("account_number2", "The two account numbers do not match.")
        if a and not data.get("ifsc"):
            self.add_error("ifsc", "Enter the IFSC code of this account.")
        return data


@never_cache
@_page("manage")
def distributor_list(request):
    status = request.GET.get("status", "active")
    qs = Distributor.objects.all()
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(mobile__icontains=q)
                       | Q(territory__icontains=q) | Q(district__icontains=q))
    rows = [{"d": d, "s": DS.summary(d)} for d in qs]
    return render(request, "erp/distributor_list.html", _c(request, "list", rows=rows, status=status, q=q))


@never_cache
@_page("manage")
@require_http_methods(["GET", "POST"])
def distributor_detail(request, pk):
    d = get_object_or_404(Distributor, pk=pk)
    form = DistributorForm(request.POST or None, instance=d)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Saved %s." % d.code)
            return redirect("erp:distributor_detail", pk=d.pk)
        messages.error(request, "Please correct the highlighted fields below.")
    from website.models import Subscription
    clients = (Subscription.objects.filter(distributor=d).select_related("erp_job").order_by("-created_at")[:50])
    lines = CommissionLine.objects.filter(distributor=d).select_related("sheet").order_by("-sheet__month")[:24]
    return render(request, "erp/distributor_detail.html", _c(request, "list", d=d, form=form, s=DS.summary(d),
                                                             clients=clients, lines=lines))


# ---------------------------------------------------------------------------
# commission sheets
# ---------------------------------------------------------------------------

@never_cache
@_page("commission")
def commission_list(request):
    w = request.dist_who
    qs = CommissionSheet.objects.all()
    if not (w["hr"] or w["manage"]):
        qs = qs.exclude(status=CommissionSheet.DRAFT)  # Accounts: only sheets HR has sent
    sheets = list(qs)
    for s in sheets:
        s.t = DS.totals(s)
    this_month = DS.month_start(timezone.localdate())
    p = DistributorProgram.load()
    return render(request, "erp/commission_list.html", _c(request, "commission", sheets=sheets,
                                                          this_month=this_month.strftime("%Y-%m"), p=p))


@access.portal_login_required
@require_POST
def commission_prepare(request):
    if not access.can(request.user, "manage_salary"):
        raise PermissionDenied
    try:
        y, m = (int(x) for x in request.POST.get("month", "").split("-"))
        month = datetime.date(y, m, 1)
    except (ValueError, TypeError):
        messages.error(request, "Choose the month.")
        return redirect("erp:commission_list")
    if month > DS.month_start(timezone.localdate()):
        messages.error(request, "A commission sheet can only be made for this month or an earlier one.")
        return redirect("erp:commission_list")
    sheet = DS.prepare(month, request.user)
    if sheet.status != CommissionSheet.DRAFT:
        messages.info(request, "The %s sheet is already %s." % (sheet.label, sheet.get_status_display().lower()))
    else:
        messages.success(request, "The %s commission sheet is counted. Check it, then send it to Accounts." % sheet.label)
    return redirect("erp:commission_sheet", pk=sheet.pk)


def _paid(request):
    try:
        paid_on = datetime.date.fromisoformat(request.POST.get("paid_on", ""))
    except ValueError:
        raise DS.DistributorError("Choose the payment date.")
    if paid_on > timezone.localdate():
        raise DS.DistributorError("The payment date cannot be in the future.")
    mode = request.POST.get("paid_mode", "")
    if mode not in VendorProposal.PAY_MODES:
        raise DS.DistributorError("Choose how the commission was paid.")
    ref = request.POST.get("paid_reference", "").strip()[:60]
    if mode != "Cash" and not ref:
        raise DS.DistributorError("Enter the bank batch / reference number.")
    return {"paid_on": paid_on, "paid_mode": mode, "paid_reference": ref}


@never_cache
@_page("commission")
@require_http_methods(["GET", "POST"])
def commission_sheet(request, pk):
    w = request.dist_who
    sheet = get_object_or_404(CommissionSheet, pk=pk)
    if sheet.status == CommissionSheet.DRAFT and not (w["hr"] or w["manage"]):
        raise Http404
    if request.method == "POST":
        do = request.POST.get("do", "")
        try:
            if do == "recount" and w["hr"]:
                DS.prepare(sheet.month, request.user)
                messages.success(request, "Recounted.")
            elif do == "send" and w["hr"]:
                DS.send(sheet.pk, request.user, request.POST.get("note", ""))
                messages.success(request, "Sent to Accounts to approve and pay.")
            elif do == "sendback" and w["acc"]:
                DS.send_back(sheet.pk, request.user, request.POST.get("note", ""))
                messages.success(request, "Sent back to HR.")
            elif do == "approve" and w["acc"]:
                DS.approve_sheet(sheet.pk, request.user)
                messages.success(request, "Approved. Record the payment below when it is paid.")
            elif do == "paid" and w["acc"]:
                DS.mark_paid(sheet.pk, request.user, _paid(request))
                messages.success(request, "Marked as paid. HR and each distributor (by email) have been told.")
            else:
                raise PermissionDenied
        except DS.DistributorError as e:
            messages.error(request, str(e))
        return redirect("erp:commission_sheet", pk=sheet.pk)
    if sheet.status == CommissionSheet.DRAFT:
        DS.recount(sheet)
    lines = list(sheet.lines.select_related("distributor"))
    for ln in lines:
        ln.clients = list(DS.new_clients(ln.distributor, sheet.month)) if ln.distributor and ln.new_clients else []
        ln.renewal_rows = list(DS.renewals(ln.distributor, sheet.month)) if ln.distributor and ln.renewals else []
    return render(request, "erp/commission_sheet.html", _c(
        request, "commission", sheet=sheet, lines=lines, t=DS.totals(sheet), pay_modes=VendorProposal.PAY_MODES,
        today=timezone.localdate()))


@never_cache
@_page("commission")
def commission_csv(request, pk):
    w = request.dist_who
    sheet = get_object_or_404(CommissionSheet, pk=pk)
    if sheet.status == CommissionSheet.DRAFT and not (w["hr"] or w["manage"]):
        raise Http404
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="distributor-commission-%s.csv"' % sheet.month.strftime("%Y-%m")
    resp.write("﻿")
    out = csv.writer(resp)
    out.writerow(["Distributor commission", sheet.label, sheet.get_status_display()])
    out.writerow(["Code", "Name", "New clients", "x Rs.", "Renewals", "x Rs.", "Commission", "Account holder",
                  "Account number", "IFSC", "Bank"])
    for ln in sheet.lines.select_related("distributor"):
        d = ln.distributor
        out.writerow([csv_safe(x) for x in [ln.code, ln.name, ln.new_clients, sheet.new_rate, ln.renewals,
                                             sheet.renewal_rate, ln.total, d.account_holder if d else "",
                                             d.account_number if d else "", d.ifsc if d else "",
                                             d.bank_name if d else ""]])
    t = DS.totals(sheet)
    out.writerow(["", "Total", t["new"], "", t["ren"], "", t["total"]])
    return resp
