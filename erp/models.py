"""
ERP staff portal: roles, staff logins and field visit reports.

Who can do what is decided by the *capabilities* of a person's role (see CAPABILITIES).
Django superusers are the Super Admin: they have every capability.
"""
import datetime
import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Max
from django.utils import timezone

from website import catalog
from website.models import EMPLOYEE_CODE_START, Counter, Employee, _private_name, code_name
from website.storage import private_storage
from website.validators import clean_gstin, clean_pan

# Capabilities a role can have. The Super Admin ticks them when creating a role.
CAPABILITIES = [
    ("view_company_dashboard", "Company dashboard (all figures: enquiries, subscriptions, visits)"),
    ("manage_staff", "Create and manage staff logins (HR)"),
    ("manage_vendors", "Manage the vendor list (HR)"),
    ("manage_hr_records", "Open the HR Section of the admin panel: employee records and documents (HR)"),
    ("submit_visit", "Submit field visit reports and bring in clients (Field Marketing)"),
    ("view_all_visits", "See every field visit report (Manager)"),
    ("approve_payments", "Check and approve client payments (Accounts)"),
    ("manage_clients", "Run client jobs: forward, stock or vendor, fitter, onboarding (Manager)"),
    ("manage_stock", "Manage the stock (Manager)"),
    ("view_clients", "See every client's details (System Admin, Technical Head)"),
    ("upload_installation", "Upload installation photos (Technical Head)"),
    ("install_jobs", "Receive installation jobs (CCTV Fitter)"),
    ("observe_cameras", "Receive cameras to watch, 20 at most (CCTV Observer)"),
    ("approve_vendor_technical", "Approve vendor proposals — technical check (Technical Head)"),
    ("approve_vendor_system", "Approve vendor proposals — system check (System Admin)"),
    ("pay_vendors", "Pay vendors for approved work orders (Accounts)"),
    ("manage_salary", "Prepare and approve the monthly salary sheet (HR)"),
    ("pay_salary", "See approved salary sheets and record salary payments (Accounts)"),
    ("review_shift_checks", "See the CCTV Observers' hourly night-shift checks (Manager)"),
    ("run_live", "Start and stop the live stream for clients (Manager, System Admin)"),
    ("approve_refunds", "Approve or reject clients' refund requests and set the amount (Manager)"),
    ("pay_refunds", "Pay approved refunds to the client's bank account (Accounts)"),
    ("manage_distributors", "Handle distributor applications and the distributor list (HR, Manager)"),
]
CAPABILITY_KEYS = [key for key, _ in CAPABILITIES]
# Only these can be given by HR when creating a login: never staff, vendor, stock, client or salary management.
HR_ASSIGNABLE_CAPABILITIES = {"submit_visit", "approve_payments", "view_clients", "upload_installation",
                              "install_jobs", "observe_cameras", "approve_vendor_technical", "approve_vendor_system",
                              "pay_vendors", "pay_salary"}
OBSERVER_CAMERA_LIMIT = 20
HIRING_ALERT_AT = 10

ROLE_CODE_RE = re.compile(r"^[A-Z]{2,6}$")


def normalize_mobile(value):
    """Indian mobile number -> 10 digits ('+91 98300-12345' -> '9830012345'), or '' if invalid."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else ""


class Role(models.Model):
    name = models.CharField(max_length=60, unique=True)
    code = models.CharField(
        max_length=6, unique=True,
        help_text="2–6 capital letters, used in the employee code (e.g. FME → REDG-FME-PRIYA-101). "
                  "Cannot be changed later.",
    )
    description = models.CharField(max_length=200, blank=True)
    capabilities = models.JSONField(default=list, blank=True)
    hr_can_assign = models.BooleanField(
        "HR can create logins for this role", default=False,
        help_text="If off, only the Super Admin can create logins with this role.",
    )
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False, editable=False)
    order = models.PositiveIntegerField(default=100)
    monthly_salary = models.PositiveIntegerField(
        "Monthly salary (₹)", default=0, editable=False,
        help_text="Set by the Super Admin on Pay rules. Used on the salary sheet for everyone in this role; "
                  "0 = not set (HR enters each person's salary on the sheet).")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        if not ROLE_CODE_RE.match(self.code):
            raise ValidationError({"code": "Use 2–6 capital letters, e.g. FME."})
        if self.code in {"EMP", "ADMIN"}:
            raise ValidationError({"code": "This code is reserved."})
        unknown = [c for c in self.capabilities if c not in CAPABILITY_KEYS]
        if unknown:
            raise ValidationError({"capabilities": "Unknown capability: %s" % ", ".join(unknown)})
        if self.hr_can_assign and not set(self.capabilities) <= HR_ASSIGNABLE_CAPABILITIES:
            raise ValidationError({"hr_can_assign": "HR can only create logins for roles without management "
                                                    "capabilities (for example Field Marketing)."})
        if self.pk:
            old = Role.objects.filter(pk=self.pk).values_list("code", flat=True).first()
            if old and old != self.code:
                raise ValidationError({"code": "The role code cannot be changed (employee codes use it)."})

    def has(self, capability):
        return self.is_active and capability in self.capabilities


def next_staff_number():
    """Shared with HR employee codes: 101, 102, ... never reused (same counter as website.Employee)."""
    with transaction.atomic():
        counter, _ = Counter.objects.select_for_update().get_or_create(
            name="employee_code", defaults={"value": EMPLOYEE_CODE_START - 1}
        )
        highest = max(Employee.objects.aggregate(m=Max("number"))["m"] or 0,
                      StaffMember.objects.aggregate(m=Max("number"))["m"] or 0)
        counter.value = max(counter.value, highest) + 1
        counter.save(update_fields=["value"])
        return counter.value


class StaffMember(models.Model):
    """A person who logs in to the staff portal with their mobile number."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="members")
    number = models.PositiveIntegerField(unique=True, editable=False, null=True)
    code = models.CharField("Employee code", max_length=60, unique=True, editable=False, blank=True)
    full_name = models.CharField(max_length=120)
    mobile = models.CharField("Mobile number (login)", max_length=10, unique=True)
    email = models.EmailField(blank=True)
    employee = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.SET_NULL, related_name="staff_logins",
        help_text="Optional: the HR record of this person.",
    )
    must_change_password = models.BooleanField(default=True, editable=False)
    login_blocked = models.BooleanField("Login blocked", default=False, editable=False,
                                        help_text="Blocked by the Super Admin: cannot log in, the account stays.")
    blocked_reason = models.CharField(max_length=200, blank=True, editable=False)
    blocked_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["number"]
        verbose_name = "Staff login"
        verbose_name_plural = "Staff logins"

    def __str__(self):
        return f"{self.code} — {self.full_name}"

    @property
    def is_active(self):
        return self.user.is_active

    @property
    def first_name(self):
        return (self.full_name or "").split()[0] if (self.full_name or "").split() else ""

    def clean(self):
        errors = {}
        mobile = normalize_mobile(self.mobile)
        if not mobile:
            errors["mobile"] = "Enter a valid 10-digit Indian mobile number."
        else:
            self.mobile = mobile
            if StaffMember.objects.filter(mobile=mobile).exclude(pk=self.pk).exists():
                errors["mobile"] = "Another staff login already uses this mobile number."
        if not re.sub(r"[^A-Za-z0-9]", "", self.first_name):
            errors["full_name"] = "The name must start with English letters (used in the employee code)."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.code:
            return super().save(*args, **kwargs)
        for _ in range(5):
            self.number = next_staff_number()
            self.code = f"REDG-{self.role.code}-{code_name(self.first_name)}-{self.number}"
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                self.pk = None
                continue
        raise IntegrityError("Could not generate a unique employee code.")


class FieldExecutiveSales(StaffMember):
    """Admin panel view: clients closed per Field Marketing Executive (same rows as StaffMember)."""

    class Meta:
        proxy = True
        verbose_name = "Field executive sales"
        verbose_name_plural = "Field executive sales"


def visit_photo_path(instance, filename):
    now = timezone.localtime()
    return f"erp/visits/{now:%Y/%m}/{uuid.uuid4().hex}.jpg"


class FieldVisit(models.Model):
    """One shop / property visit by a Field Marketing Executive. Time and location are not editable."""

    executive = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="visits")
    visited_at = models.DateTimeField("Date & time", default=timezone.now, editable=False, db_index=True)
    owner_name = models.CharField("Owner name", max_length=100)
    property_type = models.CharField("Shop / property type", max_length=60,
                                     choices=[(p, p) for p in catalog.PROPERTY_TYPES])
    latitude = models.DecimalField(max_digits=9, decimal_places=6, editable=False)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, editable=False)
    accuracy_m = models.PositiveIntegerField("Location accuracy (m)", null=True, blank=True, editable=False)
    address = models.CharField("Address (from location)", max_length=300, blank=True, editable=False)
    photo = models.FileField(upload_to=visit_photo_path, storage=private_storage, max_length=200, editable=False)
    remarks = models.TextField(max_length=1000)
    client_token = models.UUIDField(unique=True, editable=False, help_text="Stops the same visit being saved twice.")
    created_ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    user_agent = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        ordering = ["-visited_at"]
        indexes = [models.Index(fields=["executive", "visited_at"])]
        verbose_name = "Field visit"
        verbose_name_plural = "Field visits"

    def __str__(self):
        return f"{self.owner_name} — {self.executive.code} — {timezone.localtime(self.visited_at):%d %b %Y %H:%M}"

    @property
    def maps_url(self):
        return f"https://www.google.com/maps?q={self.latitude},{self.longitude}"

    @property
    def low_accuracy(self):
        return self.accuracy_m is not None and self.accuracy_m > 200


# ---------------------------------------------------------------------------
# Notifications (bell icon)
# ---------------------------------------------------------------------------

# Notification tags, picked from how the message starts (first match wins):
# (message prefix, tag key, tag label, Material icon, colour tone)
NOTE_KINDS = [
    ("Hire a CCTV Observer", "hiring", "Hiring", "person_add", "violet"),
    ("Urgent", "urgent", "Urgent", "priority_high", "red"),
    ("New client", "new_client", "New client", "storefront", "blue"),
    ("New customer added", "new_customer", "New customer", "videocam", "teal"),
    ("Payment granted", "payment_ok", "Payment approved", "verified", "green"),
    ("Payment approved", "payment_ok", "Payment approved", "verified", "green"),
    ("Payment rejected", "payment_rejected", "Payment rejected", "error", "red"),
    ("Payment to check", "payment_check", "Payment to check", "payments", "amber"),
    ("Installation", "installation", "Installation", "construction", "teal"),
    ("Please check the details and onboard", "onboard", "Ready to onboard", "task_alt", "blue"),
    ("Redo", "redo", "Redo", "history", "amber"),
    ("Your client", "live", "Client live", "videocam", "green"),
    ("Low stock", "stock", "Low stock", "inventory_2", "amber"),
    ("New job application", "application", "Job application", "work", "violet"),
    ("Offer accepted", "offer_accepted", "Offer accepted", "thumb_up", "green"),
    ("Offer declined", "offer_declined", "Offer declined", "thumb_down", "red"),
    ("Offer changed", "offer_changed", "Offer changed", "edit_document", "amber"),
    ("Vendor accepted", "vendor_ok", "Vendor accepted", "handshake", "green"),
    ("Vendor sent new prices", "vendor_counter", "New prices", "price_change", "amber"),
    ("Vendor declined", "vendor_no", "Vendor declined", "block", "red"),
    ("Approve vendor proposal", "approve_proposal", "To approve", "fact_check", "amber"),
    ("Proposal approved", "proposal_ok", "Proposal approved", "verified", "green"),
    ("Proposal not approved", "proposal_no", "Not approved", "gpp_bad", "red"),
    ("Vendor payment to make", "vendor_pay", "Vendor payment", "account_balance", "amber"),
    ("Vendor paid", "vendor_paid", "Vendor paid", "paid", "green"),
    ("Salary sheet approved", "salary", "Salary sheet", "request_quote", "violet"),
    ("Salary sheet reopened", "salary", "Salary sheet", "request_quote", "violet"),
    ("Salary paid", "salary_paid", "Salary paid", "paid", "green"),
    ("Shift alert", "shift_alert", "Shift alert", "report", "red"),
    ("Duty cover", "duty_cover", "Duty cover", "swap_horiz", "blue"),
    ("You cover", "duty_cover", "Duty cover", "swap_horiz", "blue"),
    ("Check in", "check_in", "Check in", "how_to_reg", "amber"),
    ("Check out", "check_out", "Check out", "logout", "amber"),
    ("Missing check-out", "no_out", "Missing check-out", "logout", "red"),
    ("Not checked in", "not_in", "Not checked in", "person_off", "red"),
    ("Hourly check due", "check_due", "Check due", "photo_camera", "amber"),
    ("Client messages", "client_msgs", "Client messages", "forum", "amber"),
    ("Late check-in", "late_in", "Late check-in", "schedule", "amber"),
    ("Early check-out", "early_out", "Early check-out", "logout", "amber"),
    ("Live stream", "live_stream", "Live stream", "live_tv", "red"),
    ("Refund request", "refund", "Refund request", "currency_rupee", "violet"),
    ("Refund approved", "refund_ok", "Refund approved", "verified", "green"),
    ("Refund rejected", "refund_no", "Refund rejected", "gpp_bad", "red"),
    ("Refund paid", "refund_paid", "Refund paid", "paid", "green"),
    ("Distributor application", "dist_app", "Distributor application", "handshake", "violet"),
    ("New distributor", "dist_new", "New distributor", "storefront", "green"),
    ("Renewal payment", "renewal_check", "Renewal to check", "event_repeat", "amber"),
    ("Renewal approved", "renewal_ok", "Renewal approved", "verified", "green"),
    ("Renewal rejected", "renewal_no", "Renewal rejected", "error", "red"),
    ("Distributor commission", "commission", "Commission", "request_quote", "violet"),
]
NOTE_KIND_OTHER = ("other", "Update", "notifications", "slate")


def note_kind(message):
    for prefix, *kind in NOTE_KINDS:
        if message.startswith(prefix):
            return kind
    return list(NOTE_KIND_OTHER)


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="erp_notifications")
    message = models.CharField(max_length=300)
    link = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "is_read"])]

    def __str__(self):
        return self.message

    @property
    def kind(self):
        """The tag shown on the notification: {key, label, icon, tone}."""
        return dict(zip(("key", "label", "icon", "tone"), note_kind(self.message)))

    @property
    def text(self):
        """The message without the words its tag already says ("Payment granted for X…" -> "X…")."""
        m = self.message
        for lead in NOTE_TEXT_TRIM:
            if m.startswith(lead) and len(m) > len(lead):
                rest = m[len(lead):]
                return rest[:1].upper() + rest[1:]
        return m


# Opening words dropped from the message because the tag says the same thing.
NOTE_TEXT_TRIM = [
    "Hire a CCTV Observer — ", "Urgent: ", "New client: ", "New customer added today: ",
    "Payment granted for ", "Payment approved for your client ", "Payment rejected for ",
    "Payment to check again: ", "Installation job: ", "Please check the details and onboard the client: ",
    "Redo for ", "Low stock: ", "New job application: ", "Offer accepted: ", "Offer declined: ", "Offer changed: ",
    "Vendor accepted: ", "Vendor sent new prices: ", "Vendor declined: ", "Approve vendor proposal: ",
    "Proposal approved: ", "Proposal not approved: ", "Vendor payment to make: ", "Vendor paid: ",
    "Salary sheet approved: ", "Salary paid: ", "Shift alert: ", "Duty cover: ", "Check in: ", "Late check-in: ", "Check out: ",
    "Missing check-out: ", "Not checked in: ", "Hourly check due: ", "Client messages: ",
    "Early check-out: ", "Live stream: ", "Distributor application: ", "New distributor: ", "Renewal payment: ",
    "Renewal approved: ", "Renewal rejected: ", "Distributor commission: ",
]


# ---------------------------------------------------------------------------
# Vendors (listed by HR) and stock (Manager)
# ---------------------------------------------------------------------------

def vendor_pan_path(instance, filename):
    return _private_name("vendors/pan", filename)


def vendor_gst_path(instance, filename):
    return _private_name("vendors/gst", filename)


class Vendor(models.Model):
    name = models.CharField("Firm name", max_length=120)
    contact_person = models.CharField(max_length=100, blank=True)
    mobile = models.CharField("Mobile number", max_length=10)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=300, blank=True)
    # where the firm itself is from (the West Bengal map, erp/geo.py) — not the same as the areas it serves
    home_district = models.ForeignKey("website.District", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="District the firm is from")
    home_town = models.CharField("Village / town", max_length=120, blank=True)
    home_pin = models.CharField("PIN code", max_length=6, blank=True)
    supplies_material = models.BooleanField("Supplies CCTV material", default=True)
    does_installation = models.BooleanField("Does installation (fitter team)", default=True)
    supplies_manpower = models.BooleanField("Supplies manpower", default=False)
    supplies_speaker_kit = models.BooleanField("Supplies loudspeaker kit", default=False,
                                               help_text="Speakers, amplifier, microphone and wire.")
    supplies_other = models.BooleanField("Supplies something else", default=False)
    other_supplies = models.CharField("Other — what they supply", max_length=200, blank=True,
                                      help_text="e.g. Electrical work, networking, signboards")
    # tax identity: both numbers and their documents are required for every vendor
    pan_number = models.CharField("PAN number", max_length=10, blank=True, help_text="e.g. ABCDE1234F")
    pan_document = models.FileField("PAN card document", upload_to=vendor_pan_path, storage=private_storage,
                                    max_length=200, blank=True, help_text="PDF, JPG or PNG, up to 5 MB.")
    gst_number = models.CharField("GST number (GSTIN)", max_length=15, blank=True, help_text="e.g. 19ABCDE1234F1ZX")
    gst_document = models.FileField("GST certificate", upload_to=vendor_gst_path, storage=private_storage,
                                    max_length=200, blank=True, help_text="PDF, JPG or PNG, up to 5 MB.")
    districts = models.ManyToManyField("website.District", blank=True, related_name="erp_vendors",
                                       help_text="Districts this vendor serves (its zone).")
    # areas served (at least one is required in the form)
    police_stations = models.ManyToManyField("website.PoliceStation", blank=True, related_name="erp_vendors",
                                             verbose_name="Police stations served")
    towns = models.CharField("Towns served", max_length=400, blank=True,
                             help_text="e.g. Barasat, Madhyamgram, Habra")
    localities = models.CharField("Localities served", max_length=500, blank=True,
                                  help_text="Paras, wards, markets — e.g. Champadali, Nabapally, College Street")
    pin_codes = models.CharField("PIN codes served", max_length=300, blank=True,
                                 help_text="6-digit West Bengal PIN codes — e.g. 700124, 700129")
    notes = models.TextField(blank=True)
    is_active = models.BooleanField("Active (shown to the Manager)", default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        mobile = normalize_mobile(self.mobile)
        if not mobile:
            raise ValidationError({"mobile": "Enter a valid 10-digit Indian mobile number."})
        self.mobile = mobile
        if not (self.supplies_material or self.does_installation or self.supplies_manpower
                or self.supplies_speaker_kit or self.supplies_other):
            raise ValidationError("Tick at least one thing this vendor supplies.")
        self.other_supplies = " ".join((self.other_supplies or "").split())
        if self.supplies_other and not self.other_supplies:
            raise ValidationError({"other_supplies": "Type what else this vendor supplies."})
        if not self.supplies_other:
            self.other_supplies = ""
        errors = {}
        try:
            self.pan_number = clean_pan(self.pan_number)
        except ValueError as e:
            errors["pan_number"] = str(e)
        try:
            self.gst_number = clean_gstin(self.gst_number, self.pan_number if "pan_number" not in errors else "")
        except ValueError as e:
            errors["gst_number"] = str(e)
        if not self.pan_document:
            errors["pan_document"] = "Upload the PAN card (PDF, JPG or PNG)."
        if not self.gst_document:
            errors["gst_document"] = "Upload the GST certificate (PDF, JPG or PNG)."
        if errors:
            raise ValidationError(errors)

    @property
    def kinds(self):
        parts = [("CCTV material", self.supplies_material), ("Installation", self.does_installation),
                 ("Manpower", self.supplies_manpower), ("Loudspeaker kit", self.supplies_speaker_kit),
                 (self.other_supplies or "Other", self.supplies_other)]
        return ", ".join(k for k, on in parts if on)

    @property
    def tax_complete(self):
        return bool(self.pan_number and self.pan_document and self.gst_number and self.gst_document)

    @staticmethod
    def split_list(text):
        """'a, b; a,, c' -> ['a', 'b', 'c'] (spaces tidied, duplicates and empty parts dropped)."""
        seen, out = set(), []
        for part in re.split(r"[,;\n]+", text or ""):
            part = " ".join(part.split())
            if part and part.lower() not in seen:
                seen.add(part.lower())
                out.append(part)
        return out

    @property
    def town_list(self):
        return self.split_list(self.towns)

    @property
    def locality_list(self):
        return self.split_list(self.localities)

    @property
    def pin_list(self):
        return self.split_list(self.pin_codes)

    @property
    def station_list(self):
        """Police station names (uses prefetched rows when available)."""
        return [ps.name for ps in self.police_stations.all()] if self.pk else []

    @property
    def area_groups(self):
        """[(label, icon, [values])] for display, only the kinds that have values."""
        groups = [("Police stations", "local_police", self.station_list), ("Towns", "location_city", self.town_list),
                  ("Localities", "holiday_village", self.locality_list), ("PIN codes", "pin_drop", self.pin_list)]
        return [g for g in groups if g[2]]

    @property
    def area_summary(self):
        """[(icon, '540 police stations')] - a short count of each kind of area, for long lists."""
        words = {"local_police": "police station", "location_city": "town", "holiday_village": "locality",
                 "pin_drop": "PIN code"}
        out = []
        for _label, icon, values in self.area_groups:
            word = words[icon]
            if len(values) != 1:
                word = "localities" if word == "locality" else word + "s"
            out.append((icon, "%d %s" % (len(values), word)))
        return out

    @property
    def area_list(self):
        """Every area served, as one list (police stations, towns, localities, PIN codes)."""
        return self.station_list + self.town_list + self.locality_list + self.pin_list

    @staticmethod
    def _ps_key(name):
        """'Barasat PS' / 'Barasat Police Station' / 'barasat p.s.' -> 'barasat'."""
        n = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
        n = re.sub(r"\b(police station|p s|ps|thana)\b", " ", n)
        return " ".join(n.split())

    def matching_areas(self, subscription):
        """The areas of this vendor that match a client's PIN, police station, post office or address."""
        s = subscription
        text = " ".join([s.address_line1, s.address_line2, s.landmark, s.post_office, s.police_station]).lower()
        words = set(re.findall(r"[a-z0-9]+", text))
        hits = []
        client_ps = self._ps_key(s.police_station)
        for name in self.station_list:
            if client_ps and self._ps_key(name) == client_ps:
                hits.append(name + " PS" if not name.lower().endswith(("ps", "station")) else name)
        for area in self.town_list + self.locality_list:
            tokens = re.findall(r"[a-z0-9]+", area.lower())
            if tokens and all(t in words for t in tokens):
                hits.append(area)
        if s.pin_code and s.pin_code in self.pin_list:
            hits.append("PIN " + s.pin_code)
        return hits


class StockItem(models.Model):
    name = models.CharField(max_length=80, unique=True)
    unit = models.CharField(max_length=20, default="pcs")
    quantity = models.PositiveIntegerField("In stock", default=0)
    min_level = models.PositiveIntegerField("Warn below", default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.quantity} {self.unit})"

    @property
    def low(self):
        return self.quantity <= self.min_level


KIT_TYPES = [("A", "Type A — Wired IP system"), ("B", "Type B — Wi-Fi system")]


class KitPart(models.Model):
    """One line of a Type A / Type B kit: which stock item, and how many per camera or per site.

    The Subscription form's asset type picks the kit; the camera count decides the quantities.
    """

    PER_CAMERA, PER_SITE, PER_GROUP = "camera", "site", "group"
    PER_CHOICES = [(PER_CAMERA, "per camera"), (PER_SITE, "per site (client)"),
                   (PER_GROUP, "per group of cameras")]

    asset_type = models.CharField("Kit", max_length=1, choices=KIT_TYPES)
    item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="kit_parts")
    qty = models.PositiveIntegerField("Quantity", default=1)
    per = models.CharField(max_length=6, choices=PER_CHOICES, default=PER_SITE)
    group_size = models.PositiveIntegerField(
        "Cameras per group", default=8,
        help_text="Only for 'per group of cameras': e.g. 1 NVR for every 8 cameras.")
    unit_price = models.PositiveIntegerField(
        "Price per unit (₹)", default=0,
        help_text="Type A only: the price the client pays per unit (before GST). Items with a price are listed in "
                  "the website's Subscription form, with this rule as the suggested count.")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["asset_type", "order", "id"]
        constraints = [models.UniqueConstraint(fields=["asset_type", "item"], name="erp_kit_item_once")]
        verbose_name = "Kit part (Type A / Type B)"
        verbose_name_plural = "Kit parts (Type A / Type B)"

    def __str__(self):
        return "Type %s: %s %s" % (self.asset_type, self.qty, self.rule)

    def need(self, cameras):
        """Units of this item one client with `cameras` cameras needs."""
        cameras = max(0, int(cameras or 0))
        if cameras == 0:
            return 0
        if self.per == self.PER_CAMERA:
            return self.qty * cameras
        if self.per == self.PER_GROUP:
            size = max(1, self.group_size or 1)
            return self.qty * -(-cameras // size)  # rounded up: 9 cameras -> 2 groups of 8
        return self.qty

    @property
    def rule(self):
        unit = self.item.unit if self.item_id else ""
        if self.per == self.PER_CAMERA:
            return "%s per camera" % unit
        if self.per == self.PER_GROUP:
            return "%s for every %d cameras" % (unit, self.group_size)
        return "%s per site" % unit


class StockMovement(models.Model):
    """Every change to the stock: what came in or went out, why, and who did it."""

    OPENING, RECEIVED, USED, RETURNED, DAMAGED, COUNT = "opening", "received", "used", "returned", "damaged", "count"
    KINDS = [(OPENING, "Opening stock"), (RECEIVED, "Received / purchased"), (USED, "Used for a client"),
             (RETURNED, "Returned to the store"), (DAMAGED, "Damaged / lost"), (COUNT, "Physical count correction")]

    item = models.ForeignKey(StockItem, on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=10, choices=KINDS)
    change = models.IntegerField(help_text="+ in, − out")
    balance = models.PositiveIntegerField("Stock after")
    job = models.ForeignKey("ClientJob", null=True, blank=True, on_delete=models.SET_NULL, related_name="stock_moves")
    vendor = models.ForeignKey(Vendor, null=True, blank=True, on_delete=models.SET_NULL, related_name="stock_moves",
                               verbose_name="Bought from")
    reference = models.CharField("Bill / challan no.", max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                           related_name="+")
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at", "-id"]
        verbose_name = "Stock movement"
        verbose_name_plural = "Stock movements"

    def __str__(self):
        return "%s %+d %s" % (self.item.name, self.change, self.get_kind_display())


# ---------------------------------------------------------------------------
# Client jobs: from the website Subscription form to live monitoring
# ---------------------------------------------------------------------------

RENEWAL_SOON_DAYS = 7  # the client portal and the ERP warn this many days before the next payment


class ClientJob(models.Model):
    NEW, REJECTED, APPROVED, FORWARDED = "new", "payment_rejected", "payment_approved", "forwarded"
    INSTALLATION, PHOTOS, WAITING, LIVE = "installation", "photos_uploaded", "waiting_observer", "live"
    STATUS_CHOICES = [
        (NEW, "New client — Accounts to check the payment"),
        (REJECTED, "Payment rejected"),
        (APPROVED, "Payment approved — Manager to start"),
        (FORWARDED, "With System Admin & Technical Head — Manager to arrange material"),
        (INSTALLATION, "Installation in progress"),
        (PHOTOS, "Photos uploaded — Manager to check and onboard"),
        (WAITING, "Waiting for a free CCTV Observer"),
        (LIVE, "Live — cameras with CCTV Observer"),
    ]

    subscription = models.OneToOneField("website.Subscription", on_delete=models.CASCADE, related_name="erp_job")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=NEW, db_index=True)
    executive = models.ForeignKey(StaffMember, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="client_jobs", help_text="Field Marketing Executive who closed it.")
    payment_checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                           on_delete=models.SET_NULL, related_name="+")
    payment_checked_at = models.DateTimeField(null=True, blank=True)
    payment_note = models.CharField(max_length=300, blank=True)
    forwarded_at = models.DateTimeField(null=True, blank=True)
    material_source = models.CharField(max_length=10, blank=True,
                                       choices=[("stock", "From stock"), ("vendor", "From vendor")])
    materials = models.JSONField(default=list, blank=True)
    vendor = models.ForeignKey(Vendor, null=True, blank=True, on_delete=models.SET_NULL, related_name="jobs")
    vendor_note = models.CharField(max_length=300, blank=True)
    fitter = models.ForeignKey(StaffMember, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="fitter_jobs")
    installation_note = models.CharField(max_length=300, blank=True)
    photos_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    photos_at = models.DateTimeField(null=True, blank=True)
    onboarded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    onboarded_at = models.DateTimeField(null=True, blank=True)
    live_since = models.DateField("Live since", null=True, blank=True,
                                  help_text="The day the cameras went live (the first paid period starts here).")
    paid_until = models.DateField(
        "Next payment due", null=True, blank=True,
        help_text="Set automatically when the cameras go live (live date + the plan's months). Change it when the "
                  "client renews; the client portal counts down to it.")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Client job"
        verbose_name_plural = "Client jobs"

    def __str__(self):
        return f"{self.subscription.name} — {self.get_status_display()}"

    @property
    def cameras(self):
        return self.subscription.camera_count

    @property
    def plan_months(self):
        """Months one payment of this client's plan covers (Monthly 1, Quarterly 3, Yearly 12)."""
        return catalog.plan_months(self.subscription.plan)

    def renewal(self, today=None):
        """{due, days, state} for the next payment, or None before the cameras go live.
        state: 'ok', 'soon' (7 days or less), 'today', 'overdue'."""
        if not self.paid_until:
            return None
        today = today or timezone.localdate()
        days = (self.paid_until - today).days
        state = "overdue" if days < 0 else "today" if days == 0 else "soon" if days <= RENEWAL_SOON_DAYS else "ok"
        return {"due": self.paid_until, "days": days, "late": -days if days < 0 else 0, "state": state}

    @property
    def installer(self):
        if self.material_source == "vendor" and self.vendor_id:
            return f"Vendor: {self.vendor.name} ({self.vendor.mobile})"
        if self.fitter_id:
            return f"Fitter: {self.fitter.full_name} ({self.fitter.code})"
        return ""


def installation_photo_path(instance, filename):
    now = timezone.localtime()
    return f"erp/installations/{now:%Y/%m}/{uuid.uuid4().hex}.jpg"


class InstallationPhoto(models.Model):
    job = models.ForeignKey(ClientJob, on_delete=models.CASCADE, related_name="photos")
    photo = models.FileField(upload_to=installation_photo_path, storage=private_storage, max_length=200)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at", "id"]


class ObserverAssignment(models.Model):
    job = models.ForeignKey(ClientJob, on_delete=models.CASCADE, related_name="assignments")
    observer = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="observer_assignments")
    cameras = models.PositiveIntegerField()
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["assigned_at", "id"]
        constraints = [models.UniqueConstraint(fields=["job", "observer"], name="erp_one_assignment_per_observer")]


class JobEvent(models.Model):
    """Timeline of a client job: who did what and when."""
    job = models.ForeignKey(ClientJob, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    text = models.CharField(max_length=300)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "id"]


# ---------------------------------------------------------------------------
# Recruitment: interview email -> offer letter (PDF) -> applicant accepts -> joining letter (PDF)
# ---------------------------------------------------------------------------

DEFAULT_COMPANY_ADDRESS = ("F/No. 1, Unique Pearl, F/N-1D, 1st Floor, Cabin No. 12, Noapara, Near Swami Vivekananda "
                           "Club, PIN – 700157, West Bengal, India")
DEFAULT_INTERVIEW_DOCS = "\n".join([
    "Updated CV / resume (2 copies)",
    "Aadhaar card — original and 1 photocopy",
    "PAN card — original and 1 photocopy",
    "Voter card — original and 1 photocopy",
    "Highest education certificate and mark sheet — original and 1 photocopy",
    "2 recent passport-size photographs",
    "Experience / relieving letter (if experienced)",
])
DEFAULT_JOINING_DOCS = "\n".join([
    "Aadhaar card, PAN card and Voter card — originals and 1 photocopy each",
    "Highest education certificate — original and 1 photocopy",
    "4 recent passport-size photographs",
    "Bank passbook / cancelled cheque (for salary account)",
    "Police verification certificate (if required for the post)",
    "Signed copy of this joining letter",
])


def letter_file_path(instance, filename):
    return "erp/letters/%s/%s.pdf" % (timezone.localtime().strftime("%Y/%m"), uuid.uuid4().hex)


def signature_path(instance, filename):
    import os
    return "erp/signature/%s%s" % (uuid.uuid4().hex, os.path.splitext(filename)[1].lower())


class LetterSettings(models.Model):
    """One row: how interview emails, offer letters and joining letters are written and signed."""

    company_name = models.CharField(max_length=120, default="Red Eye Digi Guard Private Limited")
    office_address = models.CharField("Office address", max_length=300, default=DEFAULT_COMPANY_ADDRESS)
    interview_address = models.CharField("Default interview address", max_length=300, default=DEFAULT_COMPANY_ADDRESS)
    contact_phone = models.CharField(max_length=40, default="+91 84203 14404")
    contact_email = models.EmailField(default="info@redeyedigiguard.com")
    signatory_name = models.CharField("Signed by (name)", max_length=100, default="Authorised Signatory")
    signatory_designation = models.CharField("Signatory designation", max_length=100, default="HR Department")
    signature = models.FileField("E-signature image", upload_to=signature_path, storage=private_storage,
                                 max_length=200, blank=True,
                                 help_text="PNG (transparent background is best) or JPG of the signature.")
    interview_documents = models.TextField("Documents to bring to the interview", default=DEFAULT_INTERVIEW_DOCS,
                                           help_text="One per line.")
    joining_documents = models.TextField("Documents to bring on the joining day", default=DEFAULT_JOINING_DOCS,
                                         help_text="One per line.")
    probation_months = models.PositiveIntegerField("Probation (months)", default=3)
    offer_valid_days = models.PositiveIntegerField("Offer valid for (days)", default=7)
    reporting_time = models.TimeField("Default reporting time on the joining day", default=datetime.time(10, 0))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Letter & email settings"
        verbose_name_plural = "Letter & email settings"

    def __str__(self):
        return "Letter & email settings"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Recruitment(models.Model):
    """The hiring steps for one job application."""

    APPLIED, INTERVIEW, OFFERED, ACCEPTED, DECLINED, JOINING, REJECTED = (
        "applied", "interview", "offered", "accepted", "declined", "joining_sent", "rejected")
    STAGES = [
        (APPLIED, "Applied"), (INTERVIEW, "Interview scheduled"), (OFFERED, "Offer letter sent"),
        (ACCEPTED, "Offer accepted"), (DECLINED, "Offer declined"), (JOINING, "Joining letter sent"),
        (REJECTED, "Not selected"),
    ]
    MODES = [("offline", "Offline — at the office"), ("online", "Online — video call")]

    application = models.OneToOneField("website.JobApplication", on_delete=models.CASCADE,
                                       related_name="recruitment")
    stage = models.CharField(max_length=14, choices=STAGES, default=APPLIED, db_index=True)
    # interview
    interview_date = models.DateField(null=True, blank=True)
    interview_time = models.TimeField(null=True, blank=True)
    interview_mode = models.CharField(max_length=8, choices=MODES, blank=True)
    meeting_link = models.URLField("Meeting link", max_length=300, blank=True)
    interview_address = models.CharField("Interview address", max_length=300, blank=True)
    interview_documents = models.TextField("Documents to bring", blank=True)
    interview_note = models.CharField("Note for the applicant", max_length=300, blank=True)
    interview_sent_at = models.DateTimeField(null=True, blank=True)
    interview_emails = models.PositiveIntegerField(default=0)
    # offer
    designation = models.CharField(max_length=100, blank=True)
    monthly_salary = models.PositiveIntegerField("Monthly salary (₹)", null=True, blank=True)
    joining_date = models.DateField(null=True, blank=True)
    work_location = models.CharField(max_length=300, blank=True)
    duty_timing = models.CharField(max_length=80, blank=True)
    probation_months = models.PositiveIntegerField(null=True, blank=True)
    reporting_to = models.CharField("Reports to", max_length=100, blank=True)
    offer_valid_until = models.DateField(null=True, blank=True)
    other_terms = models.TextField("Other terms (optional)", blank=True)
    offer_ref = models.CharField(max_length=40, blank=True)
    offer_pdf = models.FileField(upload_to=letter_file_path, storage=private_storage, max_length=200, blank=True)
    offer_sent_at = models.DateTimeField(null=True, blank=True)
    offer_token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    offer_response_at = models.DateTimeField(null=True, blank=True)
    offer_response_note = models.CharField(max_length=300, blank=True)
    # joining
    reporting_time = models.TimeField(null=True, blank=True)
    reporting_address = models.CharField(max_length=300, blank=True)
    joining_documents = models.TextField("Documents to bring on the joining day", blank=True)
    joining_ref = models.CharField(max_length=40, blank=True)
    joining_pdf = models.FileField(upload_to=letter_file_path, storage=private_storage, max_length=200, blank=True)
    joining_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Recruitment"
        verbose_name_plural = "Recruitment (interview, offer, joining)"
        ordering = ["-updated_at"]

    def __str__(self):
        return "%s — %s" % (self.application.name, self.get_stage_display())

    @property
    def offer_expired(self):
        return bool(self.offer_valid_until and self.offer_valid_until < timezone.localdate())


class OfferRevision(models.Model):
    """The Super Admin changed an offer that was already accepted: what changed, and the letters it replaced."""

    recruitment = models.ForeignKey(Recruitment, on_delete=models.CASCADE, related_name="revisions")
    ref = models.CharField("New letter", max_length=40)
    changes = models.JSONField("What changed", default=list, help_text="[[what, before, after], …]")
    salary_changed = models.BooleanField(default=False)
    note = models.CharField("Message to the employee", max_length=300, blank=True)
    old_ref = models.CharField("Replaced letter", max_length=40, blank=True)
    old_offer_pdf = models.FileField("Replaced offer letter", upload_to=letter_file_path, storage=private_storage,
                                     max_length=200, blank=True)
    old_joining_pdf = models.FileField("Replaced joining letter", upload_to=letter_file_path, storage=private_storage,
                                       max_length=200, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                           related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]
        verbose_name = "Offer change"
        verbose_name_plural = "Offer changes (after acceptance)"

    def __str__(self):
        return "%s — %s" % (self.ref, "; ".join("%s: %s → %s" % tuple(c) for c in self.changes))


class EmailLog(models.Model):
    """Every email the ERP sends (or saves, while email is not set up), with its text."""

    KINDS = [("interview", "Interview invitation"), ("offer", "Offer letter"), ("joining", "Joining letter"),
             ("proposal", "Vendor proposal"), ("work_order", "Work order to vendor"),
             ("vendor_payment", "Payment advice to vendor"), ("proposal_cancel", "Proposal withdrawn"),
             ("other", "Other")]
    STATUS = [("sent", "Sent"), ("saved", "Saved only (email not set up)"), ("failed", "Failed")]

    recruitment = models.ForeignKey(Recruitment, null=True, blank=True, on_delete=models.CASCADE,
                                    related_name="emails")
    proposal = models.ForeignKey("VendorProposal", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="emails")
    kind = models.CharField(max_length=16, choices=KINDS, default="other")
    to = models.EmailField()
    subject = models.CharField(max_length=200)
    body_html = models.TextField(blank=True)
    body_text = models.TextField(blank=True)
    attachment = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=6, choices=STATUS)
    error = models.CharField(max_length=300, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at", "-id"]
        verbose_name = "Email sent"
        verbose_name_plural = "Emails sent"

    def __str__(self):
        return "%s → %s" % (self.subject, self.to)


# ---------------------------------------------------------------------------
# Vendor proposals: Manager -> vendor (bill PDF) -> vendor accepts / sends own prices ->
# Technical Head + System Admin approve -> work order email -> Accounts pays the vendor
# ---------------------------------------------------------------------------

def proposal_file_path(instance, filename):
    return "erp/vendor-bills/%s/%s.pdf" % (timezone.localtime().strftime("%Y/%m"), uuid.uuid4().hex)


def vendor_proof_path(instance, filename):
    import os
    return "erp/vendor-payments/%s/%s%s" % (timezone.localtime().strftime("%Y/%m"), uuid.uuid4().hex,
                                            os.path.splitext(filename)[1].lower())


def bill_totals(items, installation=0, transport=0, gst_percent=0):
    """{material, subtotal, gst, total} in whole rupees for bill lines [{qty, rate}]."""
    material = sum(int(i.get("qty") or 0) * int(i.get("rate") or 0) for i in items or [])
    subtotal = material + int(installation or 0) + int(transport or 0)
    gst = int(round(subtotal * int(gst_percent or 0) / 100.0))
    return {"material": material, "subtotal": subtotal, "gst": gst, "total": subtotal + gst}


class VendorProposal(models.Model):
    SENT, COUNTER, ACCEPTED, DECLINED = "sent", "counter", "accepted", "declined"
    APPROVED, NOT_APPROVED, ORDERED, CANCELLED = "approved", "not_approved", "ordered", "cancelled"
    STATUSES = [
        (SENT, "Sent — waiting for the vendor"),
        (COUNTER, "Vendor sent different prices — Manager to decide"),
        (ACCEPTED, "Accepted by the vendor — Technical Head & System Admin to approve"),
        (DECLINED, "Declined by the vendor"),
        (APPROVED, "Approved — Manager to send the work order"),
        (NOT_APPROVED, "Not approved"),
        (ORDERED, "Work order sent — vendor supplies & installs"),
        (CANCELLED, "Cancelled"),
    ]
    OPEN = (SENT, COUNTER, ACCEPTED, APPROVED)
    PAY_REQUESTED, PAY_PAID = "requested", "paid"
    PAY_CHOICES = [("", "—"), (PAY_REQUESTED, "Waiting for Accounts"), (PAY_PAID, "Paid")]
    PAY_MODES = ["Bank Transfer", "UPI", "Cheque", "Cash"]
    GST_CHOICES = [(0, "No GST"), (5, "5%"), (12, "12%"), (18, "18%"), (28, "28%")]

    job = models.ForeignKey("ClientJob", on_delete=models.CASCADE, related_name="proposals")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="proposals")
    ref = models.CharField("Proposal no.", max_length=40, blank=True)
    status = models.CharField(max_length=14, choices=STATUSES, default=SENT, db_index=True)
    # the bill: [{"item", "unit", "qty", "rate"}] (rupees per unit, before GST)
    items = models.JSONField(default=list, blank=True)
    installation_charge = models.PositiveIntegerField("Installation charge (₹)", default=0)
    transport_charge = models.PositiveIntegerField("Transport / other charges (₹)", default=0)
    gst_percent = models.PositiveSmallIntegerField("GST %", default=18, choices=GST_CHOICES)
    total = models.PositiveIntegerField("Total with GST (₹)", default=0)
    first_total = models.PositiveIntegerField("Total first offered (₹)", default=0)
    first_offer = models.JSONField("First offer (as sent)", default=dict, blank=True,
                                   help_text="items, installation, transport — kept when the vendor's prices are accepted")
    complete_by = models.DateField("Supply & install by", null=True, blank=True)
    reply_by = models.DateField("Vendor to reply by", null=True, blank=True)
    message = models.TextField("Message to the vendor", blank=True)
    pdf = models.FileField(upload_to=proposal_file_path, storage=private_storage, max_length=200, blank=True)
    token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    revisions = models.PositiveIntegerField(default=1)
    # the vendor's answer (their own prices, if different)
    vendor_items = models.JSONField(default=list, blank=True)
    vendor_installation = models.PositiveIntegerField(null=True, blank=True)
    vendor_transport = models.PositiveIntegerField(null=True, blank=True)
    vendor_total = models.PositiveIntegerField(null=True, blank=True)
    vendor_note = models.CharField("Vendor's message", max_length=300, blank=True)
    vendor_response_at = models.DateTimeField(null=True, blank=True)
    # approvals
    tech_decision = models.CharField(max_length=3, blank=True, choices=[("yes", "Approved"), ("no", "Not approved")])
    tech_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    tech_at = models.DateTimeField(null=True, blank=True)
    tech_note = models.CharField(max_length=300, blank=True)
    sys_decision = models.CharField(max_length=3, blank=True, choices=[("yes", "Approved"), ("no", "Not approved")])
    sys_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")
    sys_at = models.DateTimeField(null=True, blank=True)
    sys_note = models.CharField(max_length=300, blank=True)
    # work order
    order_ref = models.CharField("Work order no.", max_length=40, blank=True)
    order_pdf = models.FileField(upload_to=proposal_file_path, storage=private_storage, max_length=200, blank=True)
    ordered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    ordered_at = models.DateTimeField(null=True, blank=True)
    # payment (Accounts)
    payment_status = models.CharField(max_length=10, blank=True, choices=PAY_CHOICES, db_index=True)
    payment_requested_at = models.DateTimeField(null=True, blank=True)
    paid_amount = models.PositiveIntegerField("Amount paid (₹)", null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_mode = models.CharField(max_length=20, blank=True)
    paid_reference = models.CharField("UTR / cheque / transaction no.", max_length=40, blank=True)
    paid_note = models.CharField(max_length=300, blank=True)
    payment_proof = models.FileField(upload_to=vendor_proof_path, storage=private_storage, max_length=200, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    paid_at = models.DateTimeField(null=True, blank=True)
    cancel_note = models.CharField(max_length=300, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Vendor proposal"
        verbose_name_plural = "Vendor proposals & payments"

    def __str__(self):
        return "%s — %s — ₹%s" % (self.ref or "Proposal", self.vendor.name, self.total)

    def totals(self):
        return bill_totals(self.items, self.installation_charge, self.transport_charge, self.gst_percent)

    def vendor_totals(self):
        if not self.vendor_items:
            return None
        return bill_totals(self.vendor_items, self.vendor_installation or 0, self.vendor_transport or 0,
                           self.gst_percent)

    def lines(self, items=None):
        rows = []
        for i in (self.items if items is None else items):
            q, r = int(i.get("qty") or 0), int(i.get("rate") or 0)
            rows.append({"item": i.get("item", ""), "unit": i.get("unit", ""), "qty": q, "rate": r, "amount": q * r})
        return rows

    def compare(self):
        """Our price next to the vendor's price (for the Manager and the approvers): while the vendor's prices
        wait for the Manager, and after they were accepted (first offer vs agreed). None if prices never changed."""
        if self.status == self.COUNTER and self.vendor_items:
            ours, theirs = self.items, self.vendor_items
            ours_x = (self.installation_charge, self.transport_charge)
            theirs_x = (self.vendor_installation or 0, self.vendor_transport or 0)
        elif self.first_offer.get("items") and self.price_change:
            ours, theirs = self.first_offer["items"], self.items
            ours_x = (self.first_offer.get("installation", 0), self.first_offer.get("transport", 0))
            theirs_x = (self.installation_charge, self.transport_charge)
        else:
            return None
        vendor = {i.get("item"): int(i.get("rate") or 0) for i in theirs}
        rows = []
        for row in self.lines(ours):
            vr = vendor.get(row["item"], row["rate"])
            rows.append(dict(row, vendor_rate=vr, vendor_amount=row["qty"] * vr, changed=vr != row["rate"]))
        return {"rows": rows, "our_install": ours_x[0], "their_install": theirs_x[0], "our_transport": ours_x[1],
                "their_transport": theirs_x[1],
                "our_total": bill_totals(ours, ours_x[0], ours_x[1], self.gst_percent)["total"],
                "their_total": bill_totals(theirs, theirs_x[0], theirs_x[1], self.gst_percent)["total"]}

    def save(self, *args, **kwargs):
        self.total = self.totals()["total"]
        if not self.first_total:
            self.first_total = self.total
        if not self.first_offer:
            self.first_offer = {"items": list(self.items), "installation": self.installation_charge,
                                "transport": self.transport_charge}
        super().save(*args, **kwargs)

    @property
    def is_open(self):
        return self.status in self.OPEN

    @property
    def reply_expired(self):
        return bool(self.status == self.SENT and self.reply_by and self.reply_by < timezone.localdate())

    @property
    def price_change(self):
        """Rupees the agreed total differs from the first offer (+ dearer, − cheaper)."""
        return self.total - self.first_total if self.first_total else 0


# ---------------------------------------------------------------------------
# Salary sheets: HR prepares and approves each month; Accounts pays
# ---------------------------------------------------------------------------

FME_INCENTIVE_PER_CLIENT = 250
FME_RATE_BELOW_TARGET = 881  # per client in a month below the target (no salary)
FME_TARGET_CLIENTS = 15


class PaySettings(models.Model):
    """Field Marketing pay, set by the Super Admin (one row). A successful client = payment approved by Accounts
    and the cameras live (Manager onboarded, given to a CCTV Observer) in that month.

    Successful clients >= target: monthly salary + incentive × clients.
    Fewer: the below-target rate × clients only (no salary)."""

    fme_salary = models.PositiveIntegerField(
        "Field Marketing monthly salary (₹)", default=0,
        help_text="Paid only in a month the executive reaches the target. 0 = not set yet.")
    fme_target = models.PositiveIntegerField(
        "Target — successful clients per month", default=FME_TARGET_CLIENTS,
        help_text="At this number or more the salary is paid as well as the incentive.")
    fme_incentive = models.PositiveIntegerField(
        "Incentive per successful client at the target (₹)", default=FME_INCENTIVE_PER_CLIENT,
        help_text="In a month the executive reaches the target: salary + this × successful clients.")
    fme_below_rate = models.PositiveIntegerField(
        "Per successful client below the target (₹)", default=FME_RATE_BELOW_TARGET,
        help_text="In a month below the target: this × successful clients only — no salary.")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Field Marketing pay rules"
        verbose_name_plural = "Field Marketing pay rules"

    def __str__(self):
        return "Field Marketing pay rules"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class SalarySheet(models.Model):
    DRAFT, APPROVED, PAID = "draft", "approved", "paid"
    STATUSES = [(DRAFT, "Draft — HR preparing"), (APPROVED, "Approved by HR — Accounts to pay"), (PAID, "Paid")]

    month = models.DateField(unique=True, help_text="First day of the month.")
    status = models.CharField(max_length=8, choices=STATUSES, default=DRAFT, db_index=True)
    incentive_rate = models.PositiveIntegerField(
        "Field Marketing incentive per client (₹)", default=FME_INCENTIVE_PER_CLIENT,
        help_text="Paid for each successful client of the month (payment approved by Accounts and the cameras "
                  "live), counted from the Subscription form data, never from field visits.")
    fme_salary = models.PositiveIntegerField(
        "Field Marketing salary (₹)", default=0,
        help_text="From the Super Admin's pay rules; paid when the executive reaches the target.")
    fme_target = models.PositiveIntegerField("Field Marketing target (clients)", default=FME_TARGET_CLIENTS)
    below_rate = models.PositiveIntegerField(
        "Field Marketing per client below the target (₹)", default=FME_RATE_BELOW_TARGET,
        help_text="A month below the target: this × successful clients only (no salary).")
    note = models.TextField(blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_mode = models.CharField(max_length=20, blank=True)
    paid_reference = models.CharField("Bank batch / reference", max_length=60, blank=True)
    paid_note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-month"]
        verbose_name = "Salary sheet"
        verbose_name_plural = "Salary sheets"

    def __str__(self):
        return "Salary sheet %s" % self.month.strftime("%B %Y")

    @property
    def label(self):
        return self.month.strftime("%B %Y")

    @property
    def days(self):
        import calendar
        return calendar.monthrange(self.month.year, self.month.month)[1]


class SalaryLine(models.Model):
    sheet = models.ForeignKey(SalarySheet, on_delete=models.CASCADE, related_name="lines")
    staff = models.ForeignKey(StaffMember, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    employee = models.ForeignKey(Employee, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    code = models.CharField("Employee code", max_length=60)
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=100, blank=True)
    is_fme = models.BooleanField("Field Marketing (gets incentive)", default=False)
    monthly_salary = models.PositiveIntegerField("Monthly salary (₹)", default=0)
    salary_by_role = models.BooleanField(
        "Salary set by the Super Admin for the role", default=False,
        help_text="The monthly salary comes from Pay rules (salary by role); HR cannot change it on the sheet.")
    paid_days = models.DecimalField("Days paid", max_digits=4, decimal_places=1, default=0)
    clients_closed = models.PositiveIntegerField("Successful clients (payment approved + live)", default=0)
    target_met = models.BooleanField("Field Marketing target reached", default=False)
    incentive = models.PositiveIntegerField("Incentive (₹)", default=0)
    other_allowance = models.PositiveIntegerField("Other allowance / overtime (₹)", default=0)
    deduction = models.PositiveIntegerField("Deductions (₹)", default=0)
    deduction_note = models.CharField("Deduction for", max_length=120, blank=True)
    earned = models.PositiveIntegerField("Salary for days paid (₹)", default=0)
    net_pay = models.PositiveIntegerField("Net pay (₹)", default=0)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name", "id"]
        verbose_name = "Salary line"
        verbose_name_plural = "Salary lines"

    def __str__(self):
        return "%s — %s" % (self.code, self.name)

    def compute(self, rate=None, days=None, target=None, below=None):
        """Salary for the days paid + incentive + allowance − deductions (whole rupees, never below 0).
        Field Marketing: at the target, the salary + rate × clients; below it, below-rate × clients only."""
        from decimal import ROUND_HALF_UP, Decimal

        days = days or self.sheet.days
        rate = self.sheet.incentive_rate if rate is None else rate
        target = self.sheet.fme_target if target is None else target
        below = self.sheet.below_rate if below is None else below
        paid = min(Decimal(self.paid_days or 0), Decimal(days))
        earned = Decimal(self.monthly_salary or 0) * paid / Decimal(days)
        self.target_met = bool(self.is_fme and (self.clients_closed or 0) >= target)
        if self.is_fme and not self.target_met:
            earned = Decimal(0)  # below the target: the below-target rate × clients only
        self.earned = int(earned.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        self.incentive = (self.clients_closed or 0) * (rate if self.target_met else below) if self.is_fme else 0
        self.net_pay = max(0, self.earned + self.incentive + (self.other_allowance or 0) - (self.deduction or 0))
        return self.net_pay


# ---------------------------------------------------------------------------
# CCTV Observer night shift: one check every hour, 10:30 PM - 6:30 AM
# ---------------------------------------------------------------------------

SHIFT_START = datetime.time(22, 30)
SHIFT_SLOTS = 8            # 10:30, 11:30, 12:30, 1:30, 2:30, 3:30, 4:30, 5:30 -> ends 6:30 AM
SHIFT_ON_TIME_MINUTES = 15  # a check in the first 15 minutes of its hour is "on time", later in the hour "late"


def shift_photo_path(instance, filename):
    return "erp/shift-checks/%s/%s.jpg" % (timezone.localtime().strftime("%Y/%m/%d"), uuid.uuid4().hex)


class ShiftCheck(models.Model):
    """One hourly check by a CCTV Observer: a photo of themselves, a photo of the cameras on screen, a remark.
    The time is the server's; a check is accepted only during its own hour."""

    observer = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="shift_checks")
    shift_date = models.DateField("Night of", db_index=True, help_text="The date the shift started (10:30 PM).")
    slot = models.PositiveSmallIntegerField("Hour no.", help_text="0 = 10:30 PM, 1 = 11:30 PM … 7 = 5:30 AM")
    slot_start = models.DateTimeField("Hour starts")
    submitted_at = models.DateTimeField("Submitted at (server time)", default=timezone.now, editable=False)
    on_time = models.BooleanField("On time", default=True,
                                  help_text="Submitted in the first %d minutes of the hour." % SHIFT_ON_TIME_MINUTES)
    all_okay = models.BooleanField("All okay", default=True)
    remarks = models.CharField(max_length=300, default="All okay")
    selfie = models.FileField("Photo of the observer", upload_to=shift_photo_path, storage=private_storage,
                              max_length=200)
    screen = models.FileField("Photo of the cameras being watched", upload_to=shift_photo_path,
                              storage=private_storage, max_length=200)
    cameras = models.JSONField("Cameras assigned at the time", default=list, blank=True,
                               help_text="[{client, cameras}] — what the observer was watching")
    created_ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    user_agent = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        ordering = ["-shift_date", "observer", "slot"]
        constraints = [models.UniqueConstraint(fields=["observer", "shift_date", "slot"],
                                               name="erp_one_check_per_hour")]
        verbose_name = "Night-shift check (CCTV Observer)"
        verbose_name_plural = "Night-shift checks (CCTV Observers)"

    def __str__(self):
        return "%s — %s %s" % (self.observer.full_name, self.shift_date, self.slot_label)

    @property
    def slot_label(self):
        start = timezone.localtime(self.slot_start)
        return "%s – %s" % (start.strftime("%I:%M %p").lstrip("0"),
                            (start + datetime.timedelta(hours=1)).strftime("%I:%M %p").lstrip("0"))

    @property
    def minutes_after(self):
        return int((self.submitted_at - self.slot_start).total_seconds() // 60)


class AlertLog(models.Model):
    """One row per automatic alert already sent, so each alert goes out only once."""

    key = models.CharField(max_length=120, unique=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Automatic alert sent"
        verbose_name_plural = "Automatic alerts sent"

    def __str__(self):
        return self.key


class WorkLocation(models.Model):
    """A place where staff may check in (set by the Super Admin): a point and an allowed distance around it."""

    name = models.CharField(max_length=100)
    address = models.CharField(max_length=300, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    radius_m = models.PositiveIntegerField("Allowed distance (metres)", default=150)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Work location (attendance)"
        verbose_name_plural = "Work locations (attendance)"

    def __str__(self):
        return "%s (%d m)" % (self.name, self.radius_m)


class AttendanceRule(models.Model):
    """Working hours and check-in places for one role (set by the Super Admin)."""

    role = models.OneToOneField(Role, on_delete=models.CASCADE, related_name="attendance_rule")
    start_time = models.TimeField("Duty starts", default=datetime.time(10, 0))
    end_time = models.TimeField("Duty ends", default=datetime.time(18, 0),
                                help_text="Earlier than the start = ends the next morning (night shift).")
    grace_minutes = models.PositiveIntegerField("Late after (minutes)", default=15)
    locations = models.ManyToManyField(WorkLocation, blank=True, related_name="rules",
                                       help_text="Check in / out only near one of these. None = anywhere "
                                                 "(the location is still recorded).")
    is_active = models.BooleanField("Check-in required", default=True)

    class Meta:
        ordering = ["role__order", "role__name"]
        verbose_name = "Attendance rule (per role)"
        verbose_name_plural = "Attendance rules (per role)"

    def __str__(self):
        return "%s: %s – %s" % (self.role.name, self.start_time.strftime("%I:%M %p").lstrip("0"),
                                self.end_time.strftime("%I:%M %p").lstrip("0"))

    @property
    def overnight(self):
        return self.end_time <= self.start_time

    @property
    def hours_text(self):
        return "%s – %s" % (self.start_time.strftime("%I:%M %p").lstrip("0"),
                            self.end_time.strftime("%I:%M %p").lstrip("0"))


class Attendance(models.Model):
    """One working day of one staff member: check-in and check-out with server time and GPS location."""

    member = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name="attendance")
    work_date = models.DateField("Work day", db_index=True, help_text="For a night shift: the evening it started.")
    duty_start = models.DateTimeField()
    duty_end = models.DateTimeField()
    check_in_at = models.DateTimeField()
    in_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    in_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    in_accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    in_location = models.ForeignKey(WorkLocation, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    in_distance_m = models.PositiveIntegerField(null=True, blank=True)
    late_minutes = models.PositiveIntegerField(default=0)
    check_out_at = models.DateTimeField(null=True, blank=True)
    out_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    out_location = models.ForeignKey(WorkLocation, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    out_distance_m = models.PositiveIntegerField(null=True, blank=True)
    early_minutes = models.PositiveIntegerField(default=0)
    worked_minutes = models.PositiveIntegerField(default=0)
    OUT_SELF, OUT_AUTO, OUT_HR = "self", "auto", "hr"
    out_source = models.CharField("Check-out by", max_length=4, blank=True, choices=[
        (OUT_SELF, "The employee"), (OUT_AUTO, "Closed automatically at the end of duty (no check-out)"),
        (OUT_HR, "Entered by HR / Super Admin")])
    out_set_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    note = models.CharField(max_length=300, blank=True)
    created_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-work_date", "member__full_name"]
        constraints = [models.UniqueConstraint(fields=["member", "work_date"], name="erp_one_attendance_per_day")]
        verbose_name = "Attendance (check-in / check-out)"
        verbose_name_plural = "Attendance (check-in / check-out)"

    def __str__(self):
        return "%s — %s" % (self.member.full_name, self.work_date)

    @property
    def hours_text(self):
        h, m = divmod(self.worked_minutes or 0, 60)
        return "%dh %02dm" % (h, m)

    @property
    def in_map(self):
        return "https://www.google.com/maps?q=%s,%s" % (self.in_lat, self.in_lng) if self.in_lat is not None else ""

    @property
    def out_map(self):
        return "https://www.google.com/maps?q=%s,%s" % (self.out_lat, self.out_lng) if self.out_lat is not None else ""


class ClientAccount(models.Model):
    """A client's login to the client portal (/client/): the mobile number of the Subscription form + password."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="client_account")
    mobile = models.CharField("Mobile number (login)", max_length=10, unique=True)
    name = models.CharField(max_length=120)
    email = models.EmailField(blank=True)
    must_change_password = models.BooleanField(default=True)
    login_blocked = models.BooleanField("Login blocked", default=False,
                                        help_text="Blocked by the Super Admin: cannot log in, the account stays.")
    blocked_reason = models.CharField(max_length=200, blank=True)
    blocked_at = models.DateTimeField(null=True, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Client portal login"
        verbose_name_plural = "Client portal logins"

    def __str__(self):
        return "%s (%s)" % (self.name, self.mobile)

    def jobs(self):
        """Client jobs whose Subscription form has this mobile number."""
        tail = self.mobile[-4:]
        return [j for j in ClientJob.objects.filter(subscription__phone__contains=tail).select_related("subscription")
                if normalize_mobile(j.subscription.phone) == self.mobile]


CLIENT_MESSAGE_DEFAULT = "All okay, we are watching."
CLIENT_MESSAGES_PER_NIGHT = 3


class ClientMessage(models.Model):
    """A message from the CCTV Observer to the client portal during the night ("All okay, we are watching")."""

    job = models.ForeignKey(ClientJob, on_delete=models.CASCADE, related_name="client_messages")
    observer = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="client_messages")
    shift_date = models.DateField("Night of", db_index=True)
    text = models.CharField(max_length=300, default=CLIENT_MESSAGE_DEFAULT)
    covering_for = models.ForeignKey(StaffMember, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     help_text="Sent while covering for this observer.")
    sent_at = models.DateTimeField(default=timezone.now, db_index=True)
    seen_at = models.DateTimeField("Seen by the client", null=True, blank=True)

    class Meta:
        ordering = ["-sent_at", "-id"]
        verbose_name = "Message to a client (night)"
        verbose_name_plural = "Messages to clients (night shift)"

    def __str__(self):
        return "%s → %s: %s" % (self.observer.full_name, self.job.subscription.name, self.text)


class DutyCover(models.Model):
    """A CCTV Observer off duty (leave for whole nights, or a short time within a shift), and the observer /
    standby observer who covers. The cover does the same duties: hourly checks and the absent observer's cameras."""

    LEAVE, SHORT = "leave", "short"
    KINDS = [(LEAVE, "Leave / holiday — whole night(s)"), (SHORT, "Short time — part of a shift")]

    observer = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="duty_off",
                                 verbose_name="Observer going off duty")
    cover_by = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="duty_covers",
                                 verbose_name="Covered by (observer / standby observer)")
    kind = models.CharField(max_length=6, choices=KINDS, default=LEAVE)
    start = models.DateTimeField("Off from", db_index=True)
    end = models.DateTimeField("Back at", db_index=True)
    reason = models.CharField(max_length=300)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    cancel_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-start", "-id"]
        verbose_name = "Duty cover (leave / short time)"
        verbose_name_plural = "Duty covers (CCTV Observer leave & standby)"

    def __str__(self):
        return "%s off, covered by %s (%s)" % (self.observer.full_name, self.cover_by.full_name, self.when_text)

    @property
    def active(self):
        return self.cancelled_at is None

    @property
    def hours(self):
        return round((self.end - self.start).total_seconds() / 3600, 1)

    @property
    def when_text(self):
        s, e = timezone.localtime(self.start), timezone.localtime(self.end)
        if self.kind == self.SHORT:
            return "%s, %s – %s" % (s.strftime("%d %b %Y"), s.strftime("%I:%M %p").lstrip("0"),
                                    e.strftime("%I:%M %p").lstrip("0"))
        first, last = s.date(), (e - datetime.timedelta(hours=7)).date()  # back at 6:30 AM -> the night before
        nights = (last - first).days + 1
        return "night%s of %s%s" % ("s" if nights > 1 else "", first.strftime("%d %b %Y"),
                                    (" – " + last.strftime("%d %b %Y")) if nights > 1 else "")


# ---------------------------------------------------------------------------
# Live stream: the rooms' pictures to every client, one room at a time (erp/live.py)
# ---------------------------------------------------------------------------

def _live_path():
    return "rdg-" + uuid.uuid4().hex[:20]


def _live_key():
    return uuid.uuid4().hex + uuid.uuid4().hex[:16]


class LiveSession(models.Model):
    """One live broadcast, started and stopped by the Manager, System Admin or Super Admin. Clients can watch it
    during the CCTV Observers' night (10:30 PM – 6:30 AM); it stops by itself at the end of the night."""

    BY_STAFF, BY_AUTO = "staff", "auto"
    QUALITIES = [("sd", "Standard (480p) — recommended, uses less data"), ("hd", "HD (720p)")]
    title = models.CharField(max_length=120, default="RedEye control room — live")
    quality = models.CharField(max_length=2, choices=QUALITIES, default="sd")
    path = models.CharField("Stream name", max_length=40, unique=True, default=_live_path, editable=False)
    publish_key = models.CharField(max_length=64, default=_live_key, editable=False)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    ends_at = models.DateTimeField("Stops automatically at")
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)
    ended_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    end_reason = models.CharField(max_length=5, blank=True, choices=[
        (BY_STAFF, "Stopped by staff"), (BY_AUTO, "Stopped automatically at the end of the night")])
    picture_at = models.DateTimeField("Picture last seen", null=True, blank=True,
                                      help_text="Last time the streaming server reported the picture as arriving.")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        verbose_name = "Live stream session"
        verbose_name_plural = "Live stream sessions"

    def __str__(self):
        return "%s — %s" % (timezone.localtime(self.started_at).strftime("%d %b %Y, %I:%M %p"),
                            "on air" if self.is_live else "ended")

    @property
    def is_live(self):
        return self.ended_at is None

    @property
    def minutes(self):
        end = self.ended_at or timezone.now()
        return max(0, int((end - self.started_at).total_seconds() // 60))

    @property
    def duration_text(self):
        h, m = divmod(self.minutes, 60)
        return ("%dh %02dm" % (h, m)) if h else "%d min" % m


class LiveRoom(models.Model):
    """A room with a camera in the live stream. The staff assigned to it send its picture from their own phone or
    computer (the Manager, System Admin and Super Admin can send from any room); clients switch between rooms."""

    name = models.CharField(max_length=60, unique=True, help_text="Shown to clients, e.g. “Control room 1”.")
    order = models.PositiveSmallIntegerField(default=0, help_text="Rooms with lower numbers are shown first.")
    active = models.BooleanField("On", default=True,
                                 help_text="Switched off: clients do not see it and nobody can send from it.")
    senders = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="live_rooms", limit_choices_to={"staff__isnull": False},
        verbose_name="Staff who send from this room",
        help_text="Only these staff (and the Manager, System Admin and Super Admin) can send this room's picture.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "Live stream room"
        verbose_name_plural = "Live stream rooms"

    def __str__(self):
        return self.name


class LiveFeed(models.Model):
    """One room's picture during one live session: its own stream name and its own sending key."""

    session = models.ForeignKey(LiveSession, on_delete=models.CASCADE, related_name="feeds")
    room = models.ForeignKey(LiveRoom, null=True, blank=True, on_delete=models.SET_NULL, related_name="feeds")
    room_name = models.CharField(max_length=60)
    path = models.CharField("Stream name", max_length=40, unique=True, default=_live_path, editable=False)
    publish_key = models.CharField(max_length=64, default=_live_key, editable=False)
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+", verbose_name="Sent by")
    sending_since = models.DateTimeField(null=True, blank=True)
    picture_at = models.DateTimeField("Picture last seen", null=True, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["session", "room__order", "room_name"]
        constraints = [models.UniqueConstraint(fields=["session", "room"], name="erp_livefeed_one_per_room")]
        verbose_name = "Live stream room picture"
        verbose_name_plural = "Live stream room pictures"

    def __str__(self):
        return "%s — %s" % (self.name, self.session)

    @property
    def name(self):
        return self.room.name if self.room_id and self.room else self.room_name


class LiveView(models.Model):
    """One device watching a live session: a client (or staff checking the picture), with how long it watched.
    The same person on a phone and a laptop has two rows (each device has its own pass)."""

    session = models.ForeignKey(LiveSession, on_delete=models.CASCADE, related_name="views")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(ClientAccount, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="live_views")
    feed = models.ForeignKey(LiveFeed, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                             verbose_name="Room watched last")
    token = models.CharField(max_length=48, unique=True, editable=False)
    joined_at = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now, db_index=True)
    watched_seconds = models.PositiveIntegerField(default=0)
    joins = models.PositiveIntegerField(default=1)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-last_seen"]
        indexes = [models.Index(fields=["session", "user"])]
        verbose_name = "Live stream viewer"
        verbose_name_plural = "Live stream viewers"

    def __str__(self):
        return "%s watched %s" % (self.who, self.session)

    @property
    def who(self):
        if self.account_id:
            return "%s (%s)" % (self.account.name, self.account.mobile)
        member = getattr(self.user, "staff", None) if hasattr(self.user, "staff") else None
        return ("%s (staff)" % member.full_name) if member else "%s (Super Admin)" % self.user.get_username()

    @property
    def watched_text(self):
        m = self.watched_seconds // 60
        h, m = divmod(m, 60)
        return ("%dh %02dm" % (h, m)) if h else "%d min" % max(m, 0)


# ---------------------------------------------------------------------------
# Refund requests: a client who leaves the subscription (at least 5 months after going live) asks for up to
# 60% of the asset (kit) payment back. Manager approves the amount, Accounts pays it (erp/refunds.py).
# ---------------------------------------------------------------------------

REFUND_MIN_MONTHS = 5
REFUND_MAX_PERCENT = 60


class RefundRequest(models.Model):
    NEW, APPROVED, REJECTED, PAID = "new", "approved", "rejected", "paid"
    STATUSES = [(NEW, "New — Manager to check"), (APPROVED, "Approved — Accounts to pay"),
                (REJECTED, "Rejected"), (PAID, "Refund paid")]

    subscription = models.ForeignKey("website.Subscription", on_delete=models.PROTECT, related_name="refund_requests")
    job = models.ForeignKey(ClientJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds")
    status = models.CharField(max_length=10, choices=STATUSES, default=NEW, db_index=True)
    # what the client confirmed (copied from the Subscription form when sent)
    mobile = models.CharField(max_length=10)
    name = models.CharField(max_length=80)
    email = models.EmailField()
    reason = models.CharField("Reason for leaving", max_length=500, blank=True)
    asset_paid = models.PositiveIntegerField("Asset payment (₹)", help_text="The asset (kit) payment, GST included.")
    max_refund = models.PositiveIntegerField("Refund up to (₹)", help_text="60% of the asset payment.")
    # where to pay the refund
    account_holder = models.CharField("Account holder name", max_length=100)
    account_number = models.CharField("Account number", max_length=18)
    ifsc = models.CharField("IFSC code", max_length=11)
    bank_name = models.CharField("Bank name", max_length=100)
    branch_name = models.CharField("Branch name", max_length=100)
    branch_code = models.CharField("Branch code", max_length=20, blank=True)
    agreed = models.BooleanField("Agreed to the refund terms", default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField("Received", auto_now_add=True, db_index=True)
    # Manager's decision
    approved_amount = models.PositiveIntegerField("Refund amount (₹)", null=True, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    # Accounts' payment
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_mode = models.CharField(max_length=20, blank=True)
    paid_reference = models.CharField("UTR / reference", max_length=40, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Refund request"
        verbose_name_plural = "Refund requests"

    def __str__(self):
        return "Refund #%d — %s (%s)" % (self.pk or 0, self.name, self.get_status_display())

    @property
    def account_masked(self):
        n = self.account_number or ""
        return ("•" * max(0, len(n) - 4)) + n[-4:]

    @property
    def open(self):
        return self.status in (self.NEW, self.APPROVED)


class RefundCode(models.Model):
    """A 6-digit code emailed to the client to prove the mobile number is theirs (10 minutes, 5 tries)."""

    mobile = models.CharField(max_length=10, db_index=True)
    code_hash = models.CharField(max_length=128)
    sent_at = models.DateTimeField(default=timezone.now, db_index=True)
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)

    purpose = models.CharField(max_length=10, default="refund", db_index=True,
                               help_text="What the code opens: refund (refund form) or renewal (renewal payment).")

    class Meta:
        ordering = ["-sent_at"]


# ---------------------------------------------------------------------------
# Renewal payments: the client pays the next period (website form, UPI) -> Accounts checks -> the next payment
# date moves on by the plan's months automatically (and the client's distributor earns the renewal commission)
# ---------------------------------------------------------------------------

def renewal_proof_path(instance, filename):
    return _private_name("renewal-proofs", filename)


class RenewalPayment(models.Model):
    NEW, APPROVED, REJECTED = "new", "approved", "rejected"
    STATUSES = [(NEW, "New — Accounts to check"), (APPROVED, "Approved — period added"), (REJECTED, "Rejected")]
    WEBSITE, OFFICE = "website", "office"
    SOURCES = [(WEBSITE, "Website renewal form"), (OFFICE, "Recorded by Accounts in the ERP")]

    job = models.ForeignKey(ClientJob, on_delete=models.PROTECT, related_name="renewals")
    subscription = models.ForeignKey("website.Subscription", on_delete=models.PROTECT, related_name="renewals")
    source = models.CharField(max_length=8, choices=SOURCES, default=WEBSITE)
    status = models.CharField(max_length=8, choices=STATUSES, default=NEW, db_index=True)
    plan = models.CharField(max_length=40)
    months = models.PositiveSmallIntegerField(default=1)
    cameras = models.PositiveIntegerField(default=0)
    amount_before_gst = models.PositiveIntegerField("Before GST (₹)", default=0)
    gst_percent = models.PositiveSmallIntegerField("GST (%)", default=0)
    amount = models.PositiveIntegerField("Amount paid (₹)", default=0, help_text="GST included.")
    pay_mode = models.CharField(max_length=20, default="UPI")
    paid_on = models.DateField(null=True, blank=True)
    upi_reference = models.CharField("UPI QR reference", max_length=24, blank=True)
    utr = models.CharField("UTR / transaction ID", max_length=22, blank=True)
    proof = models.FileField(upload_to=renewal_proof_path, storage=private_storage, max_length=200, blank=True)
    mobile = models.CharField(max_length=10, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Accounts' check
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    checked_at = models.DateTimeField(null=True, blank=True, db_index=True)
    note = models.CharField(max_length=300, blank=True)
    due_before = models.DateField("Next payment date before", null=True, blank=True)
    due_after = models.DateField("Next payment date after", null=True, blank=True)
    # paid online through HDFC SmartGateway: approved automatically when HDFC confirms the payment
    gateway_payment = models.OneToOneField("website.GatewayPayment", null=True, blank=True, on_delete=models.PROTECT,
                                           related_name="renewal")

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Renewal payment"
        verbose_name_plural = "Renewal payments"

    def __str__(self):
        return "Renewal #%d — %s (%s)" % (self.pk or 0, self.subscription.name if self.subscription_id else "",
                                          self.get_status_display())

    @property
    def online(self):
        """Paid through HDFC SmartGateway (confirmed by the bank)."""
        return self.gateway_payment_id is not None


class RenewalSchedule(ClientJob):
    """The live clients' next payments (admin › Renewal schedule): the same rows as Client jobs, listed by due date."""

    class Meta:
        proxy = True
        verbose_name = "Next renewal payment"
        verbose_name_plural = "Renewal schedule (next payments)"


# ---------------------------------------------------------------------------
# Distributor commission: HR prepares the month's sheet, Accounts approves and pays it
# ---------------------------------------------------------------------------

class CommissionSheet(models.Model):
    DRAFT, SENT, APPROVED, PAID = "draft", "sent", "approved", "paid"
    STATUSES = [(DRAFT, "Draft — HR preparing"), (SENT, "Sent — Accounts to approve"),
                (APPROVED, "Approved — Accounts to pay"), (PAID, "Paid")]

    month = models.DateField(unique=True, help_text="First day of the month.")
    status = models.CharField(max_length=8, choices=STATUSES, default=DRAFT, db_index=True)
    new_rate = models.PositiveIntegerField("Per new client (₹)", default=500)
    renewal_rate = models.PositiveIntegerField("Per renewal (₹)", default=200)
    note = models.CharField(max_length=500, blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_mode = models.CharField(max_length=20, blank=True)
    paid_reference = models.CharField("Bank batch / reference", max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-month"]
        verbose_name = "Distributor commission sheet"
        verbose_name_plural = "Distributor commission sheets"

    def __str__(self):
        return "Distributor commission %s" % self.month.strftime("%B %Y")

    @property
    def label(self):
        return self.month.strftime("%B %Y")


class CommissionLine(models.Model):
    sheet = models.ForeignKey(CommissionSheet, on_delete=models.CASCADE, related_name="lines")
    distributor = models.ForeignKey("website.Distributor", null=True, on_delete=models.SET_NULL, related_name="+")
    code = models.CharField(max_length=60)
    name = models.CharField(max_length=80)
    new_clients = models.PositiveIntegerField("New clients (live this month)", default=0)
    renewals = models.PositiveIntegerField("Renewals (approved this month)", default=0)
    new_amount = models.PositiveIntegerField(default=0)
    renewal_amount = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField("Commission (₹)", default=0)

    class Meta:
        ordering = ["code"]
        verbose_name = "Commission line"
        verbose_name_plural = "Commission lines"

    def __str__(self):
        return "%s — %s" % (self.code, self.name)
