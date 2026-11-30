"""
HR Section, part 2: Job openings (the Careers page table on the website) and the job
applications that come in from its Apply form. HR logins and the Super Admin only.
"""
from django import forms
from django.contrib import messages
from django.core.files.uploadedfile import UploadedFile
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.models import STATUS_CHOICES, Employee, JobApplication, JobOpening
from website.validators import check_upload

from .views_hr import _ctx, hr_only

PAGE_SIZE = 30
APP_STATUS = [(k, "Rejected" if k == "rejected" else v) for k, v in STATUS_CHOICES]
STATUS_BADGE = {"new": "new", "in_progress": "low", "done": "ok", "rejected": "off"}


def hr_tabs(active):
    """The tabs at the top of every HR Section page, with counts."""
    from .models import Recruitment
    from .recruitment import email_ready

    return {
        "active": active,
        "employees": Employee.objects.filter(is_active=True).count(),
        "openings": JobOpening.objects.filter(is_active=True).count(),
        "new_apps": JobApplication.objects.filter(status="new").count(),
        "accepted": Recruitment.objects.filter(stage=Recruitment.ACCEPTED).count(),
        "email_ready": email_ready(),
    }


# ---------------------------------------------------------------------------
# Job openings
# ---------------------------------------------------------------------------

class JobOpeningForm(forms.ModelForm):
    class Meta:
        model = JobOpening
        fields = ["title", "department", "job_type", "level", "posted_on", "summary", "monthly_salary", "duty_timing",
                  "shift", "responsibilities", "requirements", "description_pdf", "order", "is_active"]
        widgets = {
            "posted_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "responsibilities": forms.Textarea(attrs={"rows": 6, "placeholder": "One responsibility per line"}),
            "requirements": forms.Textarea(attrs={"rows": 6, "placeholder": "One quality / qualification per line"}),
            "description_pdf": forms.FileInput(attrs={"accept": "application/pdf"}),
            "summary": forms.TextInput(attrs={"placeholder": "One line shown under the position"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["shift"].choices = [("", "Not shown")] + [c for c in self.fields["shift"].choices if c[0]]
        self.fields["monthly_salary"].widget.attrs.update({"min": "0", "step": "500", "placeholder": "e.g. 13000"})
        self.fields["order"].widget.attrs["min"] = "0"

    def clean(self):
        data = super().clean()
        pdf = data.get("description_pdf")
        if isinstance(pdf, UploadedFile):
            error = check_upload(pdf, allow_pdf=True)
            if error:
                self.add_error("description_pdf", error)
        if self.data.get("description_pdf-remove") == "1" and not self.files.get("description_pdf"):
            data["description_pdf"] = False
        return data


@never_cache
@hr_only
def job_openings(request):
    qs = JobOpening.objects.annotate(
        apps=Count("applications"), new_apps=Count("applications", filter=Q(applications__status="new")),
        staff=Count("employees", filter=Q(employees__is_active=True)))
    show = request.GET.get("show", "")
    if show == "live":
        qs = qs.filter(is_active=True)
    elif show == "hidden":
        qs = qs.filter(is_active=False)
    return render(request, "erp/job_openings.html", _ctx(
        request, openings=list(qs), show=show, tabs=hr_tabs("openings"),
        live=JobOpening.objects.filter(is_active=True).count(), hidden=JobOpening.objects.filter(is_active=False).count()))


@never_cache
@hr_only
@require_http_methods(["GET", "POST"])
def job_opening_edit(request, pk=None):
    job = get_object_or_404(JobOpening, pk=pk) if pk else None
    form = JobOpeningForm(request.POST or None, request.FILES or None, instance=job)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            messages.success(request, "%s %s.%s" % (saved.title, "added" if job is None else "saved",
                                                    " It is shown on the Careers page." if saved.is_active else
                                                    " It is hidden from the website."))
            return redirect("erp:job_openings")
        messages.error(request, "Please correct the highlighted fields below.")
    apps = job.applications.count() if job else 0
    return render(request, "erp/job_opening_form.html", _ctx(request, form=form, job=job, apps=apps,
                                                             tabs=hr_tabs("openings")))


@hr_only
@require_POST
def job_opening_action(request, pk, action):
    job = get_object_or_404(JobOpening, pk=pk)
    if action == "toggle":
        job.is_active = not job.is_active
        job.save(update_fields=["is_active"])
        messages.success(request, "%s is %s." % (job.title, "now shown on the Careers page" if job.is_active
                                                  else "hidden from the website"))
    elif action == "delete":
        if job.applications.exists() or job.employees.exists():
            messages.error(request, "%s has applications or employees, so it cannot be deleted. Hide it instead."
                           % job.title)
        else:
            title = job.title
            job.delete()
            messages.success(request, "%s deleted." % title)
    else:
        raise Http404
    return redirect("erp:job_openings")


# ---------------------------------------------------------------------------
# Job applications
# ---------------------------------------------------------------------------

class ApplicationStatusForm(forms.ModelForm):
    class Meta:
        model = JobApplication
        fields = ["status", "admin_notes"]
        widgets = {"status": forms.RadioSelect(choices=APP_STATUS),
                   "admin_notes": forms.Textarea(attrs={"rows": 4, "placeholder": "e.g. Called on 2 Dec, interview on Monday 11 AM"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = APP_STATUS


@never_cache
@hr_only
def job_applications(request):
    qs = JobApplication.objects.select_related("job", "recruitment")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    job = request.GET.get("job", "")
    exp = request.GET.get("exp", "")
    if q:
        digits = "".join(c for c in q if c.isdigit())
        cond = Q(name__icontains=q) | Q(email__icontains=q) | Q(position__icontains=q) | Q(address__icontains=q)
        if digits:
            cond |= Q(phone__contains=digits)
        qs = qs.filter(cond)
    if job.isdigit():
        qs = qs.filter(job_id=int(job))
    if exp in ("Fresher", "Experienced"):
        qs = qs.filter(experience=exp)
    counts = {k: 0 for k, _ in APP_STATUS}
    for row in qs.values("status").annotate(n=Count("id")):
        counts[row["status"]] = row["n"]
    if status in counts:
        qs = qs.filter(status=status)
    else:
        status = ""
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    keep = request.GET.copy()
    keep.pop("page", None)
    no_status = keep.copy()
    no_status.pop("status", None)
    return render(request, "erp/job_applications.html", _ctx(
        request, page=page, q=q, status=status, job=job, exp=exp, tabs=hr_tabs("applications"),
        status_tabs=[(k, l, counts[k]) for k, l in APP_STATUS], total=sum(counts.values()),
        jobs=JobOpening.objects.order_by("title"), query=keep.urlencode(), base_query=no_status.urlencode(),
        badge=STATUS_BADGE))


@never_cache
@hr_only
@require_http_methods(["GET", "POST"])
def job_application(request, pk, override=None):
    a = get_object_or_404(JobApplication.objects.select_related("job"), pk=pk)
    if override is not None:  # a recruitment form came back with errors: show it, change nothing else
        return _application_page(request, a, ApplicationStatusForm(instance=a), override)
    form = ApplicationStatusForm(request.POST or None, instance=a)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Status saved: %s." % dict(APP_STATUS)[a.status])
            return redirect("erp:job_application", a.pk)
        messages.error(request, "Please check the status form.")
    elif a.status == "new":
        # opening an application counts as picking it up
        a.status = "in_progress"
        a.save(update_fields=["status"])
        form = ApplicationStatusForm(instance=a)
    return _application_page(request, a, form, {})


def _application_page(request, a, form, override):
    from .views_recruit import recruit_context

    ext = a.cv.name.rsplit(".", 1)[-1].upper() if a.cv and "." in a.cv.name else ""
    hired = Employee.objects.filter(Q(mobile=a.phone) | Q(email__iexact=a.email)).first() if a.phone or a.email else None
    recruit = recruit_context(request, a)
    recruit.update(override)
    return render(request, "erp/job_application.html", _ctx(
        request, a=a, form=form, cv_ext=ext, hired=hired, tabs=hr_tabs("applications"), badge=STATUS_BADGE,
        others=JobApplication.objects.filter(Q(phone=a.phone) | Q(email__iexact=a.email)).exclude(pk=a.pk)[:5],
        open_form=next(iter(override), ""), **recruit))


@never_cache
@hr_only
def job_application_cv(request, pk):
    a = get_object_or_404(JobApplication, pk=pk)
    if not a.cv:
        raise Http404
    try:
        fh = a.cv.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    ext = ("." + a.cv.name.rsplit(".", 1)[-1].lower()) if "." in a.cv.name else ""
    inline = ext == ".pdf" and request.GET.get("download") != "1"
    name = "CV-%s%s" % ("-".join(a.name.split())[:60] or a.pk, ext)
    resp = FileResponse(fh, as_attachment=not inline, filename=name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    resp["Referrer-Policy"] = "no-referrer"
    return resp


def initial_from_application(a):
    """Starting values for a new HR record made from a job application."""
    first, _, last = (a.name or "").strip().partition(" ")
    initial = {"first_name": first, "last_name": last.strip(), "mobile": a.phone, "whatsapp": a.phone,
               "email": a.email, "address_line": a.address[:200], "post_office": a.post_office, "post": a.job_id,
               "has_experience": "yes" if a.experience == "Experienced" else "no"}
    if a.experience == "Experienced" and a.experience_years:
        initial["experience_years"] = a.experience_years
    return initial
