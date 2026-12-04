"""
Automatic alerts, run every few minutes (by the server timer `python manage.py erp_alerts`, and also from the
web requests themselves at most once every 5 minutes — so they work even without a timer). Each alert is sent
once (AlertLog).

Night shift (CCTV Observers, 10:30 PM - 6:30 AM):
- 10 minutes into an hour without the hourly check -> "Hourly check due" to the observer;
- an hour ends without a check (and nobody covers it) -> "Shift alert: … missed" to the observer and the managers;
- 4:30 AM: clients with fewer than 3 messages tonight -> "Client messages" reminder to their observer(s);
- 6:30 AM (end of the night): clients that got fewer than 3 -> summary to the managers.
Attendance (everyone):
- duty started + late-after minutes without a check-in -> "Not checked in" to the person; one list to HR;
- 30 minutes after the end of duty, still checked in -> "Check out" reminder;
- check-out time over (12 hours after the duty) -> the day is closed at the end of duty and HR is told
  ("Missing check-out"); HR can correct the time.
Live stream:
- the end of the night (6:30 AM) -> the stream stops by itself; the people who run it are told;
- the picture stops arriving for 3 minutes -> "Live stream: no picture since …" to them.
Renewals (erp/renewals.py → send_reminders, 9 AM - 8 PM):
- each live client is emailed 7, 3 and 1 day(s) before the next payment date, on the day, and 1, 3 and 7 days late,
  with the plan, the amount and the link to pay online (not while a renewal payment waits for Accounts).
"""
import datetime
import logging

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from . import attendance as AT, shift as SH, workflow
from .models import (CLIENT_MESSAGES_PER_NIGHT, AlertLog, Attendance, AttendanceRule, ClientJob, ClientMessage,
                     DutyCover, ObserverAssignment, ShiftCheck, StaffMember)

log = logging.getLogger(__name__)
DUE_AFTER = datetime.timedelta(minutes=10)
LOOK_BACK = datetime.timedelta(hours=3)   # never alert about things older than this (e.g. first run)
OUT_REMIND_AFTER = datetime.timedelta(minutes=30)
TICK_SECONDS = 300


def once(key):
    """True the first time a key is seen (the alert should be sent), False afterwards."""
    try:
        with transaction.atomic():
            AlertLog.objects.create(key=key[:120])
        return True
    except IntegrityError:
        return False


def _t(dt):
    return timezone.localtime(dt).strftime("%I:%M %p").lstrip("0")


def _reviewers():
    return SH.reviewers()


# ---------------------------------------------------------------------------
# night shift
# ---------------------------------------------------------------------------

def night_shift(now):
    """The current night and the night that just ended (its last alerts come after 6:30 AM)."""
    current = SH.shift_date_for(now)
    return sum(_night(n, now) for n in (current - datetime.timedelta(days=1), current))


def _night(night, now):
    sent = 0
    starts = SH.slot_starts(night)
    if now < starts[0] or now > SH.shift_end(night) + LOOK_BACK:
        return 0
    from .cover import night_covers, slot_cover
    covers = night_covers(night)
    report = reverse("erp:shift_report") + "?date=%s" % night.isoformat()
    checks = {(c.observer_id, c.slot) for c in ShiftCheck.objects.filter(shift_date=night)}
    for m in workflow.observers():
        for i, start in enumerate(starts):
            end = start + datetime.timedelta(hours=1)
            if (m.pk, i) in checks or slot_cover(covers, m.pk, start):
                continue
            if start + DUE_AFTER <= now < end and once("due:%d:%s:%d" % (m.pk, night, i)):
                workflow.notify([m.user], "Hourly check due: %s — send your photo, the screen photo and a remark now "
                                          "(on time until %s)." % (SH.label(start), _t(start + datetime.timedelta(minutes=15))),
                                reverse("erp:shift_my"))
                sent += 1
            if end <= now < end + LOOK_BACK and once("miss:%d:%s:%d" % (m.pk, night, i)):
                text = "Shift alert: %s missed the hourly check for %s." % (m.full_name, SH.label(start))
                workflow.notify([m.user], text, reverse("erp:shift_my"))
                workflow.notify(_reviewers(), text, report)
                sent += 1
    sent += client_messages(night, now)
    return sent


def client_messages(night, now):
    sent = 0
    starts = SH.slot_starts(night)
    remind_at, end = starts[6], SH.shift_end(night)  # 4:30 AM reminder, 6:30 AM summary
    if not (remind_at <= now < end + LOOK_BACK):
        return 0
    counts = {}
    for job_id in ClientMessage.objects.filter(shift_date=night).values_list("job_id", flat=True):
        counts[job_id] = counts.get(job_id, 0) + 1
    short = [j for j in ClientJob.objects.filter(status=ClientJob.LIVE).select_related("subscription")
             if counts.get(j.pk, 0) < CLIENT_MESSAGES_PER_NIGHT]
    if not short:
        return 0
    if now < end:  # reminder to each observer for their own clients
        by_obs = {}
        for a in ObserverAssignment.objects.filter(job__in=short).select_related("observer__user", "job__subscription"):
            by_obs.setdefault(a.observer, []).append(a.job)
        for obs, jobs in by_obs.items():
            if once("msgs:%d:%s" % (obs.pk, night)):
                workflow.notify([obs.user], "Client messages: before 6:30 AM send “All okay, we are watching” to: %s." % (
                    ", ".join("%s (%d/%d)" % (j.subscription.name, counts.get(j.pk, 0), CLIENT_MESSAGES_PER_NIGHT)
                              for j in jobs)), reverse("erp:shift_my") + "#clients")
                sent += 1
    elif once("msgs-summary:%s" % night):
        workflow.notify(_reviewers(), "Client messages: %d client(s) got fewer than %d messages last night — %s." % (
            len(short), CLIENT_MESSAGES_PER_NIGHT, ", ".join(j.subscription.name for j in short[:8])
            + (" …" if len(short) > 8 else "")), reverse("erp:shift_report") + "?date=%s" % night.isoformat())
        sent += 1
    return sent


# ---------------------------------------------------------------------------
# attendance
# ---------------------------------------------------------------------------

def _on_leave(member, at):
    return DutyCover.objects.filter(observer=member, cancelled_at__isnull=True, start__lte=at, end__gt=at).exists()


def attendance(now):
    sent = 0
    rules = {r.role_id: r for r in AttendanceRule.objects.filter(is_active=True)}
    missing = {}  # (day, start) -> [names] for HR
    for m in StaffMember.objects.filter(user__is_active=True, login_blocked=False).select_related("user", "role"):
        rule = rules.get(m.role_id)
        if rule is None:
            continue
        day = AT.work_day(rule, now)
        start, end = AT.window(rule, day)
        late_from = start + datetime.timedelta(minutes=rule.grace_minutes)
        if late_from <= now < min(end, late_from + LOOK_BACK) and not _on_leave(m, now) \
                and not Attendance.objects.filter(member=m, work_date=day).exists():
            if once("noin:%d:%s" % (m.pk, day)):
                workflow.notify([m.user], "Not checked in: your duty started at %s. Check in now — until then you "
                                          "can only view, not work." % _t(start), reverse("erp:attendance"))
                sent += 1
            missing.setdefault((day, start), []).append(m)
    for (day, start), members in missing.items():
        if once("noin-hr:%s:%s" % (day, start.strftime("%H%M"))):
            workflow.notify(AT._hr(members[0]) if len(members) == 1 else _hr_all(),
                            "Not checked in: %d staff for the %s duty — %s." % (
                                len(members), _t(start), ", ".join(m.full_name for m in members[:10])
                                + (" …" if len(members) > 10 else "")),
                            reverse("erp:attendance_all") + "?date=%s" % day.isoformat())
            sent += 1
    # still checked in after the duty: reminder, then close at the end of duty
    for rec in Attendance.objects.filter(check_out_at__isnull=True).select_related("member__user", "member__role"):
        if now >= rec.duty_end + AT.CHECKOUT_UNTIL:
            AT.auto_close(rec)
            workflow.notify([rec.member.user] + _hr_all(), "Missing check-out: %s did not check out on %s — the day "
                            "was closed at the end of duty (%s, %s worked). HR can correct the time." % (
                                rec.member.full_name, rec.work_date.strftime("%d %b"), _t(rec.duty_end),
                                rec.hours_text), reverse("erp:attendance_all") + "?date=%s" % rec.work_date.isoformat())
            sent += 1
        elif now >= rec.duty_end + OUT_REMIND_AFTER and once("outremind:%d" % rec.pk):
            workflow.notify([rec.member.user], "Check out: your duty ended at %s. Check out when you leave — your "
                                               "hours are counted until then." % _t(rec.duty_end),
                            reverse("erp:attendance"))
            sent += 1
    return sent


def _hr_all():
    from django.contrib.auth import get_user_model
    users = workflow.users_with("manage_staff")
    return users + [u for u in get_user_model().objects.filter(is_superuser=True, is_active=True) if u not in users]


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------

def run(now=None):
    """All checks; returns how many alerts were sent. Safe to run as often as you like."""
    now = now or timezone.now()
    from .live import auto_stop
    from .renewals import send_reminders
    return night_shift(now) + attendance(now) + auto_stop(now) + send_reminders(now)


def tick():
    """Called from web requests: runs the checks at most once every 5 minutes (per server process)."""
    if not getattr(settings, "ERP_AUTO_ALERTS", True):
        return
    if not cache.add("erp-alerts-tick", 1, TICK_SECONDS):
        return
    try:
        run()
    except Exception:  # an alert must never break a page
        log.exception("Automatic alerts failed")
