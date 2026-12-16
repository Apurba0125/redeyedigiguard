"""ERP records in the Django admin — Super Admin only (day-to-day work happens in the staff portal /erp/)."""
from django import forms
from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from website.models import Employee

from . import services
from .forms import VendorForm
from .models import (
    AlertLog, Attendance, AttendanceRule, ClientAccount, ClientJob, ClientMessage, EmailLog, FieldExecutiveSales, FieldVisit, InstallationPhoto, JobEvent, KitPart, LetterSettings,
    CommissionLine, CommissionSheet, DutyCover, LiveFeed, LiveRoom, LiveSession, LiveView, Notification, ObserverAssignment, OfferRevision,
    PaySettings, Recruitment, RenewalPayment, RenewalSchedule, Role, SalaryLine, SalarySheet,
    RefundRequest, ShiftCheck, StaffMember,
    StockItem,
    StockMovement, Vendor, VendorProposal, WorkLocation, normalize_mobile,
)
from website.security import csv_writer


class SuperAdminOnly(admin.ModelAdmin):
    def _ok(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_module_permission(self, request):
        return self._ok(request)

    def has_view_permission(self, request, obj=None):
        return self._ok(request)

    def has_change_permission(self, request, obj=None):
        return self._ok(request)

    def has_add_permission(self, request):
        return False  # created in the staff portal so the login and code are set up correctly

    def has_delete_permission(self, request, obj=None):
        return False  # deactivate instead; history stays


@admin.register(Role)
class RoleAdmin(SuperAdminOnly):
    list_display = ["name", "code", "monthly_salary", "capabilities", "hr_can_assign", "is_active", "is_system"]
    readonly_fields = ["code", "is_system", "monthly_salary"]

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "title": "Roles (create and edit them in the staff portal: /erp/roles/)"}
        return super().changelist_view(request, extra_context)

    def has_change_permission(self, request, obj=None):
        return False


class StaffAdminForm(forms.ModelForm):
    # accept "+91 98300 12345" etc.; stored as 10 digits
    mobile = forms.CharField(label="Mobile number (used to log in)", max_length=20,
                             help_text="10-digit Indian mobile number. The person logs in with it.")

    class Meta:
        model = StaffMember
        fields = ["full_name", "mobile", "email", "role", "employee"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].queryset = Role.objects.filter(is_active=True)
        self.fields["employee"].queryset = Employee.objects.filter(is_active=True)
        self.fields["employee"].required = False

    def clean_mobile(self):
        mobile = normalize_mobile(self.cleaned_data.get("mobile"))
        if not mobile:
            raise forms.ValidationError("Enter a valid 10-digit Indian mobile number.")
        if StaffMember.objects.filter(mobile=mobile).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another staff login already uses this mobile number.")
        return mobile


@admin.register(StaffMember)
class StaffMemberAdmin(SuperAdminOnly):
    """Super Admin: add any staff member (any role) here or in the staff portal (/erp/staff/)."""

    form = StaffAdminForm
    list_display = ["code", "full_name", "mobile", "role", "active", "login_blocked", "must_change_password",
                    "created_at"]
    list_filter = ["role", "must_change_password", "login_blocked", "user__is_active"]
    search_fields = ["code", "full_name", "mobile", "email"]
    actions = ["reset_password", "block_login", "unblock_login", "deactivate", "activate"]

    def has_add_permission(self, request):
        return self._ok(request)

    def get_fieldsets(self, request, obj=None):
        details = ("Staff member", {"fields": ["full_name", "mobile", "email", "role", "employee"]})
        if obj is None:
            return [details, ("Login", {"fields": [], "description":
                    "The employee code (REDG-ROLE-NAME-number) is created when you save. The login gets the default "
                    "first password, and the user ID (mobile number) and password are emailed to the person; they "
                    "must choose their own at the first login."})]
        return [details, ("Login", {"fields": ["code", "active", "must_change_password", "created_by", "created_at",
                                                "portal_link"]})]

    def get_readonly_fields(self, request, obj=None):
        return [] if obj is None else ["code", "active", "must_change_password", "created_by", "created_at",
                                       "portal_link"]

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            if change:
                obj.save()
                services.sync_user(obj)
            else:
                obj.created_by = request.user
                services.attach_new_user(obj)
                obj.save()
                from .logins import email_first_login
                from .views import first_pw_note
                sent = email_first_login(obj, obj.first_password, request.user)
                self.message_user(request, format_html("Login created: {} — user ID: mobile {}. {}", obj.code,
                                                       obj.mobile, first_pw_note(obj.first_password, sent)),
                                  messages.SUCCESS)

    @admin.display(boolean=True, description="Active")
    def active(self, obj):
        return obj.user.is_active

    @admin.display(description="Manage")
    def portal_link(self, obj):
        return format_html('<a href="{}">Open in the staff portal</a>', reverse("erp:staff_detail", args=[obj.pk]))

    @admin.action(description="Reset password (back to the default first password, emailed; must change at next "
                               "login)")
    def reset_password(self, request, queryset):
        from .logins import reset_password
        from .views import first_pw_note
        for m in queryset.select_related("user"):
            raw, sent = reset_password(m, request.user)
            self.message_user(request, format_html("{} ({}): password reset. {}", m.full_name, m.mobile,
                                                   first_pw_note(raw, sent)), messages.SUCCESS)

    @admin.action(description="Block login (signed out now; account and data stay)")
    def block_login(self, request, queryset):
        from .logins import block
        for m in queryset.select_related("user"):
            block(m, "Blocked in the admin panel.")
        self.message_user(request, "%d login(s) blocked." % queryset.count(), messages.SUCCESS)

    @admin.action(description="Unblock login")
    def unblock_login(self, request, queryset):
        from .logins import unblock
        for m in queryset:
            unblock(m)
        self.message_user(request, "%d login(s) unblocked." % queryset.count(), messages.SUCCESS)

    @admin.action(description="Deactivate (cannot log in; code stays reserved)")
    def deactivate(self, request, queryset):
        n = get_user_model().objects.filter(staff__in=queryset).update(is_active=False)
        self.message_user(request, "%d login(s) deactivated." % n, messages.SUCCESS)

    @admin.action(description="Activate again")
    def activate(self, request, queryset):
        n = get_user_model().objects.filter(staff__in=queryset).update(is_active=True)
        self.message_user(request, "%d login(s) activated." % n, messages.SUCCESS)


@admin.register(FieldExecutiveSales)
class FieldExecutiveSalesAdmin(SuperAdminOnly):
    """Which Field Marketing Executive closed which client: counts, and a link to their Subscription forms."""

    list_display = ["code", "full_name", "mobile", "clients", "this_month", "live", "cameras", "subscriptions_link"]
    search_fields = ["code", "full_name", "mobile"]
    list_filter = ["user__is_active"]

    def get_queryset(self, request):
        from django.db.models import Count, IntegerField, OuterRef, Q, Subquery, Sum
        from django.db.models.functions import Coalesce
        from django.utils import timezone

        from website.models import Subscription

        roles = [r.pk for r in Role.objects.all() if "submit_visit" in (r.capabilities or [])]
        subs = Subscription.objects.filter(executive_code=OuterRef("code")).order_by().values("executive_code")
        month = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        def sub(expr, filt=None):
            q = subs.filter(filt) if filt is not None else subs
            return Coalesce(Subquery(q.annotate(v=expr).values("v")[:1], output_field=IntegerField()), 0)

        return (super().get_queryset(request).filter(role_id__in=roles).select_related("user", "role")
                .annotate(n_clients=sub(Count("id")), n_month=sub(Count("id"), Q(created_at__gte=month)),
                          n_live=sub(Count("id"), Q(erp_job__status="live")), n_cameras=sub(Sum("camera_count")))
                .order_by("-n_clients", "number"))

    @admin.display(description="Clients", ordering="n_clients")
    def clients(self, obj):
        return obj.n_clients

    @admin.display(description="This month", ordering="n_month")
    def this_month(self, obj):
        return obj.n_month

    @admin.display(description="Live", ordering="n_live")
    def live(self, obj):
        return obj.n_live

    @admin.display(description="Cameras", ordering="n_cameras")
    def cameras(self, obj):
        return obj.n_cameras

    @admin.display(description="Subscription forms")
    def subscriptions_link(self, obj):
        url = reverse("admin:website_subscription_changelist") + "?executive_code=" + obj.code
        return format_html('<a href="{}">View {} client(s)</a> · <a href="{}">in the staff portal</a>', url,
                           obj.n_clients, reverse("erp:executive_clients", args=[obj.code]))

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(FieldVisit)
class FieldVisitAdmin(SuperAdminOnly):
    list_display = ["visited_at", "executive", "owner_name", "property_type", "map_link", "accuracy_m"]
    list_filter = ["property_type", "executive", "visited_at"]
    search_fields = ["owner_name", "remarks", "address", "executive__code", "executive__full_name"]
    date_hierarchy = "visited_at"
    fields = ["executive", "visited_at", "owner_name", "property_type", "remarks", "latitude", "longitude",
              "accuracy_m", "address", "map_link", "photo_view", "created_ip", "user_agent"]
    readonly_fields = fields

    @admin.display(description="Map")
    def map_link(self, obj):
        return format_html('<a href="{}" target="_blank" rel="noopener">Open map</a>', obj.maps_url)

    @admin.display(description="Photo")
    def photo_view(self, obj):
        url = reverse("erp:visit_photo", args=[obj.pk])
        return format_html('<a href="{0}" target="_blank"><img src="{0}" style="max-width:320px;border-radius:6px"></a>', url)


def portal(url, text="Open in the staff portal"):
    return format_html('<a href="{}">{}</a>', url, text)


# ---------------------------------------------------------------------------
# Vendors and stock: the Super Admin can add and edit them here too
# ---------------------------------------------------------------------------

class VendorAdminForm(VendorForm):
    class Meta(VendorForm.Meta):
        widgets = {"notes": forms.Textarea(attrs={"rows": 3}),
                   "towns": forms.TextInput(attrs={"size": 80, "placeholder": "Barasat, Madhyamgram, Habra"}),
                   "localities": forms.TextInput(attrs={"size": 80, "placeholder": "Champadali, Nabapally"}),
                   "pin_codes": forms.TextInput(attrs={"size": 80, "placeholder": "700124, 700129"})}


@admin.register(Vendor)
class VendorAdmin(SuperAdminOnly):
    form = VendorAdminForm
    list_display = ["name", "contact_person", "mobile", "email_col", "kinds", "tax_col", "district_list", "areas_col",
                    "jobs_count", "is_active"]
    list_filter = ["is_active", "supplies_material", "does_installation", "supplies_manpower", "supplies_speaker_kit",
                   "supplies_other",
                   "districts", "police_stations"]
    search_fields = ["name", "contact_person", "mobile", "email", "towns", "localities", "pin_codes",
                     "police_stations__name", "address", "pan_number", "gst_number", "other_supplies"]
    filter_horizontal = ["districts", "police_stations"]
    readonly_fields = ["created_by", "created_at", "portal_link", "pan_link", "gst_link"]

    class Media:
        js = ["erp/admin_vendor.js"]
    fieldsets = [
        ("Firm & contact", {"fields": ["name", "contact_person", "mobile", "email", "address"]}),
        ("Where the firm is from", {"fields": ["home_district", "home_town", "home_pin"],
                                    "description": "Shown on the West Bengal map."}),
        ("PAN & GST (required)", {"fields": ["pan_number", "pan_document", "pan_link", "gst_number", "gst_document",
                                             "gst_link"],
                                  "description": "The GST number must contain the vendor's PAN. Documents: PDF, "
                                                 "JPG or PNG, up to 5 MB."}),
        ("Supplies", {"fields": ["supplies_material", "does_installation", "supplies_manpower", "supplies_speaker_kit",
                                 "supplies_other", "other_supplies"]}),
        ("Areas served (at least one)", {"fields": ["districts", "police_stations", "towns", "localities", "pin_codes"],
                                          "description": "Towns, localities and PIN codes: separate them with commas."}),
        ("Other", {"fields": ["notes", "is_active", "created_by", "created_at", "portal_link"]}),
    ]

    def has_add_permission(self, request):
        return self._ok(request)

    def has_delete_permission(self, request, obj=None):
        return self._ok(request) and (obj is None or not obj.jobs.exists())

    def get_queryset(self, request):
        from django.db.models import Count
        return (super().get_queryset(request).prefetch_related("districts", "police_stations")
                .annotate(n_jobs=Count("jobs", distinct=True)))

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.display(description="Email", ordering="email")
    def email_col(self, obj):
        if obj.email:
            return obj.email
        return format_html('<b style="color:#b91c1c">No email</b>') if (obj.supplies_material or obj.does_installation)             else "—"

    @admin.display(description="PAN / GST")
    def tax_col(self, obj):
        if obj.tax_complete:
            return "%s / %s" % (obj.pan_number, obj.gst_number)
        return format_html('<b style="color:#b91c1c">Missing</b>')

    def _doc_link(self, obj, which, field):
        if not (obj and obj.pk and getattr(obj, field)):
            return "—"
        url = reverse("erp:vendor_file", args=[obj.pk, which])
        return format_html('<a href="{}" target="_blank" rel="noopener">View</a> · <a href="{}?download=1">Download</a>',
                           url, url)

    @admin.display(description="PAN card file")
    def pan_link(self, obj):
        return self._doc_link(obj, "pan", "pan_document")

    @admin.display(description="GST certificate file")
    def gst_link(self, obj):
        return self._doc_link(obj, "gst", "gst_document")

    @admin.display(description="Districts")
    def district_list(self, obj):
        names = [d.name for d in obj.districts.all()]
        if len(names) > 3:
            from website.models import District
            if len(names) >= District.objects.filter(is_active=True).count():
                return "All West Bengal (%d districts)" % len(names)
            return "%s +%d more" % (", ".join(names[:3]), len(names) - 3)
        return ", ".join(names) or "—"

    @admin.display(description="Areas served")
    def areas_col(self, obj):
        if len(obj.area_list) > 8:
            return ", ".join(text for _icon, text in obj.area_summary)
        return "; ".join("%s: %s" % (label, ", ".join(values)) for label, _icon, values in obj.area_groups) or "—"

    @admin.display(description="Jobs", ordering="n_jobs")
    def jobs_count(self, obj):
        return obj.n_jobs

    @admin.display(description="Staff portal")
    def portal_link(self, obj):
        return portal(reverse("erp:vendor_edit", args=[obj.pk])) if obj and obj.pk else "—"


class StockMoveInline(admin.TabularInline):
    model = StockMovement
    extra = 0
    can_delete = False
    fields = ["at", "kind", "change", "balance", "job", "vendor", "reference", "note", "by"]
    readonly_fields = fields
    verbose_name_plural = "Stock history (latest first)"

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class KitPartInline(admin.TabularInline):
    model = KitPart
    extra = 0
    fields = ["asset_type", "qty", "per", "group_size", "unit_price", "order"]


@admin.register(StockItem)
class StockItemAdmin(SuperAdminOnly):
    """Quantities change only through stock movements (Stock movements → Add, or the portal's Stock page),
    so every change has a history."""

    list_display = ["name", "quantity", "unit", "min_level", "stock_ok", "kits", "updated_at"]
    list_editable = ["min_level"]
    search_fields = ["name"]
    readonly_fields = ["quantity", "portal_link"]
    fields = ["name", "unit", "quantity", "min_level", "portal_link"]
    inlines = [KitPartInline, StockMoveInline]

    def has_add_permission(self, request):
        return self._ok(request)

    @admin.display(boolean=True, description="Above warning level")
    def stock_ok(self, obj):
        return not obj.low

    @admin.display(description="Used in")
    def kits(self, obj):
        from .stock import kits_of
        return ("Type " + kits_of(obj).replace("+", " + Type ")) if kits_of(obj) else "—"

    @admin.display(description="Change the quantity")
    def portal_link(self, obj):
        add = reverse("admin:erp_stockmovement_add") + ("?item=%d" % obj.pk if obj and obj.pk else "")
        return format_html('<a href="{}">Add a stock movement</a> · <a href="{}">Stock page in the staff portal</a>',
                           add, reverse("erp:stock"))


class StockMovementAdminForm(forms.ModelForm):
    quantity = forms.IntegerField(min_value=0, label="Quantity",
                                  help_text="Amount in / out. For a physical count: the total counted.")

    class Meta:
        model = StockMovement
        fields = ["item", "kind", "vendor", "reference", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [(k, l) for k, l in StockMovement.KINDS
                                       if k not in (StockMovement.USED, StockMovement.OPENING)]

    def clean(self):
        d = super().clean()
        item, kind, qty = d.get("item"), d.get("kind"), d.get("quantity")
        if item is None or kind is None or qty is None:
            return d
        if kind == StockMovement.COUNT and qty == item.quantity:
            raise forms.ValidationError("The count is the same as the stock (%d); nothing to correct." % qty)
        if kind != StockMovement.COUNT and qty == 0:
            self.add_error("quantity", "Enter a quantity above 0.")
        if kind == StockMovement.DAMAGED and qty > item.quantity:
            self.add_error("quantity", "Only %d %s in stock." % (item.quantity, item.unit))
        return d


@admin.register(StockMovement)
class StockMovementAdmin(SuperAdminOnly):
    list_display = ["at", "item", "kind", "change", "balance", "client", "vendor", "reference", "by"]
    list_filter = ["kind", "item", "vendor"]
    search_fields = ["item__name", "reference", "note", "job__subscription__name"]
    date_hierarchy = "at"

    def has_add_permission(self, request):
        return self._ok(request)

    def has_change_permission(self, request, obj=None):
        return False  # history is never edited; add a correction instead

    def get_form(self, request, obj=None, change=False, **kwargs):
        if obj is None:
            kwargs["form"] = StockMovementAdminForm
        return super().get_form(request, obj, change, **kwargs)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["item", "kind", "quantity", "vendor", "reference", "note"]
        return ["at", "item", "kind", "change", "balance", "job", "vendor", "reference", "note", "by"]

    def get_readonly_fields(self, request, obj=None):
        return [] if obj is None else self.get_fields(request, obj)

    def get_changeform_initial_data(self, request):
        return {"item": request.GET.get("item"), "kind": StockMovement.RECEIVED}

    def save_model(self, request, obj, form, change):
        from .stock import move  # locks the item row, changes the quantity, writes the history line

        mv = move(form.cleaned_data["item"].pk, form.cleaned_data["kind"], form.cleaned_data["quantity"],
                  request.user, vendor=form.cleaned_data.get("vendor"),
                  reference=form.cleaned_data.get("reference", ""), note=form.cleaned_data.get("note", ""))
        obj.pk = mv.pk
        obj.__dict__.update(mv.__dict__)

    @admin.display(description="Client")
    def client(self, obj):
        return obj.job.subscription.name if obj.job_id else "—"


@admin.register(KitPart)
class KitPartAdmin(SuperAdminOnly):
    list_display = ["asset_type", "item", "qty", "per", "group_size", "unit_price", "order"]
    list_editable = ["qty", "per", "group_size", "unit_price", "order"]
    list_filter = ["asset_type"]

    def has_add_permission(self, request):
        return self._ok(request)

    def has_delete_permission(self, request, obj=None):
        return self._ok(request)


# ---------------------------------------------------------------------------
# Client jobs (workflow). Steps are done in the staff portal so the checks and
# notifications run; the admin shows everything, read-only.
# ---------------------------------------------------------------------------

class ReadOnlyInline(admin.TabularInline):
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class JobEventInline(ReadOnlyInline):
    model = JobEvent
    fields = ["at", "actor", "text"]
    readonly_fields = fields
    verbose_name_plural = "Timeline"


class ObserverAssignmentInline(ReadOnlyInline):
    model = ObserverAssignment
    fields = ["observer", "cameras", "assigned_at"]
    readonly_fields = fields


class InstallationPhotoInline(ReadOnlyInline):
    model = InstallationPhoto
    fields = ["preview", "uploaded_by", "uploaded_at"]
    readonly_fields = fields

    @admin.display(description="Photo")
    def preview(self, obj):
        url = reverse("erp:client_file", args=[obj.job_id, str(obj.pk)])
        return format_html('<a href="{0}" target="_blank" rel="noopener"><img src="{0}" style="height:90px;'
                           'border-radius:6px" alt=""></a>', url)


JOB_FIELDS = ["subscription_link", "status", "executive", "portal_link", "payment_checked_by", "payment_checked_at",
              "payment_note", "forwarded_at", "material_source", "materials", "vendor", "vendor_note", "fitter",
              "installation_note", "photos_by", "photos_at", "onboarded_by", "onboarded_at", "created_at",
              "updated_at"]


@admin.register(ClientJob)
class ClientJobAdmin(SuperAdminOnly):
    list_display = ["client", "status", "executive", "cameras_col", "installer_col", "paid_until", "created_at",
                    "updated_at"]
    list_filter = ["status", "material_source", "executive", "vendor"]
    search_fields = ["subscription__name", "subscription__phone", "subscription__pin_code", "executive__code",
                     "executive__full_name"]
    date_hierarchy = "created_at"
    inlines = [ObserverAssignmentInline, InstallationPhotoInline, JobEventInline]
    fieldsets = [
        ("Client", {"fields": ["subscription_link", "status", "executive", "portal_link"]}),
        ("Payment check (Accounts)", {"fields": ["payment_checked_by", "payment_checked_at", "payment_note"]}),
        ("Material & installation (Manager)", {"fields": ["forwarded_at", "material_source", "materials", "vendor",
                                                          "vendor_note", "fitter", "installation_note"]}),
        ("Photos & onboarding", {"fields": ["photos_by", "photos_at", "onboarded_by", "onboarded_at"]}),
        ("Renewal (the client portal counts down to the next payment)", {"fields": ["live_since", "paid_until"]}),
        ("Record", {"fields": ["created_at", "updated_at"]}),
    ]
    readonly_fields = JOB_FIELDS + ["live_since"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("subscription", "executive", "vendor", "fitter")

    def has_change_permission(self, request, obj=None):
        # only the next payment date can be changed here; every other step runs in the staff portal
        return self._ok(request) and (obj is None or obj.status == ClientJob.LIVE)

    def get_inline_instances(self, request, obj=None):
        # the inlines are read-only: nothing of theirs is posted when the renewal date is saved
        return [] if request.method == "POST" else super().get_inline_instances(request, obj)

    def save_model(self, request, obj, form, change):
        if change and "paid_until" in form.changed_data:
            from . import workflow
            try:
                workflow.set_renewal(obj.pk, request.user, due=obj.paid_until, note="changed in the admin panel")
            except workflow.WorkflowError as e:
                self.message_user(request, str(e), level="error")
            return  # set_renewal saved it (with a timeline entry)

    @admin.display(description="Client", ordering="subscription__name")
    def client(self, obj):
        return obj.subscription.name

    @admin.display(description="Cameras")
    def cameras_col(self, obj):
        return obj.cameras

    @admin.display(description="Installer")
    def installer_col(self, obj):
        return obj.installer or "—"

    @admin.display(description="Subscription form")
    def subscription_link(self, obj):
        url = reverse("admin:website_subscription_change", args=[obj.subscription_id])
        return format_html('<a href="{}">#{} {}</a>', url, obj.subscription_id, obj.subscription.name)

    @admin.display(description="Next step")
    def portal_link(self, obj):
        return portal(reverse("erp:client_detail", args=[obj.pk]), "Open in the staff portal (do the next step there)")


@admin.register(ObserverAssignment)
class ObserverAssignmentAdmin(SuperAdminOnly):
    """Which CCTV Observer watches which client, and how many cameras."""

    list_display = ["observer", "client", "cameras", "assigned_at"]
    list_filter = ["observer"]
    search_fields = ["observer__full_name", "observer__code", "job__subscription__name"]
    readonly_fields = ["observer", "job", "cameras", "assigned_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("observer", "job__subscription")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Client", ordering="job__subscription__name")
    def client(self, obj):
        return format_html('<a href="{}">{}</a>', reverse("erp:client_detail", args=[obj.job_id]),
                           obj.job.subscription.name)


@admin.register(Notification)
class NotificationAdmin(SuperAdminOnly):
    list_display = ["created_at", "user", "tag", "message", "is_read"]
    list_filter = ["is_read", "user"]
    search_fields = ["message", "user__username"]
    date_hierarchy = "created_at"
    readonly_fields = ["user", "message", "link", "is_read", "created_at"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return self._ok(request)

    @admin.display(description="Tag")
    def tag(self, obj):
        return obj.kind["label"]


# ---------------------------------------------------------------------------
# Recruitment: interview emails, offer and joining letters (HR works in /erp/hr/)
# ---------------------------------------------------------------------------

@admin.register(LetterSettings)
class LetterSettingsAdmin(SuperAdminOnly):
    fieldsets = [
        ("Signature", {"fields": ["signatory_name", "signatory_designation", "signature"]}),
        ("Company & contact", {"fields": ["company_name", "office_address", "interview_address", "contact_phone",
                                          "contact_email"]}),
        ("Documents lists (one per line)", {"fields": ["interview_documents", "joining_documents"]}),
        ("Defaults for offers", {"fields": ["probation_months", "offer_valid_days", "reporting_time"]}),
    ]

    def has_add_permission(self, request):
        return self._ok(request) and not LetterSettings.objects.exists()

    def changelist_view(self, request, extra_context=None):
        from django.shortcuts import redirect
        return redirect("admin:erp_lettersettings_change", LetterSettings.load().pk)


class EmailLogInline(ReadOnlyInline):
    model = EmailLog
    fields = ["at", "kind", "to", "status", "error", "attachment"]
    readonly_fields = fields


class OfferRevisionInline(ReadOnlyInline):
    model = OfferRevision
    fields = ["at", "by", "what", "note", "ref", "old_letters"]
    readonly_fields = fields

    @admin.display(description="What changed")
    def what(self, obj):
        return "; ".join("%s: %s → %s" % (w, b or "—", a or "—") for w, b, a in obj.changes)

    @admin.display(description="Replaced letters")
    def old_letters(self, obj):
        links = [(reverse("erp:recruit_old_letter", args=[obj.pk, k]), label) for k, label, f in (
            ("offer", "Offer PDF", obj.old_offer_pdf), ("joining", "Joining PDF", obj.old_joining_pdf)) if f]
        return format_html_join(" · ", '<a href="{}" target="_blank" rel="noopener">{}</a>', links) or "—"


@admin.register(Recruitment)
class RecruitmentAdmin(SuperAdminOnly):
    list_display = ["applicant", "position", "stage", "interview_date", "designation", "monthly_salary",
                    "joining_date", "updated_at"]
    list_filter = ["stage", "interview_mode"]
    search_fields = ["application__name", "application__phone", "application__email", "designation", "offer_ref",
                     "joining_ref"]
    inlines = [OfferRevisionInline, EmailLogInline]
    readonly_fields = ["application_link", "stage", "interview_date", "interview_time", "interview_mode",
                       "meeting_link", "interview_address", "interview_documents", "interview_note",
                       "interview_sent_at", "designation", "monthly_salary", "joining_date", "work_location",
                       "duty_timing", "probation_months", "reporting_to", "offer_valid_until", "other_terms",
                       "offer_ref", "offer_letter", "offer_sent_at", "offer_response_at", "offer_response_note",
                       "reporting_time", "reporting_address", "joining_documents", "joining_ref", "joining_letter",
                       "joining_sent_at"]
    fieldsets = [
        ("Applicant", {"fields": ["application_link", "stage"]}),
        ("Interview", {"fields": ["interview_date", "interview_time", "interview_mode", "meeting_link",
                                  "interview_address", "interview_documents", "interview_note", "interview_sent_at"]}),
        ("Offer", {"fields": ["designation", "monthly_salary", "joining_date", "work_location", "duty_timing",
                              "probation_months", "reporting_to", "offer_valid_until", "other_terms", "offer_ref",
                              "offer_letter", "offer_sent_at", "offer_response_at", "offer_response_note"]}),
        ("Joining", {"fields": ["reporting_time", "reporting_address", "joining_documents", "joining_ref",
                                "joining_letter", "joining_sent_at"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("application")

    @admin.display(description="Applicant", ordering="application__name")
    def applicant(self, obj):
        return obj.application.name

    @admin.display(description="Position")
    def position(self, obj):
        return obj.application.position

    @admin.display(description="Job application")
    def application_link(self, obj):
        return format_html('{} · <a href="{}">Open in the staff portal (send the next email or change the offer there)</a>',
                           obj.application.name, reverse("erp:job_application", args=[obj.application_id]))

    @admin.display(description="Offer letter")
    def offer_letter(self, obj):
        if not obj.offer_pdf:
            return "—"
        return format_html('<a href="{}" target="_blank" rel="noopener">Open PDF</a>',
                           reverse("erp:recruit_letter", args=[obj.application_id, "offer"]))

    @admin.display(description="Joining letter")
    def joining_letter(self, obj):
        if not obj.joining_pdf:
            return "—"
        return format_html('<a href="{}" target="_blank" rel="noopener">Open PDF</a>',
                           reverse("erp:recruit_letter", args=[obj.application_id, "joining"]))


@admin.register(EmailLog)
class EmailLogAdmin(SuperAdminOnly):
    list_display = ["at", "to", "kind", "subject", "status", "attachment"]
    list_filter = ["kind", "status"]
    search_fields = ["to", "subject"]
    date_hierarchy = "at"
    readonly_fields = ["at", "to", "kind", "subject", "status", "error", "attachment", "sent_by", "view_link",
                       "body_text"]
    fields = readonly_fields

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Email")
    def view_link(self, obj):
        if obj.proposal_id:
            return format_html('<a href="{}">View the email as the vendor sees it</a>',
                               reverse("erp:proposal_email", args=[obj.pk]))
        return format_html('<a href="{}">View the email as the applicant sees it</a>',
                           reverse("erp:email_view", args=[obj.pk]))


# ---------------------------------------------------------------------------
# Vendor proposals & payments (the steps run in the staff portal so approvals and emails happen)
# ---------------------------------------------------------------------------

def _pdf_link(obj, which, label):
    return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>',
                       reverse("erp:proposal_file", args=[obj.pk, which]), label)


PROPOSAL_FIELDS = [
    "client_link", "vendor", "ref", "status", "bill", "installation_charge", "transport_charge", "gst_percent",
    "total", "first_total", "first_offer", "complete_by", "reply_by", "message", "bill_pdf", "sent_by", "sent_at",
    "vendor_prices", "vendor_note", "vendor_response_at",
    "tech_decision", "tech_by", "tech_at", "tech_note", "sys_decision", "sys_by", "sys_at", "sys_note",
    "order_ref", "order_pdf_link", "ordered_by", "ordered_at",
    "payment_status", "paid_amount", "paid_on", "paid_mode", "paid_reference", "paid_note", "proof_link", "paid_by",
    "paid_at", "cancel_note", "cancelled_at",
]


class ProposalEmailInline(ReadOnlyInline):
    model = EmailLog
    fk_name = "proposal"
    fields = ["at", "kind", "to", "status", "error", "attachment"]
    readonly_fields = fields


@admin.register(VendorProposal)
class VendorProposalAdmin(SuperAdminOnly):
    list_display = ["ref", "client", "vendor", "status", "total", "price_diff", "payment_status", "sent_at"]
    list_filter = ["status", "payment_status", "vendor", "tech_decision", "sys_decision"]
    search_fields = ["ref", "order_ref", "vendor__name", "job__subscription__name", "paid_reference"]
    date_hierarchy = "created_at"
    readonly_fields = PROPOSAL_FIELDS
    inlines = [ProposalEmailInline]
    fieldsets = [
        ("Proposal (Manager)", {"fields": ["client_link", "vendor", "ref", "status", "bill", "installation_charge",
                                           "transport_charge", "gst_percent", "total", "first_total", "complete_by",
                                           "reply_by", "message", "bill_pdf", "sent_by", "sent_at"]}),
        ("Vendor's answer", {"fields": ["vendor_prices", "vendor_note", "vendor_response_at"]}),
        ("Approvals", {"fields": ["tech_decision", "tech_by", "tech_at", "tech_note", "sys_decision", "sys_by",
                                  "sys_at", "sys_note"]}),
        ("Work order", {"fields": ["order_ref", "order_pdf_link", "ordered_by", "ordered_at"]}),
        ("Payment (Accounts)", {"fields": ["payment_status", "paid_amount", "paid_on", "paid_mode", "paid_reference",
                                           "paid_note", "proof_link", "paid_by", "paid_at"]}),
        ("Closed", {"fields": ["cancel_note", "cancelled_at"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("job__subscription", "vendor")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Client", ordering="job__subscription__name")
    def client(self, obj):
        return obj.job.subscription.name

    @admin.display(description="vs first offer")
    def price_diff(self, obj):
        d = obj.price_change
        return "—" if not d else ("+₹%s" % d if d > 0 else "−₹%s" % -d)

    @admin.display(description="Client job")
    def client_link(self, obj):
        return format_html('{} · <a href="{}">Open in the staff portal (do the next step there)</a>',
                           obj.job.subscription.name, reverse("erp:client_detail", args=[obj.job_id]))

    @admin.display(description="Bill")
    def bill(self, obj):
        return format_html("<br>".join("{} × {} {} @ ₹{} = ₹{}" for _ in obj.lines()) or "—",
                           *[v for ln in obj.lines() for v in (ln["item"], ln["qty"], ln["unit"], ln["rate"],
                                                               ln["amount"])])

    @admin.display(description="Vendor's own prices")
    def vendor_prices(self, obj):
        c = obj.compare()
        if not c:
            return "—"
        rows = c["rows"]
        return format_html("<br>".join("{}: ₹{} → ₹{}" for _ in rows) + "<br>Installation ₹{} → ₹{}"
                           + "<br><b>Total ₹{} → ₹{}</b>",
                           *[v for r in rows for v in (r["item"], r["rate"], r["vendor_rate"])],
                           c["our_install"], c["their_install"], c["our_total"], c["their_total"])

    @admin.display(description="Bill PDF")
    def bill_pdf(self, obj):
        return _pdf_link(obj, "bill", "Open PDF") if obj.pdf else "—"

    @admin.display(description="Work order PDF")
    def order_pdf_link(self, obj):
        return _pdf_link(obj, "order", "Open PDF") if obj.order_pdf else "—"

    @admin.display(description="Payment proof")
    def proof_link(self, obj):
        return _pdf_link(obj, "proof", "Open file") if obj.payment_proof else "—"


class ProposalInline(ReadOnlyInline):
    model = VendorProposal
    fields = ["ref", "vendor", "status", "total", "payment_status", "sent_at"]
    readonly_fields = fields
    show_change_link = True


ClientJobAdmin.inlines = [ProposalInline] + list(ClientJobAdmin.inlines)


# ---------------------------------------------------------------------------
# Salary sheets (HR prepares and approves; Accounts pays)
# ---------------------------------------------------------------------------

class SalaryLineInline(admin.TabularInline):
    """Lines of a sheet; salary, days, allowance and deductions are editable while the sheet is a draft."""

    model = SalaryLine
    extra = 0
    can_delete = True
    fields = ["code", "name", "designation", "monthly_salary", "paid_days", "clients_col", "target_met", "incentive",
              "other_allowance", "deduction", "deduction_note", "earned", "net_pay"]
    readonly_fields = ["code", "name", "designation", "clients_col", "target_met", "incentive", "earned", "net_pay"]
    verbose_name_plural = "Employees on this sheet (net = salary for days paid + incentive + allowance − deductions)"

    def has_add_permission(self, request, obj=None):
        return False

    def _draft(self, obj):
        return obj is not None and obj.status == SalarySheet.DRAFT

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and (obj is None or self._draft(obj))

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and self._draft(obj)

    @admin.display(description="Clients closed (payment approved)")
    def clients_col(self, obj):
        if not obj.is_fme:
            return "—"
        from .salary import closed_clients
        names = [j.subscription.name for j in closed_clients(obj.code, obj.sheet.month, obj.staff)[:20]]
        return format_html('<b>{}</b><br><span style="color:#64748b">{}</span>', obj.clients_closed,
                           ", ".join(names) or "none")


class SalarySheetForm(forms.ModelForm):
    class Meta:
        model = SalarySheet
        fields = ["month", "note", "paid_on", "paid_mode", "paid_reference", "paid_note"]
        widgets = {"paid_mode": forms.Select(choices=[("", "—")] + [(m, m) for m in VendorProposal.PAY_MODES])}
        help_texts = {"month": "Any day of the month — the sheet is for that whole month.",
                      "paid_on": "Accounts: fill in after the bank transfer to mark the sheet as paid."}

    def clean_month(self):
        import datetime
        d = self.cleaned_data["month"]
        return datetime.date(d.year, d.month, 1)

    def clean(self):
        from django.utils import timezone
        d = super().clean()
        inst = self.instance
        if inst.pk and inst.status == SalarySheet.APPROVED and d.get("paid_on"):
            if d["paid_on"] > timezone.localdate():
                self.add_error("paid_on", "The payment date cannot be in the future.")
            if not d.get("paid_mode"):
                self.add_error("paid_mode", "Choose how the salaries were paid.")
            elif d["paid_mode"] != "Cash" and not (d.get("paid_reference") or "").strip():
                self.add_error("paid_reference", "Enter the bank batch / reference number.")
        if not inst.pk and d.get("month") and SalarySheet.objects.filter(month=d["month"]).exists():
            self.add_error("month", "A sheet for this month already exists — open it from the list.")
        return d


@admin.register(SalarySheet)
class SalarySheetAdmin(SuperAdminOnly):
    """Super Admin: prepare a month (Add), check / edit the lines while draft, approve, record the payment."""

    form = SalarySheetForm
    list_display = ["label_col", "status_col", "people", "clients_total", "incentive_total", "net_total",
                    "approved_by", "approved_at", "paid_on", "portal_col"]
    list_filter = ["status"]
    date_hierarchy = "month"
    inlines = [SalaryLineInline]
    actions = ["approve_sheets", "reopen_sheets", "export_csv"]

    def has_add_permission(self, request):
        return self._ok(request)

    def get_inlines(self, request, obj):
        return self.inlines if obj is not None else []  # the lines are made when the sheet is prepared

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return [("Prepare a salary sheet", {"fields": ["month", "note"], "description":
                     "Every active staff login and HR record on the company payroll is added (vendor manpower is "
                     "not), with last month's salary (or the offer letter's). Field Marketing: at the target, the "
                     "salary + incentive per successful client; below it, the below-target rate per client only — "
                     "see Field Marketing pay rules."})]
        sets = [("Sheet", {"fields": ["month", "status", "incentive_rate", "fme_salary", "fme_target", "below_rate",
                                      "note",
                                      "totals_col", "portal_link"],
                           "description": "The Field Marketing rules come from 'Field Marketing pay rules' (Super "
                                          "Admin); a draft follows them, an approved sheet keeps its own."}),
                ("HR approval", {"fields": ["prepared_by", "approved_by", "approved_at"]})]
        if obj.status == SalarySheet.APPROVED:
            sets.append(("Payment (Accounts) — fill in to mark as paid",
                         {"fields": ["paid_on", "paid_mode", "paid_reference", "paid_note"]}))
        elif obj.status == SalarySheet.PAID:
            sets.append(("Payment (Accounts)", {"fields": ["paid_on", "paid_mode", "paid_reference", "paid_note",
                                                           "paid_by", "paid_at"]}))
        return sets

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return []
        ro = ["month", "status", "prepared_by", "approved_by", "approved_at", "paid_by", "paid_at", "portal_link",
              "totals_col", "incentive_rate", "fme_salary", "fme_target", "below_rate"]
        if obj.status != SalarySheet.DRAFT:
            ro += ["note"]
        if obj.status == SalarySheet.PAID:
            ro += ["paid_on", "paid_mode", "paid_reference", "paid_note"]
        return ro

    def save_model(self, request, obj, form, change):
        from . import salary as SA

        if not change:
            sheet, added = SA.prepare(obj.month, request.user)
            SalarySheet.objects.filter(pk=sheet.pk).update(note=obj.note)
            sheet.refresh_from_db()
            obj.pk = sheet.pk
            obj.__dict__.update(sheet.__dict__)
            self.message_user(request, "%s prepared with %d employee(s). Enter the salaries below, then approve."
                              % (sheet.label, added), messages.SUCCESS)
            return
        if obj.status == SalarySheet.DRAFT:
            obj.save(update_fields=["note", "updated_at"])
        elif obj.status == SalarySheet.APPROVED and obj.paid_on:
            SA.mark_paid(obj.pk, request.user, {"paid_on": obj.paid_on, "paid_mode": obj.paid_mode,
                                                 "paid_reference": obj.paid_reference or "",
                                                 "paid_note": obj.paid_note or ""})
            obj.refresh_from_db()
            self.message_user(request, "%s marked as paid; HR and each employee were told." % obj.label,
                              messages.SUCCESS)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        from .salary import recount
        recount(form.instance)  # incentives and net pay recalculated, as in the staff portal

    def response_add(self, request, obj, post_url_continue=None):
        from django.shortcuts import redirect
        return redirect("admin:erp_salarysheet_change", obj.pk)

    def _t(self, obj):
        if not hasattr(obj, "_totals"):
            from .salary import totals
            obj._totals = totals(obj)
        return obj._totals

    @admin.display(description="Month", ordering="month")
    def label_col(self, obj):
        return obj.label

    @admin.display(description="Status", ordering="status")
    def status_col(self, obj):
        colour = {"draft": "#475569", "approved": "#c2410c", "paid": "#15803d"}[obj.status]
        return format_html('<b style="color:{}">{}</b>', colour, obj.get_status_display())

    @admin.display(description="People")
    def people(self, obj):
        return self._t(obj)["people"]

    @admin.display(description="Clients closed")
    def clients_total(self, obj):
        return self._t(obj)["clients"]

    @admin.display(description="Incentive (₹)")
    def incentive_total(self, obj):
        return self._t(obj)["incentive"]

    @admin.display(description="Net pay (₹)")
    def net_total(self, obj):
        return self._t(obj)["net"]

    @admin.display(description="Totals")
    def totals_col(self, obj):
        t = self._t(obj)
        return format_html(
            "{} people · salary ₹{} · incentive ₹{} for {} client(s) · allowance ₹{} · deductions ₹{} · "
            "<b>net ₹{}</b> · <a href=\"{}\">Download CSV</a>",
            t["people"], t["earned"], t["incentive"], t["clients"], t["allowance"], t["deduction"], t["net"],
            reverse("erp:salary_csv", args=[obj.pk]))

    @admin.display(description="Staff portal")
    def portal_link(self, obj):
        return portal(reverse("erp:salary_sheet", args=[obj.pk]), "Open in the staff portal")

    @admin.display(description="")
    def portal_col(self, obj):
        return format_html('<a href="{}">Portal</a> · <a href="{}">CSV</a>', reverse("erp:salary_sheet", args=[obj.pk]),
                           reverse("erp:salary_csv", args=[obj.pk]))

    @admin.action(description="Approve the selected draft sheets (Accounts is told to pay)")
    def approve_sheets(self, request, queryset):
        from .salary import SalaryError, approve

        done = 0
        for sheet in queryset.filter(status=SalarySheet.DRAFT):
            try:
                approve(sheet.pk, request.user)
                done += 1
            except SalaryError as e:
                self.message_user(request, "%s: %s" % (sheet.label, e), messages.ERROR)
        if done:
            self.message_user(request, "%d sheet(s) approved." % done, messages.SUCCESS)

    @admin.action(description="Reopen the selected approved (unpaid) sheets for changes")
    def reopen_sheets(self, request, queryset):
        from .salary import reopen

        n = 0
        for sheet in queryset.filter(status=SalarySheet.APPROVED):
            reopen(sheet.pk, request.user, "Reopened in the admin panel.")
            n += 1
        self.message_user(request, "%d sheet(s) reopened." % n, messages.SUCCESS if n else messages.WARNING)

    @admin.action(description="Download the selected sheets as CSV")
    def export_csv(self, request, queryset):
        return salary_lines_csv(SalaryLine.objects.filter(sheet__in=queryset), "salary-sheets")


def salary_lines_csv(lines, name):
    import csv

    from django.http import HttpResponse
    from django.utils import timezone

    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="%s-%s.csv"' % (name, timezone.localdate())
    resp.write("﻿")
    w = csv_writer(resp)
    w.writerow(["Month", "Sheet status", "Employee code", "Name", "Designation", "Monthly salary", "Days paid",
                "Salary for days paid", "Clients closed", "Incentive", "Other allowance", "Deductions",
                "Deduction for", "Net pay"])
    for ln in lines.select_related("sheet").order_by("-sheet__month", "order", "name"):
        w.writerow([ln.sheet.label, ln.sheet.get_status_display(), ln.code, ln.name, ln.designation,
                    ln.monthly_salary, ln.paid_days, ln.earned, ln.clients_closed if ln.is_fme else "", ln.incentive,
                    ln.other_allowance, ln.deduction, ln.deduction_note, ln.net_pay])
    return resp


class SalaryMonthFilter(admin.SimpleListFilter):
    title = "month"
    parameter_name = "sheet"

    def lookups(self, request, model_admin):
        return [(s.pk, s.label) for s in SalarySheet.objects.order_by("-month")[:24]]

    def queryset(self, request, queryset):
        return queryset.filter(sheet_id=self.value()) if self.value() else queryset


@admin.register(SalaryLine)
class SalaryLineAdmin(SuperAdminOnly):
    """Every employee's pay, month by month (search an employee to see their salary history)."""

    list_display = ["month_col", "code", "name", "designation", "monthly_salary", "paid_days", "clients_closed",
                    "incentive", "other_allowance", "deduction", "net_pay", "sheet_status"]
    list_filter = [SalaryMonthFilter, "sheet__status", "is_fme"]
    search_fields = ["code", "name", "designation"]
    actions = ["export_csv"]
    readonly_fields = ["sheet", "staff", "employee", "code", "name", "designation", "is_fme", "monthly_salary",
                       "salary_by_role", "paid_days", "clients_closed", "target_met", "incentive", "other_allowance", "deduction", "deduction_note",
                       "earned", "net_pay"]
    fields = readonly_fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("sheet")

    def has_change_permission(self, request, obj=None):
        return False  # edit the lines on the sheet (while it is a draft)

    @admin.display(description="Month", ordering="sheet__month")
    def month_col(self, obj):
        return format_html('<a href="{}">{}</a>', reverse("admin:erp_salarysheet_change", args=[obj.sheet_id]),
                           obj.sheet.label)

    @admin.display(description="Sheet")
    def sheet_status(self, obj):
        return obj.sheet.get_status_display().split(" —")[0]

    @admin.action(description="Download the selected lines as CSV")
    def export_csv(self, request, queryset):
        return salary_lines_csv(queryset, "salary-lines")


# ---------------------------------------------------------------------------
# CCTV Observer night-shift checks (sent in the staff portal; the Manager reviews them there too)
# ---------------------------------------------------------------------------

@admin.register(ShiftCheck)
class ShiftCheckAdmin(SuperAdminOnly):
    list_display = ["shift_date", "observer", "hour", "submitted_col", "on_time", "all_okay", "remarks", "photos"]
    list_filter = ["shift_date", "observer", "on_time", "all_okay"]
    search_fields = ["observer__full_name", "observer__code", "remarks"]
    date_hierarchy = "shift_date"
    fields = ["observer", "shift_date", "hour", "slot_start", "submitted_col", "on_time", "all_okay", "remarks",
              "photos_big", "cameras_col", "created_ip", "user_agent", "report_link"]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("observer")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Hour", ordering="slot")
    def hour(self, obj):
        return obj.slot_label

    @admin.display(description="Submitted (server time)", ordering="submitted_at")
    def submitted_col(self, obj):
        from django.utils import timezone
        return "%s · %d min after the hour started" % (
            timezone.localtime(obj.submitted_at).strftime("%d %b %Y, %I:%M:%S %p"), obj.minutes_after)

    def _img(self, obj, which, h):
        url = reverse("erp:shift_photo", args=[obj.pk, which])
        return format_html('<a href="{0}" target="_blank" rel="noopener"><img src="{0}" style="height:{1}px;'
                           'border-radius:6px;margin-right:6px" alt=""></a>', url, h)

    @admin.display(description="Photos")
    def photos(self, obj):
        return format_html("{}{}", self._img(obj, "selfie", 44), self._img(obj, "screen", 44))

    @admin.display(description="Observer · cameras on screen")
    def photos_big(self, obj):
        return format_html("{}{}", self._img(obj, "selfie", 220), self._img(obj, "screen", 220))

    @admin.display(description="Cameras assigned at the time")
    def cameras_col(self, obj):
        return ", ".join("%s (%s)" % (c.get("client"), c.get("cameras")) for c in obj.cameras) or "—"

    @admin.display(description="Night report")
    def report_link(self, obj):
        return portal(reverse("erp:shift_report") + "?date=%s" % obj.shift_date.isoformat(),
                      "Open the night report in the staff portal")


# ---------------------------------------------------------------------------
# Duty cover: CCTV Observer leave / short time and who covers (same checks as the staff portal)
# ---------------------------------------------------------------------------

class DutyCoverAdminForm(forms.ModelForm):
    date_from = forms.DateField(required=False, label="Leave: first night off",
                                widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, label="Leave: last night off",
                              widget=forms.DateInput(attrs={"type": "date"}))
    night = forms.DateField(required=False, label="Short time: night of",
                            widget=forms.DateInput(attrs={"type": "date"}))
    time_from = forms.TimeField(required=False, label="Short time: off from",
                                widget=forms.TimeInput(attrs={"type": "time"}))
    time_to = forms.TimeField(required=False, label="Short time: back at",
                              widget=forms.TimeInput(attrs={"type": "time"}))

    class Meta:
        model = DutyCover
        fields = ["observer", "cover_by", "kind", "reason"]

    def clean(self):
        from .cover import CoverError, check

        d = super().clean()
        data = {k: d.get(k) for k in ("date_from", "date_to", "night")}
        data.update({k: d[k].strftime("%H:%M") if d.get(k) else "" for k in ("time_from", "time_to")})
        try:
            check(d.get("observer"), d.get("cover_by"), d.get("kind"), data, d.get("reason"))
        except CoverError as e:
            raise forms.ValidationError(str(e))
        self.cover_data = data
        return d


@admin.register(DutyCover)
class DutyCoverAdmin(SuperAdminOnly):
    list_display = ["observer", "kind", "when", "cover_by", "reason", "status", "created_by", "created_at"]
    list_filter = ["kind", "observer", "cover_by", ("cancelled_at", admin.EmptyFieldListFilter)]
    search_fields = ["observer__full_name", "cover_by__full_name", "reason"]
    date_hierarchy = "start"
    actions = ["cancel_covers"]

    def has_add_permission(self, request):
        return self._ok(request)

    def get_form(self, request, obj=None, change=False, **kwargs):
        if obj is None:
            kwargs["form"] = DutyCoverAdminForm
        return super().get_form(request, obj, change, **kwargs)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["observer", "cover_by", "kind", "date_from", "date_to", "night", "time_from", "time_to", "reason"]
        return ["observer", "cover_by", "kind", "when", "start", "end", "reason", "created_by", "created_at",
                "cancelled_at", "cancelled_by", "cancel_note", "portal_link"]

    def get_readonly_fields(self, request, obj=None):
        return [] if obj is None else self.get_fields(request, obj)

    def has_change_permission(self, request, obj=None):
        return self._ok(request) and obj is None

    def save_model(self, request, obj, form, change):
        from .cover import create

        c = create(form.cleaned_data["observer"], form.cleaned_data["cover_by"], form.cleaned_data["kind"],
                   form.cover_data, request.user, form.cleaned_data["reason"])
        obj.pk = c.pk
        obj.__dict__.update(c.__dict__)

    @admin.display(description="When")
    def when(self, obj):
        return "%s (%s h)" % (obj.when_text, obj.hours)

    @admin.display(description="Status")
    def status(self, obj):
        from django.utils import timezone
        if obj.cancelled_at:
            return "Cancelled"
        now = timezone.now()
        return "Now" if obj.start <= now < obj.end else ("Past" if obj.end <= now else "Upcoming")

    @admin.display(description="Staff portal")
    def portal_link(self, obj):
        return portal(reverse("erp:cover_list") + "?tab=all")

    @admin.action(description="Cancel the selected covers (both observers are told)")
    def cancel_covers(self, request, queryset):
        from .cover import cancel

        n = 0
        for c in queryset.filter(cancelled_at__isnull=True):
            cancel(c.pk, request.user, "Cancelled in the admin panel.")
            n += 1
        self.message_user(request, "%d cover(s) cancelled." % n, messages.SUCCESS if n else messages.WARNING)


# ---------------------------------------------------------------------------
# Client portal: logins and the observers' night messages
# ---------------------------------------------------------------------------

@admin.register(ClientAccount)
class ClientAccountAdmin(SuperAdminOnly):
    list_display = ["name", "mobile", "email", "active", "login_blocked", "must_change_password", "last_login",
                    "last_seen"]
    list_filter = ["login_blocked", "must_change_password", "user__is_active"]
    search_fields = ["name", "mobile", "email"]
    fields = ["name", "mobile", "email", "must_change_password", "login_blocked", "blocked_reason", "blocked_at",
              "last_seen", "created_at", "subscriptions", "portal_link"]
    readonly_fields = ["mobile", "must_change_password", "login_blocked", "blocked_reason", "blocked_at", "last_seen",
                       "created_at", "subscriptions", "portal_link"]
    actions = ["reset_password", "block_login", "unblock_login", "deactivate", "activate"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(boolean=True, description="Active")
    def active(self, obj):
        return obj.user.is_active

    @admin.display(description="Last login")
    def last_login(self, obj):
        return obj.user.last_login

    @admin.display(description="Subscription forms")
    def subscriptions(self, obj):
        from .client_portal import subscriptions_for
        subs = subscriptions_for(obj.mobile)
        return format_html("<br>".join("#{} {} · {} · {} camera(s)" for _ in subs) or "—",
                           *[v for x in subs for v in (x.pk, x.name, x.plan, x.camera_count)])

    @admin.display(description="Manage")
    def portal_link(self, obj):
        return portal(reverse("erp:client_login_edit", args=[obj.pk]), "Open in Logins & passwords (staff portal)")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        obj.user.email, obj.user.first_name = obj.email, obj.name[:150]
        obj.user.save(update_fields=["email", "first_name"])

    def _each(self, request, queryset, fn, done):
        n = 0
        for acc in queryset.select_related("user"):
            fn(acc)
            n += 1
        self.message_user(request, "%d client login(s) %s." % (n, done), messages.SUCCESS)

    @admin.action(description="Reset password to the default (emailed; must change at next login)")
    def reset_password(self, request, queryset):
        from .logins import reset_password
        self._each(request, queryset, lambda a: reset_password(a, request.user),
                   "reset to the default first password (user ID and password emailed to the client)")

    @admin.action(description="Block login")
    def block_login(self, request, queryset):
        from .logins import block
        self._each(request, queryset, lambda a: block(a, "Blocked in the admin panel."), "blocked")

    @admin.action(description="Unblock login")
    def unblock_login(self, request, queryset):
        from .logins import unblock
        self._each(request, queryset, unblock, "unblocked")

    @admin.action(description="Deactivate account")
    def deactivate(self, request, queryset):
        from .logins import set_active
        self._each(request, queryset, lambda a: set_active(a, False), "deactivated")

    @admin.action(description="Activate account")
    def activate(self, request, queryset):
        from .logins import set_active
        self._each(request, queryset, lambda a: set_active(a, True), "activated")


@admin.register(ClientMessage)
class ClientMessageAdmin(SuperAdminOnly):
    list_display = ["sent_at", "client", "observer", "covering_for", "text", "seen_at"]
    list_filter = ["shift_date", "observer"]
    search_fields = ["job__subscription__name", "observer__full_name", "text"]
    date_hierarchy = "sent_at"
    readonly_fields = ["job", "observer", "covering_for", "shift_date", "text", "sent_at", "seen_at"]
    fields = readonly_fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("job__subscription", "observer", "covering_for")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Client", ordering="job__subscription__name")
    def client(self, obj):
        return obj.job.subscription.name


# ---------------------------------------------------------------------------
# Attendance: work places, working hours per role, check-in / check-out records
# ---------------------------------------------------------------------------

@admin.register(WorkLocation)
class WorkLocationAdmin(SuperAdminOnly):
    list_display = ["name", "address", "latitude", "longitude", "radius_m", "is_active", "map_link"]
    list_filter = ["is_active"]
    search_fields = ["name", "address"]

    def has_add_permission(self, request):
        return self._ok(request)

    @admin.display(description="Map")
    def map_link(self, obj):
        return format_html('<a href="https://www.google.com/maps?q={},{}" target="_blank" rel="noopener">Open map</a>',
                           obj.latitude, obj.longitude)


@admin.register(AttendanceRule)
class AttendanceRuleAdmin(SuperAdminOnly):
    list_display = ["role", "start_time", "end_time", "grace_minutes", "places", "is_active"]
    list_editable = ["start_time", "end_time", "grace_minutes", "is_active"]
    filter_horizontal = ["locations"]

    @admin.display(description="Check in near")
    def places(self, obj):
        return ", ".join(p.name for p in obj.locations.all()) or "Anywhere (location recorded)"


@admin.register(Attendance)
class AttendanceAdmin(SuperAdminOnly):
    list_display = ["work_date", "member", "role", "check_in_at", "late_minutes", "check_out_at", "out_source", "hours",
                    "in_place"]
    list_filter = ["work_date", "member__role", "member"]
    search_fields = ["member__full_name", "member__code"]
    date_hierarchy = "work_date"
    actions = ["export_csv"]
    fields = ["member", "work_date", "duty_start", "duty_end", "check_in_at", "late_minutes", "in_location",
              "in_distance_m", "in_accuracy_m", "in_map_link", "check_out_at", "early_minutes", "out_location",
              "out_distance_m", "out_accuracy_m", "out_map_link", "out_source", "out_set_by", "worked_minutes", "note",
              "created_ip"]
    readonly_fields = [f for f in fields if f != "note"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("member__role", "in_location")

    @admin.display(description="Role")
    def role(self, obj):
        return obj.member.role.name

    @admin.display(description="Hours worked", ordering="worked_minutes")
    def hours(self, obj):
        return obj.hours_text if obj.check_out_at else "no check-out"

    @admin.display(description="Check-in place")
    def in_place(self, obj):
        return obj.in_location.name if obj.in_location else format_html(
            '<a href="{}" target="_blank" rel="noopener">map</a>', obj.in_map)

    @admin.display(description="Check-in on the map")
    def in_map_link(self, obj):
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', obj.in_map, obj.in_map) if obj.in_map else "—"

    @admin.display(description="Check-out on the map")
    def out_map_link(self, obj):
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', obj.out_map, obj.out_map) if obj.out_map else "—"

    @admin.action(description="Download the selected days as CSV")
    def export_csv(self, request, queryset):
        import csv

        from django.http import HttpResponse
        from django.utils import timezone

        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="attendance.csv"'
        resp.write("﻿")
        w = csv_writer(resp)
        w.writerow(["Date", "Code", "Name", "Role", "Check-in", "Late (min)", "Check-out", "Early (min)", "Hours",
                    "Check-in map", "Check-out map"])
        for r in queryset.select_related("member__role").order_by("work_date", "member__full_name"):
            w.writerow([r.work_date, r.member.code, r.member.full_name, r.member.role.name,
                        timezone.localtime(r.check_in_at).strftime("%d-%m-%Y %H:%M"), r.late_minutes,
                        timezone.localtime(r.check_out_at).strftime("%d-%m-%Y %H:%M") if r.check_out_at else "",
                        r.early_minutes if r.check_out_at else "", r.hours_text if r.check_out_at else "",
                        r.in_map, r.out_map])
        return resp



@admin.register(AlertLog)
class AlertLogAdmin(SuperAdminOnly):
    """Automatic alerts already sent (each alert goes out once)."""

    list_display = ["created_at", "key"]
    search_fields = ["key"]
    date_hierarchy = "created_at"
    readonly_fields = ["key", "created_at"]

    def has_change_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Live stream (started / stopped on the staff portal's Live stream page)
# ---------------------------------------------------------------------------

class LiveViewInline(admin.TabularInline):
    model = LiveView
    extra = 0
    can_delete = False
    fields = ["who", "joined_at", "last_seen", "watched", "joins", "ip"]
    readonly_fields = fields
    ordering = ["-last_seen"]

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Viewer")
    def who(self, obj):
        return obj.who

    @admin.display(description="Watched")
    def watched(self, obj):
        return obj.watched_text


class LiveFeedInline(admin.TabularInline):
    model = LiveFeed
    extra = 0
    can_delete = False
    fields = ["name", "sender", "sending_since", "picture_at", "stopped_at", "stopped_by"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Room")
    def name(self, obj):
        return obj.name


@admin.register(LiveRoom)
class LiveRoomAdmin(SuperAdminOnly):
    """Rooms of the live stream (also on the staff portal: Live stream → Rooms)."""
    list_display = ["name", "order", "active", "staff", "created_at"]
    list_editable = ["order", "active"]
    list_filter = ["active"]
    search_fields = ["name"]
    filter_horizontal = ["senders"]
    fields = ["name", "order", "active", "senders"]

    def has_add_permission(self, request):
        return self._ok(request)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("senders__staff")

    @admin.display(description="Staff who send")
    def staff(self, obj):
        return ", ".join(u.staff.full_name for u in obj.senders.all() if hasattr(u, "staff")) or "—"

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        from .live import forget_passes
        forget_passes()


@admin.register(LiveSession)
class LiveSessionAdmin(SuperAdminOnly):
    list_display = ["started_at", "state", "started_by_name", "duration", "ends_or_ended", "ended_by_name", "clients",
                    "open_page"]
    list_filter = ["end_reason", "quality"]
    date_hierarchy = "started_at"
    readonly_fields = ["state", "title", "quality", "path", "started_by", "started_at", "ends_at", "ended_at", "ended_by",
                       "end_reason", "picture_at", "duration", "clients", "open_page"]
    fields = readonly_fields + ["note"]
    inlines = [LiveFeedInline, LiveViewInline]
    actions = ["stop_now"]

    def changelist_view(self, request, extra_context=None):
        if request.method == "GET":
            messages.info(request, format_html(
                'Start the stream and send the camera picture on the <a href="{}">Live stream page</a> of the staff '
                'portal. Here you can see every stream and stop one that is on.', reverse("erp:live")))
        return super().changelist_view(request, extra_context)

    @admin.display(description="State")
    def state(self, obj):
        return format_html('<b style="color:#be123c">● On air</b>') if obj.is_live else "Ended"

    @admin.display(description="Started by")
    def started_by_name(self, obj):
        from .live import who
        return who(obj.started_by)

    @admin.display(description="Stopped by")
    def ended_by_name(self, obj):
        from .live import who
        if obj.is_live:
            return "—"
        return "Automatically (end of the night)" if obj.end_reason == LiveSession.BY_AUTO else who(obj.ended_by)

    @admin.display(description="Length")
    def duration(self, obj):
        return obj.duration_text

    @admin.display(description="Stops / stopped at")
    def ends_or_ended(self, obj):
        from django.utils import timezone
        return timezone.localtime(obj.ended_at or obj.ends_at).strftime("%d %b, %I:%M %p")

    @admin.display(description="Clients watched")
    def clients(self, obj):
        from .live import clients_watched
        return clients_watched(obj)

    @admin.display(description="Staff portal")
    def open_page(self, obj):
        return format_html('<a href="{}">Live stream page</a>', reverse("erp:live"))

    @admin.action(description="Stop the stream now (clients can no longer watch)")
    def stop_now(self, request, queryset):
        from . import live
        n = 0
        for sess in queryset.filter(ended_at__isnull=True):
            try:
                live.stop(sess, request.user)
                n += 1
            except live.LiveError:
                pass
        self.message_user(request, "%d stream(s) stopped." % n if n else "No stream was on.",
                          messages.SUCCESS if n else messages.INFO)


@admin.register(LiveView)
class LiveViewAdmin(SuperAdminOnly):
    list_display = ["last_seen", "who", "session", "feed", "joined_at", "watched", "joins", "ip"]
    list_filter = [("account", admin.EmptyFieldListFilter)]
    search_fields = ["account__name", "account__mobile", "user__username", "user__staff__full_name"]
    date_hierarchy = "joined_at"
    readonly_fields = ["session", "user", "account", "feed", "joined_at", "last_seen", "watched", "joins", "ip"]
    fields = readonly_fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("session", "account", "user", "feed__room")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Viewer")
    def who(self, obj):
        return obj.who

    @admin.display(description="Watched")
    def watched(self, obj):
        return obj.watched_text


@admin.register(RefundRequest)
class RefundRequestAdmin(SuperAdminOnly):
    """Refund requests from the website. Approving and paying run in the staff portal (Refund requests), so the
    notifications and the client's emails go out; here everything is shown, read-only."""

    list_display = ["id", "created_at", "name", "mobile", "status", "asset_paid", "max_refund", "approved_amount",
                    "paid_on", "paid_reference"]
    list_filter = ["status"]
    search_fields = ["name", "mobile", "email", "account_number", "ifsc", "paid_reference", "subscription__id"]
    date_hierarchy = "created_at"
    fieldsets = [
        ("Request", {"fields": ["portal_link", "status", "subscription", "job", "created_at", "ip", "agreed"]}),
        ("Client", {"fields": ["name", "mobile", "email", "reason", "asset_paid", "max_refund"]}),
        ("Bank account", {"fields": ["account_holder", "account_number", "ifsc", "bank_name", "branch_name",
                                     "branch_code"]}),
        ("Manager's decision", {"fields": ["approved_amount", "decided_by", "decided_at", "decision_note"]}),
        ("Payment (Accounts)", {"fields": ["paid_on", "paid_mode", "paid_reference", "paid_by", "paid_at"]}),
    ]

    def get_readonly_fields(self, request, obj=None):
        return [f for fs in self.fieldsets for f in fs[1]["fields"]]

    def has_change_permission(self, request, obj=None):
        return False  # view only: approve / pay in the staff portal

    @admin.display(description="Staff portal")
    def portal_link(self, obj):
        return portal(reverse("erp:refund_detail", args=[obj.pk]), "Open in the staff portal (approve / pay there)")


# ---------------------------------------------------------------------------
# Field Marketing pay rules, renewal payments, distributor commission
# ---------------------------------------------------------------------------

@admin.register(PaySettings)
class PaySettingsAdmin(SuperAdminOnly):
    fields = ["fme_salary", "fme_target", "fme_incentive", "fme_below_rate", "updated_by", "updated_at"]
    readonly_fields = ["updated_by", "updated_at"]

    def has_add_permission(self, request):
        return self._ok(request) and not PaySettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        from django.shortcuts import redirect
        return redirect(reverse("admin:erp_paysettings_change", args=[PaySettings.load().pk]))

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)
        from . import salary as SA
        for sheet in SalarySheet.objects.filter(status=SalarySheet.DRAFT):
            SA.recount(sheet)


@admin.register(RenewalPayment)
class RenewalPaymentAdmin(SuperAdminOnly):
    """Approve / reject in the staff portal (Renewal payments): that moves the next payment date and emails."""

    list_display = ["id", "created_at", "subscription", "amount", "pay_mode", "paid_on", "status", "source",
                    "checked_by", "due_after", "hdfc"]
    list_filter = ["status", "source", "pay_mode"]
    search_fields = ["subscription__name", "subscription__phone", "utr", "upi_reference", "mobile"]
    date_hierarchy = "created_at"

    @admin.display(description="HDFC", boolean=True)
    def hdfc(self, obj):
        return obj.online

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class CommissionLineInline(admin.TabularInline):
    model = CommissionLine
    extra = 0
    can_delete = False
    fields = ["code", "name", "new_clients", "new_amount", "renewals", "renewal_amount", "total"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(CommissionSheet)
class CommissionSheetAdmin(SuperAdminOnly):
    """HR prepares and sends, Accounts approves and pays — in the staff portal (Distributors › Commission)."""

    list_display = ["month", "status", "new_rate", "renewal_rate", "sent_at", "approved_at", "paid_on"]
    list_filter = ["status"]
    inlines = [CommissionLineInline]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RenewalSchedule)
class RenewalScheduleAdmin(SuperAdminOnly):
    """The live clients' next payments, soonest first (the staff portal: Renewal payments › Renewal schedule).
    Read-only here — the date moves when a renewal is paid (online through HDFC: by itself; else Accounts approves)."""

    list_display = ["client", "plan", "cameras", "paid_until", "days_left", "amount", "last_renewal"]
    search_fields = ["subscription__name", "subscription__phone"]
    ordering = ["paid_until", "pk"]
    list_per_page = 100

    def get_queryset(self, request):
        return (super().get_queryset(request).filter(status=ClientJob.LIVE, paid_until__isnull=False)
                .select_related("subscription"))

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Client", ordering="subscription__name")
    def client(self, obj):
        return "#%d %s (%s)" % (obj.subscription_id, obj.subscription.name, obj.subscription.phone)

    @admin.display(description="Plan (payment type)")
    def plan(self, obj):
        return "%s · every %d month%s" % (obj.subscription.plan, obj.plan_months, "" if obj.plan_months == 1 else "s")

    @admin.display(description="Cameras")
    def cameras(self, obj):
        return obj.subscription.camera_count

    @admin.display(description="Days left")
    def days_left(self, obj):
        r = obj.renewal()
        return ("%d late" % r["late"]) if r["days"] < 0 else ("today" if r["days"] == 0 else r["days"])

    @admin.display(description="Amount (₹, GST incl.)")
    def amount(self, obj):
        return obj.subscription.renewal_amount["total"]

    @admin.display(description="Last renewal")
    def last_renewal(self, obj):
        rp = obj.renewals.filter(status=RenewalPayment.APPROVED).order_by("-checked_at", "-pk").first()
        return "#%d · %s · %s" % (rp.pk, rp.paid_on.strftime("%d %b %Y") if rp.paid_on else "—", rp.pay_mode) if rp             else "—"
