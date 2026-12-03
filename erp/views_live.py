"""Live stream pages: the staff page (start / stop, send a room's picture, stop one room, check the picture), the
rooms list, the client's one-click watching (switching between rooms), and the check MediaMTX calls before anyone
sends or watches a picture."""
import hmac
import json

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import access, live as LV
from .models import LiveRoom, LiveSession, LiveView
from .views import _ctx
from .views_client import client_required
from website.security import client_ip


def _ip(request):
    return client_ip(request)


def _wants_json(request):
    return request.headers.get("x-requested-with") == "fetch" or "application/json" in request.headers.get("accept", "")


def _runner(request):
    if not access.portal_user(request.user):
        raise PermissionDenied
    if not LV.can_run(request.user):
        raise PermissionDenied("Only the Manager, the System Admin and the Super Admin can do this.")


def _opener(request):
    """The people who run the stream, and the staff assigned to a room (they send its picture)."""
    if not access.portal_user(request.user):
        raise PermissionDenied
    if not LV.can_open(request.user):
        raise PermissionDenied("Only the Manager, the System Admin, the Super Admin and the staff assigned to a "
                               "room can open the live stream.")


def _json_or_back(request, ok, text):
    if _wants_json(request):
        return JsonResponse({"ok": ok, "error": None if ok else text, "text": text}, status=200 if ok else 400)
    (messages.success if ok else messages.error)(request, text)
    return redirect("erp:live")


# ---------------------------------------------------------------------------
# staff
# ---------------------------------------------------------------------------

@never_cache
@access.portal_login_required
@require_GET
def live_page(request):
    _opener(request)
    runner = LV.can_run(request.user)
    sess = LV.current()
    status = LV.staff_status(user=request.user)
    history = []
    if runner:
        history = list(LiveSession.objects.filter(ended_at__isnull=False).select_related("started_by", "ended_by")[:15])
        for h in history:
            h.clients = LV.clients_watched(h)
            h.by_name, h.end_name = LV.who(h.started_by), LV.who(h.ended_by)
    my_rooms = LV.rooms_for(request.user)
    all_rooms = list(LiveRoom.objects.filter(active=True))
    cfg = {"start": reverse("erp:live_start"), "stop": reverse("erp:live_stop"), "status": reverse("erp:live_status"),
           "watch": reverse("erp:live_watch"), "ping": reverse("erp:live_watch_ping"),
           "send": reverse("erp:live_send"), "sendStop": reverse("erp:live_send_stop"),
           "roomStop": reverse("erp:live_room_stop"), "roomOn": reverse("erp:live_room_on"),
           "session": sess.pk if sess else None, "runner": runner, "me": LV.who(request.user),
           "rooms": [{"room": r.pk, "name": r.name} for r in all_rooms],
           "myRooms": [{"room": r.pk, "name": r.name} for r in my_rooms],
           "viewOnly": bool(getattr(request, "erp_view_only", False))}
    return render(request, "erp/live.html", _ctx(
        request, sess=sess, status=status, history=history, runner=runner, my_rooms=my_rooms, all_rooms=all_rooms,
        viewers=LV.viewers(sess) if sess and runner else [], qualities=LiveSession.QUALITIES, cfg=cfg,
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
        return JsonResponse({"ok": True, "session": sess.pk, "quality": sess.quality})
    messages.success(request, "The live stream is on. In each room, press “Send from this device”.")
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


@access.portal_login_required
@require_POST
def live_send(request):
    """This device sends the picture of one room (needs a check-in, like starting the stream)."""
    _opener(request)
    room = LiveRoom.objects.filter(pk=request.POST.get("room") or 0).first()
    try:
        if room is None:
            raise LV.LiveError("Choose the room this device is in.")
        feed = LV.send(request.user, room)
    except LV.LiveError as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)
    return JsonResponse({"ok": True, "session": feed.session_id, "feed": feed.pk, "room": room.pk, "name": feed.name,
                         "publish": LV.publish_url(feed), "key": feed.publish_key})


def _feed(request):
    sess = LV.current()
    feed = LV.feed_of(sess, request.POST.get("feed")) if sess else None
    if feed is None:
        raise LV.LiveError("The live stream is off, or this room is no longer in it.")
    return feed


@access.portal_login_required
@require_POST
def live_send_stop(request):
    """'Stop sending' on the device that sends a room (always possible: a safety switch)."""
    _opener(request)
    try:
        feed = _feed(request)
        LV.stop_sending(request.user, feed)
    except LV.LiveError as e:
        return _json_or_back(request, False, str(e))
    return _json_or_back(request, True, "This device no longer sends %s." % feed.name)


@access.portal_login_required
@require_POST
def live_room_stop(request):
    """The Manager, System Admin or Super Admin stops one room (always possible: a safety switch)."""
    _runner(request)
    try:
        feed = _feed(request)
        LV.stop_room(feed, request.user)
    except LV.LiveError as e:
        return _json_or_back(request, False, str(e))
    return _json_or_back(request, True, "%s is stopped. Clients no longer see it; the other rooms carry on." % feed.name)


@access.portal_login_required
@require_POST
def live_room_on(request):
    _runner(request)
    try:
        feed = _feed(request)
        LV.start_room(feed, request.user)
    except LV.LiveError as e:
        return _json_or_back(request, False, str(e))
    return _json_or_back(request, True, "%s is on again. Its staff can press “Send from this device”." % feed.name)


@never_cache
@access.portal_login_required
@require_GET
def live_status(request):
    _opener(request)
    return JsonResponse(LV.staff_status(user=request.user))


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
# rooms (the Manager, System Admin and Super Admin; also in the admin panel)
# ---------------------------------------------------------------------------

class LiveRoomForm(forms.ModelForm):
    class Meta:
        model = LiveRoom
        fields = ["name", "order", "active", "senders"]
        widgets = {"senders": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields["senders"]
        f.queryset = (get_user_model().objects.filter(is_active=True, staff__isnull=False)
                      .select_related("staff__role").order_by("staff__full_name"))
        f.label_from_instance = lambda u: "%s · %s" % (u.staff.full_name, u.staff.role.name)
        self.fields["name"].widget.attrs.update({"placeholder": "e.g. Control room 2", "maxlength": 60})


@never_cache
@access.portal_login_required
@require_http_methods(["GET", "POST"])
def live_rooms(request, pk=None):
    _runner(request)
    room = get_object_or_404(LiveRoom, pk=pk) if pk else None
    form = LiveRoomForm(request.POST or None, instance=room,
                        initial=None if room else {"order": (LiveRoom.objects.count() + 1)})
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            LV.forget_passes()
            messages.success(request, "Room “%s” saved. %s" % (
                saved.name, "Its staff can now send its picture." if saved.active else "It is switched off."))
            return redirect("erp:live_rooms")
    rooms = list(LiveRoom.objects.prefetch_related("senders__staff"))
    for r in rooms:
        r.sender_names = ", ".join(u.staff.full_name for u in r.senders.all() if hasattr(u, "staff")) or "—"
    return render(request, "erp/live_rooms.html", _ctx(request, form=form, room=room, rooms=rooms))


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
    rooms = LV.watch_rooms(sess)
    first = next((r for r in rooms if r["on"]), rooms[0] if rooms else None)
    return {"ok": True, "token": view.token, "ping": LV.PING_SECONDS, "until": LV._t(LV.window()[1]),
            "rooms": rooms, "url": first["url"] if first else ""}


def _ping(request, account):
    token = request.POST.get("token", "")
    view = (LiveView.objects.filter(token=token, user=request.user).select_related("session", "account__user", "user")
            .first() if token else None)
    if view is None:
        return JsonResponse({"ok": False, "live": False, "error": "This viewing pass is not valid any more."})
    ok = LV.ping(view, room=request.POST.get("room"))
    if not ok:
        text = "The live stream has ended." if not view.session.is_live else \
            (LV.client_status(account)["text"] if account is not None else "You can no longer watch.")
        return JsonResponse({"ok": False, "live": False, "error": text})
    return JsonResponse({"ok": True, "live": True, "rooms": LV.watch_rooms(view.session)})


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
