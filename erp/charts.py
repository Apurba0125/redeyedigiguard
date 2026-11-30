"""Dashboard charts (data only; erp/static/erp/charts.js draws them).

Days and months are counted in Kolkata time in Python, not with database date functions
(those need MySQL time-zone tables and silently return nothing without them)."""
import datetime
from collections import Counter

from django.conf import settings
from django.db.models import Count
from django.utils import timezone

from website.models import Subscription

from .models import (
    OBSERVER_CAMERA_LIMIT, HIRING_ALERT_AT, ClientJob, FieldVisit, ObserverAssignment, StaffMember,
)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _start(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def _daily(datetimes, days):
    today = timezone.localdate()
    first = today - datetime.timedelta(days=days - 1)
    counts = Counter(timezone.localtime(dt).date() for dt in datetimes)
    out = []
    for i in range(days):
        d = first + datetime.timedelta(days=i)
        out.append({"label": f"{d.day} {MONTHS[d.month - 1]}", "short": str(d.day), "value": counts.get(d, 0)})
    return out, _start(first)


def new_clients(days=30):
    first = _start(timezone.localdate() - datetime.timedelta(days=days - 1))
    rows, _ = _daily(Subscription.objects.filter(created_at__gte=first).values_list("created_at", flat=True), days)
    return {"id": "new-clients", "kind": "col", "title": "New clients", "subtitle": "Subscription forms, last %d days" % days,
            "unit": "clients", "total": sum(r["value"] for r in rows), "data": rows}


def approved_revenue(months=6):
    today = timezone.localdate()
    keys = []
    y, m = today.year, today.month
    for _ in range(months):
        keys.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    keys.reverse()
    first = _start(datetime.date(keys[0][0], keys[0][1], 1))
    sums = Counter()
    jobs = (ClientJob.objects.filter(payment_checked_at__gte=first).exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED])
            .values_list("payment_checked_at", "subscription__amount", "subscription__asset_amount"))
    for at, amount, asset in jobs:
        local = timezone.localtime(at)
        sums[(local.year, local.month)] += (amount or 0) + (asset or 0)
    rows = [{"label": f"{MONTHS[m - 1]} {y}", "short": MONTHS[m - 1], "value": sums.get((y, m), 0)} for y, m in keys]
    return {"id": "revenue", "kind": "col", "title": "Monthly turnover",
            "subtitle": "Approved payments (subscription + asset), last %d months" % months, "total_label": "in %d months" % months,
            "unit": "₹", "money": True, "total": sum(r["value"] for r in rows), "data": rows}


def _last_months(months):
    today = timezone.localdate()
    keys, y, m = [], today.year, today.month
    for _ in range(months):
        keys.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    keys.reverse()
    return keys, _start(datetime.date(keys[0][0], keys[0][1], 1))


def visits_vs_paid(member=None, months=6):
    """Per month: shops / properties visited vs clients whose payment Accounts approved."""
    keys, first = _last_months(months)
    visits = FieldVisit.objects.filter(visited_at__gte=first)
    paid = ClientJob.objects.filter(payment_checked_at__gte=first).exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED])
    if member is not None:
        visits, paid = visits.filter(executive=member), paid.filter(executive=member)
    vc = Counter((lambda t: (t.year, t.month))(timezone.localtime(d)) for d in visits.values_list("visited_at", flat=True))
    pc = Counter((lambda t: (t.year, t.month))(timezone.localtime(d)) for d in paid.values_list("payment_checked_at", flat=True))
    rows = []
    for y, m in keys:
        v, p = vc.get((y, m), 0), pc.get((y, m), 0)
        rows.append({"label": f"{MONTHS[m - 1]} {y}", "short": MONTHS[m - 1], "values": [v, p],
                     "note": ("Conversion %d%%" % round(p * 100 / v)) if v else "No visits"})
    tv, tp = sum(r["values"][0] for r in rows), sum(r["values"][1] for r in rows)
    return {"id": "visits-vs-paid" + ("-me" if member else ""), "kind": "group",
            "title": "Visited vs payment completed" if member is None else "My visits vs my paid clients",
            "subtitle": "Clients per month, last %d months" % months, "unit": "clients",
            "series": [{"name": "Visited", "color": "#257de0"}, {"name": "Payment completed", "color": "#f47230"}],
            "data": rows, "total": tp, "total_label": "paid · %s%% of %d visits" % (round(tp * 100 / tv) if tv else 0, tv)}


def _paid_jobs(since):
    """(local datetime approved, amount) for every client whose payment Accounts approved."""
    jobs = (ClientJob.objects.filter(payment_checked_at__gte=since).exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED])
            .values_list("payment_checked_at", "subscription__amount", "subscription__asset_amount"))
    return [(timezone.localtime(at), (a or 0) + (b or 0)) for at, a, b in jobs]


def sales_closed(months=12):
    keys, first = _last_months(months)
    counts, money = Counter(), Counter()
    for at, amount in _paid_jobs(first):
        counts[(at.year, at.month)] += 1
        money[(at.year, at.month)] += amount
    rows = [{"label": f"{MONTHS[m - 1]} {y}", "short": MONTHS[m - 1], "value": counts.get((y, m), 0),
             "note": "₹" + f"{money.get((y, m), 0):,}"} for y, m in keys]
    return {"id": "sales-closed", "kind": "col", "title": "Sales closed per month",
            "subtitle": "Clients with payment approved, last %d months" % months, "unit": "clients",
            "total": sum(r["value"] for r in rows), "total_label": "in %d months" % months, "data": rows}


def fy_of(d):
    """Indian financial year (April–March) starting year: Nov 2026 -> 2026 (FY 2026-27)."""
    return d.year if d.month >= 4 else d.year - 1


def turnover_by_year(years=3):
    today = timezone.localdate()
    this_fy = fy_of(today)
    first = _start(datetime.date(this_fy - years + 1, 4, 1))
    sums = Counter()
    for at, amount in _paid_jobs(first):
        sums[fy_of(at.date())] += amount
    rows = [{"label": "FY %d-%02d" % (fy, (fy + 1) % 100), "short": "%d-%02d" % (fy, (fy + 1) % 100),
             "value": sums.get(fy, 0), "note": "So far (April to today)" if fy == this_fy else "April–March"}
            for fy in range(this_fy - years + 1, this_fy + 1)]
    return {"id": "turnover", "kind": "col", "title": "Yearly turnover", "money": True, "unit": "₹",
            "subtitle": "Approved payments per financial year (April–March)", "data": rows,
            "total": sums.get(this_fy, 0), "total_label": "this financial year"}


def team_visits(fme_ids, days=14):
    first = _start(timezone.localdate() - datetime.timedelta(days=days - 1))
    rows, _ = _daily(FieldVisit.objects.filter(visited_at__gte=first).values_list("visited_at", flat=True), days)
    target = settings.ERP_DAILY_VISIT_TARGET * len(fme_ids)
    return {"id": "team-visits", "kind": "col", "title": "Field visits per day",
            "subtitle": "All Field Marketing, last %d days" % days, "unit": "visits",
            "total": sum(r["value"] for r in rows), "data": rows,
            "target": target or None, "target_label": "Team target %d" % target}


def my_visits(member, days=14):
    first = _start(timezone.localdate() - datetime.timedelta(days=days - 1))
    rows, _ = _daily(member.visits.filter(visited_at__gte=first).values_list("visited_at", flat=True), days)
    t = settings.ERP_DAILY_VISIT_TARGET
    return {"id": "my-visits", "kind": "col", "title": "My visits per day", "subtitle": "Last %d days" % days,
            "unit": "visits", "total": sum(r["value"] for r in rows), "data": rows, "target": t,
            "target_label": "Target %d" % t}


def pipeline():
    counts = dict(ClientJob.objects.values_list("status").annotate(n=Count("id")))
    labels = {
        ClientJob.NEW: "Payment to check", ClientJob.APPROVED: "Manager to start", ClientJob.FORWARDED: "Material",
        ClientJob.INSTALLATION: "Installation", ClientJob.PHOTOS: "To onboard", ClientJob.WAITING: "Waiting observer",
        ClientJob.LIVE: "Live", ClientJob.REJECTED: "Payment rejected",
    }
    rows = [{"label": labels[k], "value": counts.get(k, 0), "href": "/erp/clients/?status=" + k} for k in labels]
    return {"id": "pipeline", "kind": "hbar", "title": "Client pipeline", "subtitle": "Clients at each step now",
            "unit": "clients", "total": sum(r["value"] for r in rows), "data": rows}


def top_executives(limit=8):
    month = _start(timezone.localdate().replace(day=1))
    rows = list(Subscription.objects.filter(created_at__gte=month).exclude(executive_code="")
                .values("executive_code").annotate(n=Count("id")).order_by("-n", "executive_code")[:limit])
    names = dict(StaffMember.objects.filter(code__in=[r["executive_code"] for r in rows]).values_list("code", "full_name"))
    data = [{"label": names.get(r["executive_code"], r["executive_code"]), "sub": r["executive_code"], "value": r["n"],
             "href": "/erp/sales/" + r["executive_code"] + "/"} for r in rows]
    return {"id": "top-exec", "kind": "hbar", "title": "Top executives this month", "subtitle": "Clients closed",
            "unit": "clients", "total": sum(r["value"] for r in data), "data": data,
            "empty": "No clients closed this month yet."}


def demand_by_type(days=30, limit=8):
    first = _start(timezone.localdate() - datetime.timedelta(days=days - 1))
    rows = list(FieldVisit.objects.filter(visited_at__gte=first).values("property_type").annotate(n=Count("id"))
                .order_by("-n")[:limit])
    data = [{"label": r["property_type"], "value": r["n"]} for r in rows]
    return {"id": "demand", "kind": "hbar", "title": "Where the demand is", "subtitle": "Visits by shop / property type, last %d days" % days,
            "unit": "visits", "total": sum(r["value"] for r in data), "data": data, "empty": "No visits in the last %d days." % days}


def observer_load(observers):
    from django.db.models import Sum
    loads = dict(ObserverAssignment.objects.filter(observer__in=observers, job__status=ClientJob.LIVE)
                 .values_list("observer_id").annotate(n=Sum("cameras")))
    data = [{"label": o.full_name, "sub": o.code, "value": loads.get(o.pk, 0) or 0} for o in observers]
    return {"id": "observer-load", "kind": "hbar", "title": "CCTV Observer load", "subtitle": "Cameras each observer watches",
            "unit": "cameras", "max": OBSERVER_CAMERA_LIMIT, "marks": [
                {"value": HIRING_ALERT_AT, "label": "Hire at %d" % HIRING_ALERT_AT},
                {"value": OBSERVER_CAMERA_LIMIT, "label": "Full %d" % OBSERVER_CAMERA_LIMIT}],
            "total": sum(r["value"] for r in data), "data": data, "empty": "No active CCTV Observers yet."}
