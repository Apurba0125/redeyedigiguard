"""Renewal payments: the website Subscription form's "Renewal" (public, JSON) and the ERP section where Accounts
checks them (approving moves the client's next payment date on by the plan's months)."""
import re
import time

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.filepreview import INLINE_EXTS
from website.security import client_ip, throttle, too_many
from website.validators import check_upload

from . import access, renewals as RN
from .models import RenewalPayment
from .views import PAGE_SIZE, _ctx

SESSION_KEY = "renewal_verified"
VERIFIED_MINUTES = 30


def _fail(e, status=400):
    errors = dict(getattr(e, "errors", {}) or {})
    if e.field and e.field not in errors:
        errors[e.field] = str(e)
    return JsonResponse({"ok": False, "errors": errors, "message": str(e)}, status=status)


def _verified(request):
    v = request.session.get(SESSION_KEY) or {}
    if v.get("mobile") and v.get("until", 0) > time.time():
        return v["mobile"]
    return None


def verified_subscription(request, sub_id):
    """(subscription, '') for a subscription of the mobile number this browser proved, else (None, why)."""
    mobile = _verified(request)
    if not mobile:
        return None, "Please confirm your mobile number again (the code is valid for 30 minutes)."
    sub = next((s for s in RN.subscriptions(mobile) if str(s.pk) == str(sub_id)), None)
    if sub is None:
        return None, "Choose your subscription."
    info = RN.details(sub)
    if not info["canPay"]:
        return None, info["why"]
    return sub, ""


# ---------------------------------------------------------------------------
# public: Subscription form → Renewal
# ---------------------------------------------------------------------------

@require_POST
def api_renewal_code(request):
    if not throttle(request, "renewal-code", 15):
        return too_many()
    try:
        masked = RN.send_code(request.POST.get("phone", ""), client_ip(request))
    except RN.RenewalError as e:
        return _fail(e)
    return JsonResponse({"ok": True, "email": masked, "minutes": 10})


@require_POST
def api_renewal_verify(request):
    if not throttle(request, "renewal-verify", 40):
        return too_many()
    try:
        mobile = RN.check_code(request.POST.get("phone", ""), request.POST.get("code", ""))
    except RN.RenewalError as e:
        return _fail(e)
    request.session[SESSION_KEY] = {"mobile": mobile, "until": time.time() + VERIFIED_MINUTES * 60}
    request.session.cycle_key()
    return JsonResponse({"ok": True, "subs": [RN.details_json(s) for s in RN.subscriptions(mobile)]})


@require_POST
def api_renewal_submit(request):
    from website import upi

    if int(request.META.get("CONTENT_LENGTH") or 0) > 12 * 1024 * 1024:
        return JsonResponse({"ok": False, "errors": {"file": "The upload is too large (max 5 MB)."},
                             "message": "The upload is too large."}, status=400)
    if not throttle(request, "renewal-submit", 10):
        return too_many()
    mobile = _verified(request)
    if not mobile:
        return JsonResponse({"ok": False, "errors": {}, "message": "Please confirm your mobile number again "
                                                                   "(the code is valid for 30 minutes)."}, status=403)
    p = request.POST
    sub, why = verified_subscription(request, p.get("sub", ""))
    if sub is None:
        return JsonResponse({"ok": False, "errors": {"sub": why}, "message": why}, status=400)
    errors = {}
    ref, utr = (p.get("upiRef") or "").strip()[:24], (p.get("utr") or "").strip().upper()[:22]
    if (p.get("paidUpi") or "") not in ("1", "true", "on"):
        errors["paidUpi"] = "Pay with the UPI QR, then tick 'I have paid via UPI'."
    else:
        bad = upi.check(request, "renewal", ref, sub.renewal_amount["total"])
        if bad:
            errors["paidUpi"] = bad
    if utr and not re.fullmatch(r"[A-Z0-9]{12,22}", utr):
        errors["utr"] = "The UPI transaction ID (UTR) is 12 digits — check it, or leave it empty."
    proof = request.FILES.get("file")
    bad_file = check_upload(proof, allow_pdf=True, allow_images=True)
    if bad_file:
        errors["file"] = bad_file if proof else "Upload the payment screenshot."
    if errors:
        return JsonResponse({"ok": False, "errors": errors, "message": "Please fix the highlighted fields above."},
                            status=400)
    try:
        rp = RN.submit(mobile, sub.pk, {"ref": ref, "utr": utr}, proof, client_ip(request))
    except RN.RenewalError as e:
        return _fail(e)
    upi.used(request, ref)
    return JsonResponse({"ok": True, "id": rp.pk, "amount": rp.amount})


# ---------------------------------------------------------------------------
# ERP: Renewal payments (Accounts approves; the Manager and the Super Admin see them)
# ---------------------------------------------------------------------------

def _can_open(user):
    return access.can(user, "approve_payments") or access.can(user, "manage_clients")


def _page(view):
    @access.portal_login_required
    def wrapper(request, *args, **kwargs):
        if not _can_open(request.user):
            raise PermissionDenied("Your role cannot open renewal payments.")
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


@never_cache
@_page
def renewal_list(request):
    tabs = [("new", "To check"), ("approved", "Approved"), ("rejected", "Rejected"), ("all", "All")]
    tab = request.GET.get("tab") or "new"
    if tab not in dict(tabs):
        tab = "new"
    qs = RenewalPayment.objects.select_related("subscription", "job", "checked_by", "subscription__distributor")
    if tab != "all":
        qs = qs.filter(status=tab)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(subscription__name__icontains=q) | Q(subscription__phone__icontains=q)
                       | Q(utr__icontains=q) | Q(upi_reference__icontains=q)
                       | Q(subscription__pk__iexact=q.lstrip("#")))
    counts = {s: RenewalPayment.objects.filter(status=s).count() for s, _ in RenewalPayment.STATUSES}
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/renewal_list.html", _ctx(request, page=page, tabs=tabs, tab=tab, q=q, counts=counts,
                                                         checker=access.can(request.user, "approve_payments"),
                                                         nav_on="erp:renewals"))


@never_cache
@_page
def renewal_schedule(request):
    """Every live client's next payment, soonest first (reminders go out by email by themselves)."""
    tabs = [("soon", "Due in 7 days"), ("overdue", "Overdue"), ("month", "Due in 30 days"), ("all", "All live clients")]
    tab = request.GET.get("tab") or "soon"
    if tab not in dict(tabs):
        tab = "soon"
    rows = RN.schedule()
    counts = {"overdue": sum(1 for r in rows if r["days"] < 0), "soon": sum(1 for r in rows if 0 <= r["days"] <= 7),
              "month": sum(1 for r in rows if 0 <= r["days"] <= 30), "all": len(rows)}
    keep = {"overdue": lambda r: r["days"] < 0, "soon": lambda r: 0 <= r["days"] <= 7,
            "month": lambda r: 0 <= r["days"] <= 30, "all": lambda r: True}[tab]
    q = request.GET.get("q", "").strip().lower()
    shown = [r for r in rows if keep(r) and (not q or q in r["sub"].name.lower() or q in r["sub"].phone
                                             or q.lstrip("#") == str(r["sub"].pk))]
    due_total = sum(r["amount"] for r in rows if r["days"] <= 7)
    return render(request, "erp/renewal_schedule.html", _ctx(
        request, rows=shown, tabs=tabs, tab=tab, q=request.GET.get("q", "").strip(), counts=counts,
        due_total=due_total, remind_days=[d for d in RN.REMIND_DAYS if d > 0], nav_on="erp:renewals"))


@never_cache
@_page
@require_http_methods(["GET", "POST"])
def online_payments(request):
    """Payments made online through HDFC SmartGateway (subscriptions and renewals), to match with HDFC's settlement
    report. "Paid — form not sent": a new client paid but did not finish the Subscription form — call them."""
    from website import gateway
    from website.models import GatewayPayment as GP

    if request.method == "POST":
        if not access.can(request.user, "approve_payments"):
            raise PermissionDenied
        gp = get_object_or_404(GP, order_id=request.POST.get("order", "")[:24])
        gp = gateway.sync(gp)
        messages.info(request, "Checked with HDFC: %s is %s%s." % (
            gp.order_id, gp.get_status_display().lower(), " (%s)" % gp.error if gp.error else ""))
        return redirect(request.get_full_path())
    tabs = [("paid", "Paid"), ("unlinked", "Paid — form not sent"), ("open", "Not paid / failed"), ("all", "All")]
    tab = request.GET.get("tab") or "paid"
    if tab not in dict(tabs):
        tab = "paid"
    base = GP.objects.select_related("subscription")
    unlinked = base.filter(status=GP.PAID, kind=GP.NEW_CLIENT, subscription__isnull=True)
    qs = {"paid": base.filter(status=GP.PAID), "unlinked": unlinked, "open": base.exclude(status=GP.PAID),
          "all": base}[tab]
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(order_id__icontains=q) | Q(name__icontains=q) | Q(phone__icontains=q)
                       | Q(bank_ref__icontains=q) | Q(txn_id__icontains=q))
    from django.db.models import Sum
    today = timezone.localdate()
    month = base.filter(status=GP.PAID, paid_at__date__gte=today.replace(day=1))
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/online_payments.html", _ctx(
        request, page=page, tabs=tabs, tab=tab, q=q, unlinked=unlinked.count(), mode=gateway.mode(),
        month_count=month.count(), month_total=month.aggregate(t=Sum("amount"))["t"] or 0,
        checker=access.can(request.user, "approve_payments"), nav_on="erp:renewals"))


@never_cache
@_page
@require_http_methods(["GET", "POST"])
def renewal_detail(request, pk):
    rp = get_object_or_404(RenewalPayment.objects.select_related("subscription", "job", "checked_by"), pk=pk)
    u = request.user
    if request.method == "POST":
        if not access.can(u, "approve_payments"):
            raise PermissionDenied
        action = request.POST.get("action", "")
        try:
            if action == "approve":
                rp = RN.approve(rp.pk, u, request.POST.get("note", ""))
                messages.success(request, "Renewal approved. Next payment due %s — the client portal shows it."
                                 % rp.due_after.strftime("%d %b %Y"))
            elif action == "reject":
                RN.reject(rp.pk, u, request.POST.get("note", ""))
                messages.success(request, "Renewal payment rejected. The client has been emailed the reason.")
            else:
                raise PermissionDenied
        except RN.RenewalError as e:
            messages.error(request, str(e))
        return redirect("erp:renewal_detail", pk=rp.pk)
    s = rp.subscription
    from website.catalog import add_months
    new_due = add_months(rp.job.paid_until, rp.job.plan_months) if rp.job.paid_until else None
    return render(request, "erp/renewal_detail.html", _ctx(
        request, rp=rp, s=s, job=rp.job, new_due=new_due,
        can_check=rp.status == RenewalPayment.NEW and access.can(u, "approve_payments"),
        history=RN.recent_for(rp.job), nav_on="erp:renewals"))


@never_cache
@_page
def renewal_proof(request, pk):
    rp = get_object_or_404(RenewalPayment, pk=pk)
    f = rp.proof
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    name = f.name.rsplit("/", 1)[-1]
    inline = ("." + name.rsplit(".", 1)[-1].lower()) in INLINE_EXTS if "." in name else False
    resp = FileResponse(fh, as_attachment=not inline or request.GET.get("download") == "1", filename=name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    return resp
