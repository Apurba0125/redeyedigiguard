"""
Client portal (/client/): a client logs in with the mobile number of their Subscription form. The first password
is set through a link emailed to the email of their Accounts-approved Subscription form (or a one-time password the
Super Admin reads out after a reset); they then use their own password. The portal shows their plan,
cameras, status, the CCTV Observer watching, and the observer's night messages ("All okay, we are watching").

Observers send at least 3 messages to each client every night (CLIENT_MESSAGES_PER_NIGHT), during the shift,
at least 1 hour apart for the same client.
"""
import datetime

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from website.models import Subscription

from . import shift as SH
from .models import (CLIENT_MESSAGE_DEFAULT, CLIENT_MESSAGES_PER_NIGHT, ClientAccount, ClientJob, ClientMessage,
                     ObserverAssignment, normalize_mobile)

MIN_GAP_MINUTES = 60


class PortalError(ValueError):
    """Shown to the user; nothing was saved."""


def subscriptions_for(mobile):
    return [s for s in Subscription.objects.filter(phone__contains=mobile[-4:]).order_by("-created_at")
            if normalize_mobile(s.phone) == mobile]


def approved_subscriptions(mobile):
    """Only forms whose payment Accounts has approved (newest first). Anyone can send a Subscription form with any
    mobile number and email, so an unchecked or rejected form must never decide where a code, a password link or
    a client's details go."""
    mobile = normalize_mobile(mobile)
    if not mobile:
        return []
    bad = {ClientJob.NEW, ClientJob.REJECTED}
    return [s for s in subscriptions_for(mobile)
            if getattr(s, "erp_job", None) is not None and s.erp_job.status not in bad]


@transaction.atomic
def ensure_account(mobile):
    """The portal login for a mobile number with an Accounts-approved Subscription form (made on first use, with
    no usable password: the client sets one through the emailed link)."""
    mobile = normalize_mobile(mobile)
    if not mobile:
        return None
    acc = ClientAccount.objects.filter(mobile=mobile).select_related("user").first()
    if acc is not None:
        return acc
    subs = approved_subscriptions(mobile)
    if not subs:
        return None
    U = get_user_model()
    try:
        with transaction.atomic():
            user = U.objects.create_user("client-%s" % mobile, email=subs[0].email, password=None)
            user.first_name = subs[0].name[:150]
            user.save(update_fields=["first_name"])
            return ClientAccount.objects.create(user=user, mobile=mobile, name=subs[0].name, email=subs[0].email)
    except IntegrityError:  # created at the same moment by another request
        return ClientAccount.objects.filter(mobile=mobile).select_related("user").first()


def account_of(user):
    if not (user and user.is_authenticated):
        return None
    try:
        return user.client_account
    except ClientAccount.DoesNotExist:
        return None


def reset_password(acc):
    """Back to the first password (returned); the client sets their own at the next login."""
    from .services import first_password
    raw = first_password()
    acc.user.set_password(raw)
    acc.user.save(update_fields=["password"])
    ClientAccount.objects.filter(pk=acc.pk).update(must_change_password=True)
    acc.must_change_password = True
    return raw


def reset_email(acc):
    """Where the password link goes: the newest Accounts-approved Subscription form's email (never an unchecked
    form's, which anyone could send with this mobile number)."""
    subs = approved_subscriptions(acc.mobile)
    return subs[0].email if subs else ""


def welcome(job, user=None):
    """The client's cameras went live (given to a CCTV Observer) for the first time: their portal login is set to
    the first password and emailed — user ID = the mobile number. A client already using the portal (an earlier
    subscription) keeps their own password. Never breaks the go-live step."""
    import logging

    try:
        acc = ensure_account(job.subscription.phone)
        if acc is None or acc.login_blocked or not acc.user.is_active:
            return None
        if acc.user.has_usable_password() and not acc.must_change_password:
            return None  # they chose their own password already
        from .logins import email_first_login
        raw = reset_password(acc)
        return email_first_login(acc, raw, user)
    except Exception:  # pragma: no cover - the client still goes live; the Super Admin can reset later
        logging.getLogger(__name__).exception("client portal welcome email failed")
        return None


def set_password(acc, raw):
    acc.user.set_password(raw)
    acc.user.save(update_fields=["password"])
    ClientAccount.objects.filter(pk=acc.pk).update(must_change_password=False)
    acc.must_change_password = False


# ---------------------------------------------------------------------------
# what the client sees
# ---------------------------------------------------------------------------

STATUS_FOR_CLIENT = {
    ClientJob.NEW: ("Payment being checked", "hourglass_top", "amber"),
    ClientJob.REJECTED: ("Payment needs attention — please call us", "error", "red"),
    ClientJob.APPROVED: ("Payment received — installation being planned", "task_alt", "blue"),
    ClientJob.FORWARDED: ("Installation being arranged", "construction", "blue"),
    ClientJob.INSTALLATION: ("Installation in progress", "construction", "blue"),
    ClientJob.PHOTOS: ("Installation done — final checks", "fact_check", "blue"),
    ClientJob.WAITING: ("Connecting your cameras to our control room", "hourglass_top", "amber"),
    ClientJob.LIVE: ("Live — your cameras are being watched", "videocam", "green"),
}


def client_view(acc, now=None):
    now = now or timezone.now()
    night = SH.shift_date_for(now)
    rows = []
    for job in acc.jobs():
        sub = job.subscription
        watchers = list(ObserverAssignment.objects.filter(job=job).select_related("observer"))
        msgs = list(job.client_messages.select_related("observer").order_by("-sent_at")[:40])
        tonight = [m for m in msgs if m.shift_date == night]
        from .purchase import site_area
        from .stock import asset_key, kit_label
        key = asset_key(sub)
        renewal = job.renewal(timezone.localdate(now))
        if renewal:
            # the countdown runs to the start of the due day (India time)
            renewal["at"] = timezone.make_aware(datetime.datetime.combine(renewal["due"], datetime.time.min)).isoformat()
        rows.append({"system": kit_label(key) if key else sub.asset_type, "area": site_area(sub),
                     "renewal": renewal, "months": job.plan_months,
                     "job": job, "s": sub, "status": STATUS_FOR_CLIENT.get(job.status, (job.get_status_display(),
                                                                                         "info", "slate")),
                     "watchers": watchers, "tonight": tonight, "earlier": [m for m in msgs if m.shift_date != night][:15],
                     "latest": msgs[0] if msgs else None})
    return {"rows": rows, "night": night, "in_shift": SH.current_slot(now) is not None}


def mark_seen(acc):
    ids = [j.pk for j in acc.jobs()]
    ClientMessage.objects.filter(job_id__in=ids, seen_at__isnull=True).update(seen_at=timezone.now())
    ClientAccount.objects.filter(pk=acc.pk).update(last_seen=timezone.now())


# ---------------------------------------------------------------------------
# observers send messages
# ---------------------------------------------------------------------------

def my_clients(member, now=None):
    """Live clients this observer watches now (own + covering), with tonight's message count."""
    from .cover import covering_now

    now = now or timezone.now()
    night = SH.shift_date_for(now)
    owners = [(member, None)] + [(c.observer, c.observer) for c in covering_now(member, now)]
    out, seen = [], set()
    for owner, covering in owners:
        for a in (ObserverAssignment.objects.filter(observer=owner, job__status=ClientJob.LIVE)
                  .select_related("job__subscription")):
            if a.job_id in seen:
                continue
            seen.add(a.job_id)
            sent = list(ClientMessage.objects.filter(job=a.job, shift_date=night).order_by("-sent_at"))
            last = sent[0].sent_at if sent else None
            wait = (last + datetime.timedelta(minutes=MIN_GAP_MINUTES) - now) if last else None
            out.append({"job": a.job, "cameras": a.cameras, "covering": covering, "sent": len(sent),
                        "need": max(0, CLIENT_MESSAGES_PER_NIGHT - len(sent)), "last": last,
                        "wait_min": int(wait.total_seconds() // 60) + 1 if wait and wait.total_seconds() > 0 else 0})
    return out


def send(member, job_ids, text="", now=None):
    """Sends the message to these clients (only ones the observer watches now). Returns (sent, skipped)."""
    now = now or timezone.now()
    if SH.current_slot(now) is None:
        raise PortalError("Messages to clients are sent during the night shift, 10:30 PM – 6:30 AM.")
    text = " ".join((text or "").split())[:300] or CLIENT_MESSAGE_DEFAULT
    mine = {r["job"].pk: r for r in my_clients(member, now)}
    wanted = [int(j) for j in job_ids if str(j).isdigit() and int(j) in mine]
    if not wanted:
        raise PortalError("Choose at least one of your clients.")
    night = SH.shift_date_for(now)
    sent, skipped = [], []
    for jid in wanted:
        r = mine[jid]
        if r["wait_min"]:
            skipped.append("%s (wait %d min)" % (r["job"].subscription.name, r["wait_min"]))
            continue
        ClientMessage.objects.create(job=r["job"], observer=member, shift_date=night, text=text, sent_at=now,
                                     covering_for=r["covering"])
        sent.append(r["job"].subscription.name)
    return sent, skipped


def night_messages(night):
    """For the Manager's report: per live client, how many messages it got that night (and from whom)."""
    rows = []
    for job in ClientJob.objects.filter(status=ClientJob.LIVE).select_related("subscription"):
        msgs = list(job.client_messages.filter(shift_date=night).select_related("observer").order_by("sent_at"))
        rows.append({"job": job, "msgs": msgs, "short": len(msgs) < CLIENT_MESSAGES_PER_NIGHT})
    rows.sort(key=lambda r: (not r["short"], r["job"].subscription.name.lower()))
    return rows
