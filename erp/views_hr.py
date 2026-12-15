"""
HR Section inside the ERP: employee records with personal details, address, post, identity
documents, police verification and education. HR logins and the Super Admin only.

It uses the same form (and so the same checks) as the HR Section of the admin panel.
"""
import csv

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.admin import EmployeeForm
from website.filepreview import INLINE_EXTS
from website.models import Employee, JobOpening, PoliceStation

from . import access
from .views import _ctx as _base_ctx
from website.security import csv_writer


def _ctx(request, **extra):
    return _base_ctx(request, nav_on="erp:hr_list", **extra)

PAGE_SIZE = 30
hr_only = access.require("manage_hr_records")

# (field, label, icon, accepted types for the file picker)
DOCUMENTS = [
    ("photo", "Passport-size photo", "person", "image/jpeg,image/png,image/webp"),
    ("pan_document", "PAN card", "badge", "application/pdf,image/jpeg,image/png"),
    ("voter_document", "Voter card", "how_to_vote", "application/pdf,image/jpeg,image/png"),
    ("aadhaar_document", "Aadhaar card", "fingerprint", "application/pdf,image/jpeg,image/png"),
    ("passport_document", "Passport (optional)", "travel_explore", "application/pdf,image/jpeg,image/png"),
    ("police_verification_document", "Police verification", "local_police", "application/pdf,image/jpeg,image/png"),
    ("education_document", "Education certificate", "school", "application/pdf"),
]
DOC_FIELDS = {d[0] for d in DOCUMENTS}
ACCEPT = {d[0]: d[3] for d in DOCUMENTS}

# form layout: (section title, Material icon, rows of field names; a row holds 1-2 fields)
SECTIONS = [
    ("Personal details", "person", [["first_name", "last_name"], ["photo"], ["blood_group", "qualification"]]),
    ("Contact", "call", [["mobile", "whatsapp"], ["email"]]),
    ("Address", "home", [["address_line"], ["village_town", "post_office"], ["district", "police_station"], ["pin_code"]]),
    ("Post", "work", [["post"]]),
    ("Identity documents", "badge", [["pan_number", "pan_document"], ["voter_number", "voter_document"],
                                     ["aadhaar_number", "aadhaar_document"], ["passport_number", "passport_document"]]),
    ("Police verification", "local_police", [["police_verification_status"], ["police_verification_document"]]),
    ("Education & experience", "school", [["education_document"], ["has_experience"],
                                          ["experience_field", "experience_years"], ["other_skills"]]),
    ("Payroll", "account_balance_wallet", [["payroll"], ["vendor"]]),
    ("Status", "toggle_on", [["is_active"]]),
]


class HrRecordForm(EmployeeForm):
    """The admin's HR form, shown with the ERP's own widgets."""

    class Meta(EmployeeForm.Meta):
        exclude = ["police_verification_due"]  # set automatically
        fields = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["has_experience"].widget = forms.RadioSelect(choices=f["has_experience"].choices)
        f["police_verification_status"].widget = forms.RadioSelect(choices=f["police_verification_status"].choices)
        f["other_skills"].widget = forms.Textarea(attrs={"rows": 3})
        f["district"].empty_label = "Choose district"
        f["police_station"].empty_label = "Choose police station"
        f["post"].empty_label = "Choose post"
        f["payroll"].widget = forms.RadioSelect(choices=f["payroll"].choices[-2:] if f["payroll"].choices[0][0] == ""
                                                else f["payroll"].choices)
        from .models import Vendor
        f["vendor"].queryset = Vendor.objects.filter(supplies_manpower=True, is_active=True).order_by("name")
        f["vendor"].empty_label = "Choose the manpower vendor"
        f["vendor"].required = False
        for name, first in (("blood_group", "Choose blood group"), ("qualification", "Choose qualification")):
            f[name].choices = [("", first)] + [c for c in f[name].choices if c[0] != ""]
        f["police_station"].queryset = PoliceStation.objects.filter(is_active=True).prefetch_related("districts")
        for name in DOC_FIELDS:
            f[name].widget = forms.FileInput(attrs={"accept": ACCEPT[name]})
        hints = {"mobile": ("tel", "numeric"), "whatsapp": ("tel", "numeric"), "pin_code": ("text", "numeric"),
                 "aadhaar_number": ("text", "numeric")}
        for name, (typ, mode) in hints.items():
            f[name].widget.input_type = typ
            f[name].widget.attrs["inputmode"] = mode
        f["pan_number"].widget.attrs.update({"style": "text-transform:uppercase", "autocapitalize": "characters"})
        f["email"].widget.attrs["autocomplete"] = "off"
        f["experience_years"].widget.attrs.update({"step": "0.5", "min": "0"})

    def clean(self):
        data = super().clean()
        # optional passport: "Remove" tick box on the edit page
        if self.data.get("passport_document-remove") == "1" and not self.files.get("passport_document"):
            data["passport_document"] = False
            errs = self.errors.get("passport_number")
            if errs and list(errs) == ["Enter the passport number for the uploaded passport."]:
                del self.errors["passport_number"]
        return data


def _police_map():
    """{district id: [[station id, name], ...]} for the district -> police station picker."""
    out = {}
    for ps in PoliceStation.objects.filter(is_active=True).prefetch_related("districts"):
        for d in ps.districts.all():
            out.setdefault(str(d.pk), []).append([ps.pk, str(ps)])
    for v in out.values():
        v.sort(key=lambda x: x[1])
    return out


def doc_status(e):
    """(documents uploaded, documents needed) — same rule as the admin list."""
    needed = ["photo", "education_document", "pan_document", "voter_document", "aadhaar_document"]
    if e.police_verification_status == "submitted" or (e.needs_police_verification
                                                       and e.police_verification_status != "pending"):
        needed.append("police_verification_document")
    return sum(1 for n in needed if getattr(e, n)), len(needed)


def pv_badge(e):
    """(text, badge class) for the police verification state."""
    s = e.police_verification_status
    if s == "submitted":
        return "Submitted", "ok"
    if s == "pending":
        due = e.police_verification_due
        if e.police_verification_overdue:
            return "Overdue since %s" % due.strftime("%d %b %Y"), "off"
        if due:
            left = (due - timezone.localdate()).days
            return "Due %s · %d day%s left" % (due.strftime("%d %b"), left, "" if left == 1 else "s"), "low"
        return "Due within 1 month", "low"
    if s == "not_required":
        return "Not required", ""
    return "Not set", "off"


def masked_aadhaar(number):
    return ("XXXX XXXX " + number[-4:]) if number and len(number) >= 4 else ""


def _rows(qs):
    rows = []
    for e in qs:
        have, need = doc_status(e)
        rows.append({"e": e, "have": have, "need": need, "pv": pv_badge(e)})
    return rows


@never_cache
@hr_only
def hr_list(request):
    today = timezone.localdate()
    qs = Employee.objects.select_related("post", "district", "police_station")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "active")
    post = request.GET.get("post", "")
    pv = request.GET.get("pv", "")
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        cond = (Q(code__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q)
                | Q(village_town__icontains=q) | Q(pan_number__iexact=q) | Q(voter_number__iexact=q))
        if digits:
            cond |= Q(mobile__contains=digits) | Q(whatsapp__contains=digits) | Q(pin_code=digits)
        if len(q.split()) > 1:
            first, last = q.split(None, 1)
            cond |= Q(first_name__icontains=first, last_name__icontains=last)
        qs = qs.filter(cond)
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "left":
        qs = qs.filter(is_active=False)
    if post.isdigit():
        qs = qs.filter(post_id=int(post))
    if pv == "overdue":
        qs = qs.filter(police_verification_status="pending", police_verification_due__lt=today)
    elif pv == "pending":
        qs = qs.filter(police_verification_status="pending")
    elif pv == "missing":
        qs = qs.filter(police_verification_status="")
    elif pv in ("submitted", "not_required"):
        qs = qs.filter(police_verification_status=pv)
    if request.GET.get("export") == "csv":
        return _csv(qs)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    active = Employee.objects.filter(is_active=True)
    incomplete = sum(1 for e in active.select_related("post") if doc_status(e)[0] < doc_status(e)[1])
    totals = {
        "active": active.count(),
        "left": Employee.objects.filter(is_active=False).count(),
        "overdue": active.filter(police_verification_status="pending", police_verification_due__lt=today).count(),
        "due": active.filter(police_verification_status="pending", police_verification_due__gte=today).count(),
        "incomplete": incomplete,
    }
    filters = request.GET.copy()
    filters.pop("page", None)
    from .views_jobs import hr_tabs

    return render(request, "erp/hr_list.html", _ctx(
        request, tabs=hr_tabs("employees"), page=page, rows=_rows(page.object_list), q=q, status=status, post=post, pv=pv, totals=totals,
        posts=JobOpening.objects.order_by("title"), query=filters.urlencode(),
        pv_choices=[("submitted", "Submitted"), ("pending", "Due within 1 month"), ("overdue", "Overdue"),
                    ("not_required", "Not required"), ("missing", "Not set")]))


def _csv(qs):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="hr-records-%s.csv"' % timezone.localdate().isoformat()
    resp.write("﻿")
    w = csv_writer(resp)
    w.writerow(["Code", "First name", "Last name", "Active", "Post", "Mobile", "WhatsApp", "Email", "Blood group",
                "Qualification", "Address", "Village / town", "Post office", "District", "Police station", "PIN",
                "PAN", "Voter card", "Aadhaar (last 4)", "Passport", "Police verification", "PV due",
                "Documents", "Experience", "Experience field", "Years", "Created"])
    for e in qs:
        have, need = doc_status(e)
        w.writerow([e.code, e.first_name, e.last_name, "Yes" if e.is_active else "No", e.post or "", e.mobile,
                    e.whatsapp, e.email, e.blood_group, e.get_qualification_display(), e.address_line, e.village_town,
                    e.post_office, e.district or "", e.police_station or "", e.pin_code, e.pan_number, e.voter_number,
                    masked_aadhaar(e.aadhaar_number), e.passport_number, pv_badge(e)[0],
                    e.police_verification_due or "", "%d/%d" % (have, need), e.get_has_experience_display(),
                    e.experience_field, e.experience_years or "", e.created_at.strftime("%d %b %Y")])
    return resp


def _layout(form):
    """Sections -> rows -> bound fields, for the template."""
    return [(title, icon, [[form[n] for n in row] for row in rows]) for title, icon, rows in SECTIONS]


@never_cache
@hr_only
@require_http_methods(["GET", "POST"])
def hr_edit(request, pk=None):
    from website.models import JobApplication

    from .views_jobs import hr_tabs, initial_from_application

    emp = get_object_or_404(Employee, pk=pk) if pk else None
    # "Create HR record" on a job application: start from the applicant's details
    app_id = request.GET.get("from_application", "")
    application = JobApplication.objects.filter(pk=int(app_id)).first() if (emp is None and app_id.isdigit()) else None
    initial = initial_from_application(application) if application else None
    form = HrRecordForm(request.POST or None, request.FILES or None, instance=emp, initial=initial)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            if emp is None:
                messages.success(request, "HR record saved. Executive code %s created." % saved.code)
                if application:
                    note = "HR record %s created on %s." % (saved.code, timezone.localdate().strftime("%d %b %Y"))
                    application.status = "done"
                    application.admin_notes = (application.admin_notes + "\n" + note).strip()
                    application.save(update_fields=["status", "admin_notes"])
            else:
                messages.success(request, "Changes saved for %s." % saved.full_name)
            return redirect("erp:hr_detail", saved.pk)
        messages.error(request, "Please correct the highlighted fields below.")
    return render(request, "erp/hr_form.html", _ctx(
        request, form=form, emp=emp, sections=_layout(form), police_map=_police_map(), application=application,
        documents={name: (label, icon) for name, label, icon, _ in DOCUMENTS}, tabs=hr_tabs("employees")))


@never_cache
@hr_only
def hr_detail(request, pk):
    e = get_object_or_404(Employee.objects.select_related("post", "district", "police_station"), pk=pk)
    have, need = doc_status(e)
    numbers = {"pan_document": e.pan_number, "voter_document": e.voter_number, "aadhaar_document": e.aadhaar_number,
               "passport_document": e.passport_number}
    docs = []
    for name, label, icon, _ in DOCUMENTS:
        f = getattr(e, name)
        if name == "passport_document" and not f:
            continue  # optional
        if name == "police_verification_document" and not f and e.police_verification_status != "submitted":
            continue
        ext = f.name.rsplit(".", 1)[-1].upper() if f and "." in f.name else ""
        docs.append({"name": name, "label": label, "icon": icon, "file": f, "ext": ext, "number": numbers.get(name, "")})
    from .models import Recruitment
    from .views_jobs import hr_tabs

    same = Q(application__email__iexact=e.email) if e.email else Q(pk=None)
    if e.mobile:
        same |= Q(application__phone=e.mobile)
    offer = (Recruitment.objects.filter(same, offer_sent_at__isnull=False).select_related("application")
             .order_by("-offer_sent_at").first())
    return render(request, "erp/hr_detail.html", _ctx(
        request, tabs=hr_tabs("employees"), e=e, offer=offer, have=have, need=need, pct=int(100 * have / need) if need else 100, pv=pv_badge(e), docs=docs))


@hr_only
@require_POST
def hr_toggle(request, pk):
    e = get_object_or_404(Employee, pk=pk)
    e.is_active = not e.is_active
    e.save(update_fields=["is_active", "updated_at"])
    messages.success(request, ("%s is active again." if e.is_active else
                               "%s marked as left. The code stays reserved.") % e.full_name)
    return redirect("erp:hr_detail", e.pk)


@never_cache
@hr_only
def hr_file(request, pk, field):
    """An HR document, shown in the browser (images / PDF) or downloaded with ?download=1."""
    if field not in DOC_FIELDS:
        raise Http404
    e = get_object_or_404(Employee, pk=pk)
    f = getattr(e, field)
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    ext = ("." + f.name.rsplit(".", 1)[-1].lower()) if "." in f.name else ""
    inline = ext in INLINE_EXTS and request.GET.get("download") != "1"
    label = dict((d[0], d[1]) for d in DOCUMENTS)[field].split(" (")[0].replace(" ", "-").lower()
    resp = FileResponse(fh, as_attachment=not inline, filename="%s-%s%s" % (e.code, label, ext))
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    resp["Referrer-Policy"] = "no-referrer"
    return resp
