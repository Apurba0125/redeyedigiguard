"""Refund requests: the website footer form (public, JSON) and the ERP section (Manager, Accounts, Super Admin)."""
import datetime
import time

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import access, refunds as RF
from .models import REFUND_MAX_PERCENT, REFUND_MIN_MONTHS, RefundRequest
from .views import PAGE_SIZE, _ctx
from website.security import client_ip

SESSION_KEY = "refund_verified"


def _ip(request):
    return client_ip(request)


def _fail(e, status=400):
    errors = dict(getattr(e, "errors", {}) or {})
    if e.field and e.field not in errors:
        errors[e.field] = str(e)
    return JsonResponse({"ok": False, "errors": errors, "message": str(e)}, status=status)


def _verified(request):
    """The mobile number this browser proved with the email code (for 30 minutes), or None."""
    v = request.session.get(SESSION_KEY) or {}
    if v.get("mobile") and v.get("until", 0) > time.time():
        return v["mobile"]
    return None


# ---------------------------------------------------------------------------
# public: the website's refund form
# ---------------------------------------------------------------------------

@require_POST
def api_refund_code(request):
    try:
        masked = RF.send_code(request.POST.get("phone", ""), _ip(request))
    except RF.RefundError as e:
        return _fail(e)
    return JsonResponse({"ok": True, "email": masked, "minutes": RF.CODE_MINUTES})


@require_POST
def api_refund_verify(request):
    try:
        mobile = RF.check_code(request.POST.get("phone", ""), request.POST.get("code", ""))
    except RF.RefundError as e:
        return _fail(e)
    request.session[SESSION_KEY] = {"mobile": mobile, "until": time.time() + RF.VERIFIED_MINUTES * 60}
    request.session.cycle_key()
    return JsonResponse({"ok": True, "mobile": mobile, "subs": [RF.details(s) for s in RF.subscriptions(mobile)]})


@require_POST
def api_refund_submit(request):
    mobile = _verified(request)
    if not mobile:
        return JsonResponse({"ok": False, "errors": {}, "message": "Please confirm your mobile number again "
                                                                   "(the code is valid for 30 minutes)."}, status=403)
    try:
        req = RF.submit(mobile, request.POST.get("sub", ""), request.POST, _ip(request))
    except RF.RefundError as e:
        return _fail(e)
    request.session.pop(SESSION_KEY, None)
    return JsonResponse({"ok": True, "id": req.pk, "maxRefund": req.max_refund})


# ---------------------------------------------------------------------------
# ERP: Refund requests (Manager approves, Accounts pays, Super Admin sees all)
# ---------------------------------------------------------------------------

def _can_open(user):
    return access.can(user, "approve_refunds") or access.can(user, "pay_refunds")


def _refund_page(view):
    @access.portal_login_required
    def wrapper(request, *args, **kwargs):
        if not _can_open(request.user):
            raise PermissionDenied("Your role cannot open refund requests.")
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


@never_cache
@_refund_page
def refund_list(request):
    u = request.user
    approver, payer = access.can(u, "approve_refunds"), access.can(u, "pay_refunds")
    tabs = [("todo", "Waiting for me"), ("new", "New"), ("approved", "Approved — to pay"), ("paid", "Paid"),
            ("rejected", "Rejected"), ("all", "All")]
    tab = request.GET.get("tab") or "todo"
    if tab not in dict(tabs):
        tab = "todo"
    qs = RefundRequest.objects.select_related("subscription", "decided_by", "paid_by")
    if tab == "todo":
        wanted = ([RefundRequest.NEW] if approver else []) + ([RefundRequest.APPROVED] if payer else [])
        qs = qs.filter(status__in=wanted)
    elif tab != "all":
        qs = qs.filter(status=tab)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(mobile__icontains=q) | Q(email__icontains=q)
                       | Q(subscription__pk__iexact=q.lstrip("#")) | Q(paid_reference__icontains=q))
    counts = {s: RefundRequest.objects.filter(status=s).count() for s, _ in RefundRequest.STATUSES}
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/refund_list.html", _ctx(request, page=page, tabs=tabs, tab=tab, q=q, counts=counts,
                                                        approver=approver, payer=payer, nav_on="erp:refunds"))


@never_cache
@_refund_page
@require_http_methods(["GET", "POST"])
def refund_detail(request, pk):
    req = get_object_or_404(RefundRequest.objects.select_related("subscription", "job", "decided_by", "paid_by"),
                            pk=pk)
    u = request.user
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "approve" and access.can(u, "approve_refunds"):
                RF.approve(req.pk, u, request.POST.get("amount", ""), request.POST.get("note", ""))
                messages.success(request, "Refund approved. Accounts has been told to pay it.")
            elif action == "reject" and access.can(u, "approve_refunds"):
                RF.reject(req.pk, u, request.POST.get("note", ""))
                messages.success(request, "Refund rejected. The client has been emailed the reason.")
            elif action == "paid" and access.can(u, "pay_refunds"):
                try:
                    paid_on = datetime.date.fromisoformat(request.POST.get("paid_on", "").strip())
                except ValueError:
                    paid_on = None
                RF.mark_paid(req.pk, u, paid_on, request.POST.get("paid_mode", ""),
                             request.POST.get("paid_reference", ""))
                messages.success(request, "Refund recorded as paid. The client has been emailed.")
            else:
                raise PermissionDenied
        except RF.RefundError as e:
            messages.error(request, str(e))
        return redirect("erp:refund_detail", pk=req.pk)
    s = req.subscription
    return render(request, "erp/refund_detail.html", _ctx(
        request, req=req, s=s, job=req.job, info=RF.details(s),
        can_decide=req.status == RefundRequest.NEW and access.can(u, "approve_refunds"),
        can_pay=req.status == RefundRequest.APPROVED and access.can(u, "pay_refunds"),
        pay_modes=RF.PAY_MODES, today=datetime.date.today().isoformat(), percent=REFUND_MAX_PERCENT,
        min_months=REFUND_MIN_MONTHS, nav_on="erp:refunds"))
