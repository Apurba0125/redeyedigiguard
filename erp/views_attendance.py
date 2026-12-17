"""Attendance: my check-in / check-out, the all-staff table (Super Admin, HR) and the settings (Super Admin)."""
import csv
import datetime
import math

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import access, attendance as AT
from .models import Attendance, AttendanceRule, Role, StaffMember, WorkLocation
from .views import _ctx
from website.security import client_ip, csv_writer


def sees_all(user):
    return access.is_super_admin(user) or access.can(user, "manage_staff")


@never_cache
@access.portal_login_required
@require_http_methods(["GET", "POST"])
def attendance(request):
    member = access.staff_of(request.user)
    if member is None:
        return redirect("erp:attendance_all")
    if request.method == "POST":
        post = request.POST
        try:
            if post.get("do") == "in":
                rec = AT.check_in(member, post.get("lat"), post.get("lng"), post.get("accuracy"),
                                  ip=client_ip(request))
                messages.success(request, "Checked in at %s%s. Your work pages are open." % (
                    timezone.localtime(rec.check_in_at).strftime("%I:%M %p").lstrip("0"),
                    (" — %d min late" % rec.late_minutes) if rec.late_minutes else ""))
                return redirect("erp:dashboard")
            if post.get("do") == "out":
                rec = AT.check_out(member, post.get("lat"), post.get("lng"), post.get("accuracy"))
                messages.success(request, "Checked out at %s. Worked %s today." % (
                    timezone.localtime(rec.check_out_at).strftime("%I:%M %p").lstrip("0"), rec.hours_text))
        except AT.AttendanceError as e:
            messages.error(request, str(e))
        return redirect("erp:attendance")
    ctx = my_context(member)
    today = timezone.localdate()
    month = datetime.date(today.year, today.month, 1)
    recs = list(Attendance.objects.filter(member=member, work_date__gte=month - datetime.timedelta(days=31))
                .select_related("in_location", "out_location").order_by("-work_date"))
    for r in recs:
        r.st = AT.status(r)
    return render(request, "erp/attendance.html", _ctx(
        request, recs=recs, summary=AT.month_summary(member, month), month=month,
        closed=request.GET.get("closed") == "1", **ctx))


def my_context(member, now=None):
    """The check-in card (dashboard and attendance page)."""
    now = now or timezone.now()
    rule = AT.rule_for(member)
    if rule is None:
        return {"att": None}
    day, rec = AT.today_record(member, rule, now)
    start, end = AT.window(rule, day)
    if rec is None and now >= end:  # today's duty is over without a check-in: show the next one
        day = day + datetime.timedelta(days=1)
        start, end = AT.window(rule, day)
    can_out = rec is not None and rec.check_out_at is None
    out_opens = AT.check_out_opens(rec, rule) if can_out else None
    out_wait = max(0, math.ceil((out_opens - now).total_seconds())) if can_out else 0  # seconds until the button works
    return {"att": {"rule": rule, "day": day, "rec": rec, "start": start, "end": end, "now": now,
                    "opens": start - AT.OPENS_BEFORE, "can_in": rec is None and start - AT.OPENS_BEFORE <= now < end,
                    "can_out": can_out, "out_opens": out_opens, "out_wait": out_wait,
                    "places": [p for p in rule.locations.all() if p.is_active]}}


@never_cache
@access.portal_login_required
def attendance_all(request):
    if not sees_all(request.user):
        raise PermissionDenied("Only HR and the Super Admin see everyone's attendance.")
    today = timezone.localdate()
    month_raw = request.GET.get("month", "")
    role = request.GET.get("role", "")
    members = StaffMember.objects.filter(user__is_active=True).select_related("role").order_by("role__order",
                                                                                               "full_name")
    if role.isdigit():
        members = members.filter(role_id=int(role))
    rules = {r.role_id: r for r in AttendanceRule.objects.filter(is_active=True)}
    if month_raw:  # monthly totals per person
        try:
            y, m = (int(x) for x in month_raw.split("-"))
            month = datetime.date(y, m, 1)
        except (ValueError, TypeError):
            month = datetime.date(today.year, today.month, 1)
        rows = [{"m": m, "rule": rules.get(m.role_id), "sum": AT.month_summary(m, month)} for m in members]
        if request.GET.get("export") == "csv":
            resp = HttpResponse(content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = 'attachment; filename="attendance-%s.csv"' % month.strftime("%Y-%m")
            resp.write("﻿")
            w = csv_writer(resp)
            w.writerow(["Month", "Code", "Name", "Role", "Duty hours", "Days present", "Late days", "No check-out",
                        "Hours worked"])
            for r in rows:
                w.writerow([month.strftime("%B %Y"), r["m"].code, r["m"].full_name, r["m"].role.name,
                            r["rule"].hours_text if r["rule"] else "", r["sum"]["days"], r["sum"]["late"],
                            r["sum"]["no_out"], r["sum"]["hours"]])
            return resp
        return render(request, "erp/attendance_all.html", _ctx(
            request, mode="month", month=month, rows=rows, role=role, roles=Role.objects.all(),
            month_value=month.strftime("%Y-%m"), nav_on="erp:attendance_all"))
    try:
        day = datetime.date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        day = today
    recs = {r.member_id: r for r in Attendance.objects.filter(work_date=day).select_related("in_location",
                                                                                           "out_location")}
    rows = []
    for m in members:
        rule = rules.get(m.role_id)
        if rule is None:
            continue
        rec = recs.get(m.pk)
        start, end = AT.window(rule, day)
        if rec:  # HR's check-out form starts with this time: now, for someone who leaves before the duty ends
            rec.out_default = rec.check_out_at or min(rec.duty_end, timezone.now())
        st = AT.status(rec) if rec else (("Not yet", "slate") if timezone.now() < start + datetime.timedelta(
            minutes=rule.grace_minutes) else ("Absent", "red"))
        rows.append({"m": m, "rule": rule, "rec": rec, "st": st})
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="attendance-%s.csv"' % day.isoformat()
        resp.write("﻿")
        w = csv_writer(resp)
        w.writerow(["Date", "Code", "Name", "Role", "Duty", "Status", "Check-in", "Late (min)", "Check-in place",
                    "Check-in map", "Check-out", "Check-out map", "Hours worked"])
        for r in rows:
            rec = r["rec"]
            w.writerow([day.isoformat(), r["m"].code, r["m"].full_name, r["m"].role.name, r["rule"].hours_text,
                        r["st"][0],
                        timezone.localtime(rec.check_in_at).strftime("%d-%m-%Y %H:%M") if rec else "",
                        rec.late_minutes if rec else "", rec.in_location.name if rec and rec.in_location else "",
                        rec.in_map if rec else "",
                        timezone.localtime(rec.check_out_at).strftime("%d-%m-%Y %H:%M") if rec and rec.check_out_at else "",
                        rec.out_map if rec else "",
                        rec.hours_text if rec and rec.check_out_at else ""])
        return resp
    counts = {"present": sum(1 for r in rows if r["rec"]), "late": sum(1 for r in rows if r["rec"] and r["rec"].late_minutes),
              "absent": sum(1 for r in rows if r["st"][0] == "Absent"), "total": len(rows)}
    return render(request, "erp/attendance_all.html", _ctx(
        request, mode="day", day=day, rows=rows, counts=counts, role=role, roles=Role.objects.all(),
        prev=day - datetime.timedelta(days=1), next=day + datetime.timedelta(days=1), today=today,
        month_value=day.strftime("%Y-%m"), nav_on="erp:attendance_all"))


# ---------------------------------------------------------------------------
# Super Admin: working hours per role and the work locations
# ---------------------------------------------------------------------------

class LocationForm(forms.ModelForm):
    class Meta:
        model = WorkLocation
        fields = ["name", "address", "latitude", "longitude", "radius_m", "is_active"]


@never_cache
@access.super_admin_only
@require_http_methods(["GET", "POST"])
def attendance_settings(request):
    loc = None
    if request.GET.get("loc", "").isdigit():
        loc = get_object_or_404(WorkLocation, pk=int(request.GET["loc"]))
    form = LocationForm(request.POST if request.POST.get("form") == "loc" else None, instance=loc)
    if request.method == "POST":
        if request.POST.get("form") == "loc" and form.is_valid():
            form.save()
            messages.success(request, "Work location saved.")
            return redirect("erp:attendance_settings")
        if request.POST.get("form") == "rules":
            error = _save_rules(request.POST)
            if error:
                messages.error(request, error)
            else:
                messages.success(request, "Working hours and check-in places saved.")
            return redirect("erp:attendance_settings")
    for r in Role.objects.all():  # a role made later gets the office hours
        AttendanceRule.objects.get_or_create(role=r)
    rules = list(AttendanceRule.objects.select_related("role").prefetch_related("locations"))
    return render(request, "erp/attendance_settings.html", _ctx(
        request, rules=rules, locations=WorkLocation.objects.all(), form=form, loc=loc, nav_on="erp:attendance_all"))


def _save_rules(post):
    places = {p.pk: p for p in WorkLocation.objects.all()}
    for rule in AttendanceRule.objects.all():
        k = "r%d-" % rule.pk
        if k + "start" not in post:
            continue
        try:
            rule.start_time = datetime.time.fromisoformat(post[k + "start"][:5])
            rule.end_time = datetime.time.fromisoformat(post[k + "end"][:5])
        except ValueError:
            return "Enter both times for %s." % rule.role.name
        if rule.start_time == rule.end_time:
            return "Start and end cannot be the same for %s." % rule.role.name
        grace = post.get(k + "grace", "15").strip()
        if not grace.isdigit() or int(grace) > 180:
            return "Late-after minutes for %s must be 0–180." % rule.role.name
        rule.grace_minutes = int(grace)
        rule.is_active = post.get(k + "active") == "on"
        rule.save()
        rule.locations.set([places[int(x)] for x in post.getlist(k + "loc") if x.isdigit() and int(x) in places])
    return ""


@access.super_admin_only
@require_POST
def location_delete(request, pk):
    loc = get_object_or_404(WorkLocation, pk=pk)
    loc.is_active = False
    loc.save(update_fields=["is_active"])
    messages.success(request, "%s switched off (kept in old attendance records)." % loc.name)
    return redirect("erp:attendance_settings")


@access.portal_login_required
@require_POST
def attendance_fix(request, pk):
    """HR / Super Admin: enter or correct a check-out (forgotten, or closed automatically)."""
    if not sees_all(request.user):
        raise PermissionDenied
    rec = get_object_or_404(Attendance.objects.select_related("member"), pk=pk)
    try:
        when = timezone.make_aware(datetime.datetime.combine(
            datetime.date.fromisoformat(request.POST.get("date", "")),
            datetime.time.fromisoformat(request.POST.get("time", "")[:5])))
        AT.set_check_out(rec, when, request.user, request.POST.get("note", ""))
        messages.success(request, "%s: check-out set to %s — %s worked." % (
            rec.member.full_name, timezone.localtime(when).strftime("%d %b, %I:%M %p"), rec.hours_text))
    except ValueError as e:
        messages.error(request, str(e) if isinstance(e, AT.AttendanceError) else "Enter the date and time.")
    from django.urls import reverse
    return redirect("%s?date=%s" % (reverse("erp:attendance_all"), rec.work_date.isoformat()))
