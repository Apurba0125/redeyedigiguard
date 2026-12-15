"""
HR Section, part 3: recruitment emails and letters for a job application, letter settings,
and the applicant's public "accept / decline offer" page.
"""
import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import UploadedFile
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.models import JobApplication
from website.validators import check_upload

from . import access, recruitment as R
from .models import EmailLog, LetterSettings, Notification, OfferRevision, Recruitment
from .views_hr import _ctx, hr_only

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
TIME = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


class InterviewForm(forms.Form):
    interview_date = forms.DateField(label="Interview date", widget=DATE)
    interview_time = forms.TimeField(label="Time", widget=TIME)
    interview_mode = forms.ChoiceField(label="Interview", choices=Recruitment.MODES, widget=forms.RadioSelect)
    meeting_link = forms.URLField(label="Meeting link (online)", required=False, max_length=300,
                                  widget=forms.URLInput(attrs={"placeholder": "https://meet.google.com/…"}))
    interview_address = forms.CharField(label="Interview address (offline)", required=False, max_length=300)
    interview_documents = forms.CharField(label="Documents to bring (one per line)", required=False,
                                          widget=forms.Textarea(attrs={"rows": 6}))
    interview_note = forms.CharField(label="Note for the applicant (optional)", required=False, max_length=300,
                                     widget=forms.TextInput(attrs={"placeholder": "e.g. Ask for Mr. Das at the reception"}))

    def clean_interview_date(self):
        d = self.cleaned_data["interview_date"]
        if d < timezone.localdate():
            raise forms.ValidationError("Choose today or a later date.")
        return d

    def clean(self):
        data = super().clean()
        if data.get("interview_mode") == "online" and not data.get("meeting_link"):
            self.add_error("meeting_link", "Paste the meeting link for an online interview.")
        if data.get("interview_mode") == "offline" and not (data.get("interview_address") or "").strip():
            self.add_error("interview_address", "Enter the address for an offline interview.")
        return data


class OfferForm(forms.Form):
    designation = forms.CharField(label="Position / designation", max_length=100)
    monthly_salary = forms.IntegerField(label="Monthly salary (₹, gross)", min_value=1000, max_value=10_000_000,
                                        widget=forms.NumberInput(attrs={"step": "500"}))
    joining_date = forms.DateField(label="Date of joining", widget=DATE)
    work_location = forms.CharField(label="Place of work", max_length=300)
    duty_timing = forms.CharField(label="Working hours / shift", max_length=80, required=False,
                                  widget=forms.TextInput(attrs={"placeholder": "e.g. 10:30 PM – 6:30 AM (Night shift)"}))
    probation_months = forms.IntegerField(label="Probation (months)", min_value=0, max_value=24)
    reporting_to = forms.CharField(label="Reports to (optional)", max_length=100, required=False)
    offer_valid_until = forms.DateField(label="Accept by", widget=DATE)
    other_terms = forms.CharField(label="Other terms (optional, one per line)", required=False,
                                  widget=forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. Travel allowance Rs. 1,000 per month"}))

    def clean(self):
        data = super().clean()
        today = timezone.localdate()
        if data.get("joining_date") and data["joining_date"] < today:
            self.add_error("joining_date", "Choose today or a later date.")
        if data.get("offer_valid_until") and data["offer_valid_until"] < today:
            self.add_error("offer_valid_until", "Choose today or a later date.")
        return data


class ReviseForm(OfferForm):
    """The Super Admin changes an offer that was already accepted (the person may already be working)."""
    offer_valid_until = None
    reporting_time = forms.TimeField(label="Reporting time", widget=TIME)
    reporting_address = forms.CharField(label="Report at (address in the joining letter)", max_length=300)
    note = forms.CharField(label="Message to the employee (optional, added to the letter)", max_length=300,
                           required=False, widget=forms.TextInput(attrs={
                               "placeholder": "e.g. Your joining is moved because the site opens later"}))

    def __init__(self, *args, joining_sent=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not joining_sent:
            del self.fields["reporting_time"], self.fields["reporting_address"]

    def clean(self):
        data = forms.Form.clean(self)  # not OfferForm's: a joining date in the past is right for someone who joined
        d = data.get("joining_date")
        if d and abs((d - timezone.localdate()).days) > 2 * 366 and "joining_date" in self.changed_data:
            self.add_error("joining_date", "Check the year of this date.")
        return data


class JoiningForm(forms.Form):
    joining_date = forms.DateField(label="Joining date", widget=DATE)
    reporting_time = forms.TimeField(label="Reporting time", widget=TIME)
    reporting_address = forms.CharField(label="Report at (address)", max_length=300)
    joining_documents = forms.CharField(label="Documents to bring (one per line)", required=False,
                                        widget=forms.Textarea(attrs={"rows": 6}))


class LetterSettingsForm(forms.ModelForm):
    class Meta:
        model = LetterSettings
        exclude = ["updated_at"]
        widgets = {"interview_documents": forms.Textarea(attrs={"rows": 7}),
                   "joining_documents": forms.Textarea(attrs={"rows": 7}),
                   "reporting_time": TIME, "signature": forms.FileInput(attrs={"accept": "image/png,image/jpeg"})}

    def clean(self):
        data = super().clean()
        sig = data.get("signature")
        if isinstance(sig, UploadedFile):
            error = check_upload(sig, allow_images=True)
            if error:
                self.add_error("signature", error)
        if self.data.get("signature-remove") == "1" and not self.files.get("signature"):
            data["signature"] = False
        return data


# ---------------------------------------------------------------------------
# Starting values for each form
# ---------------------------------------------------------------------------

def interview_initial(rec, cfg):
    if rec.interview_date:
        return {k: getattr(rec, k) for k in InterviewForm.base_fields}
    return {"interview_date": timezone.localdate() + datetime.timedelta(days=2), "interview_time": datetime.time(11, 0),
            "interview_mode": "offline", "interview_address": cfg.interview_address,
            "interview_documents": cfg.interview_documents}


def offer_initial(rec, cfg):
    if rec.designation:
        return {k: getattr(rec, k) for k in OfferForm.base_fields}
    job = rec.application.job
    today = timezone.localdate()
    timing = " · ".join(x for x in [job.duty_timing if job else "", job.shift if job else ""] if x)
    return {"designation": rec.application.position, "monthly_salary": job.monthly_salary if job else None,
            "joining_date": today + datetime.timedelta(days=7), "work_location": cfg.office_address,
            "duty_timing": timing, "probation_months": cfg.probation_months,
            "offer_valid_until": today + datetime.timedelta(days=cfg.offer_valid_days)}


def joining_initial(rec, cfg):
    return {"joining_date": rec.joining_date, "reporting_time": rec.reporting_time or cfg.reporting_time,
            "reporting_address": rec.reporting_address or rec.work_location or cfg.office_address,
            "joining_documents": rec.joining_documents or cfg.joining_documents}


def revise_form(rec, data=None):
    names = [n for n, _ in R.REVISE_FIELDS + R.REVISE_JOINING_FIELDS]
    return ReviseForm(data, initial={n: getattr(rec, n) for n in names}, prefix="rv",
                      joining_sent=rec.stage == Recruitment.JOINING)


def recruit_context(request, a):
    """The recruitment card on the job application page."""
    rec = R.recruitment_for(a)
    cfg = LetterSettings.load()
    return {"rec": rec, "cfg": cfg, "email_ready": R.email_ready(),
            "interview_form": InterviewForm(initial=interview_initial(rec, cfg), prefix="iv"),
            "offer_form": OfferForm(initial=offer_initial(rec, cfg), prefix="of"),
            "joining_form": JoiningForm(initial=joining_initial(rec, cfg), prefix="jn"),
            "revise_form": revise_form(rec) if access.is_super_admin(request.user)
            and rec.stage in (Recruitment.ACCEPTED, Recruitment.JOINING) else None,
            "revisions": rec.revisions.select_related("by"),
            "emails": rec.emails.all()[:20], "steps": steps(rec)}


def steps(rec):
    S = Recruitment
    order = [S.APPLIED, S.INTERVIEW, S.OFFERED, S.ACCEPTED, S.JOINING]
    labels = ["Applied", "Interview", "Offer sent", "Accepted", "Joining letter"]
    pos = order.index(rec.stage) if rec.stage in order else (2 if rec.stage == S.DECLINED else -1)
    out = []
    for i, label in enumerate(labels):
        state = "done" if i < pos or (i == pos and rec.stage == S.JOINING) else ("now" if i == pos else "")
        out.append((label, state))
    return out


def _report(request, log, what):
    if log.status == "sent":
        messages.success(request, "%s emailed to %s." % (what, log.to))
    elif log.status == "saved":
        messages.warning(request, "%s prepared for %s — but email is not set up on this server yet, so it was "
                                  "saved, not sent. Open it under “Emails” below." % (what, log.to))
    else:
        messages.error(request, "%s could not be emailed: %s" % (what, log.error))


def _pdf_response(data, name, inline=True):
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = '%s; filename="%s"' % ("inline" if inline else "attachment", name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------------------
# HR actions (POST from the job application page)
# ---------------------------------------------------------------------------

@hr_only
@require_POST
def recruit_step(request, pk, step):
    a = get_object_or_404(JobApplication, pk=pk)
    rec = R.recruitment_for(a)
    preview = request.POST.get("do") == "preview"
    try:
        if step == "interview":
            form = InterviewForm(request.POST, prefix="iv")
            if not form.is_valid():
                return _invalid(request, a, "interview_form", form)
            _report(request, R.send_interview(rec, form.cleaned_data, request.user), "Interview invitation")
        elif step == "offer":
            form = OfferForm(request.POST, prefix="of")
            if not form.is_valid():
                return _invalid(request, a, "offer_form", form)
            if preview:
                R.apply_offer(rec, form.cleaned_data)
                return _pdf_response(R.offer_pdf(rec, "DRAFT — not sent"), "Offer-letter-preview.pdf")
            _report(request, R.send_offer(rec, form.cleaned_data, request.user, request), "Offer letter")
        elif step == "joining":
            form = JoiningForm(request.POST, prefix="jn")
            if not form.is_valid():
                return _invalid(request, a, "joining_form", form)
            if preview:
                R.apply_joining(rec, form.cleaned_data)
                return _pdf_response(R.joining_pdf(rec, "DRAFT — not sent"), "Joining-letter-preview.pdf")
            _report(request, R.send_joining(rec, form.cleaned_data, request.user), "Joining letter")
        elif step == "revise":
            if not access.is_super_admin(request.user):
                raise PermissionDenied("Only the Super Admin can change an accepted offer.")
            form = revise_form(rec, request.POST)
            if not form.is_valid():
                return _invalid(request, a, "revise_form", form)
            if preview:
                return _pdf_response(R.revision_preview(rec, form.cleaned_data), "Revised-offer-preview.pdf")
            _report(request, R.revise_offer(rec.pk, form.cleaned_data, request.user), "Revised offer letter")
        elif step == "accepted":
            R.respond_offer(rec, True, request.POST.get("note", ""), by_hr=request.user)
            messages.success(request, "Marked as accepted. You can now send the joining letter.")
        elif step == "declined":
            R.respond_offer(rec, False, request.POST.get("note", ""), by_hr=request.user)
            messages.success(request, "Marked as declined.")
        elif step == "reject":
            R.reject(rec)
            messages.success(request, "%s marked as not selected." % a.name)
        else:
            raise Http404
    except R.StepError as exc:
        messages.error(request, str(exc))
    return redirect("erp:job_application", a.pk)


def _invalid(request, a, name, form):
    from .views_jobs import job_application

    messages.error(request, "Please correct the highlighted fields.")
    return job_application(request, a.pk, override={name: form})


@never_cache
@hr_only
def recruit_letter(request, pk, which):
    rec = get_object_or_404(Recruitment, application_id=pk)
    f = {"offer": rec.offer_pdf, "joining": rec.joining_pdf}.get(which)
    return _letter(request, f, R._file_name("Offer-Letter" if which == "offer" else "Joining-Letter", rec))


@never_cache
@hr_only
def recruit_old_letter(request, pk, which):
    """A letter that was replaced when the Super Admin changed the offer."""
    rev = get_object_or_404(OfferRevision.objects.select_related("recruitment__application"), pk=pk)
    f = {"offer": rev.old_offer_pdf, "joining": rev.old_joining_pdf}.get(which)
    return _letter(request, f, R._file_name("Old-Offer-Letter" if which == "offer" else "Old-Joining-Letter",
                                            rev.recruitment))


def _letter(request, f, name):
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    resp = FileResponse(fh, as_attachment=request.GET.get("download") == "1", filename=name,
                        content_type="application/pdf")
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@never_cache
@hr_only
def email_view(request, pk):
    log = get_object_or_404(_hr_emails(request.user), pk=pk)
    if request.GET.get("raw") == "1":
        # the email's own HTML, shown inside a sandboxed frame (no scripts, no same-origin access)
        resp = HttpResponse(log.body_html or "<pre>%s</pre>" % log.body_text)
        resp["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src https: data:; style-src 'unsafe-inline'"
        resp["X-Frame-Options"] = "SAMEORIGIN"
        return resp
    from .views_jobs import hr_tabs
    return render(request, "erp/email_view.html", _ctx(request, log=log, tabs=hr_tabs("applications")))


def _hr_emails(user):
    """The email log HR may read: recruitment emails only. Other emails can carry a client's password-reset link
    or personal details (refunds, renewals), so only the Super Admin sees them; vendor emails are the Manager's."""
    qs = EmailLog.objects.filter(proposal__isnull=True)
    return qs if access.is_super_admin(user) else qs.filter(recruitment__isnull=False)


@never_cache
@hr_only
@require_http_methods(["GET", "POST"])
def letter_settings(request):
    from .views_jobs import hr_tabs

    cfg = LetterSettings.load()
    form = LetterSettingsForm(request.POST or None, request.FILES or None, instance=cfg)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Letter & email settings saved.")
            return redirect("erp:letter_settings")
        messages.error(request, "Please correct the highlighted fields below.")
    return render(request, "erp/letter_settings.html", _ctx(
        request, form=form, cfg=cfg, tabs=hr_tabs("letters"), email_ready=R.email_ready(),
        emails=_hr_emails(request.user).select_related("recruitment__application")[:30]))


@never_cache
@hr_only
def signature_image(request):
    cfg = LetterSettings.load()
    if not cfg.signature:
        raise Http404
    try:
        fh = cfg.signature.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    resp = FileResponse(fh)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------------------
# Pop-up on the screen of HR and the Super Admin when an offer is accepted (static/erp/offer_popup.js asks
# for it every 30 seconds). It stays until that person opens the application, closes it or reads it in the bell.
# ---------------------------------------------------------------------------

POPUP_DAYS = 7


@never_cache
@hr_only
@require_http_methods(["GET", "POST"])
def offer_popup(request):
    """The pop-up as HTML, empty when there is nothing new. POST: close it (marks those notifications read)."""
    notes = Notification.objects.filter(
        user=request.user, is_read=False, message__startswith="Offer accepted",
        created_at__gte=timezone.now() - datetime.timedelta(days=POPUP_DAYS))
    if request.method == "POST":
        notes.filter(pk__in=[n for n in request.POST.getlist("id") if n.isdigit()]).update(is_read=True)
        return HttpResponse(status=204)
    return render(request, "erp/_offer_popup.html", {"notes": list(notes[:4])})


# ---------------------------------------------------------------------------
# Public: the applicant's offer page (link in the offer email; no login)
# ---------------------------------------------------------------------------

def _offer(token):
    if not token or len(token) < 20:
        raise Http404
    return get_object_or_404(Recruitment.objects.select_related("application"), offer_token=token)


@never_cache
@require_http_methods(["GET", "POST"])
def offer_response(request, token):
    rec = _offer(token)
    error = ""
    if request.method == "POST" and rec.stage == Recruitment.OFFERED:
        choice = request.POST.get("choice")
        if choice in ("accept", "decline"):
            try:
                R.respond_offer(rec, choice == "accept", request.POST.get("note", "").strip()[:300])
                return redirect("offer_response", token)
            except R.StepError as exc:
                error = str(exc)
    return render(request, "erp/offer_public.html", {
        "rec": rec, "a": rec.application, "cfg": LetterSettings.load(), "error": error,
        "salary": R.inr(rec.monthly_salary), "salary_words": R.rupees_in_words(rec.monthly_salary),
        "joining": R.long_date(rec.joining_date), "valid_until": R.short_date(rec.offer_valid_until)})


@never_cache
def offer_letter_public(request, token):
    rec = _offer(token)
    if not rec.offer_pdf:
        raise Http404
    try:
        fh = rec.offer_pdf.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    resp = FileResponse(fh, filename=R._file_name("Offer-Letter", rec), content_type="application/pdf")
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["X-Robots-Tag"] = "noindex, nofollow"
    return resp
