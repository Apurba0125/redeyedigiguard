"""Staff portal pages. Every page checks the role's capabilities (erp/access.py)."""
import csv
import datetime
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website import catalog
from website.models import Enquiry, Subscription

from . import access, services
from .forms import LoginForm, NewPasswordForm, RoleForm, StaffForm, VisitForm
from .models import FieldVisit, Role, StaffMember
from website.security import client_ip, csv_writer

PAGE_SIZE = 50
def first_pw_note(raw, emailed_to=""):
    """The message after a login is made or reset. The default first password is never shown on screen."""
    sent = (format_html(" The user ID (mobile number) and password were emailed to {}.", emailed_to) if emailed_to
            else format_html(" <b>No email on file</b> — tell them yourself."))
    if services.is_default_password(raw):
        return format_html("First password: the default password.{} They must choose their own at the first "
                           "login.", sent)
    return format_html("One-time first password: <b>{}</b> — it is not shown again.{} They must choose their own "
                       "at the first login.", raw, sent)


def _ip(request):
    return client_ip(request)


def _refund_todo(user, caps):
    if "approve_refunds" not in caps and "pay_refunds" not in caps:
        return 0
    from .refunds import todo
    return todo(user)


def _renewal_todo(user, caps):
    if "approve_payments" not in caps:
        return 0
    from .renewals import todo
    return todo(user)


def _distributor_todo(user, caps):
    from . import distributors as DS
    return (DS.todo(user) if "manage_distributors" in caps else 0) + (
        DS.sheet_todo(user) if "pay_salary" in caps else 0)


def _day_start(day):
    """Start of a local (Kolkata) day as an aware datetime. Used instead of __date lookups,
    which need MySQL time-zone tables and silently match nothing without them."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def _today_range():
    today = timezone.localdate()
    start = _day_start(today)
    return today, start, start + datetime.timedelta(days=1)


def _ctx(request, **extra):
    caps = access.capabilities(request.user)
    member = access.staff_of(request.user)
    is_super = access.is_super_admin(request.user)
    fme_only = bool(member and "submit_visit" in caps and not access.sees_sales(request.user))
    from .models import Notification
    mine = Notification.objects.filter(user=request.user, is_read=False)
    # Visiting the page a notification points to counts as seeing it (the dashboard and the
    # notifications list don't, so new alerts are not cleared the moment you log in).
    if request.method == "GET" and request.path not in (reverse("erp:dashboard"), reverse("erp:notifications")):
        mine.filter(link=request.path).update(is_read=True)
    unread = mine.count()
    # bell dropdown: unread first, then the latest; plus round count tags per category
    bell_notes = list(Notification.objects.filter(user=request.user).order_by("is_read", "-created_at", "-id")[:6])
    bell_chips = _unread_by_kind(request.user) if unread else []
    from .views_purchase import list_label, sees_bills
    bills = sees_bills(request.user)
    manage = "manage_clients" in caps
    approver = "approve_vendor_technical" in caps or "approve_vendor_system" in caps
    proposals_item = [("erp:proposals", list_label(request.user), "request_quote")]
    # (url name, label, Material icon) per sidebar section; a section shows only if it has items
    groups = [
        ("Overview", [("erp:dashboard", "Dashboard", "space_dashboard"),
                      ("erp:notifications", "Notifications", "notifications")]
         + ([("erp:attendance", "My attendance", "how_to_reg")] if member else [])
         + ([("erp:attendance_all", "Attendance (all staff)", "groups")]
            if is_super or "manage_staff" in caps else [])),
        ("Clients", ([("erp:clients", "Clients", "storefront")] if access.can_open_clients(request.user) else [])
         + ([("erp:executive_sales", "My sales" if fme_only else "Sales by executive", "leaderboard")]
            if access.sees_sales(request.user) or ("submit_visit" in caps and member) else [])
         + ([("erp:observers", "Observer assignments", "videocam")]
            if is_super or "manage_clients" in caps or "view_clients" in caps else
            [("erp:observers", "My cameras", "videocam")] if "observe_cameras" in caps and member else [])
         + ([("erp:shift_my", "Night shift checks", "nights_stay")] if "observe_cameras" in caps and member else [])
         + ([("erp:shift_report", "Night-shift checks", "nights_stay")]
            if is_super or "review_shift_checks" in caps else [])
         + ([("erp:cover_list", "Leave & duty cover", "swap_horiz")]
            if is_super or "view_clients" in caps or "review_shift_checks" in caps
            or ("observe_cameras" in caps and member) else [])
         + ([("erp:renewals", "Renewal payments", "event_repeat")]
            if manage and "approve_payments" not in caps else [])
         + ([("erp:live", "Live stream", "live_tv")] if "run_live" in caps or _live_sender(request.user) else [])),
        ("Field work", ([("erp:visit_new", "New visit", "add_location_alt"), ("erp:my_visits", "My visits", "pin_drop")]
                        if "submit_visit" in caps and member else [])
         + ([("erp:visits", "All visits", "map")] if "view_all_visits" in caps else [])),
        ("Operations", ([("erp:stock", "Stock", "inventory_2")] if "manage_stock" in caps else [])
         + ([("erp:vendors", "Vendors", "local_shipping")] if "manage_vendors" in caps else [])
         + (proposals_item if bills and (manage or approver) else [])),
        ("Accounts", (proposals_item if bills and not (manage or approver) else [])
         + ([("erp:renewals", "Renewal payments", "event_repeat")] if "approve_payments" in caps else [])
         + ([("erp:refunds", "Refund requests", "currency_rupee")]
            if "approve_refunds" in caps or "pay_refunds" in caps else [])
         + ([("erp:salary_list", "Salary sheets", "payments")]
            if "pay_salary" in caps and "manage_salary" not in caps else [])
         + ([("erp:commission_list", "Distributor commission", "request_quote")]
            if "pay_salary" in caps and not ("manage_salary" in caps or "manage_distributors" in caps) else [])),
        ("People", ([("erp:staff", "Staff logins", "badge")] if "manage_staff" in caps else [])
         + ([("erp:hr_list", "HR Section", "folder_shared")]
            if "manage_hr_records" in caps or is_super else [])
         + ([("erp:salary_list", "Salary sheets", "payments")] if "manage_salary" in caps else [])
         + ([("erp:distributor_applications", "Distributors", "handshake")] if "manage_distributors" in caps else
            [("erp:commission_list", "Distributor commission", "request_quote")] if "manage_salary" in caps else [])),
        ("Administration", [("erp:roles", "Roles", "admin_panel_settings"),
                            ("erp:pay_rules", "Pay rules (salaries)", "price_change"),
                            ("erp:logins", "Logins & passwords", "manage_accounts"),
                            ("admin:index", "Admin panel", "settings")]
         if is_super else []),
        ("Account", [("erp:password", "Set your password", "key")] if member and member.must_change_password else []),
    ]
    sidebar = [(title, items) for title, items in groups if items]
    nav = [(url, label) for _, items in sidebar for url, label, _icon in items]
    ctx = {"caps": caps, "member": member, "nav": nav, "sidebar": sidebar, "is_super": is_super,
           "target": settings.ERP_DAILY_VISIT_TARGET, "unread": unread,
           "bell_notes": bell_notes, "bell_chips": bell_chips,
           "new_apps": _new_applications() if "manage_hr_records" in caps else 0,
           "prop_todo": _proposal_todo(request.user, caps) if bills else 0,
           "salary_todo": _salary_todo(caps),
           "refund_todo": _refund_todo(request.user, caps),
           "renewal_todo": _renewal_todo(request.user, caps),
           "dist_todo": _distributor_todo(request.user, caps),
           "live_on": ("run_live" in caps or _live_sender(request.user)) and _live_on()}
    ctx.update(extra)
    return ctx


# ---------------------------------------------------------------------------
# Login, logout, new password
# ---------------------------------------------------------------------------

@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    # A POST always signs in as the number typed, even if this browser is already signed in
    # as someone else (e.g. switching between staff logins on one computer).
    if request.method != "POST" and access.portal_user(request.user):
        return redirect("erp:dashboard")
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        ident, pw, ip = form.cleaned_data["mobile"], form.cleaned_data["password"], _ip(request)
        if services.login_locked(ident, ip):
            error = "Too many wrong attempts. Please wait 15 minutes and try again."
        else:
            user = authenticate(request, mobile=ident, password=pw)
            if user is None and not ident.strip().isdigit():
                # Super Admin may sign in here with the admin username
                candidate = authenticate(request, username=ident.strip(), password=pw)
                user = candidate if candidate is not None and candidate.is_superuser else None
            if user is None or not access.portal_user(user):
                services.login_failed(ident, ip)
                error = "Mobile number or password is wrong."
                blocked = services.find_member_by_mobile(ident)
                if blocked is not None and blocked.login_blocked and blocked.user.check_password(pw):
                    error = "This login is blocked by the Super Admin. Please contact the office."
            else:
                services.login_succeeded(ident, ip)
                login(request, user)
                nxt = request.POST.get("next") or request.GET.get("next") or ""
                if url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()) \
                        and nxt.startswith("/erp/"):
                    return redirect(nxt)
                return redirect("erp:dashboard")
    return render(request, "erp/login.html", {"form": form, "error": error, "next": request.GET.get("next", ""),
                                              "expired": request.GET.get("expired") == "1",
                                              "blocked": request.GET.get("blocked") == "1",
                                              "other": request.GET.get("other") == "1" and request.user.is_authenticated
                                              and not access.portal_user(request.user)})


def csrf_failure(request, reason=""):
    """Friendly page instead of Django's bare "CSRF verification failed" (settings.CSRF_FAILURE_VIEW)."""
    from django.http import JsonResponse
    from django.urls import reverse

    msg = "This page had expired — usually because someone signed in or out in another tab. " \
          "Reload the page and try again."
    if request.path.startswith("/api/"):  # website forms read the JSON message
        return JsonResponse({"ok": False, "errors": {}, "message": msg}, status=403)
    login_url = reverse("erp:login")
    if request.path == login_url:
        return redirect(login_url + "?expired=1")
    back = request.META.get("HTTP_REFERER", "")
    if not url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure()):
        back = ""
    home = "/admin/" if request.path.startswith("/admin/") else reverse("erp:dashboard")
    return render(request, "erp/csrf_failure.html", {"message": msg, "back": back or home, "home": home}, status=403)


@require_POST
def logout_view(request):
    logout(request)
    return redirect("erp:login")


@never_cache
@access.portal_login_required
@require_http_methods(["GET", "POST"])
def password_view(request):
    member = access.staff_of(request.user)
    if member is None:  # Super Admin changes the password in the admin
        return redirect("admin:password_change")
    if not member.must_change_password:
        messages.info(request, "Your password is already set. If you forget it, ask the Super Admin to reset it.")
        return redirect("erp:dashboard")
    form = NewPasswordForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.set_new_password(member, form.cleaned_data["password1"])
        update_session_auth_hash(request, request.user)
        messages.success(request, "Your new password is saved.")
        return redirect("erp:dashboard")
    ctx = _ctx(request, form=form, first=member.must_change_password)
    if member.must_change_password:
        ctx["nav"], ctx["sidebar"] = [], []  # nothing else opens until the new password is set
    return render(request, "erp/password.html", ctx)


# ---------------------------------------------------------------------------
# Dashboard (built from the role's capabilities)
# ---------------------------------------------------------------------------

def _executive_rows(day_start, day_end):
    """Every active Field Marketing login with today's visit count (lowest first)."""
    fme_roles = [r.pk for r in Role.objects.all() if "submit_visit" in (r.capabilities or [])]
    rows = (StaffMember.objects.filter(role_id__in=fme_roles, user__is_active=True)
            .annotate(today=Count("visits", filter=Q(visits__visited_at__gte=day_start, visits__visited_at__lt=day_end)),
                      last=Max("visits__visited_at"))
            .order_by("today", "full_name"))
    return list(rows)


@never_cache
@access.portal_login_required
def dashboard(request):
    caps = access.capabilities(request.user)
    member = access.staff_of(request.user)
    today, start, end = _today_range()
    cards, extra = [], {}
    target = settings.ERP_DAILY_VISIT_TARGET

    if "submit_visit" in caps and member:
        mine = member.visits.filter(visited_at__gte=start, visited_at__lt=end)
        done = mine.count()
        extra["my_today"] = done
        extra["my_pct"] = min(100, round(done * 100 / target)) if target else 100
        extra["my_recent"] = member.visits.all()[:6]
        extra["my_week"] = member.visits.filter(visited_at__gte=start - datetime.timedelta(days=6)).count()

    if "view_all_visits" in caps:
        rows = _executive_rows(start, end)
        extra["exec_rows"] = rows
        extra["visits_today"] = FieldVisit.objects.filter(visited_at__gte=start, visited_at__lt=end).count()
        extra["below_target"] = sum(1 for r in rows if r.today < target)
        cards += [("Visits today", extra["visits_today"], "erp:visits"),
                  ("Executives below %d today" % target, extra["below_target"], "erp:visits")]

    if "manage_staff" in caps:
        roles = access.assignable_roles(request.user)
        staff = StaffMember.objects.filter(role__in=roles) if not access.is_super_admin(request.user) \
            else StaffMember.objects.all()
        extra["staff_by_role"] = (staff.filter(user__is_active=True).values("role__name")
                                  .annotate(n=Count("id")).order_by("role__name"))
        extra["waiting_first_login"] = staff.filter(must_change_password=True, user__is_active=True).count()
        cards.append(("Active staff logins", staff.filter(user__is_active=True).count(), "erp:staff"))

    if "manage_vendors" in caps:
        from .models import Vendor
        cards.append(("Active vendors", Vendor.objects.filter(is_active=True).count(), "erp:vendors"))
    if "manage_hr_records" in caps:
        from website.models import JobApplication, JobOpening
        new_apps = JobApplication.objects.filter(status="new").count()
        cards += [
            ("Job openings on website", JobOpening.objects.filter(is_active=True).count(), "erp:job_openings"),
            ("Job applications" + (" · %d new" % new_apps if new_apps else ""), JobApplication.objects.count(),
             "erp:job_applications"),
        ]

    # client workflow: what is waiting for this person
    from . import workflow
    from .models import ClientJob, ObserverAssignment

    jobs = access.client_jobs_for(request.user)
    waiting_for_me = []
    if "approve_payments" in caps:
        waiting_for_me.append(("Payments to check", jobs.filter(status=ClientJob.NEW).count(), ClientJob.NEW))
    if "manage_clients" in caps:
        waiting_for_me += [
            ("Payment granted — start the job", jobs.filter(status=ClientJob.APPROVED).count(), ClientJob.APPROVED),
            ("Arrange material (stock or vendor)", jobs.filter(status=ClientJob.FORWARDED).count(), ClientJob.FORWARDED),
            ("Check and onboard", jobs.filter(status=ClientJob.PHOTOS).count(), ClientJob.PHOTOS),
            ("Waiting for an observer", jobs.filter(status=ClientJob.WAITING).count(), ClientJob.WAITING),
        ]
    if "upload_installation" in caps:
        waiting_for_me.append(("Installations — upload photos", jobs.filter(status=ClientJob.INSTALLATION).count(),
                               ClientJob.INSTALLATION))
    if "install_jobs" in caps and member:
        waiting_for_me.append(("My installation jobs", jobs.filter(status=ClientJob.INSTALLATION).count(),
                               ClientJob.INSTALLATION))
    if "view_clients" in caps:
        waiting_for_me.append(("Clients live", jobs.filter(status=ClientJob.LIVE).count(), ClientJob.LIVE))
    if "submit_visit" in caps and member:
        waiting_for_me.append(("My clients", jobs.count(), ""))
        from .salary import my_incentive
        extra["my_incentive"] = my_incentive(member)
    # vendor proposals and salary sheets: (label, n, None, link)
    waiting_for_me += [(label, n, None, url) for label, n, url in _proposal_counts(request.user, caps)]
    if "review_shift_checks" in caps:
        from .shift import last_night_missed
        night, missed, issues = last_night_missed()
        waiting_for_me.append(("Night-shift hours missed (%s)" % night.strftime("%d %b"), missed, None,
                               reverse("erp:shift_report") + "?date=" + night.isoformat()))
        if issues:
            waiting_for_me.append(("Night-shift alerts (not okay)", issues, None,
                                   reverse("erp:shift_report") + "?date=" + night.isoformat()))
    if "observe_cameras" in caps and member:
        from .shift import current_slot
        from .models import ShiftCheck
        cur = current_slot()
        if cur is not None:
            done = ShiftCheck.objects.filter(observer=member, shift_date=cur[0], slot=cur[1]).exists()
            waiting_for_me.append(("Night-shift check due now" if not done else "Night-shift check sent",
                                   0 if done else 1, None, reverse("erp:shift_my")))
    from .views_salary import dashboard_tiles as salary_tiles
    waiting_for_me += [(label, n, None, reverse(name)) for label, n, name in salary_tiles(request.user)]
    extra["waiting_for_me"] = waiting_for_me
    if "observe_cameras" in caps and member:
        mine = (ObserverAssignment.objects.filter(observer=member, job__status=ClientJob.LIVE)
                .select_related("job__subscription").order_by("-assigned_at"))
        extra["my_cameras"] = sum(a.cameras for a in mine)
        extra["my_assignments"] = mine
        extra["camera_limit"] = 20
    if "manage_staff" in caps or "manage_clients" in caps:
        need, last, load = workflow.hiring_needed()
        extra["hiring"] = {"need": need, "last": last, "load": load}

    if "view_company_dashboard" in caps:
        month_start = today.replace(day=1)
        cards += [
            ("Enquiries this week",
             Enquiry.objects.filter(created_at__gte=_day_start(today - datetime.timedelta(days=6))).count(), None),
            ("Subscriptions this month", Subscription.objects.filter(created_at__gte=_day_start(month_start)).count(), None),
        ]

    # tiles: label -> (Material icon, colour)
    def tile(label, n, href):
        icon, tone = next(((i, t) for key, i, t in TILE_STYLE if label.startswith(key)), ("insights", "slate"))
        return {"label": label, "n": n, "href": href, "icon": icon, "tone": tone}

    # charts that help grow the business, by role
    from . import charts as ch
    chart_list = []
    if "view_company_dashboard" in caps or "approve_payments" in caps:
        chart_list += [ch.turnover_by_year(), ch.sales_closed(), ch.approved_revenue(12), ch.new_clients()]
    if "view_all_visits" in caps:
        fme_ids = [r.pk for r in extra.get("exec_rows", [])]
        chart_list += [ch.visits_vs_paid(), ch.team_visits(fme_ids), ch.demand_by_type()]
    if "submit_visit" in caps and member:
        chart_list += [ch.my_visits(member), ch.visits_vs_paid(member)]
    if "view_company_dashboard" in caps or "manage_clients" in caps:
        chart_list += [ch.pipeline(), ch.top_executives()]
    if "manage_staff" in caps or "manage_clients" in caps:
        chart_list.append(ch.observer_load(workflow.observers()))
    seen, charts = set(), []
    for c in chart_list:
        if c["id"] not in seen:
            seen.add(c["id"])
            charts.append(c)
    extra["charts"] = charts
    if request.GET.get("format") == "json":  # live refresh of the charts (charts.js, every 2 minutes)
        from django.http import JsonResponse
        return JsonResponse({"charts": charts})

    work_tiles = [tile(w[0], w[1], w[3] if len(w) > 3 else reverse("erp:clients") + ("?status=%s" % w[2] if w[2] else ""))
                  for w in extra.pop("waiting_for_me", [])]
    stat_tiles = [tile(label, n, reverse(link) if link else "") for label, n, link in cards]
    if member is not None:
        from .attendance import remind
        from .views_attendance import my_context
        remind(member)
        extra.update(my_context(member))
    return render(request, "erp/dashboard.html",
                  _ctx(request, work_tiles=work_tiles, stat_tiles=stat_tiles, today=today, **extra))


def _new_applications():
    from website.models import JobApplication

    return JobApplication.objects.filter(status="new").count()


def _proposal_counts(user, caps):
    """Vendor proposals waiting for this person: [(label, n, url)]."""
    from .models import VendorProposal as VP

    P = VP.objects.filter(job__in=access.client_jobs_for(user).values("pk"))
    url = reverse("erp:proposals")
    out = []
    if "manage_clients" in caps:
        out += [("Vendor prices to decide", P.filter(status=VP.COUNTER).count(), url + "?tab=open"),
                ("Send work orders to vendors", P.filter(status=VP.APPROVED).count(), url + "?tab=open")]
    mine = Q(pk__in=[])
    if "approve_vendor_technical" in caps:
        mine |= Q(tech_decision="")
    if "approve_vendor_system" in caps:
        mine |= Q(sys_decision="")
    if "approve_vendor_technical" in caps or "approve_vendor_system" in caps:
        out.append(("Vendor proposals to approve", P.filter(mine, status=VP.ACCEPTED).count(), url + "?tab=approve"))
    if "pay_vendors" in caps:
        out.append(("Vendor payments to make", P.filter(status=VP.ORDERED, payment_status=VP.PAY_REQUESTED).count(),
                    url + "?tab=topay"))
    return out


def _proposal_todo(user, caps):
    return sum(n for _, n, _ in _proposal_counts(user, caps))


def _salary_todo(caps):
    from .models import SalarySheet

    if "pay_salary" in caps:
        return SalarySheet.objects.filter(status=SalarySheet.APPROVED).count()
    return 0


def _live_on():
    from .models import LiveSession

    return LiveSession.objects.filter(ended_at__isnull=True).exists()


def _live_sender(user):
    """Staff assigned to a live stream room (they send its picture) — they see the Live stream page too."""
    if not getattr(user, "is_authenticated", False):
        return False
    if not hasattr(user, "_rdg_live_sender"):
        user._rdg_live_sender = user.live_rooms.filter(active=True).exists()
    return user._rdg_live_sender


def _unread_by_kind(user):
    """Unread notifications grouped by tag, e.g. [{label: "Hiring", n: 2, ...}], most first."""
    from .models import Notification, note_kind

    groups = {}
    for msg in Notification.objects.filter(user=user, is_read=False).values_list("message", flat=True)[:500]:
        key, label, icon, tone = note_kind(msg)
        g = groups.setdefault(key, {"key": key, "label": label, "icon": icon, "tone": tone, "n": 0})
        g["n"] += 1
    return sorted(groups.values(), key=lambda g: (-g["n"], g["label"]))


TILE_STYLE = [  # label prefix, Material icon, colour
    ("Payments to check", "payments", "blue"), ("Payment granted", "task_alt", "green"),
    ("Arrange material", "inventory", "amber"), ("Check and onboard", "verified", "violet"),
    ("Waiting for an observer", "hourglass_top", "red"), ("Installations", "photo_camera", "teal"),
    ("My installation jobs", "construction", "teal"), ("Clients live", "videocam", "green"),
    ("My clients", "storefront", "blue"), ("Visits today", "pin_drop", "blue"),
    ("Executives below", "trending_down", "amber"), ("Active staff", "group", "violet"),
    ("Enquiries", "forum", "teal"), ("Subscriptions", "receipt_long", "green"),
    ("Active vendors", "local_shipping", "blue"), ("Job openings", "work", "teal"),
    ("Job applications", "inbox", "amber"),
    ("Vendor prices to decide", "price_change", "amber"), ("Send work orders", "local_shipping", "blue"),
    ("Vendor proposals to approve", "fact_check", "violet"), ("Vendor payments", "account_balance", "amber"),
    ("Salary sheets to pay", "payments", "green"), ("Salary sheet", "request_quote", "violet"),
    ("Night-shift hours missed", "nights_stay", "red"), ("Night-shift alerts", "report", "violet"),
    ("Night-shift check", "photo_camera", "blue"),
]


# ---------------------------------------------------------------------------
# Field visits
# ---------------------------------------------------------------------------

@never_cache
@access.require("submit_visit")
@require_http_methods(["GET", "POST"])
def visit_new(request):
    member = access.staff_of(request.user)
    if member is None:
        messages.info(request, "Visits are submitted by Field Marketing logins. Showing all visits instead.")
        return redirect("erp:visits")
    photo_error = None
    if request.method == "POST":
        form = VisitForm(request.POST)
        if not request.FILES.get("photo"):
            photo_error = "Take a photo of the shop / property."
        if form.is_valid():
            d = form.cleaned_data
            done_before = FieldVisit.objects.filter(client_token=d["token"]).first()
            if done_before is not None:
                # the same form sent twice (double tap / slow network): it is already saved
                if done_before.executive_id != member.pk:
                    raise PermissionDenied
                return redirect(reverse("erp:visit_new") + "?saved=%d" % done_before.pk)
            if not photo_error:
                try:
                    photo = services.process_photo(request.FILES.get("photo"))
                except services.PhotoError as e:
                    photo_error = str(e)
            if not photo_error:
                visit = FieldVisit(
                    executive=member, owner_name=d["owner_name"].strip(), property_type=d["property_type"],
                    latitude=d["latitude"], longitude=d["longitude"], accuracy_m=d.get("accuracy"),
                    address=(d.get("address") or "").strip()[:300], remarks=d["remarks"].strip(),
                    client_token=d["token"], created_ip=_ip(request),
                    user_agent=request.META.get("HTTP_USER_AGENT", "")[:200],
                )
                visit.visited_at = timezone.now()  # set by the server, never by the phone
                visit.photo.save("visit.jpg", photo, save=False)
                try:
                    with transaction.atomic():
                        visit.save()
                except IntegrityError:
                    visit.photo.delete(save=False)
                    dup = FieldVisit.objects.filter(client_token=d["token"], executive=member).first()
                    if dup is None:
                        raise
                    visit = dup
                return redirect(reverse("erp:visit_new") + "?saved=%d" % visit.pk)
        # show the errors; keep the same token so a re-send can never create two visits
    else:
        form = VisitForm(initial={"token": uuid.uuid4()})
    today, start, end = _today_range()
    done = member.visits.filter(visited_at__gte=start, visited_at__lt=end).count()
    saved = None
    if request.method == "GET" and request.GET.get("saved", "").isdigit():
        saved = member.visits.filter(pk=int(request.GET["saved"])).first()
    return render(request, "erp/visit_form.html",
                  _ctx(request, form=form, photo_error=photo_error, done=done, saved=saved,
                       now=timezone.localtime()))


def _visit_queryset(request, own):
    qs = FieldVisit.objects.select_related("executive", "executive__role")
    if own:
        member = access.staff_of(request.user)
        if member is None:
            raise PermissionDenied
        qs = qs.filter(executive=member)
    f = {"from": request.GET.get("from", ""), "to": request.GET.get("to", ""),
         "exec": request.GET.get("exec", ""), "type": request.GET.get("type", ""), "q": request.GET.get("q", "")}
    try:
        if f["from"]:
            qs = qs.filter(visited_at__gte=_day_start(datetime.date.fromisoformat(f["from"])))
        if f["to"]:
            qs = qs.filter(visited_at__lt=_day_start(datetime.date.fromisoformat(f["to"]) + datetime.timedelta(days=1)))
    except ValueError:
        f["from"] = f["to"] = ""
    if f["exec"].isdigit() and not own:
        qs = qs.filter(executive_id=int(f["exec"]))
    if f["type"] in catalog.PROPERTY_TYPES:
        qs = qs.filter(property_type=f["type"])
    if f["q"]:
        qs = qs.filter(Q(owner_name__icontains=f["q"]) | Q(remarks__icontains=f["q"]) | Q(address__icontains=f["q"]))
    return qs, f


def _visit_list(request, own):
    qs, f = _visit_queryset(request, own)
    if request.GET.get("export") == "csv" and not own:
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="field-visits-%s.csv"' % timezone.localdate()
        resp.write("﻿")
        w = csv_writer(resp)
        w.writerow(["Date & time", "Executive code", "Executive", "Owner name", "Shop / property type",
                    "Latitude", "Longitude", "Accuracy (m)", "Address", "Remarks", "Map"])
        for v in qs.iterator():
            w.writerow([timezone.localtime(v.visited_at).strftime("%d-%m-%Y %H:%M"), v.executive.code,
                        v.executive.full_name, v.owner_name, v.property_type, v.latitude, v.longitude,
                        v.accuracy_m or "", v.address, v.remarks, v.maps_url])
        return resp
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    execs = [] if own else StaffMember.objects.filter(visits__isnull=False).distinct().order_by("full_name")
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "erp/visit_list.html",
                  _ctx(request, page=page, f=f, own=own, execs=execs, types=catalog.PROPERTY_TYPES,
                       total=page.paginator.count, query=query.urlencode()))


@never_cache
@access.require("submit_visit")
def my_visits(request):
    return _visit_list(request, own=True)


@never_cache
@access.require("view_all_visits")
def visits(request):
    return _visit_list(request, own=False)


def _visit_for(request, pk):
    visit = get_object_or_404(FieldVisit.objects.select_related("executive", "executive__role"), pk=pk)
    member = access.staff_of(request.user)
    if access.can(request.user, "view_all_visits") or (member and visit.executive_id == member.pk):
        return visit
    raise Http404


@never_cache
@access.portal_login_required
def visit_detail(request, pk):
    visit = _visit_for(request, pk)
    return render(request, "erp/visit_detail.html", _ctx(request, v=visit))


@never_cache
@access.portal_login_required
def visit_photo(request, pk):
    visit = _visit_for(request, pk)
    try:
        fh = visit.photo.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404
    resp = FileResponse(fh, content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------------------
# Staff logins (HR: only roles HR may assign; Super Admin: all)
# ---------------------------------------------------------------------------

@never_cache
@access.require("manage_staff")
def staff_list(request):
    roles = access.assignable_roles(request.user)
    qs = StaffMember.objects.select_related("role", "user")
    if not access.is_super_admin(request.user):
        qs = qs.filter(role__hr_can_assign=True)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(code__icontains=q) | Q(mobile__icontains=q))
    role = request.GET.get("role", "")
    if role.isdigit():
        qs = qs.filter(role_id=int(role))
    page = Paginator(qs.order_by("-created_at"), PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/staff_list.html", _ctx(request, page=page, roles=roles, q=q, role=role))


@never_cache
@access.require("manage_staff")
@require_http_methods(["GET", "POST"])
def staff_new(request):
    roles = access.assignable_roles(request.user)
    form = StaffForm(request.POST or None, roles=roles)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if not roles.filter(pk=d["role"].pk).exists():
            raise PermissionDenied
        member = services.create_staff(full_name=d["full_name"], mobile=d["mobile"], role=d["role"],
                                       email=d.get("email", ""), employee=d.get("employee"),
                                       created_by=request.user)
        from .logins import email_first_login
        sent = email_first_login(member, member.first_password, request.user)
        messages.success(request, format_html("Login created: {}. User ID: mobile {}. {}", member.code,
                                              member.mobile, first_pw_note(member.first_password, sent)))
        return redirect("erp:staff_detail", pk=member.pk)
    return render(request, "erp/staff_form.html", _ctx(request, form=form, creating=True))


def _member_for(request, pk):
    member = get_object_or_404(StaffMember.objects.select_related("role", "user"), pk=pk)
    if not access.can_manage_member(request.user, member):
        raise Http404
    return member


@never_cache
@access.require("manage_staff")
@require_http_methods(["GET", "POST"])
def staff_detail(request, pk):
    member = _member_for(request, pk)
    roles = access.assignable_roles(request.user)
    form = StaffForm(request.POST or None, instance=member, roles=roles)
    if request.method == "POST" and form.is_valid():
        if not roles.filter(pk=form.cleaned_data["role"].pk).exists():
            raise PermissionDenied
        with transaction.atomic():
            member = form.save()
            services.sync_user(member)
        messages.success(request, "Saved.")
        return redirect("erp:staff_detail", pk=member.pk)
    visits_count = member.visits.count()
    return render(request, "erp/staff_form.html", _ctx(request, form=form, creating=False, m=member,
                                                        visits_count=visits_count))


@access.require("manage_staff")
@require_POST
def staff_action(request, pk, action):
    member = _member_for(request, pk)
    if action == "reset":
        if not access.is_super_admin(request.user):
            raise PermissionDenied("Only the Super Admin can reset a password.")
        from .logins import reset_password
        raw, sent = reset_password(member, request.user)
        messages.success(request, format_html("Password of {} reset. {}", member.full_name, first_pw_note(raw, sent)))
    elif action in ("deactivate", "activate"):
        member.user.is_active = action == "activate"
        member.user.save(update_fields=["is_active"])
        messages.success(request, "%s is now %s." % (member.full_name, "active" if member.user.is_active else
                                                       "deactivated (cannot log in; code stays reserved)"))
    else:
        raise Http404
    return redirect("erp:staff_detail", pk=member.pk)


# ---------------------------------------------------------------------------
# Roles (Super Admin only)
# ---------------------------------------------------------------------------

@never_cache
@access.super_admin_only
def roles(request):
    items = Role.objects.annotate(n=Count("members"))
    return render(request, "erp/role_list.html", _ctx(request, roles=items))


@never_cache
@access.super_admin_only
@require_http_methods(["GET", "POST"])
def role_edit(request, pk=None):
    role = get_object_or_404(Role, pk=pk) if pk else None
    form = RoleForm(request.POST or None, instance=role)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, "Role saved: %s." % obj)
        return redirect("erp:roles")
    return render(request, "erp/role_form.html", _ctx(request, form=form, role=role))
