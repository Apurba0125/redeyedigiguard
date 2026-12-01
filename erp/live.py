"""
Live stream: the rooms' camera pictures to every client, one room at a time.

- The Manager, the System Admin or the Super Admin (capability "run_live") starts the stream on the "Live stream"
  page. That opens every room that is on (LiveRoom). The same people (any of them) can stop it; it also stops by
  itself at the end of the night.
- In each room, a staff member assigned to that room (or the Manager / System Admin / Super Admin) presses "Send from
  this device" on their own phone or computer. Each room has its own stream name and key (LiveFeed), so several rooms
  send at the same time. The browser sends the picture to the streaming server (MediaMTX, free, runs next to the
  site) with WebRTC; the server turns each room into a normal web video stream (HLS) for any number of viewers.
- The Manager, System Admin or Super Admin can stop one room (and turn it back on) without stopping the others.
- Clients watch from their portal with one click and switch between the rooms, only during the CCTV Observers'
  night (10:30 PM – 6:30 AM, the Observer attendance hours) and only with a live subscription. Each viewer gets
  their own pass (it covers every room), which stops working when their page stops reporting in, when the night
  ends or when the stream is stopped.
- MediaMTX asks the site (/live/auth/) before anyone may send or watch a picture (authorize()).
"""
import datetime
import hashlib
import hmac
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import access, workflow
from .models import AttendanceRule, ClientJob, LiveFeed, LiveRoom, LiveSession, LiveView, _live_key

log = logging.getLogger(__name__)

DEFAULT_NIGHT = (datetime.time(22, 30), datetime.time(6, 30))
PING_SECONDS = 30                               # the player reports in this often
WATCH_STALE = datetime.timedelta(minutes=3)     # ... and its pass stops working this long after the last report
WATCHING_NOW = datetime.timedelta(seconds=90)   # counted as "watching now"
PICTURE_LOST_AFTER = datetime.timedelta(minutes=3)
MAX_PING_GAP = 60                               # seconds counted per report at most (a sleeping phone is not watching)


class LiveError(ValueError):
    """Shown to the user; nothing was changed."""


def enabled():
    return getattr(settings, "LIVE_ENABLED", True)


def can_run(user):
    """Manager, System Admin (capability run_live) and the Super Admin: start / stop, rooms, any room."""
    return access.can(user, "run_live")


def rooms_for(user):
    """The rooms this user may send from (all rooms that are on for the people who run the stream)."""
    if can_run(user):
        return list(LiveRoom.objects.filter(active=True))
    if not access.portal_user(user):
        return []
    return list(user.live_rooms.filter(active=True))


def can_open(user):
    """May this user open the Live stream page? The people who run it, and the staff assigned to a room."""
    return can_run(user) or (access.portal_user(user) and user.live_rooms.filter(active=True).exists())


def can_send(user, room):
    if room is None or not room.active or not (user and user.is_authenticated and user.is_active):
        return False
    return can_run(user) or (access.portal_user(user) and room.senders.filter(pk=user.pk).exists())


def _t(dt):
    return timezone.localtime(dt).strftime("%I:%M %p").lstrip("0")


def who(user):
    if user is None:
        return "—"
    member = access.staff_of(user)
    return member.full_name if member else "Super Admin"


# ---------------------------------------------------------------------------
# when clients can watch: the CCTV Observers' night
# ---------------------------------------------------------------------------

def night_hours():
    rule = AttendanceRule.objects.filter(role__code="OBS").first()
    return (rule.start_time, rule.end_time) if rule else DEFAULT_NIGHT


def window(now=None):
    """(start, end, open_now) of the viewing time: tonight's if it is on now, else the next one."""
    now = now or timezone.now()
    st, et = night_hours()
    today = timezone.localtime(now).date()
    for d in (today - datetime.timedelta(days=1), today, today + datetime.timedelta(days=1)):
        start = timezone.make_aware(datetime.datetime.combine(d, st))
        end_day = d + datetime.timedelta(days=1) if et <= st else d
        end = timezone.make_aware(datetime.datetime.combine(end_day, et))
        if now < end:
            return start, end, start <= now
    raise AssertionError("unreachable")  # pragma: no cover


def open_now(now=None):
    """Can clients watch now? (the night; settings.LIVE_ANY_TIME opens it all day, for testing)"""
    return window(now)[2] or getattr(settings, "LIVE_ANY_TIME", False)


def hours_text():
    st, et = night_hours()
    return "%s – %s" % (st.strftime("%I:%M %p").lstrip("0"), et.strftime("%I:%M %p").lstrip("0"))


# ---------------------------------------------------------------------------
# the streaming server (MediaMTX control API, server side only)
# ---------------------------------------------------------------------------

MEDIA_KEY = "live-media-all"


def _cget(key, default=None):
    """The cache is only a short memory here: if it cannot be read (e.g. a file being replaced at that moment),
    work it out again instead of failing."""
    try:
        return cache.get(key, default)
    except Exception:  # pragma: no cover - depends on the file system
        return default


def _cset(key, value, timeout):
    try:
        cache.set(key, value, timeout)
    except Exception:  # pragma: no cover
        pass


def _cdel(key):
    try:
        cache.delete(key)
    except Exception:  # pragma: no cover
        pass


def _api(path, method="GET"):
    base = getattr(settings, "LIVE_API_URL", "")
    if not base:
        raise urllib.error.URLError("no streaming server set")
    req = urllib.request.Request(base + path, method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=2) as r:
        body = r.read()
    return json.loads(body) if body else None


def media_states(fresh=False):
    """{'reachable': bool, 'ready': {stream name: True}}: is the streaming server up, and which pictures arrive?
    One question to the server for every room (remembered for 3 seconds)."""
    state = None if fresh else _cget(MEDIA_KEY)
    if state is None:
        try:
            items = (_api("/v3/paths/list?itemsPerPage=1000") or {}).get("items") or []
            state = {"reachable": True, "ready": {it.get("name"): True for it in items if it.get("ready")}}
        except urllib.error.HTTPError as e:
            state = {"reachable": e.code < 500, "ready": {}}
        except Exception:
            state = {"reachable": False, "ready": {}}
        _cset(MEDIA_KEY, state, 3)
    return state


def media_state(path, fresh=False):
    """{'reachable': bool, 'ready': bool} for one stream."""
    st = media_states(fresh)
    return {"reachable": st["reachable"], "ready": bool(st["ready"].get(path))}


def server_up():
    try:
        _api("/v3/paths/list?itemsPerPage=1")
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def kick(path):
    """Disconnect everyone sending / watching this stream over WebRTC (best effort)."""
    try:
        items = (_api("/v3/webrtcsessions/list?itemsPerPage=500") or {}).get("items") or []
        for it in items:
            if it.get("path") == path and it.get("id"):
                _api("/v3/webrtcsessions/kick/" + urllib.parse.quote(str(it["id"])), method="POST")
    except Exception:
        pass
    _cdel(MEDIA_KEY)


def publish_url(feed):
    return "%s/%s/whip" % (settings.LIVE_WEBRTC_URL, feed.path)


def watch_url(feed):
    return "%s/%s/index.m3u8" % (settings.LIVE_HLS_URL, feed.path)


# ---------------------------------------------------------------------------
# rooms of the current stream
# ---------------------------------------------------------------------------

def feeds(sess):
    """The rooms of this stream (one LiveFeed per room that is on), in the rooms' order. A room added while the
    stream is on joins it at once."""
    have = {f.room_id: f for f in sess.feeds.select_related("sender", "stopped_by")}
    out = []
    for room in LiveRoom.objects.filter(active=True):
        f = have.get(room.pk)
        if f is None:
            f, _new = LiveFeed.objects.get_or_create(session=sess, room=room, defaults={"room_name": room.name})
        f.room = room
        out.append(f)
    return out


def feed_of(sess, feed_id):
    try:
        fid = int(feed_id)
    except (TypeError, ValueError):
        return None
    return next((f for f in feeds(sess) if f.pk == fid), None)


def watch_rooms(sess, with_urls=True):
    """The rooms a viewer can switch between: every room that is on and not stopped; 'on' = its picture arrives."""
    st = media_states() if getattr(settings, "LIVE_API_URL", "") else None
    known = st is not None and st["reachable"]      # else: someone is sending it
    out = []
    for f in feeds(sess):
        if f.stopped_at is not None:
            continue
        row = {"id": f.pk, "room": f.room_id, "name": f.name,
               "on": bool(st["ready"].get(f.path)) if known else f.sending_since is not None}
        if with_urls:
            row["url"] = watch_url(f)
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# start / stop
# ---------------------------------------------------------------------------

def current():
    return LiveSession.objects.filter(ended_at__isnull=True).select_related("started_by").order_by("-started_at").first()


def _runners(exclude=None):
    from django.contrib.auth import get_user_model
    users = workflow.users_with("run_live")
    users += [u for u in get_user_model().objects.filter(is_superuser=True, is_active=True) if u not in users]
    return [u for u in users if exclude is None or u.pk != exclude.pk]


def _room_senders():
    """{user: [room names]} of the staff assigned to rooms that are on (not the people who run the stream)."""
    runners = {u.pk for u in _runners()}
    out = {}
    for room in LiveRoom.objects.filter(active=True).prefetch_related("senders"):
        for u in room.senders.all():
            if u.is_active and u.pk not in runners:
                out.setdefault(u, []).append(room.name)
    return out


def start(user, quality="sd", now=None):
    now = now or timezone.now()
    if not enabled():
        raise LiveError("The live stream is switched off on this server (LIVE_ENABLED).")
    if not can_run(user):
        raise LiveError("Your role cannot start the live stream.")
    quality = quality if quality in dict(LiveSession.QUALITIES) else "sd"
    with transaction.atomic():
        cur = current()
        if cur is not None:
            raise LiveError("The stream is already live — started by %s at %s." % (who(cur.started_by),
                                                                                   _t(cur.started_at)))
        _s, end, _open = window(now)
        sess = LiveSession.objects.create(started_by=user, started_at=now, ends_at=end, quality=quality)
    feeds(sess)
    s, e, open_ = window(now)
    workflow.notify(_runners(exclude=user), "Live stream: started by %s at %s. %s It stops by itself at %s." % (
        who(user), _t(now), "Clients can watch now." if open_ else "Clients can watch from %s." % _t(s), _t(e)),
        reverse("erp:live"))
    for u, names in _room_senders().items():
        if u.pk != user.pk:
            workflow.notify([u], "Live stream: started by %s at %s. Open Live stream and press “Send from this "
                                 "device” for %s." % (who(user), _t(now), ", ".join(names)), reverse("erp:live"))
    return sess


def stop(sess, user=None, reason=LiveSession.BY_STAFF, now=None):
    now = now or timezone.now()
    updated = LiveSession.objects.filter(pk=sess.pk, ended_at__isnull=True).update(
        ended_at=now, ended_by=user, end_reason=reason)
    if not updated:
        raise LiveError("This stream has already been stopped.")
    sess.refresh_from_db()
    forget_passes()
    for f in sess.feeds.all():
        kick(f.path)
    kick(sess.path)
    clients = clients_watched(sess)
    if reason == LiveSession.BY_AUTO:
        text = "Live stream: stopped automatically at %s (end of the night) after %s — %d client%s watched." % (
            _t(now), sess.duration_text, clients, "" if clients == 1 else "s")
        users = _runners()
    else:
        text = "Live stream: stopped by %s at %s after %s — %d client%s watched." % (
            who(user), _t(now), sess.duration_text, clients, "" if clients == 1 else "s")
        users = _runners(exclude=user)
    senders = [f.sender for f in sess.feeds.select_related("sender") if f.sender_id and f.sending_since]
    workflow.notify([u for u in users + senders if user is None or u.pk != user.pk], text, reverse("erp:live"))
    return sess


# ---------------------------------------------------------------------------
# sending a room's picture
# ---------------------------------------------------------------------------

def send(user, room, now=None):
    """This device sends the picture of this room: a new key for the room (a device that sent it before is cut
    off when it reconnects, so two devices never fight over one room)."""
    now = now or timezone.now()
    sess = current()
    if sess is None:
        raise LiveError("The live stream is off. Once the Manager starts it, press “Send from this device”.")
    if not can_send(user, room):
        raise LiveError("You cannot send the picture of this room.")
    feed = next((f for f in feeds(sess) if f.room_id == room.pk), None)
    if feed is None:
        raise LiveError("This room is switched off.")
    if feed.stopped_at is not None and not can_run(user):
        raise LiveError("%s was stopped by %s at %s. Ask the Manager to turn it back on." % (
            feed.name, who(feed.stopped_by), _t(feed.stopped_at)))
    feed.publish_key, feed.sender, feed.sending_since = _live_key(), user, now
    feed.stopped_at = feed.stopped_by = None
    feed.save(update_fields=["publish_key", "sender", "sending_since", "stopped_at", "stopped_by"])
    forget_passes()
    return feed


def stop_sending(user, feed):
    """The device sending this room stops (its own 'Stop sending' button)."""
    if not (feed.sender_id == user.pk or can_run(user)):
        raise LiveError("Only the person sending this room (or the Manager) can stop it.")
    LiveFeed.objects.filter(pk=feed.pk).update(sending_since=None, publish_key=_live_key())
    forget_passes()
    kick(feed.path)


def stop_room(feed, user, now=None):
    """The Manager, System Admin or Super Admin stops one room; the other rooms carry on."""
    now = now or timezone.now()
    if not can_run(user):
        raise LiveError("Only the Manager, the System Admin and the Super Admin can stop a room.")
    if feed.stopped_at is not None:
        raise LiveError("%s is already stopped." % feed.name)
    sender = feed.sender if feed.sending_since else None
    LiveFeed.objects.filter(pk=feed.pk).update(stopped_at=now, stopped_by=user, sending_since=None,
                                               publish_key=_live_key())
    forget_passes()
    kick(feed.path)
    if sender is not None and sender.pk != user.pk:
        workflow.notify([sender], "Live stream: %s was stopped by %s at %s. Clients no longer see it." % (
            feed.name, who(user), _t(now)), reverse("erp:live"))


def start_room(feed, user):
    """Turn a stopped room back on (its staff can then send again)."""
    if not can_run(user):
        raise LiveError("Only the Manager, the System Admin and the Super Admin can turn a room back on.")
    LiveFeed.objects.filter(pk=feed.pk).update(stopped_at=None, stopped_by=None)
    forget_passes()


def auto_stop(now=None):
    """Called by the automatic alerts: stops streams at the end of the night, and tells the people who run it
    (and the person sending that room) when a room's picture has stopped arriving."""
    now = now or timezone.now()
    sent = 0
    for sess in LiveSession.objects.filter(ended_at__isnull=True, ends_at__lte=now):
        try:
            stop(sess, None, LiveSession.BY_AUTO, now)
            sent += 1
        except LiveError:
            pass
    sess = current()
    if sess is None or not getattr(settings, "LIVE_API_URL", ""):
        return sent
    state = media_states(fresh=True)
    if not state["reachable"]:
        return sent
    from .alerts import once
    for f in feeds(sess):
        if f.stopped_at is not None or f.sending_since is None:
            continue
        if state["ready"].get(f.path):
            LiveFeed.objects.filter(pk=f.pk).update(picture_at=now)
            LiveSession.objects.filter(pk=sess.pk).update(picture_at=now)
            continue
        since = max(f.sending_since, f.picture_at or f.sending_since)
        if now - since >= PICTURE_LOST_AFTER and once("live-lost:%d:%s" % (f.pk, since.strftime("%Y%m%d%H%M%S"))):
            workflow.notify(_runners() + ([f.sender] if f.sender_id else []),
                            "Live stream: no picture from %s since %s — the phone or computer sending it may be off "
                            "or offline. Open Live stream on it and press “Send from this device”." % (f.name, _t(since)),
                            reverse("erp:live"))
            sent += 1
    return sent


# ---------------------------------------------------------------------------
# watching
# ---------------------------------------------------------------------------

def has_live_subscription(acc):
    return any(j.status == ClientJob.LIVE for j in acc.jobs())


def client_status(acc, now=None):
    """What the client's Live card shows: state is 'live' (can watch), 'off', 'closed' (outside the night),
    'not_yet' (no live subscription yet) or 'disabled'."""
    now = now or timezone.now()
    s, e, _o = window(now)
    open_ = open_now(now)
    out = {"hours": hours_text(), "opens": _t(s), "closes": _t(e), "ping": PING_SECONDS}
    if not enabled():
        return dict(out, state="disabled", text="Live view is not available.")
    if not has_live_subscription(acc):
        return dict(out, state="not_yet", text="Live view opens once your cameras are connected to our control "
                                               "room.")
    if not open_:
        return dict(out, state="closed", text="Live view opens tonight at %s and runs until %s." % (_t(s), _t(e)))
    sess = current()
    if sess is None:
        return dict(out, state="off", text="Live view is off right now. Our CCTV Observers are still watching your "
                                           "cameras — check back in a little while.")
    rooms = watch_rooms(sess, with_urls=False)
    text = ("Watch our %d rooms live, one at a time, until %s." % (len(rooms), _t(e)) if len(rooms) > 1
            else "Watch our control room live, until %s." % _t(e))
    return dict(out, state="live", text=text, session=sess.pk, rooms=rooms)


def _new_token():
    return secrets.token_urlsafe(30)[:40]


def join(user, account=None, now=None, ip=None, token=""):
    """A pass to watch the current stream (every room of it). Each device has its own (a phone and a laptop can
    watch together); a device that reconnects sends its old pass and keeps its row, with a new pass."""
    now = now or timezone.now()
    sess = current()
    if sess is None:
        raise LiveError("The live stream is not on right now.")
    if account is not None:
        st = client_status(account, now)
        if st["state"] != "live":
            raise LiveError(st["text"])
    elif not can_run(user):
        raise LiveError("Your role cannot watch the live stream.")
    view = LiveView.objects.filter(session=sess, user=user, token=token).first() if token else None
    if view is None:
        return LiveView.objects.create(session=sess, user=user, account=account, token=_new_token(), joined_at=now,
                                       last_seen=now, ip=ip)
    view.token, view.last_seen, view.joins, view.ip = _new_token(), now, view.joins + 1, ip or view.ip
    view.save(update_fields=["token", "last_seen", "joins", "ip"])
    return view


def ping(view, now=None, room=None):
    """The player reports in (and which room it shows): counts the time watched; returns False when the viewer
    may no longer watch."""
    now = now or timezone.now()
    view.refresh_from_db()
    gap = int((now - view.last_seen).total_seconds())
    view.watched_seconds += max(0, min(gap, MAX_PING_GAP))
    view.last_seen = now
    fields = ["watched_seconds", "last_seen"]
    if room:
        try:
            fid = int(room)
        except (TypeError, ValueError):
            fid = None
        if fid and fid != view.feed_id and LiveFeed.objects.filter(pk=fid, session_id=view.session_id).exists():
            view.feed_id = fid
            fields.append("feed")
    view.save(update_fields=fields)
    return _may_watch(view, now)


def _may_watch(view, now):
    sess = view.session
    if not sess.is_live:
        return False
    if view.account_id is None:
        return can_run(view.user)
    acc = view.account
    if acc.login_blocked or not acc.user.is_active:
        return False
    return open_now(now) and has_live_subscription(acc)


def authorize(data, now=None):
    """MediaMTX asks: may this connection send (publish) or watch (read) this room's picture? Only a room of the
    current stream that is not stopped: sending needs that room's key, watching needs a viewer pass of the stream
    that is still reporting in."""
    now = now or timezone.now()
    action = data.get("action") or ""
    path = (data.get("path") or "").strip("/")
    secret = data.get("password") or data.get("token") or ""
    if not secret and data.get("query"):
        q = urllib.parse.parse_qs(data.get("query") or "")
        secret = (q.get("pass") or q.get("token") or [""])[0]
    if action not in ("publish", "read") or not path.startswith("rdg-") or not secret:
        return False
    key = "live-auth:%s:%s:%s:%s" % (_generation(), action, path, hashlib.sha256(secret.encode()).hexdigest()[:32])
    ok = _cget(key)
    if ok is None:
        ok = _authorize(action, path, secret, now)
        _cset(key, ok, 15 if ok else 5)
    return ok


def _generation():
    return _cget("live-auth-gen") or 0


def forget_passes():
    """Answers to MediaMTX are remembered for a few seconds; this drops them (stream or room stopped, new key,
    login blocked)."""
    gen = _generation() + 1
    try:
        cache.set("live-auth-gen", gen, None)
    except Exception:  # pragma: no cover - must not be lost: try once more
        cache.set("live-auth-gen", gen, None)


def _authorize(action, path, secret, now):
    feed = (LiveFeed.objects.filter(path=path, session__ended_at__isnull=True).select_related("session", "room")
            .first())
    if feed is None or feed.stopped_at is not None or feed.room is None or not feed.room.active:
        return False
    if action == "publish":
        ok = hmac.compare_digest(secret.encode(), feed.publish_key.encode())
        if ok:
            LiveFeed.objects.filter(pk=feed.pk).update(picture_at=now)
            LiveSession.objects.filter(pk=feed.session_id).update(picture_at=now)
        return ok
    view = (LiveView.objects.filter(session_id=feed.session_id, token=secret)
            .select_related("session", "account__user", "user").first())
    if view is None or now - view.last_seen > WATCH_STALE:
        return False
    return _may_watch(view, now)


# ---------------------------------------------------------------------------
# what the staff page shows
# ---------------------------------------------------------------------------

def staff_status(now=None, with_media=True, user=None):
    now = now or timezone.now()
    s, e, _o = window(now)
    open_ = open_now(now)
    sess = current()
    out = {"live": sess is not None, "window_open": open_, "hours": hours_text(), "opens": _t(s), "closes": _t(e),
           "rooms": []}
    if sess is not None:
        views = list(sess.views.all())
        recent = [v for v in views if now - v.last_seen <= WATCHING_NOW]
        out.update({
            "session": sess.pk, "started_by": who(sess.started_by), "started_at": _t(sess.started_at),
            "since": timezone.localtime(sess.started_at).strftime("%d %b, %I:%M %p"), "duration": sess.duration_text,
            "ends_at": _t(sess.ends_at), "quality": sess.get_quality_display(),
            "watching_now": len({v.account_id for v in recent if v.account_id}),
            "staff_now": len({v.user_id for v in recent if not v.account_id}),
            "clients_total": len({v.account_id for v in views if v.account_id}),
        })
        state = media_states() if with_media else {"reachable": False, "ready": {}}
        rooms = []
        for f in feeds(sess):
            sending = f.sending_since is not None and f.stopped_at is None
            rooms.append({
                "id": f.pk, "room": f.room_id, "name": f.name, "picture": bool(state["ready"].get(f.path)),
                "stopped": f.stopped_at is not None,
                "stopped_text": ("Stopped by %s at %s" % (who(f.stopped_by), _t(f.stopped_at))) if f.stopped_at else "",
                "sending": sending, "sender": who(f.sender) if sending and f.sender_id else "",
                "mine": bool(sending and user is not None and f.sender_id == user.pk),
                "since": _t(f.sending_since) if sending else "",
                "watching": len({v.account_id for v in recent if v.account_id and v.feed_id == f.pk}),
            })
        out["rooms"] = rooms
        if with_media:
            out.update({"server": state["reachable"], "picture": any(r["picture"] for r in rooms)})
    return out


def clients_watched(sess):
    return sess.views.filter(account__isnull=False).values("account_id").distinct().count()


def viewers(sess, now=None):
    """One row per person (their devices added up): who, first joined, time watched, devices, room, watching now."""
    now = now or timezone.now()
    people = {}
    for v in sess.views.select_related("account", "user", "user__staff", "feed__room").order_by("joined_at"):
        p = people.setdefault(v.user_id, {"who": v.who, "joined_at": v.joined_at, "seconds": 0, "devices": 0,
                                          "last_seen": v.last_seen, "client": bool(v.account_id), "room": ""})
        p["seconds"] += v.watched_seconds
        p["devices"] += 1
        if v.last_seen >= p["last_seen"] or not p["room"]:
            p["room"] = v.feed.name if v.feed_id and v.feed else p["room"]
        p["last_seen"] = max(p["last_seen"], v.last_seen)
    rows = sorted(people.values(), key=lambda p: p["last_seen"], reverse=True)
    for p in rows:
        p["now"] = now - p["last_seen"] <= WATCHING_NOW
        h, m = divmod(p["seconds"] // 60, 60)
        p["watched_text"] = ("%dh %02dm" % (h, m)) if h else "%d min" % m
    return rows
