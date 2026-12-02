import csv

from django import forms
from django.contrib import admin
from django.core.files.uploadedfile import UploadedFile
from django.contrib.admin.widgets import AdminFileWidget
from django.db import models
from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from .filepreview import hr_section_allowed, preview_url
from .models import POLICE_VERIFICATION_CHOICES, YES_NO_CHOICES
from .validators import check_upload, clean_aadhaar, clean_pan, clean_passport, clean_voter, valid_wb_pin
from .models import (
    BrandFilm, ContactPerson, DistributorApplication, DistributorProgram, District, Employee, Enquiry,
    JobApplication, JobOpening, Perk, PoliceStation, Sector, ServiceRule, SiteSettings, Subscription,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


# Every file in the admin opens a preview page in a new tab; downloading is done from there.


def image_preview(field, height=60, link=False):
    if not field:
        return "—"
    img = format_html('<img src="{}" style="height:{}px;border-radius:6px;object-fit:cover" alt="">', field.url, height)
    if not link:
        return img
    return format_html('<a href="{}" target="_blank" rel="noopener" title="Open preview in a new tab">{}</a>',
                       preview_url(field), img)


def file_link(field, label="View file"):
    if not field:
        return "—"
    return format_html('<a href="{}" target="_blank" rel="noopener" title="Opens a preview in a new tab">{} ↗</a>',
                       preview_url(field), label)


class PreviewFileWidget(AdminFileWidget):
    """Upload field whose 'Currently:' link opens the preview page in a new tab."""

    template_name = "admin/website/widgets/preview_file_input.html"

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["preview_url"] = preview_url(value) if self.is_initial(value) else ""
        return context


FILE_WIDGETS = {
    models.FileField: {"widget": PreviewFileWidget},
    models.ImageField: {"widget": PreviewFileWidget},
}


def export_as_csv(modeladmin, request, queryset):
    """Admin action: download the selected rows as a CSV file (opens in Excel)."""
    meta = modeladmin.model._meta
    fields = [f for f in meta.fields]
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="%s-%s.csv"' % (
        meta.model_name, timezone.localdate().isoformat()
    )
    response.write("﻿")  # BOM so Excel shows ₹ and other characters correctly
    writer = csv.writer(response)
    writer.writerow([str(f.verbose_name) for f in fields])
    for obj in queryset:
        row = []
        for f in fields:
            value = getattr(obj, f.name)
            if hasattr(value, "url") and value:
                value = request.build_absolute_uri(preview_url(value))
            elif f.choices:
                value = getattr(obj, "get_%s_display" % f.name)()
            row.append("" if value is None else str(value))
        writer.writerow(row)
    return response


export_as_csv.short_description = "Download selected as CSV"


def mark_status(status, label):
    def action(modeladmin, request, queryset):
        updated = queryset.update(status=status)
        modeladmin.message_user(request, "%d marked as %s." % (updated, label))

    action.__name__ = "mark_%s" % status
    action.short_description = "Mark selected as %s" % label
    return action


# ---------------------------------------------------------------------------
# Website content
# ---------------------------------------------------------------------------


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = [
        ("Company", {"fields": ["brand_name", "legal_name", "phone", "email", "website_url"]}),
        ("Office address", {"fields": ["address_line1", "address_line2", "address_line3"]}),
        ("Pricing", {"fields": ["monthly_rate", "gst_percent"],
                     "description": "The Type A kit (items and price per unit) is set in the staff portal: "
                                    "Stock › Kit recipes (or Kit parts here)."}),
        ("Search engines", {"fields": ["page_title", "meta_description"]}),
    ]

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        # go straight to the single settings form
        from django.shortcuts import redirect

        obj = SiteSettings.load()
        return redirect(reverse("admin:website_sitesettings_change", args=[obj.pk]))


class OrderedAdmin(admin.ModelAdmin):
    list_editable = ["order", "is_active"]
    list_filter = ["is_active"]
    formfield_overrides = FILE_WIDGETS


@admin.register(ContactPerson)
class ContactPersonAdmin(OrderedAdmin):
    list_display = ["label", "email", "order", "is_active"]


@admin.register(Sector)
class SectorAdmin(OrderedAdmin):
    list_display = ["thumb", "title", "icon", "order", "is_active"]
    list_display_links = ["thumb", "title"]
    search_fields = ["title", "description"]
    readonly_fields = ["preview"]
    fields = ["title", "description", "icon", "image", "preview", "order", "is_active"]

    @admin.display(description="Photo")
    def thumb(self, obj):
        return image_preview(obj.image, 44)

    @admin.display(description="Current photo")
    def preview(self, obj):
        return image_preview(obj.image, 160, link=True)


@admin.register(BrandFilm)
class BrandFilmAdmin(OrderedAdmin):
    list_display = ["thumb", "title", "has_video", "order", "is_active"]
    list_display_links = ["thumb", "title"]
    readonly_fields = ["poster_preview", "video_link"]
    fieldsets = [
        (None, {"fields": ["tag", "title", "text", "length"]}),
        ("Streaming video (S3 + CloudFront) — for long videos", {
            "fields": ["stream_url", "preview_url"],
            "description": "Long videos are converted to streaming format and stored in S3 under /video/. "
                           "Enter the links here; the video file below is then only a backup.",
        }),
        ("Video file or YouTube", {"fields": ["video", "video_link", "youtube_url"]}),
        (None, {"fields": ["poster", "poster_preview", "order", "is_active"]}),
    ]

    @admin.display(description="Poster")
    def thumb(self, obj):
        return image_preview(obj.poster, 44)

    @admin.display(description="Video", boolean=True)
    def has_video(self, obj):
        return bool(obj.video or obj.youtube_url or obj.stream_url)

    @admin.display(description="Current poster")
    def poster_preview(self, obj):
        return image_preview(obj.poster, 160, link=True)

    @admin.display(description="Current video")
    def video_link(self, obj):
        return file_link(obj.video, "Play video")


@admin.register(ServiceRule)
class ServiceRuleAdmin(OrderedAdmin):
    list_display = ["title", "icon", "order", "is_active"]
    search_fields = ["title", "text"]


@admin.register(JobOpening)
class JobOpeningAdmin(OrderedAdmin):
    list_display = ["title", "department", "job_type", "level", "monthly_salary", "shift", "posted_on", "has_pdf",
                    "applications_count", "order", "is_active"]
    list_filter = ["is_active", "job_type", "level", "shift", "department"]
    search_fields = ["title", "department"]
    readonly_fields = ["pdf_link"]
    fieldsets = [
        ("Position", {"fields": ["title", "department", "job_type", "level", "posted_on", "summary"]}),
        ("Salary & timing", {"fields": ["monthly_salary", "duty_timing", "shift"]}),
        ("Job details", {"fields": ["responsibilities", "requirements", "description_pdf", "pdf_link"]}),
        ("Website", {"fields": ["order", "is_active"]}),
    ]

    @admin.display(description="PDF", boolean=True)
    def has_pdf(self, obj):
        return bool(obj.description_pdf)

    @admin.display(description="Current PDF")
    def pdf_link(self, obj):
        return file_link(obj.description_pdf, "View PDF")

    @admin.display(description="Applications")
    def applications_count(self, obj):
        n = obj.applications.count()
        url = reverse("admin:website_jobapplication_changelist") + "?job__id__exact=%d" % obj.pk
        return format_html('<a href="{}">{}</a>', url, n)


@admin.register(Perk)
class PerkAdmin(OrderedAdmin):
    list_display = ["title", "icon", "order", "is_active"]


# ---------------------------------------------------------------------------
# Employees / executive codes
# ---------------------------------------------------------------------------


HR_REQUIRED = [
    "first_name", "last_name", "photo", "blood_group", "qualification", "mobile", "whatsapp", "email",
    "village_town", "post_office", "district", "police_station", "pin_code", "post",
    "pan_number", "pan_document", "voter_number", "voter_document", "aadhaar_number", "aadhaar_document",
    "police_verification_status", "education_document", "has_experience",
]
HR_FILE_RULES = {
    "photo": {"allow_images": True},
    "education_document": {"allow_pdf": True},
    "pan_document": {"allow_pdf": True, "allow_images": True},
    "voter_document": {"allow_pdf": True, "allow_images": True},
    "aadhaar_document": {"allow_pdf": True, "allow_images": True},
    "passport_document": {"allow_pdf": True, "allow_images": True},
    "police_verification_document": {"allow_pdf": True, "allow_images": True},
}


class EmployeeForm(forms.ModelForm):
    """HR record form: required fields, Indian ID number checks and real-content checks for uploads."""

    # typed with spaces ("2345 6789 0124"); stored as 12 digits after checking
    aadhaar_number = forms.CharField(label="Aadhaar number", max_length=20,
                                     help_text="12 digits; spaces are fine.")
    pan_number = forms.CharField(label="PAN number", max_length=14, help_text="e.g. ABCDE1234F")

    class Meta:
        model = Employee
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in HR_REQUIRED:
            if name in self.fields:
                self.fields[name].required = True
        for name, choices in [("has_experience", YES_NO_CHOICES), ("police_verification_status", POLICE_VERIFICATION_CHOICES)]:
            if name in self.fields:
                self.fields[name].choices = choices  # radio buttons without an empty "None" option
        if "district" in self.fields:
            self.fields["district"].queryset = District.objects.filter(is_active=True)
        if "police_station" in self.fields:
            self.fields["police_station"].queryset = PoliceStation.objects.filter(is_active=True)
        if "post" in self.fields:
            self.fields["post"].queryset = JobOpening.objects.all()

    def _id(self, name, cleaner, optional=False):
        value = (self.cleaned_data.get(name) or "").strip()
        if optional and not value:
            return ""
        try:
            return cleaner(value)
        except ValueError as exc:
            raise forms.ValidationError(str(exc))

    def clean_pan_number(self):
        return self._id("pan_number", clean_pan)

    def clean_voter_number(self):
        return self._id("voter_number", clean_voter)

    def clean_aadhaar_number(self):
        return self._id("aadhaar_number", clean_aadhaar)

    def clean_passport_number(self):
        return self._id("passport_number", clean_passport, optional=True)

    def clean_pin_code(self):
        pin = (self.cleaned_data.get("pin_code") or "").strip()
        if not valid_wb_pin(pin):
            raise forms.ValidationError("Enter a valid 6-digit West Bengal PIN code (starts with 70–74).")
        return pin

    def clean(self):
        data = super().clean()
        for name, rules in HR_FILE_RULES.items():
            upload = data.get(name)
            if isinstance(upload, UploadedFile):  # only newly uploaded files
                error = check_upload(upload, **rules)
                if error:
                    self.add_error(name, error)
        if data.get("passport_document") and not data.get("passport_number"):
            self.add_error("passport_number", "Enter the passport number for the uploaded passport.")
        return data


class PoliceVerificationFilter(admin.SimpleListFilter):
    title = "police verification"
    parameter_name = "pv"

    def lookups(self, request, model_admin):
        return [("submitted", "Submitted"), ("pending", "Due within 1 month"), ("overdue", "Overdue"),
                ("not_required", "Not required"), ("missing", "Not set")]

    def queryset(self, request, queryset):
        today = timezone.localdate()
        v = self.value()
        if v == "overdue":
            return queryset.filter(police_verification_status="pending", police_verification_due__lt=today)
        if v == "pending":
            return queryset.filter(police_verification_status="pending")
        if v == "missing":
            return queryset.filter(police_verification_status="")
        if v in ("submitted", "not_required"):
            return queryset.filter(police_verification_status=v)
        return queryset


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    """HR Section — superusers only (personal data and identity documents)."""

    form = EmployeeForm
    formfield_overrides = FILE_WIDGETS
    list_display = ["code", "hr_photo", "full_name_col", "post", "mobile", "district", "police_verification_col",
                    "documents_col", "is_active", "subscriptions_count"]
    list_display_links = ["code", "hr_photo", "full_name_col"]
    list_filter = ["is_active", "post", PoliceVerificationFilter, "blood_group", "qualification", "district"]
    search_fields = ["code", "first_name", "last_name", "mobile", "whatsapp", "email", "pan_number", "voter_number",
                     "village_town", "pin_code"]
    readonly_fields = ["code", "created_at", "updated_at", "police_verification_due", "photo_preview"]
    autocomplete_fields = ["police_station"]
    radio_fields = {"has_experience": admin.HORIZONTAL, "police_verification_status": admin.VERTICAL}
    actions = [export_as_csv]
    list_per_page = 50

    class Media:
        js = ["website/admin/hr.js"]

    # ---- superusers, and ERP HR logins (role capability "manage_hr_records") ----
    def _allowed(self, request):
        return hr_section_allowed(request.user)

    def has_module_permission(self, request):
        return self._allowed(request)

    def has_view_permission(self, request, obj=None):
        return self._allowed(request)

    def has_add_permission(self, request):
        return self._allowed(request)

    def has_change_permission(self, request, obj=None):
        return self._allowed(request)

    def has_delete_permission(self, request, obj=None):
        return self._allowed(request)

    def get_fieldsets(self, request, obj=None):
        sets = [
            ("Personal details", {"fields": [("first_name", "last_name"), "photo", "photo_preview", "blood_group",
                                             "qualification"]}),
            ("Contact", {"fields": ["mobile", "whatsapp", "email"]}),
            ("Address", {"fields": ["address_line", "village_town", "post_office", "district", "police_station",
                                    "pin_code"]}),
            ("Post", {"fields": ["post"]}),
            ("Identity documents", {"fields": [
                ("pan_number", "pan_document"), ("voter_number", "voter_document"),
                ("aadhaar_number", "aadhaar_document"), ("passport_number", "passport_document")]}),
            ("Police verification", {
                "fields": ["police_verification_status", "police_verification_document", "police_verification_due"],
                "description": "Mandatory for CCTV Monitoring Executive — upload the document now, or choose "
                               "'Will submit within 1 month' (the due date is set automatically)."}),
            ("Education & experience", {"fields": ["education_document", "has_experience", "experience_field",
                                                   "experience_years", "other_skills"]}),
        ]
        head = ("Executive code & status", {"fields": (["code", "is_active", "created_at", "updated_at"] if obj
                                                       else ["is_active"]),
                                            "description": None if obj else "The executive code (REDG-EMP-FIRSTNAME-number) is created automatically when you save."})
        return [head] + sets

    @admin.display(description="Photo")
    def hr_photo(self, obj):
        if not obj.photo:
            return "—"
        return format_html('<img src="{}" style="height:44px;width:36px;object-fit:cover;border-radius:6px" alt="">',
                           obj.photo.url)

    @admin.display(description="Current photo")
    def photo_preview(self, obj):
        if not obj or not obj.photo:
            return "—"
        return format_html('<a href="{}" target="_blank" rel="noopener"><img src="{}" style="height:150px;width:120px;'
                           'object-fit:cover;border-radius:8px" alt=""></a>', preview_url(obj.photo), obj.photo.url)

    @admin.display(description="Name", ordering="first_name")
    def full_name_col(self, obj):
        return obj.full_name

    @admin.display(description="Police verification")
    def police_verification_col(self, obj):
        s = obj.police_verification_status
        if s == "submitted":
            return format_html('<span style="color:#14935f;font-weight:600">✓ Submitted</span>')
        if s == "pending":
            due = obj.police_verification_due
            if obj.police_verification_overdue:
                return format_html('<span style="color:#d93a3a;font-weight:700">OVERDUE since {}</span>',
                                   due.strftime("%d %b %Y"))
            left = (due - timezone.localdate()).days if due else ""
            return format_html('<span style="color:#a86c12;font-weight:600">Due {} ({} days left)</span>',
                               due.strftime("%d %b %Y") if due else "—", left)
        if s == "not_required":
            return "Not required"
        return format_html('<span style="color:#d93a3a">Not set</span>')

    @admin.display(description="Documents")
    def documents_col(self, obj):
        needed = ["photo", "education_document", "pan_document", "voter_document", "aadhaar_document"]
        if obj.police_verification_status == "submitted" or (obj.needs_police_verification
                                                              and obj.police_verification_status != "pending"):
            needed.append("police_verification_document")
        have = sum(1 for n in needed if getattr(obj, n))
        colour = "#14935f" if have == len(needed) else "#a86c12"
        return format_html('<span style="color:{};font-weight:600">{}/{}</span>', colour, have, len(needed))

    @admin.display(description="Subscriptions")
    def subscriptions_count(self, obj):
        n = obj.subscriptions.count()
        url = reverse("admin:website_subscription_changelist") + "?executive__id__exact=%d" % obj.pk
        return format_html('<a href="{}">{}</a>', url, n)

    def response_add(self, request, obj, post_url_continue=None):
        self.message_user(request, "Executive code created: %s — it now appears in the Subscription form." % obj.code)
        return super().response_add(request, obj, post_url_continue)


# ---------------------------------------------------------------------------
# Visitor submissions (read-only except status / notes)
# ---------------------------------------------------------------------------


class SubmissionAdmin(admin.ModelAdmin):
    date_hierarchy = "created_at"
    list_per_page = 50
    actions = [export_as_csv, mark_status("in_progress", "In progress"), mark_status("done", "Done"),
               mark_status("rejected", "Rejected / spam")]
    editable = ["status", "admin_notes"]

    def has_add_permission(self, request):
        return False

    def get_readonly_fields(self, request, obj=None):
        names = [f.name for f in self.model._meta.fields if f.name not in self.editable]
        return names + list(getattr(self, "extra_readonly", []))


@admin.register(Enquiry)
class EnquiryAdmin(SubmissionAdmin):
    list_display = ["created_at", "name", "phone", "location", "source", "preferred_plan", "status"]
    list_filter = ["status", "source"]
    search_fields = ["name", "phone", "email", "location"]


@admin.register(Subscription)
class SubscriptionAdmin(SubmissionAdmin):
    list_display = ["id", "created_at", "name", "phone", "plan", "camera_count", "amount", "asset_amount",
                    "total", "payment_type", "asset_payment_type", "executive_code", "delivery_date", "status"]
    list_filter = ["status", "plan", "payment_type", "asset_payment_type", "property_type", "executive",
                   "executive_code"]
    search_fields = ["name", "phone", "email", "pin_code", "utr_number", "transaction_number",
                     "asset_utr_number", "asset_transaction_number", "executive_code"]
    extra_readonly = ["proof_link", "asset_proof_link", "total", "kit_col", "gst_col"]
    fieldsets = [
        ("Status", {"fields": ["status", "admin_notes", "created_at"]}),
        ("Customer", {"fields": ["name", "phone", "email", "emergency_contact"]}),
        ("Property address", {"fields": ["address_line1", "address_line2", "landmark", "pin_code", "post_office",
                                         "police_station", "fire_station", "property_type"]}),
        ("Equipment & plan", {"fields": ["asset_type", "kit_col", "plan", "camera_count", "gst_col", "amount",
                                         "total"]}),
        ("Subscription payment", {"fields": ["payment_type", "payment_date", "transaction_number", "utr_number",
                                             "proof_link"]}),
        ("Asset cost payment", {"fields": ["asset_amount", "asset_payment_type", "asset_payment_date",
                                           "asset_transaction_number", "asset_utr_number", "asset_proof_link"]}),
        ("Delivery & executive", {"fields": ["delivery_date", "delivery_time", "executive_code", "executive"]}),
    ]

    @admin.display(description="Total — subscription + asset (₹)")
    def total(self, obj):
        return obj.total_amount

    @admin.display(description="Kit (count × price per unit)")
    def kit_col(self, obj):
        lines = obj.kit_lines
        if not lines:
            return "—"
        return format_html_join(mark_safe("<br>"), "{} × {} @ ₹{} = ₹{}",
                                ((r["qty"], r["item"], r["rate"], r["total"]) for r in lines))

    @admin.display(description="GST")
    def gst_col(self, obj):
        rows = obj.gst_lines
        if not rows:
            return "No GST (form sent before GST was added)"
        return format_html_join(mark_safe("<br>"), "{}: ₹{} + GST {}% ₹{} = ₹{}",
                                ((label, base, obj.gst_percent, gst, total) for label, base, gst, total in rows))

    @admin.display(description="Subscription payment proof")
    def proof_link(self, obj):
        return file_link(obj.payment_proof, "View payment proof")

    @admin.display(description="Asset payment proof")
    def asset_proof_link(self, obj):
        return file_link(obj.asset_payment_proof, "View asset payment proof")


@admin.register(JobApplication)
class JobApplicationAdmin(SubmissionAdmin):
    list_display = ["created_at", "name", "position", "experience", "experience_years", "phone", "email", "cv_short",
                    "status"]
    list_filter = ["status", "job", "experience"]
    search_fields = ["name", "phone", "email", "position", "reference_name"]
    extra_readonly = ["cv_link"]
    fieldsets = [
        ("Status", {"fields": ["status", "admin_notes", "created_at"]}),
        ("Applicant", {"fields": ["position", "job", "name", "phone", "email", "experience", "experience_years",
                                  "cv_link"]}),
        ("Address", {"fields": ["address", "post_office", "police_station"]}),
        ("Reference (optional)", {"fields": ["reference_name", "reference_phone"]}),
        ("Declaration", {"fields": ["no_criminal_record"]}),
    ]

    @admin.display(description="CV")
    def cv_link(self, obj):
        return file_link(obj.cv, obj.cv_original_name or "View CV")

    @admin.display(description="CV")
    def cv_short(self, obj):
        return file_link(obj.cv, "View CV")


# ---------------------------------------------------------------------------
# Distributor programme
# ---------------------------------------------------------------------------


@admin.register(DistributorProgram)
class DistributorProgramAdmin(admin.ModelAdmin):
    formfield_overrides = FILE_WIDGETS
    fieldsets = [
        ("Applications", {"fields": ["enrollment_open"]}),
        ("Commission (shown on the website and in the earnings table)",
         {"fields": ["new_commission", "renewal_commission", "monthly_target", "max_per_territory"]}),
        ("Dates & contact", {"fields": ["training_start", "launch_date", "contact_hours"]}),
        ("Brochures (readable on the website)", {"fields": ["brochure_english", "brochure_bengali"]}),
    ]

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not DistributorProgram.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        from django.shortcuts import redirect

        obj = DistributorProgram.load()
        return redirect(reverse("admin:website_distributorprogram_change", args=[obj.pk]))


def _private_photo(field, height):
    if not field:
        return "—"
    return format_html(
        '<a href="{}" target="_blank" rel="noopener" title="Open preview in a new tab">'
        '<img src="{}" style="height:{}px;width:{}px;object-fit:cover;border-radius:6px" alt=""></a>',
        preview_url(field), field.url, height, int(height * 0.8),
    )


@admin.register(DistributorApplication)
class DistributorApplicationAdmin(SubmissionAdmin):
    list_display = ["thumb", "created_at", "name", "age", "mobile", "district", "territory", "pin_code", "education",
                    "status"]
    list_display_links = ["thumb", "name"]
    list_filter = ["status", "district", "education", "has_experience", "police_station_listed"]
    search_fields = ["name", "mobile", "whatsapp", "email", "district", "territory", "pin_code", "area", "occupation"]
    actions = [export_as_csv, mark_status("shortlisted", "Shortlisted"),
               mark_status("interview", "Interview scheduled"), mark_status("approved", "Approved — distributor"),
               mark_status("rejected", "Not selected")]
    extra_readonly = ["photo_preview", "cv_link"]
    fieldsets = [
        ("Status", {"fields": ["status", "admin_notes", "created_at"]}),
        ("Applicant", {"fields": ["photo_preview", "name", "age", "mobile", "whatsapp", "email", "address"]}),
        ("Preferred territory", {"fields": ["district", "territory", "police_station_listed", "pin_code", "area"]}),
        ("Background", {"fields": ["education", "occupation", "has_experience", "experience"]}),
        ("CV / introduction", {"fields": ["cv_link", "intro"]}),
        ("Consents", {"fields": ["consent_interview", "consent_target"]}),
    ]

    @admin.display(description="Photo")
    def thumb(self, obj):
        return _private_photo(obj.photo, 44)

    @admin.display(description="Passport-size photo")
    def photo_preview(self, obj):
        return _private_photo(obj.photo, 150)

    @admin.display(description="CV")
    def cv_link(self, obj):
        return file_link(obj.cv, obj.cv_original_name or "View CV") if obj.cv else "— (no CV, see introduction)"


# ---------------------------------------------------------------------------
# West Bengal districts & police stations (distributor form dropdowns)
# ---------------------------------------------------------------------------


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ["name", "station_count", "order", "is_active"]
    list_editable = ["order", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]

    def get_queryset(self, request):
        from django.db.models import Count, Q

        return super().get_queryset(request).annotate(
            active_stations=Count("police_stations", filter=Q(police_stations__is_active=True))
        )

    @admin.display(description="Police stations", ordering="active_stations")
    def station_count(self, obj):
        url = reverse("admin:website_policestation_changelist") + "?districts__id__exact=%d" % obj.pk
        return format_html('<a href="{}">{}</a>', url, obj.active_stations)


@admin.register(PoliceStation)
class PoliceStationAdmin(admin.ModelAdmin):
    list_display = ["name", "unit", "district_names", "is_active"]
    list_editable = ["is_active"]
    list_filter = ["is_active", "districts", "unit"]
    search_fields = ["name", "unit", "districts__name"]
    filter_horizontal = ["districts"]
    list_per_page = 100

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("districts")

    @admin.display(description="District(s)")
    def district_names(self, obj):
        return ", ".join(d.name for d in obj.districts.all())
