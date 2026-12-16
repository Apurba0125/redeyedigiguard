"""
HDFC Bank SmartGateway: the subscription amount (new clients) and renewals are paid online. The asset cost is still
paid by cash or cheque in the Subscription form.

How a payment goes:
1. The form asks the server to start a payment. The SERVER works out the amount (plan × cameras + GST, or the
   renewal amount), keeps a GatewayPayment row and asks HDFC for a payment page (session API). The browser only
   gets the page address — it can never change the amount.
2. The client pays on HDFC's page (UPI apps, cards, net banking). HDFC sends the browser back to /pay/return/ and
   also calls /pay/webhook/ (server to server, with the username / password set in HDFC's dashboard).
   With HDFC's response key in .env the signature of that return is checked too: a changed answer is refused.
   If neither arrives (the page was closed), the server's 5-minute timer asks HDFC (settle_open).
3. Whichever arrives, the server asks HDFC's order status API itself (never trusting what the browser or the
   webhook body says), checks the order number, the amount and that the bank's transaction number was not already used
   by another order, and only then marks the payment paid.
4. New client: the Subscription form is accepted only with a paid order of this browser, for the same amount, used
   once. Renewal: the renewal is recorded and approved at once (erp/renewals.py → record_online): the next payment
   date moves on by the plan's months and the client is emailed.

Modes (HDFC_SG_MODE in .env): "uat" = HDFC's test system, "live", "off", "simulator" = a built-in test checkout
for a developer's computer (only with DEBUG on — never on the server). The keys stay in the server's .env.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote_plus, unquote

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

log = logging.getLogger(__name__)

HOSTS = {"uat": "https://smartgateway.hdfcuat.bank.in", "live": "https://smartgateway.hdfc.bank.in"}
SESSION_KEY = "pay_orders"
KEEP = 10  # orders remembered per browser
PAID_STATES = {"CHARGED"}
FAILED_STATES = {"AUTHENTICATION_FAILED", "AUTHORIZATION_FAILED", "JUSPAY_DECLINED", "AUTO_REFUNDED", "VOIDED",
                 "CAPTURE_FAILED", "FAILED", "CANCELLED", "DECLINED"}
LEFT_AFTER = timedelta(minutes=30)  # an order still "NEW" after this: the payment page was left
CHECK_EVERY = 3  # seconds between two status checks of the same order from the browser
SIMULATOR_ANSWERS = {"success": "CHARGED", "fail": "AUTHORIZATION_FAILED", "pending": "PENDING_VBV",
                     "cancel": "NEW"}


class GatewayError(Exception):
    pass


def mode():
    """'uat', 'live', 'simulator' or 'off'."""
    m = (getattr(settings, "HDFC_SG_MODE", "") or "").strip().lower()
    if not m:
        m = "simulator" if settings.DEBUG else "off"
    if m == "simulator":
        return m if settings.DEBUG else "off"  # the test checkout never runs on the server
    if m in HOSTS and settings.HDFC_SG_MERCHANT_ID and settings.HDFC_SG_API_KEY:
        return m
    return "off"


def enabled():
    return mode() != "off"


def base_url():
    return getattr(settings, "HDFC_SG_BASE_URL", "") or HOSTS.get(mode(), "")


def client_id():
    """payment_page_client_id: HDFC's guide says "hdfcmaster" on the test system and the Merchant ID when live."""
    return settings.HDFC_SG_CLIENT_ID or ("hdfcmaster" if mode() == "uat" else settings.HDFC_SG_MERCHANT_ID)


def _digits(v):
    return re.sub(r"\D", "", v or "")


def customer_id(phone):
    return "rdg" + _digits(phone)[-10:]


def _plain_name(v):
    """HDFC takes only plain letters, digits and ().-_ in a name."""
    return " ".join(re.sub(r"[^A-Za-z0-9().\-_ ]+", " ", v or "").split())[:40] or "Customer"


# ---------------------------------------------------------------------------
# HDFC API (server to server)
# ---------------------------------------------------------------------------

def _headers(cust=""):
    token = base64.b64encode(settings.HDFC_SG_API_KEY.encode()).decode()  # the key alone, as in HDFC's guide
    h = {"Authorization": "Basic " + token, "x-merchantid": settings.HDFC_SG_MERCHANT_ID,
         "x-resellerid": "hdfc_reseller",
         "Content-Type": "application/json", "Accept": "application/json", "version": "2023-06-30",
         "User-Agent": "RedEye-Website/1.0"}
    if cust:
        h["x-customerid"] = cust
    return h


def _call(method, path, body=None, cust=""):
    url = base_url() + path
    if not url.startswith("https://"):
        raise GatewayError("The HDFC address is not set.")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=_headers(cust))
    try:
        with urllib.request.urlopen(req, timeout=25) as r:  # noqa: S310 (https only, checked above)
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            info = json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            info = {}
        msg = (info.get("user_message") or info.get("error_message") or info.get("error_code")
               or "HDFC answered %s." % e.code)
        raise GatewayError(str(msg)[:200])
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise GatewayError("Could not reach HDFC (%s)." % e.__class__.__name__)


# ---------------------------------------------------------------------------
# starting a payment
# ---------------------------------------------------------------------------

def remember(request, order_id):
    orders = [o for o in (request.session.get(SESSION_KEY) or []) if o != order_id] + [order_id]
    request.session[SESSION_KEY] = orders[-KEEP:]


def owns(request, order_id):
    return bool(order_id) and order_id in (request.session.get(SESSION_KEY) or [])


def start(request, kind, amount, *, name, phone, email, details, description, subscription=None):
    """A new payment of `amount` (worked out by the caller on the server). Returns (GatewayPayment, page URL).
    Raises GatewayError."""
    from .models import GatewayPayment
    from .security import client_ip
    from .upi import new_reference

    m = mode()
    if m == "off":
        raise GatewayError("Online payment is not available at the moment. Please call us.")
    if amount <= 0:
        raise GatewayError("Nothing to pay.")
    cust = customer_id(phone)
    gp = GatewayPayment.objects.create(
        order_id=new_reference(kind), kind=kind, mode=m, amount=amount, name=(name or "")[:80],
        phone=(phone or "")[:16], email=(email or "")[:254], details=dict(details or {}, customer_id=cust),
        subscription=subscription, ip=client_ip(request) or None)
    if m == "simulator":
        url = reverse("pay-simulator", args=[gp.order_id])
    else:
        body = {
            "order_id": gp.order_id, "amount": "%d.00" % amount, "customer_id": cust,
            "customer_email": gp.email, "customer_phone": _digits(phone)[-10:],
            "payment_page_client_id": client_id(), "action": "paymentPage",
            "return_url": request.build_absolute_uri(reverse("pay-return")),
            "description": description[:100], "first_name": _plain_name(gp.name),
        }
        try:
            res = _call("POST", "/session", body, cust)
            url = str(((res.get("payment_links") or {}).get("web")) or "")
            if not url.startswith("https://"):
                raise GatewayError("HDFC did not give a payment page.")
        except GatewayError as e:
            gp.status, gp.error = GatewayPayment.FAILED, ("Could not start: %s" % e)[:300]
            gp.save(update_fields=["status", "error"])
            log.warning("HDFC session for %s failed: %s", gp.order_id, e)
            raise GatewayError("The bank's payment page could not be opened just now. Please try again in a "
                               "minute, or call us.")
        gp.gateway_order = str(res.get("id") or "")[:60]
        gp.save(update_fields=["gateway_order"])
    remember(request, gp.order_id)
    return gp, url


# ---------------------------------------------------------------------------
# checking a payment (always with HDFC itself)
# ---------------------------------------------------------------------------

def fetch(gp):
    """HDFC's order status for this payment (a dict like the order status API's answer)."""
    if gp.mode == "simulator":
        if mode() != "simulator":
            raise GatewayError("The test checkout is off.")
        st = gp.sim_status or "NEW"
        res = {"order_id": gp.order_id, "status": st, "amount": "%d.00" % gp.amount}
        if st == "CHARGED":
            res.update({"txn_id": "SIM-" + gp.order_id, "payment_method_type": "UPI", "payment_method": "TEST",
                        "payment_gateway_response": {"rrn": "TEST" + gp.order_id[-8:]}})
        return res
    return _call("GET", "/orders/%s" % gp.order_id, cust=(gp.details or {}).get("customer_id", ""))


def _amount(v):
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _apply(gp, res, now):
    """Updates the row from HDFC's answer; True when it became paid."""
    from .models import GatewayPayment

    st = str(res.get("status") or "").upper()[:40]
    gp.gateway_status, gp.checked_at = st, now
    if str(res.get("order_id") or "") != gp.order_id:
        gp.error = "HDFC answered for another order."
        return False
    if st in PAID_STATES:
        if _amount(res.get("amount")) != Decimal(gp.amount):
            gp.status, gp.error = GatewayPayment.FAILED, ("Amount at HDFC (%s) is not Rs. %s — check with HDFC."
                                                         % (res.get("amount"), gp.amount))[:300]
            return False
        pgr = res.get("payment_gateway_response") or {}
        txn = str(res.get("txn_id") or "")[:80]
        other = GatewayPayment.objects.filter(txn_id=txn).exclude(pk=gp.pk).first() if txn else None
        if other is not None and gp.status != GatewayPayment.PAID:
            gp.status, gp.error = GatewayPayment.FAILED, (
                "Transaction %s was already used for order %s — check with HDFC." % (txn, other.order_id))[:300]
            log.warning("HDFC transaction of %s already belongs to %s", gp.order_id, other.order_id)
            return False
        gp.txn_id = txn
        gp.bank_ref = str(pgr.get("rrn") or pgr.get("epg_txn_id") or "")[:40]
        gp.method = " ".join(str(x) for x in (res.get("payment_method_type"), res.get("payment_method")) if x)[:40]
        was = gp.status
        gp.status, gp.error = GatewayPayment.PAID, ""
        if not gp.paid_at:
            gp.paid_at = now
        return was != GatewayPayment.PAID
    if gp.status == GatewayPayment.PAID:
        return False  # never un-pay a confirmed payment because of a later odd answer
    if st in FAILED_STATES:
        gp.status = GatewayPayment.FAILED
        why = str((res.get("txn_detail") or {}).get("error_message") or res.get("bank_error_message") or "").strip()
        if re.fullmatch(r"[A-Z0-9_]*", why):  # nothing, or only a code such as AUTHORIZATION_FAILED
            why = "The bank did not accept the payment. Please try again or use another way to pay."
        gp.error = why[:300]
    elif st in ("", "NEW") and now - gp.created_at > LEFT_AFTER:
        gp.status, gp.error = GatewayPayment.FAILED, "Not paid — the payment page was closed."
    elif st and st != "NEW":
        gp.status = GatewayPayment.PENDING
    return False


def sync(gp):
    """Asks HDFC for the payment's status and updates it; a renewal paid now is recorded and approved. Returns the
    fresh row. Errors reaching HDFC are kept on the row (the status stays as it was)."""
    from .models import GatewayPayment

    now = timezone.now()
    try:
        res = fetch(gp)
    except GatewayError as e:
        GatewayPayment.objects.filter(pk=gp.pk).update(checked_at=now, error=str(e)[:300])
        log.warning("HDFC status of %s failed: %s", gp.order_id, e)
        return GatewayPayment.objects.get(pk=gp.pk)
    with transaction.atomic():
        gp = GatewayPayment.objects.select_for_update().get(pk=gp.pk)
        _apply(gp, res, now)
        gp.save()
    if gp.status == GatewayPayment.PAID and gp.kind == GatewayPayment.RENEWAL:
        gp = record_renewal(gp)
    return gp


def record_renewal(gp):
    """The renewal of a paid order (once): recorded, approved and emailed by erp/renewals.py."""
    from .models import GatewayPayment

    try:
        from erp import renewals as RN
        from erp.models import RenewalPayment
    except ImportError:  # pragma: no cover
        return gp
    if RenewalPayment.objects.filter(gateway_payment=gp).exists():
        return gp
    try:
        RN.record_online(gp)
    except Exception as e:  # the money is taken: keep it visible for Accounts, never lose it
        log.exception("Recording the renewal of %s failed", gp.order_id)
        GatewayPayment.objects.filter(pk=gp.pk).update(
            error=("Paid, but the renewal could not be recorded (%s). Accounts: record it on the client page."
                   % e)[:300])
    return GatewayPayment.objects.get(pk=gp.pk)


def settle_open(now=None, limit=30):
    """Run by the server's timer (manage.py erp_alerts): asks HDFC about the orders whose client never came back from
    the payment page, so a paid or failed payment is always stored. Open orders of the last 3 days; one marked "page
    was closed" is asked about for a day more, as the client may still have paid. Returns how many were asked."""
    from .models import GatewayPayment

    if mode() not in HOSTS:
        return 0
    now = now or timezone.now()
    rows = GatewayPayment.objects.filter(mode=mode(), created_at__lt=now - timedelta(minutes=2)).filter(
        Q(status__in=[GatewayPayment.CREATED, GatewayPayment.PENDING], created_at__gt=now - timedelta(days=3))
        | Q(status=GatewayPayment.FAILED, gateway_status="NEW", created_at__gt=now - timedelta(days=1))
    ).filter(Q(checked_at=None) | Q(checked_at__lt=now - timedelta(minutes=4))).order_by("checked_at", "pk")[:limit]
    n = 0
    for gp in rows:
        sync(gp)
        n += 1
    return n


def due_for_check(gp):
    """The browser may ask again: pending payments are re-checked at most every CHECK_EVERY seconds."""
    from .models import GatewayPayment

    if gp.status in (GatewayPayment.PAID, GatewayPayment.FAILED) and gp.checked_at:
        return False
    return not gp.checked_at or (timezone.now() - gp.checked_at).total_seconds() >= CHECK_EVERY


def return_signature_ok(params):
    """The signature HDFC puts on the answer it sends the browser back with. True / False, or None when no response
    key is set (the status then rests on the order status API alone, as it always does).
    HDFC signs every parameter except the signature itself: names and values percent-encoded, sorted, joined as
    name=value&…, the whole encoded once more, then HMAC-SHA256 with the response key, in base64."""
    key = settings.HDFC_SG_RESPONSE_KEY
    if not key:
        return None
    got = str(params.get("signature") or "")
    if not got or str(params.get("signature_algorithm") or "HMAC-SHA256").upper() != "HMAC-SHA256":
        return False
    pairs = sorted((quote_plus(str(k)), quote_plus(str(v))) for k, v in params.items()
                   if k not in ("signature", "signature_algorithm"))
    text = quote_plus("&".join("%s=%s" % p for p in pairs))
    want = base64.b64encode(hmac.new(key.encode(), text.encode(), hashlib.sha256).digest())
    # the browser's answer may still be percent-encoded once, and a "+" may have arrived as a space
    return any(hmac.compare_digest(want, g.replace(" ", "+").encode()) for g in (got, unquote(got)))


def webhook_allowed(request):
    """HDFC's webhook carries the username / password set in HDFC's dashboard (Basic auth)."""
    user, pw = settings.HDFC_SG_WEBHOOK_USER, settings.HDFC_SG_WEBHOOK_PASSWORD
    if not (user and pw):
        return False
    head = request.META.get("HTTP_AUTHORIZATION", "")
    if not head.startswith("Basic "):
        return False
    try:
        got = base64.b64decode(head[6:].strip()).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(got.encode(), ("%s:%s" % (user, pw)).encode())


def webhook_order_id(body):
    """The order number in a webhook body (only used to know which order to check with HDFC)."""
    content = body.get("content") if isinstance(body, dict) else None
    order = (content or {}).get("order") if isinstance(content, dict) else None
    oid = (order or {}).get("order_id") if isinstance(order, dict) else None
    oid = oid or (body.get("order_id") if isinstance(body, dict) else None)
    return str(oid or "")[:24]


def public(gp):
    """What the paying browser is shown."""
    # charged at the bank but not matching this order (another amount, a used transaction): staff must look at it
    check = gp.status == "failed" and gp.gateway_status in PAID_STATES
    d = {"order": gp.order_id, "status": gp.status, "amount": gp.amount, "kind": gp.kind,
         "paidAt": timezone.localtime(gp.paid_at).strftime("%d %b %Y, %I:%M %p") if gp.paid_at else "",
         "ref": gp.bank_ref or gp.txn_id, "method": gp.method, "test": gp.mode == "simulator",
         "check": check,
         "message": "the bank's answer does not match this order. Please do not pay again — call us and we will "
                    "check it with HDFC Bank." if check else gp.error if gp.status == "failed" else ""}
    if gp.kind == "new":
        d.update({"planKey": (gp.details or {}).get("planKey", ""), "cams": (gp.details or {}).get("cams", 0)})
    else:
        rp = getattr(gp, "renewal", None) if gp.status == "paid" else None
        d.update({"renewal": rp.pk if rp else None,
                  "newDue": rp.due_after.strftime("%d %b %Y") if rp and rp.due_after else "",
                  "sub": gp.subscription_id})
    return d
