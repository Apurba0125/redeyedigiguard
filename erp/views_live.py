"""Live stream pages: the staff page (start / stop / broadcast / check the picture), the client's one-click
watching, and the check MediaMTX calls before anyone sends or watches the picture."""
import hmac
import json

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import access, live as LV
from .models import LiveSession, LiveView
from .views import _ctx
from .views_client import client_required


def _ip(request):
    return request.META.get("REMOTE_ADDR") or None


def _wants_json(request):
    return request.headers.get("x-requested-with") == "fetch" or "application/json" in request.headers.get("accept", "")


def _runner(request):
    if not access.portal_user(request.user):
        raise PermissionDenied
    if not LV.can_run(request.user):
        raise PermissionDenied("Only the Manager, the System Admin and the Super Admin can open the live stream.")


# ---------------------------------------------------------------------------
# staff
# ---------------------------------------------------------------------------

@never_cache
@access.portal_login_required
@require_GET
def live_page(request):
    _runner(request)
    sess = LV.current()
    status = LV.staff_status()
    history = list(LiveSession.objects.filter(ended_at__isnull=False).select_related("started_by", "ended_by")[:15])
    for h in history:
        h.clients = LV.clients_watched(h)
        h.by_name, h.end_name = LV.who(h.started_by), LV.who(h.ended_by)
    cfg = {"start": reverse("erp:live_start"), "stop": reverse("erp:live_stop"), "status": reverse("erp:live_status"),
           "watch": reverse("erp:live_watch"), "ping": reverse("erp:live_watch_ping"),
           "session": sess.pk if sess else None, "publish": LV.publish_url(sess) if sess else "",
           "key": sess.publish_key if sess else "", "viewOnly": bool(getattr(request, "erp_view_only", False))}
    return render(request, "erp/live.html", _ctx(
        request, sess=sess, status=status, history=history, viewers=LV.viewers(sess) if sess else [],
        qualities=LiveSession.QUALITIES, cfg=cfg,
        server_up=LV.server_up() if getattr(settings, "LIVE_API_URL", "") else None, enabled=LV.enabled()))


@access.portal_login_required
@require_POST
def live_start(request):
    _runner(request)
    try:
        sess = LV.start(request.user, request.POST.get("quality", "sd"))
    except LV.LiveError as e:
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": str(e)}, status=400)
        messages.error(request, str(e))
        return redirect("erp:live")
    if _wants_json(request):
        return JsonResponse({"ok": True, "session": sess.pk, "publish": LV.publish_url(sess), "key": sess.publish_key,
                             "quality": sess.quality})
    messages.success(request, "The live stream is on. Keep the Live stream page open on this computer.")
    return redirect("erp:live")


@access.portal_login_required
@require_POST
def live_stop(request):
    """Stopping is always possible (also before check-in / after check-out): it is a safety switch."""
    _runner(request)
    sess = LV.current()
    error = None
    if sess is None:
        error = "The live stream is already off."
    else:
        try:
            LV.stop(sess, request.user)
        except LV.LiveError as e:
            error = str(e)
    if _wants_json(request):
        return JsonResponse({"ok": error is None, "error": error})
    if error:
        messages.info(request, error)
    else:
        messages.success(request, "The live stream is stopped. Clients can no longer watch it.")
    return redirect("erp:live")


@never_cache
@access.portal_login_required
@require_GET
def live_status(request):
    _runner(request)
    return JsonResponse(LV.staff_status())


@access.portal_login_required
@require_POST
def live_staff_watch(request):
    """Staff check what the clients see (any time while the stream is on)."""
    _runner(request)
    try:
        view = LV.join(request.user, None, ip=_ip(request), token=request.POST.get("token", ""))
    except LV.LiveError as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)
    return JsonResponse(_pass(view))


@access.portal_login_required
@require_POST
def live_staff_ping(request):
    _runner(request)
    return _ping(request, account=None)


# ---------------------------------------------------------------------------
# client portal
# ---------------------------------------------------------------------------

@never_cache
@client_required
@require_GET
def client_live_status(request):
    st = LV.client_status(request.client)
    st.pop("session", None)
    return JsonResponse(st)


@client_required
@require_POST
def client_live_join(request):
    try:
        view = LV.join(request.user, request.client, ip=_ip(request), token=request.POST.get("token", ""))
    except LV.LiveError as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)
    return JsonResponse(_pass(view))


@client_required
@require_POST
def client_live_ping(request):
    return _ping(request, account=request.client)


def _pass(view):
    sess = view.session
    return {"ok": True, "url": LV.watch_url(sess), "token": view.token, "ping": LV.PING_SECONDS,
            "until": LV._t(LV.window()[1])}


def _ping(request, account):
    token = request.POST.get("token", "")
    view = (LiveView.objects.filter(token=token, user=request.user).select_related("session", "account__user", "user")
            .first() if token else None)
    if view is None:
        return JsonResponse({"ok": False, "live": False, "error": "This viewing pass is not valid any more."})
    ok = LV.ping(view)
    if not ok:
        text = "The live stream has ended." if not view.session.is_live else \
            (LV.client_status(account)["text"] if account is not None else "You can no longer watch.")
        return JsonResponse({"ok": False, "live": False, "error": text})
    return JsonResponse({"ok": True, "live": True})


# ---------------------------------------------------------------------------
# MediaMTX asks: may this connection send / watch?
# ---------------------------------------------------------------------------

@csrf_exempt
@require_POST
def media_auth(request):
    secret = request.GET.get("secret", "")
    if not hmac.compare_digest(secret.encode(), settings.LIVE_AUTH_SECRET.encode()):
        return HttpResponse(status=403)
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse(status=400)
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    return HttpResponse(status=200 if LV.authorize(data) else 401)
