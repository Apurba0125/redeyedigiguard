"""
Live stream: one picture from the control room to every client (one to many).

- The Manager, the System Admin or the Super Admin (capability "run_live") starts the stream on the
  "Live stream" page. Their browser sends the camera picture to the streaming server (MediaMTX, free, runs next
  to the site) with WebRTC; the server turns it into a normal web video stream (HLS) for any number of viewers.
- The same people (any of them) can stop it. It also stops by itself at the end of the night.
- Clients watch from their portal with one click, only during the CCTV Observers' night (10:30 PM – 6:30 AM,
  the Observer attendance hours) and only with a live subscription. Each viewer gets their own pass, which stops
  working when their page stops reporting in, when the night ends or when the stream is stopped.
- MediaMTX asks the site (/live/auth/) before anyone may send or watch the picture (authorize()).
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
from .models import AttendanceRule, ClientJob, LiveSession, LiveView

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
    """Manager, System Admin (capability run_live) and the Super Admin."""
    return access.can(user, "run_live")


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

def _api(path, method="GET"):
    base = getattr(settings, "LIVE_API_URL", "")
    if not base:
        raise urllib.error.URLError("no streaming server set")
    req = urllib.request.Request(base + path, method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=2) as r:
        body = r.read()
    return json.loads(body) if body else None


def media_state(path, fresh=False):
    """{'reachable': bool, 'ready': bool}: is the streaming server up, and is the picture arriving?"""
    key = "live-media:" + path
    state = None if fresh else cache.get(key)
    if state is None:
        try:
            info = _api("/v3/paths/get/" + urllib.parse.quote(path))
            state = {"reachable": True, "ready": bool(info and info.get("ready"))}
        except urllib.error.HTTPError as e:
            state = {"reachable": e.code < 500, "ready": False}  # 404: nobody is sending this stream
        except Exception:
            state = {"reachable": False, "ready": False}
        cache.set(key, state, 3)
    return state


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
    cache.delete("live-media:" + path)


def publish_url(sess):
    return "%s/%s/whip" % (settings.LIVE_WEBRTC_URL, sess.path)


def watch_url(sess):
    return "%s/%s/index.m3u8" % (settings.LIVE_HLS_URL, sess.path)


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
    s, e, open_ = window(now)
    workflow.notify(_runners(exclude=user), "Live stream: started by %s at %s. %s It stops by itself at %s." % (
        who(user), _t(now), "Clients can watch now." if open_ else "Clients can watch from %s." % _t(s), _t(e)),
        reverse("erp:live"))
    return sess


def stop(sess, user=None, reason=LiveSession.BY_STAFF, now=None):
    now = now or timezone.now()
    updated = LiveSession.objects.filter(pk=sess.pk, ended_at__isnull=True).update(
        ended_at=now, ended_by=user, end_reason=reason)
    if not updated:
        raise LiveError("This stream has already been stopped.")
    sess.refresh_from_db()
    forget_passes()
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
    workflow.notify(users, text, reverse("erp:live"))
    return sess


def auto_stop(now=None):
    """Called by the automatic alerts: stops streams at the end of the night, and tells the people who run it
    when the picture has stopped arriving."""
    now = now or timezone.now()
    sent = 0
    for sess in LiveSession.objects.filter(ended_at__isnull=True, ends_at__lte=now):
        try:
            stop(sess, None, LiveSession.BY_AUTO, now)
            sent += 1
        except LiveError:
            pass
    sess = current()
    if sess is not None and getattr(settings, "LIVE_API_URL", ""):
        state = media_state(sess.path, fresh=True)
        if state["ready"]:
            LiveSession.objects.filter(pk=sess.pk).update(picture_at=now)
        elif state["reachable"]:
            since = sess.picture_at or sess.started_at
            if now - since >= PICTURE_LOST_AFTER:
                from .alerts import once
                if once("live-lost:%d:%s" % (sess.pk, since.strftime("%Y%m%d%H%M%S"))):
                    workflow.notify(_runners(), "Live stream: no picture since %s — the broadcasting computer may be "
                                                "off or offline. Open Live stream and press “Broadcast from this "
                                                "computer”." % _t(since), reverse("erp:live"))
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
    return dict(out, state="live", text="Watch our control room live, until %s." % _t(e), session=sess.pk)


def _new_token():
    return secrets.token_urlsafe(30)[:40]


def join(user, account=None, now=None, ip=None, token=""):
    """A pass to watch the current stream. Each device has its own (a phone and a laptop can watch together);
    a device that reconnects sends its old pass and keeps its row, with a new pass."""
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


def ping(view, now=None):
    """The player reports in: counts the time watched; returns False when the viewer may no longer watch."""
    now = now or timezone.now()
    view.refresh_from_db()
    gap = int((now - view.last_seen).total_seconds())
    view.watched_seconds += max(0, min(gap, MAX_PING_GAP))
    view.last_seen = now
    view.save(update_fields=["watched_seconds", "last_seen"])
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
    """MediaMTX asks: may this connection send (publish) or watch (read) this stream? Only the current stream:
    sending needs the stream's key, watching needs a viewer pass that is still reporting in."""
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
    ok = cache.get(key)
    if ok is None:
        ok = _authorize(action, path, secret, now)
        cache.set(key, ok, 15 if ok else 5)
    return ok


def _generation():
    return cache.get("live-auth-gen") or 0


def forget_passes():
    """Answers to MediaMTX are remembered for a few seconds; this drops them (stream stopped, login blocked)."""
    cache.set("live-auth-gen", _generation() + 1, None)


def _authorize(action, path, secret, now):
    sess = LiveSession.objects.filter(path=path, ended_at__isnull=True).first()
    if sess is None:
        return False
    if action == "publish":
        ok = hmac.compare_digest(secret.encode(), sess.publish_key.encode())
        if ok:
            LiveSession.objects.filter(pk=sess.pk).update(picture_at=now)
        return ok
    view = (LiveView.objects.filter(session=sess, token=secret).select_related("session", "account__user", "user")
            .first())
    if view is None or now - view.last_seen > WATCH_STALE:
        return False
    return _may_watch(view, now)


# ---------------------------------------------------------------------------
# what the staff page shows
# ---------------------------------------------------------------------------

def staff_status(now=None, with_media=True):
    now = now or timezone.now()
    s, e, _o = window(now)
    open_ = open_now(now)
    sess = current()
    out = {"live": sess is not None, "window_open": open_, "hours": hours_text(), "opens": _t(s), "closes": _t(e)}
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
        if with_media:
            state = media_state(sess.path)
            out.update({"server": state["reachable"], "picture": state["ready"]})
    return out


def clients_watched(sess):
    return sess.views.filter(account__isnull=False).values("account_id").distinct().count()


def viewers(sess, now=None):
    """One row per person (their devices added up): who, first joined, time watched, devices, watching now."""
    now = now or timezone.now()
    people = {}
    for v in sess.views.select_related("account", "user", "user__staff").order_by("joined_at"):
        p = people.setdefault(v.user_id, {"who": v.who, "joined_at": v.joined_at, "seconds": 0, "devices": 0,
                                          "last_seen": v.last_seen, "client": bool(v.account_id)})
        p["seconds"] += v.watched_seconds
        p["devices"] += 1
        p["last_seen"] = max(p["last_seen"], v.last_seen)
    rows = sorted(people.values(), key=lambda p: p["last_seen"], reverse=True)
    for p in rows:
        p["now"] = now - p["last_seen"] <= WATCHING_NOW
        h, m = divmod(p["seconds"] // 60, 60)
        p["watched_text"] = ("%dh %02dm" % (h, m)) if h else "%d min" % m
    return rows
