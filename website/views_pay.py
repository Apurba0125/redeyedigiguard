"""Online payment (HDFC SmartGateway) — see website/gateway.py for how a payment is confirmed."""
import json
import logging
from urllib.parse import urlencode

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import catalog, gateway
from .models import GatewayPayment, SiteSettings
from .security import throttle, too_many
from .validators import valid_email, valid_phone


log = logging.getLogger(__name__)


def _bad(errors, message="Please fix the highlighted fields above.", status=400):
    return JsonResponse({"ok": False, "errors": errors, "message": message}, status=status)


@require_POST
def api_pay_start(request):
    """Starts an online payment. kind=new: planKey + cams (+ name, phone, email for HDFC's page);
    kind=renewal: sub (the renewal email code must have been confirmed). Returns the HDFC payment page address."""
    from .views import _subscription_amount

    if not throttle(request, "pay-start", 30):
        return too_many()
    if not gateway.enabled():
        return _bad({}, "Online payment is not available at the moment. Please call us.")
    p = request.POST
    kind = p.get("kind", "new")
    if kind == "renewal":
        try:
            from erp import renewals as RN
            from erp.views_renewal import _verified, verified_subscription
        except ImportError:  # pragma: no cover
            raise Http404
        sub, why = verified_subscription(request, p.get("sub", ""))
        if sub is None:
            return _bad({"sub": why}, why)
        info, amt = RN.details(sub), sub.renewal_amount
        details = {"mobile": _verified(request), "base": amt["base"], "percent": amt["percent"],
                   "dueBefore": info["nextDue"], "newDue": info["newDue"], "months": info["months"]}
        args = dict(kind=GatewayPayment.RENEWAL, amount=amt["total"], name=sub.name, phone=sub.phone,
                    email=sub.email, details=details, subscription=sub,
                    description="RedEye renewal %s (%s)" % (sub.pk, sub.plan))
    else:
        name, phone, email = (p.get(k, "").strip()[:120] for k in ("name", "phone", "email"))
        plan_key, cams = p.get("planKey", ""), p.get("cams", "")
        cams = int(cams) if cams.isdigit() else 0
        er = {}
        if plan_key not in catalog.PLANS:
            er["planKey"] = "Choose a payment plan."
        if not 1 <= cams <= 64:
            er["cams"] = "Enter the number of cameras (1–64)."
        if len(name) < 2:
            er["name"] = "Enter your full name."
        if not valid_phone(phone):
            er["phone"] = "Enter a valid phone number with at least 10 digits."
        if not valid_email(email):
            er["email"] = "Enter a valid email, e.g. you@example.com."
        if er:
            return _bad(er)
        site = SiteSettings.load()
        base, amount = _subscription_amount(plan_key, cams, site)
        args = dict(kind=GatewayPayment.NEW_CLIENT, amount=amount, name=name, phone=phone, email=email,
                    details={"planKey": plan_key, "cams": cams, "base": base, "percent": site.gst_percent},
                    description="RedEye subscription: %s, %d camera%s" % (
                        catalog.PLANS[plan_key]["name"], cams, "" if cams == 1 else "s"))
    try:
        gp, url = gateway.start(request, **args)
    except gateway.GatewayError as e:
        return _bad({}, str(e))
    return JsonResponse({"ok": True, "order": gp.order_id, "url": url, "amount": gp.amount,
                         "test": gp.mode == "simulator"})


@never_cache
@require_GET
def api_pay_status(request):
    """The status of one of this browser's payments (asks HDFC again while it is not settled)."""
    if not throttle(request, "pay-status", 240):
        return too_many()
    order = request.GET.get("order", "")[:24]
    if not gateway.owns(request, order):
        return _bad({}, "This payment was not started in this browser.", 404)
    gp = get_object_or_404(GatewayPayment, order_id=order)
    if gateway.due_for_check(gp) or (gp.status == GatewayPayment.PAID and gp.kind == GatewayPayment.RENEWAL
                                     and not hasattr(gp, "renewal")):
        gp = gateway.sync(gp)
    return JsonResponse({"ok": True, **gateway.public(gp)})


def _back_to_form(gp):
    return redirect(reverse("subscribe-page") + "?" + urlencode({"paid": gp.order_id, "k": gp.kind}))


@csrf_exempt  # HDFC's page posts the client back here from its own site; nothing is trusted from the request
@never_cache
@require_http_methods(["GET", "POST"])
def pay_return(request):
    """HDFC sends the client back here after paying: check the order with HDFC, then back to the form."""
    if not throttle(request, "pay-return", 60):
        return too_many()
    data = request.POST if request.method == "POST" else request.GET
    order = (data.get("order_id") or data.get("orderId") or "")[:24]
    gp = GatewayPayment.objects.filter(order_id=order).first() if order else None
    if gp is None:
        return redirect("subscribe-page")
    gateway.sync(gp)  # always: the status comes from HDFC itself, so a real payment is never lost
    if gateway.return_signature_ok(data.dict()) is False:
        log.warning("The return of %s did not carry HDFC's signature", gp.order_id)
        return redirect(reverse("subscribe-page") + "?payerr=1")  # a changed answer never shows a receipt
    return _back_to_form(gp)


@csrf_exempt  # server to server from HDFC, checked with the webhook username / password
@require_POST
def pay_webhook(request):
    if not gateway.webhook_allowed(request):
        return HttpResponse("Unauthorized", status=401, content_type="text/plain")
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        body = {}
    gp = GatewayPayment.objects.filter(order_id=gateway.webhook_order_id(body)).first()
    if gp is not None:
        gateway.sync(gp)  # the body is only a hint: the status comes from HDFC's order status API
    return HttpResponse("OK", content_type="text/plain")


@never_cache
@require_http_methods(["GET", "POST"])
def pay_simulator(request, order):
    """Developer computers only (DEBUG on): a stand-in for HDFC's payment page, to try the whole flow."""
    if gateway.mode() != "simulator":
        raise Http404
    gp = get_object_or_404(GatewayPayment, order_id=order, mode="simulator")
    if request.method == "POST":
        answer = gateway.SIMULATOR_ANSWERS.get(request.POST.get("answer", ""))
        if answer and gp.status != GatewayPayment.PAID:
            gp.sim_status = answer
            gp.save(update_fields=["sim_status"])
        return redirect(reverse("pay-return") + "?" + urlencode({"order_id": gp.order_id}))
    return render(request, "website/pay_simulator.html", {"gp": gp, "site": SiteSettings.load()})
