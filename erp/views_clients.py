"""Client workflow pages, notifications, stock and vendors."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.filepreview import INLINE_EXTS

from . import access, services, workflow
from .forms import VendorForm
from .models import ClientJob, InstallationPhoto, Notification, StaffMember, Vendor
from .views import PAGE_SIZE, _ctx
from website.security import csv_writer


def _open_clients(view):
    @access.portal_login_required
    def wrapper(request, *args, **kwargs):
        if not access.can_open_clients(request.user):
            raise PermissionDenied("Your role cannot open client jobs.")
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


def _job_for(request, pk):
    job = access.client_jobs_for(request.user).filter(pk=pk).first()
    if job is None:
        raise Http404
    return job


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------

@never_cache
@_open_clients
def clients(request):
    qs = access.client_jobs_for(request.user)
    status = request.GET.get("status", "")
    if status in dict(ClientJob.STATUS_CHOICES):
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(subscription__name__icontains=q) | Q(subscription__phone__icontains=q)
                       | Q(subscription__pin_code__icontains=q) | Q(subscription__executive_code__icontains=q))
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    legacy = []
    if access.is_super_admin(request.user):
        from website.models import Subscription
        legacy = Subscription.objects.filter(erp_job__isnull=True).order_by("-created_at")[:20]
    return render(request, "erp/client_list.html",
                  _ctx(request, page=page, status=status, q=q, statuses=ClientJob.STATUS_CHOICES, legacy=legacy))


@never_cache
@_open_clients
def client_detail(request, pk):
    job = _job_for(request, pk)
    u = request.user
    st = job.status
    can_act = {
        "pay": st == ClientJob.NEW and access.can(u, "approve_payments"),
        "reopen": st == ClientJob.REJECTED and access.can(u, "approve_payments"),
        "forward": st == ClientJob.APPROVED and access.can(u, "manage_clients"),
        "material": st == ClientJob.FORWARDED and access.can(u, "manage_clients"),
        "photos": st == ClientJob.INSTALLATION and access.can(u, "upload_installation"),
        "onboard": st == ClientJob.PHOTOS and access.can(u, "manage_clients"),
        "retry": st == ClientJob.WAITING and access.can(u, "manage_clients"),
    }
    extra = {}
    if can_act["material"]:
        extra["materials"] = workflow.required_materials(job)
        extra["all_enough"] = bool(extra["materials"]) and all(m["enough"] for m in extra["materials"])
        extra["fitters"] = [m for m in StaffMember.objects.filter(user__is_active=True).select_related("role")
                            .order_by("full_name") if m.role.has("install_jobs")]
    # vendor proposal / approvals / vendor payment (Manager, Technical Head, System Admin, Accounts)
    from .views_purchase import card_context
    extra.update(card_context(request, job))
    if access.is_super_admin(u) or access.can(u, "manage_clients") or access.can(u, "view_clients"):
        from . import client_portal as CP, logins as L
        from .models import ClientAccount, normalize_mobile
        from .shift import shift_date_for
        mobile = normalize_mobile(job.subscription.phone)
        acc = ClientAccount.objects.filter(mobile=mobile).select_related("user").first() if mobile else None
        extra["portal"] = {"mobile": mobile, "acc": acc, "state": L.state(acc) if acc else None,
                           "tonight": job.client_messages.filter(shift_date=shift_date_for())
                           .select_related("observer").order_by("sent_at")}
    extra["renewal"] = job.renewal()
    if access.sees_payments(u):
        from . import renewals as RN
        extra["renewal_history"] = RN.recent_for(job, 6)
    extra["can_renew"] = job.status == ClientJob.LIVE and access.sees_payments(u)
    return render(request, "erp/client_detail.html",
                  _ctx(request, job=job, s=job.subscription, act=can_act, pay=access.sees_payments(u),
                       events=job.events.select_related("actor"), photos=job.photos.all(),
                       assignments=job.assignments.select_related("observer"), **extra))


@_open_clients
@require_POST
def client_action(request, pk, action):
    job = _job_for(request, pk)
    u = request.user
    note = request.POST.get("note", "").strip()
    try:
        if action == "approve" and access.can(u, "approve_payments"):
            workflow.approve_payment(job.pk, u, note)
            messages.success(request, "Payment approved. The Manager has been told.")
        elif action == "reject" and access.can(u, "approve_payments"):
            workflow.reject_payment(job.pk, u, note)
            messages.success(request, "Payment rejected. The executive has been told.")
        elif action == "reopen" and access.can(u, "approve_payments"):
            workflow.reopen_payment(job.pk, u)
            messages.success(request, "Opened again for a payment check.")
        elif action == "forward" and access.can(u, "manage_clients"):
            workflow.forward(job.pk, u)
            messages.success(request, "Sent to the System Admin and the Technical Head. Now arrange the material.")
        elif action == "stock" and access.can(u, "manage_clients"):
            quantities = {}
            for m in workflow.required_materials(job):
                raw = request.POST.get("qty-" + m["item"], "0").strip() or "0"
                if not raw.isdigit():
                    raise workflow.WorkflowError("Quantities must be whole numbers.")
                quantities[m["item"]] = int(raw)
            fitter = StaffMember.objects.filter(pk=request.POST.get("fitter") or 0).select_related("user", "role").first()
            workflow.use_stock(job.pk, u, quantities, fitter)
            messages.success(request, "Stock reserved and the CCTV Fitter has been told.")
        elif action == "photos" and access.can(u, "upload_installation"):
            files = request.FILES.getlist("photos")[:12]
            processed = []
            for f in files:
                try:
                    processed.append(services.process_photo(f))
                except services.PhotoError as e:
                    raise workflow.WorkflowError("%s: %s" % (f.name, e))
            workflow.upload_photos(job.pk, u, processed, note)
            messages.success(request, "Photos saved. The Manager has been asked to check and onboard the client.")
        elif action == "sendback" and access.can(u, "manage_clients"):
            workflow.send_back(job.pk, u, note)
            messages.success(request, "Sent back to the Technical Head.")
        elif action == "onboard" and access.can(u, "manage_clients"):
            job = workflow.onboard(job.pk, u)
            if job.status == ClientJob.LIVE:
                messages.success(request, "Client onboarded and given to the CCTV Observer(s).")
            else:
                messages.warning(request, "Onboarded, but no CCTV Observer has free space. HR has been told to hire.")
        elif action == "retry" and access.can(u, "manage_clients"):
            n = workflow.assign_waiting(u)
            messages.info(request, "%d waiting client(s) given to observers." % n)
        elif action == "renewal" and access.sees_payments(u) and job.status == ClientJob.LIVE:
            import datetime
            extend = request.POST.get("extend") == "1"
            due = None
            if not extend:
                try:
                    due = datetime.date.fromisoformat(request.POST.get("due", "").strip())
                except ValueError:
                    raise workflow.WorkflowError("Choose the next payment date.")
            if extend:  # kept as a renewal payment too (it counts for the client's distributor)
                from . import renewals as RN
                try:
                    RN.record_office(job.pk, u, note)
                except RN.RenewalError as e:
                    raise workflow.WorkflowError(str(e))
                job.refresh_from_db()
            else:
                job = workflow.set_renewal(job.pk, u, due=due, note=note)
            messages.success(request, "Next payment due %s. The client portal shows the new date."
                             % job.paid_until.strftime("%d %b %Y"))
        else:
            raise PermissionDenied
    except workflow.WorkflowError as e:
        messages.error(request, str(e))
    return redirect("erp:client_detail", pk=job.pk)


@_open_clients
@require_POST
def client_start(request, sub_pk):
    """Super Admin: put an older subscription (from before the ERP) into the workflow."""
    if not access.is_super_admin(request.user):
        raise PermissionDenied
    from website.models import Subscription
    sub = get_object_or_404(Subscription, pk=sub_pk)
    job = workflow.start_job(sub, request.user)
    messages.success(request, "%s is now in the workflow; Accounts has been told." % sub.name)
    return redirect("erp:client_detail", pk=job.pk)


@never_cache
@_open_clients
def client_file(request, pk, which):
    """Payment proofs (Accounts, Manager, Super Admin) and installation photos."""
    job = _job_for(request, pk)
    if which in ("payment", "asset"):
        if not access.sees_payments(request.user):
            raise Http404
        field = job.subscription.payment_proof if which == "payment" else job.subscription.asset_payment_proof
    elif which.isdigit():
        photo = get_object_or_404(InstallationPhoto, pk=int(which), job=job)
        field = photo.photo
    else:
        raise Http404
    if not field:
        raise Http404
    try:
        fh = field.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404
    name = field.name.rsplit("/", 1)[-1]
    inline = ("." + name.rsplit(".", 1)[-1].lower()) in INLINE_EXTS if "." in name else False
    resp = FileResponse(fh, as_attachment=not inline or request.GET.get("download") == "1", filename=name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    return resp


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

@never_cache
@access.portal_login_required
def notifications(request):
    from django.db.models import Q

    from .models import NOTE_KIND_OTHER, NOTE_KINDS

    qs = Notification.objects.filter(user=request.user)
    # tag filter chips: one per tag this person has notifications for
    present = {}
    for msg in qs.values_list("message", flat=True)[:1000]:
        k = Notification(message=msg).kind
        present.setdefault(k["key"], k)
    kind = request.GET.get("kind", "")
    if kind in present:
        prefixes = Q()
        for p, key, *_ in NOTE_KINDS:
            prefixes |= Q(message__startswith=p) if key == kind or kind == NOTE_KIND_OTHER[0] else Q()
        qs = qs.exclude(prefixes) if kind == NOTE_KIND_OTHER[0] else qs.filter(prefixes)
    else:
        kind = ""
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/notifications.html",
                  _ctx(request, page=page, kind=kind, kinds=sorted(present.values(), key=lambda k: k["label"])))


@access.portal_login_required
@require_POST
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    if not n.is_read:
        n.is_read = True
        n.save(update_fields=["is_read"])
    if n.link and n.link.startswith("/erp/") and url_has_allowed_host_and_scheme(n.link, {request.get_host()}):
        return redirect(n.link)
    return redirect("erp:notifications")


@access.portal_login_required
@require_POST
def notifications_read_all(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect("erp:notifications")


# ---------------------------------------------------------------------------
# Stock (Manager) and vendors (HR)
# ---------------------------------------------------------------------------

@never_cache
@access.require("manage_vendors")
def vendors(request):
    from django.db.models import Count

    from website.models import District

    qs = Vendor.objects.prefetch_related("districts", "police_stations").annotate(n_jobs=Count("jobs", distinct=True))
    q = request.GET.get("q", "").strip()
    district = request.GET.get("district", "")
    kind = request.GET.get("kind", "")
    status = request.GET.get("status", "active")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(contact_person__icontains=q) | Q(mobile__icontains=q)
                       | Q(email__icontains=q)
                       | Q(towns__icontains=q) | Q(localities__icontains=q) | Q(pin_codes__icontains=q)
                       | Q(police_stations__name__icontains=q) | Q(address__icontains=q)
                       | Q(districts__name__icontains=q) | Q(other_supplies__icontains=q)
                       | Q(pan_number__icontains=q) | Q(gst_number__icontains=q)).distinct()
    if district.isdigit():
        qs = qs.filter(districts__pk=int(district))
    if kind in ("supplies_material", "does_installation", "supplies_manpower", "supplies_speaker_kit", "supplies_other"):
        qs = qs.filter(**{kind: True})
    no_email = Q(email="") & (Q(supplies_material=True) | Q(does_installation=True))
    no_tax = Q(pan_number="") | Q(pan_document="") | Q(gst_number="") | Q(gst_document="")
    email = request.GET.get("email", "")
    if email == "missing":
        qs = qs.filter(no_email)
    else:
        email = ""
    tax = request.GET.get("tax", "")
    if tax == "missing":
        qs = qs.filter(no_tax)
    else:
        tax = ""
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "off":
        qs = qs.filter(is_active=False)
    all_v = Vendor.objects.all()
    totals = {"active": all_v.filter(is_active=True).count(), "off": all_v.filter(is_active=False).count(),
              "material": all_v.filter(is_active=True, supplies_material=True).count(),
              "install": all_v.filter(is_active=True, does_installation=True).count(),
              "manpower": all_v.filter(is_active=True, supplies_manpower=True).count(),
              "speaker": all_v.filter(is_active=True, supplies_speaker_kit=True).count(),
              "no_email": all_v.filter(no_email, is_active=True).count(),
              "no_tax": all_v.filter(no_tax, is_active=True).count()}
    return render(request, "erp/vendor_list.html", _ctx(
        request, vendors=qs, q=q, district=district, kind=kind, status=status, totals=totals, email=email, tax=tax,
        n_districts=District.objects.filter(is_active=True).count(),
        districts=District.objects.filter(erp_vendors__isnull=False).distinct().order_by("name")))


@never_cache
@access.require("manage_vendors")
@require_http_methods(["GET", "POST"])
def vendor_edit(request, pk=None):
    vendor = get_object_or_404(Vendor, pk=pk) if pk else None
    form = VendorForm(request.POST or None, request.FILES or None, instance=vendor)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if vendor is None:
            obj.created_by = request.user
        obj.save()
        form.save_m2m()
        messages.success(request, "Vendor saved: %s." % obj)
        return redirect("erp:vendors")
    if request.method == "POST":
        messages.error(request, "Please correct the highlighted fields below.")
    jobs = vendor.jobs.select_related("subscription").order_by("-created_at")[:10] if vendor else []
    manpower = (vendor.manpower.select_related("post").order_by("-is_active", "first_name")
                if vendor and vendor.supplies_manpower else [])
    tax_fields = [(form["pan_number"], form["pan_document"], "pan"), (form["gst_number"], form["gst_document"], "gst")]
    return render(request, "erp/vendor_form.html", _ctx(request, form=form, vendor=vendor, jobs=jobs,
                                                       tax_fields=tax_fields, manpower=manpower,
                                                       can_open_clients=access.sees_all_clients(request.user)))


VENDOR_DOCS = {"pan": ("pan_document", "pan-card"), "gst": ("gst_document", "gst-certificate")}


@never_cache
@access.require("manage_vendors")
def vendor_file(request, pk, which):
    """A vendor's PAN card / GST certificate, shown in the browser (images, PDF) or downloaded (?download=1)."""
    import re

    if which not in VENDOR_DOCS:
        raise Http404
    vendor = get_object_or_404(Vendor, pk=pk)
    field_name, label = VENDOR_DOCS[which]
    f = getattr(vendor, field_name)
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    ext = ("." + f.name.rsplit(".", 1)[-1].lower()) if "." in f.name else ""
    inline = ext in INLINE_EXTS and request.GET.get("download") != "1"
    firm = re.sub(r"[^a-z0-9]+", "-", vendor.name.lower()).strip("-")[:40] or "vendor"
    resp = FileResponse(fh, as_attachment=not inline, filename="%s-%s%s" % (firm, label, ext))
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    resp["Referrer-Policy"] = "no-referrer"
    return resp


# ---------------------------------------------------------------------------
# Sales by executive: which Field Marketing Executive closed which client
# ---------------------------------------------------------------------------

def _sales_scope(request):
    """Subscriptions this user may count: everyone's (office roles), only their own (executive)."""
    import datetime

    from django.utils import timezone

    from website import catalog
    from website.models import Subscription

    from .views import _day_start

    u = request.user
    qs = Subscription.objects.exclude(executive_code__in=["", catalog.NO_EXECUTIVE])
    member = access.staff_of(u)
    office = access.sees_sales(u)
    if not office:
        if member is None or not access.can(u, "submit_visit"):
            raise PermissionDenied("Your role cannot open sales by executive.")
        qs = qs.filter(executive_code=member.code)
    f = {"from": request.GET.get("from", ""), "to": request.GET.get("to", "")}
    try:
        if f["from"]:
            qs = qs.filter(created_at__gte=_day_start(datetime.date.fromisoformat(f["from"])))
        if f["to"]:
            qs = qs.filter(created_at__lt=_day_start(datetime.date.fromisoformat(f["to"]) + datetime.timedelta(days=1)))
    except ValueError:
        f = {"from": "", "to": ""}
    month_start = _day_start(timezone.localdate().replace(day=1))
    return qs, f, office, month_start


def _names(codes):
    from website.models import Employee
    names = {m.code: (m.full_name, m.mobile, m.role.name) for m in
             StaffMember.objects.filter(code__in=codes).select_related("role")}
    for e in Employee.objects.filter(code__in=codes):
        names.setdefault(e.code, (e.full_name, e.mobile, "HR record"))
    return names


@never_cache
@access.portal_login_required
def executive_sales(request):
    from django.db.models import Count, Sum

    qs, f, office, month_start = _sales_scope(request)
    rows = list(qs.values("executive_code").annotate(
        total=Count("id"), month=Count("id", filter=Q(created_at__gte=month_start)),
        live=Count("id", filter=Q(erp_job__status=ClientJob.LIVE)),
        rejected=Count("id", filter=Q(erp_job__status=ClientJob.REJECTED)),
        cameras=Sum("camera_count"), amount=Sum("amount"), asset=Sum("asset_amount")).order_by("-total", "executive_code"))
    names = _names([r["executive_code"] for r in rows])
    for r in rows:
        r["name"], r["mobile"], r["role"] = names.get(r["executive_code"], ("(code not found)", "", ""))
        r["in_progress"] = r["total"] - r["live"] - r["rejected"]
    totals = {k: sum((r[k] or 0) for r in rows) for k in ("total", "month", "live", "cameras", "amount", "asset")}
    return render(request, "erp/executive_sales.html",
                  _ctx(request, rows=rows, f=f, office=office, totals=totals, pay=access.sees_payments(request.user)))


@never_cache
@access.portal_login_required
def executive_clients(request, code):
    import csv

    from django.http import HttpResponse
    from django.utils import timezone

    qs, f, office, _ = _sales_scope(request)
    qs = qs.filter(executive_code=code).select_related("erp_job").order_by("-created_at")
    member = access.staff_of(request.user)
    if not office and (member is None or member.code != code):
        raise Http404
    pay = access.sees_payments(request.user)
    if request.GET.get("export") == "csv" and office:
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="clients-%s-%s.csv"' % (code, timezone.localdate())
        resp.write("﻿")
        w = csv_writer(resp)
        head = ["Received", "Client", "Phone", "Email", "Address", "Landmark", "PIN", "Police station", "Property type",
                "Asset type", "Plan", "Cameras", "Status"]
        if pay:
            head += ["Subscription amount", "Asset amount", "Payment type", "UTR", "Asset UTR"]
        w.writerow(head)
        for s in qs:
            job = getattr(s, "erp_job", None)
            row = [timezone.localtime(s.created_at).strftime("%d-%m-%Y %H:%M"), s.name, s.phone, s.email,
                   (s.address_line1 + (", " + s.address_line2 if s.address_line2 else "")), s.landmark, s.pin_code,
                   s.police_station, s.property_type, s.asset_type, s.plan, s.camera_count,
                   job.get_status_display() if job else "Not in the ERP workflow"]
            if pay:
                row += [s.amount, s.asset_amount, s.payment_type, s.utr_number, s.asset_utr_number]
            w.writerow(row)
        return resp
    name = _names([code]).get(code, ("(code not found)", "", ""))
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/executive_clients.html",
                  _ctx(request, code=code, name=name, page=page, f=f, office=office, pay=pay,
                       total=page.paginator.count))


# ---------------------------------------------------------------------------
# Observer assignments: which CCTV Observer handles which client, and the camera names
# ---------------------------------------------------------------------------

def camera_names(job, assignments):
    """'<client> – Cam 01'... numbered across the whole client, in assignment order (a split client
    keeps one numbering: Cam 01–20 with the first observer, Cam 21–30 with the next)."""
    out, n = {}, 0
    for a in sorted(assignments, key=lambda x: (x.assigned_at, x.pk)):
        out[a.pk] = ["%s – Cam %02d" % (job.subscription.name, n + i + 1) for i in range(a.cameras)]
        n += a.cameras
    return out


@never_cache
@access.portal_login_required
def observer_assignments(request):
    from collections import defaultdict

    from .models import ObserverAssignment

    u = request.user
    member = access.staff_of(u)
    sees_all = access.is_super_admin(u) or access.can(u, "manage_clients") or access.can(u, "view_clients")
    if not sees_all and not (member and access.can(u, "observe_cameras")):
        raise PermissionDenied("Your role cannot open observer assignments.")
    members = workflow.observers() if sees_all else [member]
    loads = workflow.observer_loads(members)
    live = (ObserverAssignment.objects.filter(job__status=ClientJob.LIVE)
            .select_related("job__subscription", "observer"))
    if not sees_all:
        live = live.filter(job__assignments__observer=member).distinct()
    by_job = defaultdict(list)
    for a in live:
        by_job[a.job_id].append(a)
    names = {}
    for job_id, items in by_job.items():
        names.update(camera_names(items[0].job, items))
    q = request.GET.get("q", "").strip().lower()
    rows = []
    for m in members:
        mine = []
        for a in sorted((x for items in by_job.values() for x in items if x.observer_id == m.pk),
                        key=lambda x: x.assigned_at, reverse=True):
            s = a.job.subscription
            cams = names.get(a.pk, [])
            if q and q not in s.name.lower() and q not in m.full_name.lower() and not any(q in c.lower() for c in cams):
                continue
            mine.append({"a": a, "job": a.job, "s": s, "cams": cams,
                         "shared": len(by_job[a.job_id]) > 1})
        if q and not mine and q not in m.full_name.lower():
            continue
        load = loads.get(m.pk, 0)
        rows.append({"m": m, "load": load, "free": max(0, 20 - load), "pct": min(100, round(load * 100 / 20)),
                     "clients": mine})
    waiting = ClientJob.objects.filter(status=ClientJob.WAITING).select_related("subscription") if sees_all else []
    totals = {"observers": len(members), "cameras": sum(loads.values()), "clients": len(by_job),
              "free": sum(max(0, 20 - v) for v in loads.values())}
    return render(request, "erp/observer_assignments.html",
                  _ctx(request, rows=rows, waiting=waiting, totals=totals, sees_all=sees_all, q=request.GET.get("q", "")))
