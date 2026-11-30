"""
Duty cover for CCTV Observers — one form for both cases:
- Leave / holiday: whole nights (10:30 PM - 6:30 AM) from one night to another;
- Short time: part of one night's shift (e.g. 1:30 AM - 3:30 AM).
Another observer or a standby observer covers. For those hours the cover does the same duties: the hourly
night-shift checks and the absent observer's cameras. The night report shows the hours as "covered by …".
Seen and managed by the System Admin, Technical Head, Manager and Super Admin (and the admin panel).
"""
import datetime

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import access, workflow
from .models import SHIFT_START, DutyCover, StaffMember
from .shift import shift_end, slot_starts

MAX_LEAVE_NIGHTS = 31
BACKDATE_DAYS = 3


class CoverError(ValueError):
    """Shown to the user; nothing was saved."""


def can_manage(user):
    """System Admin, Technical Head, Manager (view_clients / review_shift_checks) and the Super Admin."""
    return access.is_super_admin(user) or access.can(user, "view_clients") or access.can(user, "review_shift_checks")


def observers():
    return workflow.observers()


def active():
    return DutyCover.objects.filter(cancelled_at__isnull=True)


def overlapping(start, end):
    return active().filter(start__lt=end, end__gt=start)


def _time(raw, label):
    try:
        return datetime.time.fromisoformat((raw or "").strip()[:5])
    except ValueError:
        raise CoverError("Enter the %s time." % label)


def short_window(night, t_from, t_to):
    """Times inside one night's shift -> aware datetimes (after midnight = the next calendar day)."""
    def at(t):
        day = night if t >= SHIFT_START else night + datetime.timedelta(days=1)
        return timezone.make_aware(datetime.datetime.combine(day, t))
    start, end = at(t_from), at(t_to)
    first, last = slot_starts(night)[0], shift_end(night)
    if not (first <= start < last) or not (first < end <= last):
        raise CoverError("A short time must be inside the night shift, 10:30 PM – 6:30 AM.")
    if end <= start:
        raise CoverError("'Back at' must be after 'Off from'.")
    return start, end


def window(kind, data):
    if kind == DutyCover.LEAVE:
        d_from, d_to = data.get("date_from"), data.get("date_to") or data.get("date_from")
        if not d_from:
            raise CoverError("Choose the first night of the leave.")
        if d_to < d_from:
            raise CoverError("The last night cannot be before the first night.")
        if (d_to - d_from).days + 1 > MAX_LEAVE_NIGHTS:
            raise CoverError("At most %d nights in one form." % MAX_LEAVE_NIGHTS)
        return slot_starts(d_from)[0], shift_end(d_to)
    if kind == DutyCover.SHORT:
        if not data.get("night"):
            raise CoverError("Choose the night of the short time.")
        return short_window(data["night"], _time(data.get("time_from"), "'off from'"),
                            _time(data.get("time_to"), "'back at'"))
    raise CoverError("Choose leave or short time.")


def check(observer, cover_by, kind, data, reason):
    """Validates the form; returns (start, end, reason) or raises CoverError."""
    obs = {m.pk: m for m in observers()}
    if observer is None or observer.pk not in obs:
        raise CoverError("Choose the CCTV Observer who is going off duty.")
    if cover_by is None or cover_by.pk not in obs:
        raise CoverError("Choose an active CCTV Observer / standby observer to cover.")
    if cover_by.pk == observer.pk:
        raise CoverError("The cover must be a different observer.")
    reason = " ".join((reason or "").split())[:300]
    if not reason:
        raise CoverError("Write the reason (e.g. sick leave, family function, doctor's visit).")
    start, end = window(kind, data)
    if end <= timezone.now() - datetime.timedelta(days=BACKDATE_DAYS):
        raise CoverError("This is more than %d days ago." % BACKDATE_DAYS)
    clash = overlapping(start, end)
    if clash.filter(observer=observer).exists():
        raise CoverError("%s is already off duty during part of this time." % observer.full_name)
    if clash.filter(observer=cover_by).exists():
        raise CoverError("%s is off duty during part of this time and cannot cover." % cover_by.full_name)
    if clash.filter(cover_by=observer).exists():
        raise CoverError("%s is covering for someone else during this time." % observer.full_name)
    return start, end, reason


@transaction.atomic
def create(observer, cover_by, kind, data, user, reason):
    if observer is not None and cover_by is not None:  # one cover at a time for these two observers
        list(StaffMember.objects.select_for_update().filter(pk__in=[observer.pk, cover_by.pk]))
    start, end, reason = check(observer, cover_by, kind, data, reason)
    c = DutyCover.objects.create(observer=observer, cover_by=cover_by, kind=kind, start=start, end=end,
                                 reason=reason, created_by=user)
    link = reverse("erp:cover_list")
    workflow.notify([cover_by.user], "You cover %s: %s — do the hourly checks and watch their cameras too." % (
        observer.full_name, c.when_text), reverse("erp:shift_my"))
    workflow.notify(reviewers(), "Duty cover: %s off (%s, %s), covered by %s." % (
        observer.full_name, c.get_kind_display().split(" —")[0], c.when_text, cover_by.full_name), link)
    return c


@transaction.atomic
def cancel(cover_pk, user, note=""):
    c = DutyCover.objects.select_for_update().select_related("observer", "cover_by").get(pk=cover_pk)
    if c.cancelled_at:
        raise CoverError("Already cancelled.")
    c.cancelled_at, c.cancelled_by, c.cancel_note = timezone.now(), user, (note or "").strip()[:300]
    c.save()
    workflow.notify([c.cover_by.user, c.observer.user], "Duty cover: cancelled — %s off (%s), cover %s." % (
        c.observer.full_name, c.when_text, c.cover_by.full_name), reverse("erp:cover_list"))
    return c


def reviewers():
    users = []
    for cap in ("view_clients", "review_shift_checks"):
        users += [u for u in workflow.users_with(cap) if u not in users]
    users += [u for u in get_user_model().objects.filter(is_superuser=True, is_active=True) if u not in users]
    return users


def for_member(member):
    return DutyCover.objects.filter(Q(observer=member) | Q(cover_by=member))


def night_covers(night):
    """Active covers touching this night's shift."""
    first, last = slot_starts(night)[0], shift_end(night)
    return list(overlapping(first, last).select_related("observer", "cover_by"))


def covering_now(member, at=None):
    at = at or timezone.now()
    return list(active().filter(cover_by=member, start__lte=at, end__gt=at).select_related("observer"))


def slot_cover(covers, observer_id, start):
    """The cover in force for this observer's hour (the hour overlaps the time off), or None."""
    end = start + datetime.timedelta(hours=1)
    for c in covers:
        if c.observer_id == observer_id and c.start < end and c.end > start:
            return c
    return None


def covering_slot(covers, member_id, start):
    end = start + datetime.timedelta(hours=1)
    return [c for c in covers if c.cover_by_id == member_id and c.start < end and c.end > start]
