"""Night-shift checks: the CCTV Observer's hourly form, the Manager's / Super Admin's night report, photos."""
import csv
import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import access, shift as SH
from .models import CLIENT_MESSAGE_DEFAULT, CLIENT_MESSAGES_PER_NIGHT, SHIFT_ON_TIME_MINUTES, ShiftCheck
from .views import _ctx
from website.security import client_ip, csv_writer


def can_review(user):
    return access.is_super_admin(user) or access.can(user, "review_shift_checks")


@never_cache
@access.require("observe_cameras")
@require_http_methods(["GET", "POST"])
def shift_my(request):
    member = access.staff_of(request.user)
    if member is None:  # the Super Admin has no observer login: show the report instead
        return redirect("erp:shift_report")
    now = timezone.now()
    if request.method == "POST":
        try:
            check = SH.submit(member, request.FILES.get("selfie"), request.FILES.get("screen"),
                              all_okay=request.POST.get("status", "ok") == "ok", remarks=request.POST.get("remarks", ""),
                              ip=client_ip(request),
                              user_agent=request.META.get("HTTP_USER_AGENT", ""))
            messages.success(request, "Check for %s saved at %s%s." % (
                check.slot_label, timezone.localtime(check.submitted_at).strftime("%I:%M %p").lstrip("0"),
                "" if check.on_time else " (late — after the first %d minutes)" % SHIFT_ON_TIME_MINUTES))
            if not check.all_okay:
                messages.warning(request, "The Manager has been alerted.")
        except SH.ShiftError as e:
            messages.error(request, str(e))
        return redirect("erp:shift_my")
    day = SH.shift_date_for(now)
    cur = SH.current_slot(now)
    from .client_portal import my_clients
    from .cover import for_member, night_covers
    covers = night_covers(day)
    slots = SH.night_slots(ShiftCheck.objects.filter(observer=member, shift_date=day), day, now, covers, member.pk)
    due = None
    if cur is not None:
        due = next(s for s in slots if s["slot"] == cur[1])
    past = []
    for i in range(1, 8):
        d = day - datetime.timedelta(days=i)
        n = ShiftCheck.objects.filter(observer=member, shift_date=d)
        past.append({"date": d, "done": n.count(), "late": n.filter(on_time=False).count(),
                     "issues": n.filter(all_okay=False).count()})
    watching, clients = SH.watching(member, now, with_jobs=True), my_clients(member, now)
    # one details card per client (the Subscription form without payments), opened with one click
    cards = {}
    for job in [w["job"] for w in watching] + [c["job"] for c in clients]:
        cards.setdefault(job.pk, job)
    return render(request, "erp/shift_my.html", _ctx(
        request, day=day, slots=slots, due=due, now=now, watching=watching, past=past,
        my_covers=[c for c in covers if member.pk in (c.observer_id, c.cover_by_id)],
        my_clients=clients, client_cards=list(cards.values()),
        per_night=CLIENT_MESSAGES_PER_NIGHT, default_text=CLIENT_MESSAGE_DEFAULT,
        upcoming_covers=for_member(member).filter(cancelled_at__isnull=True, end__gt=now)
        .select_related("observer", "cover_by").order_by("start")[:6],
        next_check=SH.next_check_text(now), on_time_minutes=SHIFT_ON_TIME_MINUTES,
        closes_at=(due["end"] if due else None)))


@never_cache
@access.portal_login_required
def shift_report(request):
    if not can_review(request.user):
        raise PermissionDenied("Your role cannot open the night-shift checks.")
    now = timezone.now()
    try:
        day = datetime.date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        day = SH.shift_date_for(now)
        if now < SH.slot_starts(day)[0]:  # daytime: show last night
            day -= datetime.timedelta(days=1)
    obs = request.GET.get("observer", "")
    rep = SH.report(day, now, int(obs) if obs.isdigit() else None)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="night-shift-%s.csv"' % day.isoformat()
        resp.write("﻿")
        w = csv_writer(resp)
        w.writerow(["Night of", "Observer", "Code", "Hour", "Status", "Submitted at", "Minutes after start",
                    "All okay", "Remarks", "Cameras watched"])
        for r in rep["rows"]:
            for s in r["slots"]:
                c = s["check"]
                w.writerow([day.isoformat(), r["m"].full_name, r["m"].code, s["label"], s["state"].replace("_", " "),
                            timezone.localtime(c.submitted_at).strftime("%d-%m-%Y %H:%M:%S") if c else "",
                            c.minutes_after if c else "", ("Yes" if c.all_okay else "No") if c else "",
                            c.remarks if c else "",
                            "; ".join("%s (%d)" % (x["client"], x["cameras"]) for x in c.cameras) if c else ""])
        return resp
    from . import workflow
    from .client_portal import night_messages
    return render(request, "erp/shift_report.html", _ctx(
        request, day=day, rep=rep, observer=obs, observers=workflow.observers(),
        prev=day - datetime.timedelta(days=1), next=day + datetime.timedelta(days=1),
        is_future=day >= SH.shift_date_for(now), on_time_minutes=SHIFT_ON_TIME_MINUTES,
        client_msgs=night_messages(day), per_night=CLIENT_MESSAGES_PER_NIGHT))


@never_cache
@access.portal_login_required
def shift_photo(request, pk, which):
    check = get_object_or_404(ShiftCheck.objects.select_related("observer"), pk=pk)
    member = access.staff_of(request.user)
    if not (can_review(request.user) or (member and check.observer_id == member.pk)):
        raise Http404
    f = {"selfie": check.selfie, "screen": check.screen}.get(which)
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    resp = FileResponse(fh, content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------------------
# Messages to the client portal ("All okay, we are watching") and client portal logins
# ---------------------------------------------------------------------------

@access.require("observe_cameras")
@require_http_methods(["POST"])
def client_message(request):
    from . import client_portal as CP

    member = access.staff_of(request.user)
    if member is None:
        raise PermissionDenied
    ids = request.POST.getlist("job")
    if request.POST.get("all") == "1":
        ids = [r["job"].pk for r in CP.my_clients(member)]
    try:
        sent, skipped = CP.send(member, ids, request.POST.get("text", ""))
        if sent:
            messages.success(request, "Message sent to: %s." % ", ".join(sent))
        if skipped:
            messages.warning(request, "Not sent (one message per client per hour): %s." % ", ".join(skipped))
    except CP.PortalError as e:
        messages.error(request, str(e))
    return redirect(reverse("erp:shift_my") + "#clients")


@access.portal_login_required
@require_http_methods(["POST"])
def client_portal_action(request, pk, action):
    """Super Admin: give a client a new one-time first password (they set their own at the next login)."""
    from . import client_portal as CP

    if not access.is_super_admin(request.user):
        raise PermissionDenied("Only the Super Admin can reset a password.")
    job = access.client_jobs_for(request.user).filter(pk=pk).select_related("subscription").first()
    if job is None:
        raise Http404
    acc = CP.ensure_account(job.subscription.phone)
    if acc is None:
        messages.error(request, "The Subscription form's mobile number is not a valid Indian mobile number.")
    elif action == "reset":
        from .logins import reset_password
        raw, sent = reset_password(acc, request.user)
        from django.utils.html import format_html

        from .views import first_pw_note
        messages.success(request, format_html("Client portal password for {} reset. {}", acc.mobile,
                                              first_pw_note(raw, sent)))
    else:
        raise Http404
    return redirect(reverse("erp:client_detail", args=[job.pk]) + "#portal")
