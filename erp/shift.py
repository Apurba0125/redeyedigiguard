"""
CCTV Observer night shift, 10:30 PM - 6:30 AM: one check every hour (8 checks).

Each check = a photo of the observer + a photo of the cameras on their screen + a remark ("All okay").
Time is kept by the server, never by the phone:
- a check can only be sent during its own hour (10:30-11:30, 11:30-12:30 ... 5:30-6:30), once;
- in the first 15 minutes of the hour it is "on time", later in the hour "late";
- an hour that passes without a check is "missed";
- a photo whose own date (from the camera) is more than 30 minutes away from now is refused, so an old
  photo from the gallery cannot be used.
Not okay -> the Manager gets a "Shift alert" at once.
"""
import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import services, workflow
from .models import SHIFT_ON_TIME_MINUTES, SHIFT_SLOTS, SHIFT_START, ClientJob, ObserverAssignment, ShiftCheck

PHOTO_MAX_AGE_MINUTES = 30


class ShiftError(ValueError):
    """Shown to the observer; nothing was saved."""


def _aware(day, t):
    return timezone.make_aware(datetime.datetime.combine(day, t))


def slot_starts(shift_date):
    first = _aware(shift_date, SHIFT_START)
    return [first + datetime.timedelta(hours=i) for i in range(SHIFT_SLOTS)]


def shift_end(shift_date):
    return slot_starts(shift_date)[-1] + datetime.timedelta(hours=1)


def shift_date_for(now=None):
    """The night a moment belongs to: after 10:30 PM -> today; before 6:30 AM -> yesterday;
    during the day -> tonight (the coming shift)."""
    local = timezone.localtime(now or timezone.now())
    yesterday = local.date() - datetime.timedelta(days=1)
    if local < shift_end(yesterday):
        return yesterday
    return local.date()


def current_slot(now=None):
    """(shift_date, slot no., slot start) if a check is due right now, else None."""
    now = now or timezone.now()
    day = shift_date_for(now)
    for i, start in enumerate(slot_starts(day)):
        if start <= now < start + datetime.timedelta(hours=1):
            return day, i, start
    return None


def label(start):
    local = timezone.localtime(start)
    end = local + datetime.timedelta(hours=1)
    return "%s – %s" % (local.strftime("%I:%M %p").lstrip("0"), end.strftime("%I:%M %p").lstrip("0"))


def night_slots(checks, shift_date, now=None, covers=None, member_id=None):
    """One row per hour: {slot, start, label, check, state, cover, covering} — state: on_time / late / now /
    missed / upcoming / covered (the observer is off duty and another observer covers the hour)."""
    from .cover import covering_slot, slot_cover

    now = now or timezone.now()
    covers = covers or []
    by_slot = {c.slot: c for c in checks}
    rows = []
    for i, start in enumerate(slot_starts(shift_date)):
        c = by_slot.get(i)
        end = start + datetime.timedelta(hours=1)
        off = slot_cover(covers, member_id, start) if member_id else None
        if c is not None:
            state = "on_time" if c.on_time else "late"
        elif off is not None:
            state = "covered"
        elif start <= now < end:
            state = "now"
        elif now >= end:
            state = "missed"
        else:
            state = "upcoming"
        rows.append({"slot": i, "start": start, "end": end, "label": label(start), "check": c, "state": state,
                     "deadline": start + datetime.timedelta(minutes=SHIFT_ON_TIME_MINUTES), "cover": off,
                     "covering": covering_slot(covers, member_id, start) if member_id else []})
    return rows


def watching(member, at=None, with_jobs=False):
    """What the observer watches now: [{client, cameras}] (live clients only), plus the cameras of any
    observer they are covering for at that moment. Plain data (it is saved with each check); with_jobs adds
    each row's ClientJob for the observer's page."""
    from .cover import covering_now

    def rows(m, note=""):
        qs = (ObserverAssignment.objects.filter(observer=m, job__status=ClientJob.LIVE)
              .select_related("job__subscription").order_by("assigned_at"))
        return [dict({"client": a.job.subscription.name, "cameras": a.cameras},
                     **({"for": note} if note else {}), **({"job": a.job} if with_jobs else {}))
                for a in qs]
    out = rows(member)
    for c in covering_now(member, at):
        out += rows(c.observer, c.observer.full_name)
    return out


# ---------------------------------------------------------------------------
# photo checks
# ---------------------------------------------------------------------------

def photo_taken_at(upload):
    """The time the camera wrote into the photo (EXIF), as an aware local datetime, or None."""
    from PIL import Image

    try:
        upload.seek(0)
        with Image.open(upload) as img:
            exif = img.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal, else DateTime
        upload.seek(0)
        if not raw:
            return None
        taken = datetime.datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
        return timezone.make_aware(taken)
    except Exception:
        try:
            upload.seek(0)
        except Exception:
            pass
        return None


def _fresh(upload, what, now):
    taken = photo_taken_at(upload)
    if taken is not None and abs((now - taken).total_seconds()) > PHOTO_MAX_AGE_MINUTES * 60:
        raise ShiftError("The %s was taken at %s, not now. Take a new photo with the camera." % (
            what, timezone.localtime(taken).strftime("%d %b, %I:%M %p")))


# ---------------------------------------------------------------------------
# sending a check
# ---------------------------------------------------------------------------

def next_check_text(now=None):
    now = now or timezone.now()
    day = shift_date_for(now)
    for start in slot_starts(day):
        if start > now:
            return label(start)
    return label(slot_starts(day + datetime.timedelta(days=1))[0])


def submit(member, selfie, screen, all_okay=True, remarks="", now=None, ip=None, user_agent=""):
    now = now or timezone.now()
    cur = current_slot(now)
    if cur is None:
        raise ShiftError("Checks are sent only during the night shift, 10:30 PM – 6:30 AM. Next check: %s."
                         % next_check_text(now))
    day, slot, start = cur
    if ShiftCheck.objects.filter(observer=member, shift_date=day, slot=slot).exists():
        raise ShiftError("You already sent the check for %s. The next one opens at %s." % (
            label(start), timezone.localtime(start + datetime.timedelta(hours=1)).strftime("%I:%M %p").lstrip("0")))
    if selfie is None:
        raise ShiftError("Take your photo (front camera).")
    if screen is None:
        raise ShiftError("Take a photo of the camera screen you are watching.")
    remarks = " ".join((remarks or "").split())[:300]
    if not all_okay and not remarks:
        raise ShiftError("Write what is wrong in the remarks.")
    _fresh(selfie, "photo of you", now)
    _fresh(screen, "photo of the cameras", now)
    try:
        selfie_jpg, screen_jpg = services.process_photo(selfie), services.process_photo(screen)
    except services.PhotoError as e:
        raise ShiftError(str(e).replace("shop / property", "screen"))
    minutes = int((now - start).total_seconds() // 60)
    check = ShiftCheck(observer=member, shift_date=day, slot=slot, slot_start=start, submitted_at=now,
                       on_time=minutes < SHIFT_ON_TIME_MINUTES, all_okay=bool(all_okay),
                       remarks=remarks or "All okay", cameras=watching(member, now), created_ip=ip,
                       user_agent=(user_agent or "")[:200])
    check.selfie.save("selfie.jpg", selfie_jpg, save=False)
    check.screen.save("screen.jpg", screen_jpg, save=False)
    try:
        with transaction.atomic():
            check.save()
    except IntegrityError:  # sent twice at the same moment (double tap)
        check.selfie.delete(save=False)
        check.screen.delete(save=False)
        raise ShiftError("You already sent the check for %s." % label(start))
    if not check.all_okay:
        from django.urls import reverse
        workflow.notify(reviewers(), "Shift alert: %s at %s — %s" % (member.full_name, label(start), check.remarks),
                        reverse("erp:shift_report") + "?date=%s" % day.isoformat())
    return check


def reviewers():
    from django.contrib.auth import get_user_model

    users = workflow.users_with("review_shift_checks")
    return users + [u for u in get_user_model().objects.filter(is_superuser=True, is_active=True) if u not in users]


# ---------------------------------------------------------------------------
# the Manager's night report
# ---------------------------------------------------------------------------

def report(shift_date, now=None, observer_id=None):
    now = now or timezone.now()
    from .cover import night_covers

    checks = list(ShiftCheck.objects.filter(shift_date=shift_date).select_related("observer"))
    covers = night_covers(shift_date)
    members = {m.pk: m for m in workflow.observers()}
    for c in checks:  # include observers who sent checks but have left since
        members.setdefault(c.observer_id, c.observer)
    rows = []
    for m in sorted(members.values(), key=lambda x: x.full_name.lower()):
        if observer_id and m.pk != observer_id:
            continue
        slots = night_slots([c for c in checks if c.observer_id == m.pk], shift_date, now, covers, m.pk)
        count = {k: sum(1 for s in slots if s["state"] == k)
                 for k in ("on_time", "late", "missed", "now", "upcoming", "covered")}
        rows.append({"m": m, "slots": slots, "count": count,
                     "issues": [s["check"] for s in slots if s["check"] and not s["check"].all_okay]})
    totals = {k: sum(r["count"][k] for r in rows) for k in ("on_time", "late", "missed", "covered")}
    totals["issues"] = sum(len(r["issues"]) for r in rows)
    return {"rows": rows, "totals": totals, "headers": [label(s) for s in slot_starts(shift_date)], "covers": covers}


def last_night_missed():
    """For the Manager's dashboard: hours missed on the latest finished (or running) night."""
    day = shift_date_for()
    rep = report(day)
    if not any(r["count"]["on_time"] + r["count"]["late"] + r["count"]["missed"] for r in rep["rows"]):
        rep = report(day - datetime.timedelta(days=1))  # tonight not started yet: show last night
        day = day - datetime.timedelta(days=1)
    return day, rep["totals"]["missed"], rep["totals"]["issues"]
