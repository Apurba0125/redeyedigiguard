"""
Attendance: staff check in and check out with the server's time and their phone's location.

- Working hours per role (AttendanceRule, set by the Super Admin): CCTV Observer 10:30 PM - 6:30 AM, everyone
  else 10:00 AM - 6:00 PM by default. Check-in opens 1 hour before the duty starts and closes when it ends;
  after the start + grace minutes it is late.
- If the role has work locations, check-in and check-out must be within the allowed distance of one of them.
- Check-in must be on time; check-out opens when the duty ends and stays open for 12 hours. Someone who must leave
  earlier is checked out by HR or the Super Admin (Attendance, all staff). Hours worked = check-out - check-in
  (a day without a check-out counts 0 and shows "no check-out").
- Without a check-in (or after checking out) the person can view their pages but not change anything
  (settings.ERP_ATTENDANCE_GATE).
"""
import datetime
import math
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from . import workflow
from .models import Attendance, AttendanceRule, Notification

OPENS_BEFORE = datetime.timedelta(hours=1)
CHECKOUT_UNTIL = datetime.timedelta(hours=12)  # check-out stays open for 12 hours after the duty ends
MAX_ACCURACY_M = 300


class AttendanceError(ValueError):
    """Shown to the user; nothing was saved."""


def rule_for(member):
    if member is None:
        return None
    rule = AttendanceRule.objects.filter(role_id=member.role_id, is_active=True).prefetch_related("locations").first()
    return rule


def window(rule, day):
    start = timezone.make_aware(datetime.datetime.combine(day, rule.start_time))
    end_day = day + datetime.timedelta(days=1) if rule.overnight else day
    return start, timezone.make_aware(datetime.datetime.combine(end_day, rule.end_time))


def work_day(rule, now=None):
    """The duty a check-in now belongs to: the one whose check-in time is open (1 hour before the start until the
    end), else the next one. A night shift after midnight belongs to the evening before."""
    now = now or timezone.now()
    today = timezone.localtime(now).date()
    for d in (today - datetime.timedelta(days=1), today):
        start, end = window(rule, d)
        if start - OPENS_BEFORE <= now < end:
            return d
    return today if now < window(rule, today)[0] else today + datetime.timedelta(days=1)


def open_record(member, now=None):
    """The check-in not yet checked out (still within the check-out time), or None."""
    now = now or timezone.now()
    rec = (Attendance.objects.filter(member=member, check_out_at__isnull=True).order_by("-work_date").first())
    return rec if rec is not None and now <= rec.duty_end + CHECKOUT_UNTIL else None


def check_out_opens(rec, rule):
    """When the employee may check out: the end of the duty (sooner if the Super Admin shortened today's hours)."""
    return min(rec.duty_end, window(rule, rec.work_date)[1])


def today_record(member, rule=None, now=None):
    """(duty day, record) for the card: an open check-in first, else the record of the current / next duty."""
    rule = rule or rule_for(member)
    if rule is None:
        return None, None
    rec = open_record(member, now)
    if rec is not None:
        return rec.work_date, rec
    day = work_day(rule, now)
    return day, Attendance.objects.filter(member=member, work_date=day).first()


def on_duty(member, now=None):
    """True if checked in and not yet checked out (or no attendance rule applies)."""
    if rule_for(member) is None:
        return True
    return open_record(member, now) is not None


def gate_open(user):
    """May this user open their work pages now?"""
    if not getattr(settings, "ERP_ATTENDANCE_GATE", True):
        return True
    if not (user and user.is_authenticated) or user.is_superuser:
        return True
    member = getattr(user, "staff", None) if hasattr(user, "staff") else None
    return member is None or on_duty(member)


# ---------------------------------------------------------------------------
# location
# ---------------------------------------------------------------------------

def distance_m(lat1, lng1, lat2, lng2):
    r = 6371000.0
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp, dl = p2 - p1, math.radians(float(lng2) - float(lng1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(a))))


def _coords(lat, lng, accuracy):
    try:
        lat, lng = Decimal(str(lat)), Decimal(str(lng))
    except Exception:
        raise AttendanceError("Your location is needed. Allow location access and try again.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        raise AttendanceError("Your location is needed. Allow location access and try again.")
    try:
        acc = int(float(accuracy)) if accuracy not in (None, "") else None
    except (TypeError, ValueError):
        acc = None
    if acc is not None and acc > MAX_ACCURACY_M:
        raise AttendanceError("Your location is not accurate enough (±%d m). Turn on GPS, go near a window and try "
                              "again." % acc)
    return lat.quantize(Decimal("0.000001")), lng.quantize(Decimal("0.000001")), acc


def _place(rule, lat, lng):
    """(location, distance) — the nearest allowed place; error if the rule has places and none is near."""
    places = [p for p in rule.locations.all() if p.is_active]
    if not places:
        return None, None
    best = min(((p, distance_m(lat, lng, p.latitude, p.longitude)) for p in places), key=lambda x: x[1])
    if best[1] > best[0].radius_m:
        raise AttendanceError("You are %s from %s (allowed: %d m). Check in at your work place." % (
            ("%.1f km" % (best[1] / 1000.0)) if best[1] >= 1000 else "%d m" % best[1], best[0].name, best[0].radius_m))
    return best


# ---------------------------------------------------------------------------
# check in / out
# ---------------------------------------------------------------------------

def check_in(member, lat, lng, accuracy=None, now=None, ip=None):
    now = now or timezone.now()
    rule = rule_for(member)
    if rule is None:
        raise AttendanceError("No working hours are set for your role. Ask the Super Admin.")
    day = work_day(rule, now)
    start, end = window(rule, day)
    if now < start - OPENS_BEFORE:
        raise AttendanceError("Check-in opens at %s (duty %s)." % (
            timezone.localtime(start - OPENS_BEFORE).strftime("%I:%M %p").lstrip("0"), rule.hours_text))
    if now >= end:
        raise AttendanceError("Today's duty (%s) is over. Check-in is closed." % rule.hours_text)
    if Attendance.objects.filter(member=member, work_date=day).exists():
        raise AttendanceError("You have already checked in for today.")
    lat, lng, acc = _coords(lat, lng, accuracy)
    place, dist = _place(rule, lat, lng)
    late = max(0, int((now - start).total_seconds() // 60))
    late = late if late > rule.grace_minutes else 0
    try:
        with transaction.atomic():
            rec = Attendance.objects.create(member=member, work_date=day, duty_start=start, duty_end=end,
                                            check_in_at=now, in_lat=lat, in_lng=lng, in_accuracy_m=acc,
                                            in_location=place, in_distance_m=dist, late_minutes=late, created_ip=ip)
    except IntegrityError:
        raise AttendanceError("You have already checked in for today.")
    Notification.objects.filter(user=member.user, is_read=False, message__startswith="Check in:").update(is_read=True)
    if late:
        workflow.notify(_hr(member), "Late check-in: %s (%s) at %s — %d min late." % (
            member.full_name, member.role.name, timezone.localtime(now).strftime("%I:%M %p").lstrip("0"), late),
            reverse("erp:attendance_all") + "?date=%s" % day.isoformat())
    return rec


def check_out(member, lat, lng, accuracy=None, now=None):
    now = now or timezone.now()
    rule = rule_for(member)
    day, rec = today_record(member, rule, now)
    if rec is None:
        raise AttendanceError("You have not checked in today.")
    if rec.check_out_at:
        raise AttendanceError("You have already checked out.")
    opens = check_out_opens(rec, rule)
    if now < opens:
        raise AttendanceError("Check-out opens at %s, when your duty ends. To leave earlier, ask HR to check you out."
                              % timezone.localtime(opens).strftime("%I:%M %p").lstrip("0"))
    if now > rec.duty_end + CHECKOUT_UNTIL:
        raise AttendanceError("Check-out for this duty has closed. Ask HR to correct it.")
    lat, lng, acc = _coords(lat, lng, accuracy)
    place, dist = _place(rule, lat, lng)
    rec.check_out_at, rec.out_lat, rec.out_lng, rec.out_accuracy_m = now, lat, lng, acc
    rec.out_location, rec.out_distance_m = place, dist
    # hours = check-out - check-in, so the time after the duty counts too
    rec.worked_minutes = max(0, int((now - rec.check_in_at).total_seconds() // 60))
    rec.early_minutes = 0
    rec.out_source = Attendance.OUT_SELF
    rec.save()
    return rec


def auto_close(rec, user=None):
    """A forgotten check-out: the day is closed at the end of duty (HR can correct the time)."""
    rec.check_out_at = max(rec.duty_end, rec.check_in_at)
    rec.worked_minutes = max(0, int((rec.check_out_at - rec.check_in_at).total_seconds() // 60))
    rec.early_minutes, rec.out_source, rec.out_set_by = 0, Attendance.OUT_AUTO, user
    rec.save()
    return rec


def set_check_out(rec, when, user, note=""):
    """HR / Super Admin enter (or correct) the check-out time of a day."""
    if when <= rec.check_in_at:
        raise AttendanceError("The check-out must be after the check-in (%s)." % timezone.localtime(
            rec.check_in_at).strftime("%d %b, %I:%M %p"))
    if when > rec.check_in_at + datetime.timedelta(hours=24):
        raise AttendanceError("The check-out must be within 24 hours of the check-in.")
    if when > timezone.now():
        raise AttendanceError("The check-out cannot be in the future.")
    rec.check_out_at = when
    rec.worked_minutes = int((when - rec.check_in_at).total_seconds() // 60)
    rec.early_minutes, rec.out_source, rec.out_set_by = 0, Attendance.OUT_HR, user
    if note:
        rec.note = note.strip()[:300]
    rec.save()
    return rec


def _hr(member):
    """HR and the Super Admins (HR's own late check-in goes to the Super Admins only)."""
    from django.contrib.auth import get_user_model
    users = [u for u in workflow.users_with("manage_staff") if u.pk != member.user_id]
    return users + [u for u in get_user_model().objects.filter(is_superuser=True, is_active=True) if u not in users]


def remind(member, now=None):
    """One 'Check in' notification per duty day, when the person opens the portal on duty time without checking in."""
    if not getattr(settings, "ERP_ATTENDANCE_GATE", True):
        return  # the message says "until then your pages are view only" — only true while the gate is on
    now = now or timezone.now()
    rule = rule_for(member)
    if rule is None:
        return
    day, rec = today_record(member, rule, now)
    start, end = window(rule, day)
    if rec is not None or not (start - OPENS_BEFORE <= now < end):
        return
    text = "Check in: your duty is %s. Check in to start work — until then your pages are view only." % rule.hours_text
    since = timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))
    if not Notification.objects.filter(user=member.user, message__startswith="Check in:", created_at__gte=since).exists():
        workflow.notify([member.user], text, reverse("erp:attendance"))


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def status(rec, now=None):
    now = now or timezone.now()
    if rec is None:
        return ("Absent", "red")
    if rec.check_out_at is None:
        return ("On duty", "green") if now < rec.duty_end + CHECKOUT_UNTIL else ("No check-out", "amber")
    if rec.late_minutes:
        return ("Late", "amber")
    return ("Present", "green")


def month_summary(member, month_start):
    nxt = datetime.date(month_start.year + (month_start.month == 12), month_start.month % 12 + 1, 1)
    recs = list(Attendance.objects.filter(member=member, work_date__gte=month_start, work_date__lt=nxt))
    mins = sum(r.worked_minutes for r in recs)
    return {"days": len(recs), "late": sum(1 for r in recs if r.late_minutes), "minutes": mins,
            "hours": "%dh %02dm" % divmod(mins, 60), "no_out": sum(1 for r in recs if not r.check_out_at)}
