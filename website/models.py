import datetime
import os
import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator, RegexValidator
from django.db import IntegrityError, models, transaction
from django.db.models import Max
from django.utils import timezone

from . import catalog
from .catalog import EDUCATION_CHOICES, EXPERIENCE_CHOICES, ICON_CHOICES
from .storage import private_storage


# ---------------------------------------------------------------------------
# Website content (edited in the admin, shown on the website)
# ---------------------------------------------------------------------------


class SiteSettings(models.Model):
    """Company details and price shown across the website. Only one row exists."""

    brand_name = models.CharField(max_length=80, default="RedEye Digi Guard")
    legal_name = models.CharField(max_length=120, default="Red Eye Digi Guard Private Limited")
    phone = models.CharField("Phone (as shown)", max_length=30, default="+91 84203 14404")
    email = models.EmailField(default="info@redeyedigiguard.com")
    website_url = models.URLField(default="https://www.redeyedigiguard.com")
    address_line1 = models.CharField(max_length=150, default="F/No. 1, Unique Pearl, F/N-1D, 1st Floor")
    address_line2 = models.CharField(max_length=150, default="Noapara, Near Swami Vivekananda Club", blank=True)
    address_line3 = models.CharField(max_length=150, default="Kolkata – 700157, West Bengal, India", blank=True)
    monthly_rate = models.PositiveIntegerField(
        "Price per camera per month (₹)", default=4500, validators=[MinValueValidator(1)],
        help_text="Used for all prices and plan totals on the website.",
    )
    gst_percent = models.PositiveSmallIntegerField(
        "GST (%)", default=18, validators=[MaxValueValidator(28)],
        help_text="Added to the subscription and to the asset (kit) cost in the Subscription form.",
    )
    installation_fee = models.PositiveIntegerField(
        "Installation fee (₹)", default=800,
        help_text="Added once to the asset cost (before GST) of every Subscription form. 0 = no fee.",
    )
    # UPI QR in the Subscription form (subscription and renewal payments). Empty UPI ID = the form asks how the
    # client paid instead (cash / UPI / bank transfer with the UTR), as before.
    upi_id = models.CharField(
        "UPI ID (VPA)", max_length=100, blank=True,
        validators=[RegexValidator(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9]{1,63}$",
                                   "Enter a UPI ID like redeyedigiguard@okhdfcbank.")],
        help_text="The company's UPI ID that receives subscription and renewal payments, e.g. "
                  "redeyedigiguard@okhdfcbank. The website draws a QR code with the exact amount for each client.",
    )
    upi_payee_name = models.CharField(
        "UPI payee name", max_length=60, blank=True,
        help_text="The account holder's name exactly as the bank shows it (UPI apps show it to the client). "
                  "Empty = the legal name.",
    )
    upi_merchant = models.BooleanField(
        "Merchant (business) UPI ID", default=False,
        help_text="Tick only if the bank or a payment gateway gave this UPI ID as a merchant / business UPI ID "
                  "(current account with a merchant QR). A personal UPI ID (e.g. name@okaxis from Google Pay) must "
                  "stay unticked — otherwise banks hold or decline the payments.",
    )
    upi_mcc = models.CharField(
        "Merchant category code (MCC)", max_length=4, blank=True,
        validators=[RegexValidator(r"^\d{4}$", "The MCC is 4 digits, e.g. 7393.")],
        help_text="Only for a merchant UPI ID: the 4-digit code the bank gave with it. It is in the bank's QR text "
                  "after “mc=” (e.g. HDFC SmartHub Vyapar). Empty = not sent.",
    )
    # No longer used: the asset cost now comes from the Type A kit prices (ERP › Stock › Kit recipes).
    # Kept so nothing stored is lost.
    asset_price_a = models.PositiveIntegerField("Type A asset price (₹, old)", default=0, editable=False)
    asset_price_b = models.PositiveIntegerField("Type B asset price (₹, old)", default=0, editable=False)
    page_title = models.CharField(
        "Google title (home page)", max_length=80,
        default="Overnight CCTV Monitoring in Kolkata | RedEye Digi Guard",
        help_text="The blue headline in Google results and the browser tab. Keep it under about 60 characters "
                  "and include what you do and where (e.g. CCTV monitoring, Kolkata).",
    )
    meta_description = models.CharField(
        "Google description (home page)", max_length=300,
        default="Overnight remote CCTV monitoring in Kolkata. We watch your cameras live from 11 PM to 6 AM "
                "and alert you instantly — for shops, banks, offices and homes.",
        help_text="The text under the headline in Google results and in WhatsApp / Facebook link previews. "
                  "Aim for 120–160 characters.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Site settings"
        verbose_name_plural = "Site settings"

    def __str__(self):
        return "Site settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # always a single row
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def tel_link(self):
        return "tel:" + re.sub(r"[^\d+]", "", self.phone)

    @property
    def website_display(self):
        return re.sub(r"^https?://", "", self.website_url).rstrip("/")

    @property
    def upi_ready(self):
        return bool(self.upi_id)

    @property
    def upi_name(self):
        return (self.upi_payee_name or self.legal_name or self.brand_name).strip()


class OrderedContent(models.Model):
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers are shown first.")
    is_active = models.BooleanField("Show on website", default=True)

    class Meta:
        abstract = True
        ordering = ["order", "id"]


class ContactPerson(OrderedContent):
    """Extra emails in the Contact section, e.g. 'Director · Abhirup'."""

    label = models.CharField(max_length=60, help_text="e.g. Director · Abhirup, HR")
    email = models.EmailField()

    class Meta(OrderedContent.Meta):
        verbose_name = "Contact person"
        verbose_name_plural = "Contact persons"

    def __str__(self):
        return f"{self.label} <{self.email}>"


class Sector(OrderedContent):
    """A card in the 'Sectors we protect' slider."""

    title = models.CharField(max_length=80)
    description = models.CharField(max_length=300)
    icon = models.CharField(max_length=20, choices=ICON_CHOICES, default="building")
    image = models.ImageField(
        upload_to="sectors/",
        help_text="Landscape photo, ideally 800×500 px (16:10). JPG, PNG or WEBP.",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
    )

    class Meta(OrderedContent.Meta):
        verbose_name = "Sector"
        verbose_name_plural = "Sectors"

    def __str__(self):
        return self.title


class BrandFilm(OrderedContent):
    """A video in the 'See RedEye DigiGuard in action' section."""

    tag = models.CharField(max_length=40, default="BRAND FILM")
    title = models.CharField(max_length=100)
    text = models.CharField(max_length=300)
    video = models.FileField(
        upload_to="films/", blank=True,
        validators=[FileExtensionValidator(["mp4", "webm"])],
        help_text="MP4 (H.264) recommended. Leave empty if you use a YouTube link instead.",
    )
    youtube_url = models.URLField("YouTube link", blank=True, help_text="Optional instead of a video file.")
    stream_url = models.CharField(
        "Streaming link (HLS)", max_length=300, blank=True,
        validators=[RegexValidator(r"^(https://[^\s]+|/[^\s]*)\.m3u8$", "Enter the address of a .m3u8 playlist, "
                                   "e.g. /video/brand-film-v7/master.m3u8")],
        help_text="For long videos stored in S3 and streamed through CloudFront, e.g. "
                  "/video/brand-film-v7/master.m3u8. Plays in the pop-up player; the quality adjusts to each "
                  "visitor's connection.",
    )
    preview_url = models.CharField(
        "Preview clip link", max_length=300, blank=True,
        validators=[RegexValidator(r"^(https://[^\s]+|/[^\s]*)\.(mp4|webm)$", "Enter the address of an MP4 or WebM clip.")],
        help_text="Short silent clip (about 10 seconds) that loops in the card, e.g. /video/brand-film-v7/preview.mp4. "
                  "Used with a streaming link; leave empty to show only the poster.",
    )
    length = models.CharField(
        max_length=8, blank=True, validators=[RegexValidator(r"^\d{1,2}:\d{2}$", "Use minutes:seconds, e.g. 2:48")],
        help_text="Running time shown on the card, e.g. 2:48.",
    )
    poster = models.ImageField(
        upload_to="films/posters/", blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
        help_text="Preview image shown before the video plays (16:9).",
    )
    home_popup = models.BooleanField(
        "Opens by itself on the home page", default=False,
        help_text="Tick one film. If none is ticked, the first streaming film opens.",
    )

    class Meta(OrderedContent.Meta):
        verbose_name = "Brand film / video"
        verbose_name_plural = "Brand films / videos"

    def __str__(self):
        return self.title

    def clean(self):
        if not self.video and not self.youtube_url and not self.stream_url:
            raise ValidationError("Upload a video file, enter a streaming link or enter a YouTube link.")


class ServiceRule(OrderedContent):
    """An item in 'Service rules & customer responsibilities'."""

    icon = models.CharField(max_length=20, choices=ICON_CHOICES, default="check")
    title = models.CharField(max_length=80)
    text = models.TextField()

    class Meta(OrderedContent.Meta):
        verbose_name = "Service rule"
        verbose_name_plural = "Service rules"

    def __str__(self):
        return self.title


class JobOpening(OrderedContent):
    """A row in the Careers page table."""

    TYPE_CHOICES = [
        ("Full-Time", "Full-Time"),
        ("Full-Time / Contractual / Case-to-case contract", "Full-Time / Contractual / Case-to-case contract"),
        ("Part-Time", "Part-Time"),
        ("Contract", "Contract"),
        ("Internship", "Internship"),
        ("Commission-Based", "Commission-Based"),
    ]
    LEVEL_CHOICES = [("Both", "Freshers & Experienced"), ("Freshers", "Freshers"), ("Experienced", "Experienced")]
    SHIFT_CHOICES = [
        ("Day Shift", "Day Shift"),
        ("Night Shift", "Night Shift"),
        ("Rotational Shift", "Rotational Shift"),
        ("Flexible", "Flexible"),
    ]

    title = models.CharField("Position", max_length=100, unique=True)
    department = models.CharField(max_length=80)
    job_type = models.CharField("Type", max_length=60, choices=TYPE_CHOICES, default="Full-Time")
    level = models.CharField("Freshers / Experienced", max_length=12, choices=LEVEL_CHOICES, default="Both")
    posted_on = models.DateField(default=timezone.localdate)
    summary = models.CharField(max_length=200, blank=True, help_text="One line shown under the position.")
    monthly_salary = models.PositiveIntegerField(
        "Monthly salary (₹)", null=True, blank=True,
        help_text="e.g. 13000. Leave empty to not show a salary.",
    )
    duty_timing = models.CharField(
        "Duty timing", max_length=60, blank=True, help_text="e.g. 10:30 PM – 6:30 AM",
    )
    shift = models.CharField(max_length=20, choices=SHIFT_CHOICES, blank=True)
    responsibilities = models.TextField(
        blank=True, help_text="One responsibility per line. Shown in the job details.",
    )
    requirements = models.TextField(
        "Required qualities", blank=True,
        help_text="One quality / qualification per line. Shown in the job details.",
    )
    description_pdf = models.FileField(
        "Job description PDF", upload_to="jobs/", blank=True,
        validators=[FileExtensionValidator(["pdf"])],
    )

    class Meta(OrderedContent.Meta):
        verbose_name = "Job opening"
        verbose_name_plural = "Job openings"

    def __str__(self):
        return self.title

    @staticmethod
    def _lines(text):
        return [line.strip(" \t-•■▪*") for line in text.splitlines() if line.strip(" \t-•■▪*")]

    @property
    def responsibility_list(self):
        return self._lines(self.responsibilities)

    @property
    def requirement_list(self):
        return self._lines(self.requirements)

    @property
    def salary_text(self):
        return "₹{:,} per month".format(self.monthly_salary) if self.monthly_salary else ""


class Perk(OrderedContent):
    """A card in 'Why join us?' on the Careers page."""

    icon = models.CharField(max_length=20, choices=ICON_CHOICES, default="star")
    title = models.CharField(max_length=60)
    text = models.CharField(max_length=200)

    class Meta(OrderedContent.Meta):
        verbose_name = "Why join us — point"
        verbose_name_plural = "Why join us — points"

    def __str__(self):
        return self.title


class DistributorProgram(models.Model):
    """Settings and brochures for the Distributor page. Only one row exists."""

    enrollment_open = models.BooleanField(
        "Applications open", default=True,
        help_text="Untick to close the application form on the website.",
    )
    new_commission = models.PositiveIntegerField("Commission per new subscription (₹)", default=500)
    renewal_commission = models.PositiveIntegerField(
        "Commission per monthly renewal (₹)", default=200, help_text="Paid from the second month onward."
    )
    monthly_target = models.PositiveIntegerField(
        "Minimum new subscriptions per month", default=20, validators=[MinValueValidator(1)],
        help_text="Also used for the earnings example table.",
    )
    max_per_territory = models.PositiveIntegerField(
        "Maximum distributors per territory", default=2, validators=[MinValueValidator(1)],
        help_text="Per police-station area (থানা).",
    )
    training_start = models.DateField("Recruitment & training starts", default=datetime.date(2026, 12, 15))
    launch_date = models.DateField("Official service launch", default=datetime.date(2027, 1, 1))
    contact_hours = models.CharField(max_length=60, default="12:30 PM to 7:00 PM")
    brochure_english = models.FileField(
        "Brochure PDF (English)", upload_to="distributor/", blank=True,
        validators=[FileExtensionValidator(["pdf"])],
    )
    brochure_bengali = models.FileField(
        "Brochure PDF (বাংলা)", upload_to="distributor/", blank=True,
        validators=[FileExtensionValidator(["pdf"])],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Distributor programme settings"
        verbose_name_plural = "Distributor programme settings"

    def __str__(self):
        return "Distributor programme settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # always a single row
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class District(models.Model):
    """West Bengal district, used in the distributor form's District dropdown."""

    name = models.CharField(max_length=60, unique=True)
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers are shown first.")
    is_active = models.BooleanField("Show in form", default=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "District (West Bengal)"
        verbose_name_plural = "Districts (West Bengal)"

    def __str__(self):
        return self.name


class PoliceStation(models.Model):
    """Police station offered in the distributor form, grouped by its police unit."""

    name = models.CharField(max_length=100)
    unit = models.CharField(
        "Police unit", max_length=100,
        help_text="Police district or commissionerate, e.g. Barasat Police District, Kolkata Police.",
    )
    districts = models.ManyToManyField(
        District, related_name="police_stations",
        help_text="District(s) where this police station is offered. Use two for stations of a unit that crosses a border.",
    )
    is_active = models.BooleanField("Show in form", default=True)

    class Meta:
        ordering = ["unit", "name"]
        unique_together = [("name", "unit")]
        verbose_name = "Police station"
        verbose_name_plural = "Police stations"

    def __str__(self):
        return "%s (%s)" % (self.name, self.unit)


class PostOffice(models.Model):
    """India Post office in West Bengal: the Subscription and job forms list the offices of the PIN code typed."""

    KINDS = [("HO", "Head office"), ("SO", "Sub office"), ("BO", "Branch office")]
    name = models.CharField(max_length=100)
    pin = models.CharField("PIN code", max_length=6, db_index=True)
    kind = models.CharField("Type", max_length=2, choices=KINDS, blank=True)
    district = models.ForeignKey(District, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="post_offices")
    is_active = models.BooleanField("Show in forms", default=True)

    class Meta:
        ordering = ["pin", "name"]
        unique_together = [("name", "pin")]
        verbose_name = "Post office"
        verbose_name_plural = "Post offices"

    def __str__(self):
        return "%s — %s" % (self.name, self.pin)


class FireStation(models.Model):
    """West Bengal Fire & Emergency Services station, offered by district in the Subscription form."""

    name = models.CharField(max_length=100)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="fire_stations")
    is_active = models.BooleanField("Show in forms", default=True)

    class Meta:
        ordering = ["district__order", "district__name", "name"]
        unique_together = [("name", "district")]
        verbose_name = "Fire station"
        verbose_name_plural = "Fire stations"

    def __str__(self):
        return "%s (%s)" % (self.name, self.district.name)


# ---------------------------------------------------------------------------
# Employees and executive codes
# ---------------------------------------------------------------------------


class Counter(models.Model):
    """Named number sequences that never go backwards (used for employee codes)."""

    name = models.CharField(max_length=50, unique=True)
    value = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.name} = {self.value}"


EMPLOYEE_CODE_START = 101


def next_employee_number():
    """101, 102, 103, ... — numbers are never reused, even after an employee is deleted."""
    with transaction.atomic():
        counter, _ = Counter.objects.select_for_update().get_or_create(
            name="employee_code", defaults={"value": EMPLOYEE_CODE_START - 1}
        )
        highest = Employee.objects.aggregate(m=Max("number"))["m"] or 0
        counter.value = max(counter.value, highest) + 1
        counter.save(update_fields=["value"])
        return counter.value


def code_name(first_name):
    """First name for the code: letters/digits only, upper case (e.g. 'Abhirup' -> 'ABHIRUP')."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", first_name or "").upper()
    return cleaned or "EMP"


# HR documents are private; only superusers can open them (see views.private_media).
def hr_photo_path(instance, filename):
    return _private_name("hr/photos", filename)


def hr_education_path(instance, filename):
    return _private_name("hr/education", filename)


def hr_pan_path(instance, filename):
    return _private_name("hr/pan", filename)


def hr_voter_path(instance, filename):
    return _private_name("hr/voter", filename)


def hr_aadhaar_path(instance, filename):
    return _private_name("hr/aadhaar", filename)


def hr_passport_path(instance, filename):
    return _private_name("hr/passport", filename)


def hr_police_path(instance, filename):
    return _private_name("hr/police-verification", filename)


POLICE_VERIFICATION_CHOICES = [
    ("submitted", "Submitted — document uploaded"),
    ("pending", "Will submit within 1 month"),
    ("not_required", "Not required for this post"),
]
YES_NO_CHOICES = [("yes", "Yes"), ("no", "No")]
PAYROLL_COMPANY, PAYROLL_VENDOR = "company", "vendor"
PAYROLL_CHOICES = [(PAYROLL_COMPANY, "Direct — company payroll"), (PAYROLL_VENDOR, "Vendor manpower — paid by the vendor")]


def _hr_file(label, upload_to, help_text=""):
    return models.FileField(label, upload_to=upload_to, storage=private_storage, max_length=200, blank=True,
                            help_text=help_text)


class Employee(models.Model):
    """
    HR record of a RedEye employee. Saving a new record generates an executive code like
    REDG-EMP-ABHIRUP-101 (shown in the Subscription form while active). Only superusers can access it.
    """

    # code & status
    number = models.PositiveIntegerField(unique=True, editable=False, null=True)
    code = models.CharField("Executive code", max_length=60, unique=True, editable=False, blank=True)
    is_active = models.BooleanField(
        "Active (shown in subscription form)", default=True,
        help_text="Untick when the employee leaves; the code stays reserved.",
    )
    # personal
    first_name = models.CharField(max_length=60, help_text="Used in the executive code (English letters).")
    last_name = models.CharField(max_length=60)
    photo = _hr_file("Passport-size photo", hr_photo_path, "JPG, PNG or WEBP, up to 5 MB.")
    blood_group = models.CharField(max_length=3, choices=catalog.BLOOD_GROUP_CHOICES, blank=True)
    qualification = models.CharField(max_length=40, choices=catalog.EMPLOYEE_QUALIFICATION_CHOICES, blank=True)
    # contact
    mobile = models.CharField("Mobile number", max_length=16)
    whatsapp = models.CharField("WhatsApp number", max_length=16, blank=True)
    email = models.EmailField("Email ID")
    # address
    address_line = models.CharField("House no. / street / para", max_length=200, blank=True)
    village_town = models.CharField("Village / town", max_length=120, blank=True)
    post_office = models.CharField(max_length=80, blank=True)
    district = models.ForeignKey(District, null=True, blank=True, on_delete=models.SET_NULL, related_name="employees")
    police_station = models.ForeignKey(
        PoliceStation, null=True, blank=True, on_delete=models.SET_NULL, related_name="employees",
        help_text="Type to search, e.g. Barasat. Must belong to the chosen district.",
    )
    pin_code = models.CharField("PIN code", max_length=6, blank=True)
    # post
    post = models.ForeignKey(
        JobOpening, null=True, blank=True, on_delete=models.SET_NULL, related_name="employees",
        verbose_name="Applied post", help_text="From Job openings.",
    )
    # payroll: on the company's own payroll, or manpower supplied (and paid) by a vendor
    payroll = models.CharField(
        "Payroll", max_length=8, choices=PAYROLL_CHOICES, default=PAYROLL_COMPANY,
        help_text="Vendor manpower is paid by the vendor, so it is not put on the company's salary sheet.",
    )
    vendor = models.ForeignKey(
        "erp.Vendor", null=True, blank=True, on_delete=models.SET_NULL, related_name="manpower",
        verbose_name="Manpower vendor", limit_choices_to={"supplies_manpower": True},
        help_text="Vendors whose 'Manpower' box is ticked in the vendor list.",
    )
    # identity documents
    pan_number = models.CharField("PAN number", max_length=10, blank=True)
    pan_document = _hr_file("PAN card document", hr_pan_path, "PDF, JPG or PNG, up to 5 MB.")
    voter_number = models.CharField("Voter card (EPIC) number", max_length=20, blank=True)
    voter_document = _hr_file("Voter card document", hr_voter_path, "PDF, JPG or PNG, up to 5 MB.")
    aadhaar_number = models.CharField("Aadhaar number", max_length=12, blank=True)
    aadhaar_document = _hr_file("Aadhaar card document", hr_aadhaar_path, "PDF, JPG or PNG, up to 5 MB.")
    passport_number = models.CharField("Passport number (optional)", max_length=8, blank=True)
    passport_document = _hr_file("Passport document (optional)", hr_passport_path, "PDF, JPG or PNG, up to 5 MB.")
    # police verification
    police_verification_status = models.CharField(
        "Police verification", max_length=14, choices=POLICE_VERIFICATION_CHOICES, blank=True,
        help_text="Mandatory for CCTV Monitoring Executive: upload it now, or allow 1 month to submit it.",
    )
    police_verification_document = _hr_file("Police verification document", hr_police_path,
                                            "PDF, JPG or PNG, up to 5 MB.")
    police_verification_due = models.DateField(
        "Police verification due by", null=True, blank=True,
        help_text="Set automatically to 1 month after choosing 'Will submit within 1 month'.",
    )
    # education & experience
    education_document = _hr_file("Education document (PDF)", hr_education_path, "Highest qualification certificate, PDF up to 5 MB.")
    has_experience = models.CharField("Previous experience?", max_length=3, choices=YES_NO_CHOICES, blank=True)
    experience_field = models.CharField("Experience — in which field", max_length=120, blank=True)
    experience_years = models.DecimalField("Experience — years", max_digits=4, decimal_places=1, null=True, blank=True)
    other_skills = models.TextField("Other skills (optional)", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["number"]
        verbose_name = "HR record"
        verbose_name_plural = "HR Section"

    def __str__(self):
        return f"{self.code} — {self.first_name} {self.last_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def needs_police_verification(self):
        title = (self.post.title if self.post_id and self.post else "").lower()
        return any(p in title for p in catalog.POLICE_VERIFICATION_POSTS)

    @property
    def police_verification_overdue(self):
        return (self.police_verification_status == "pending" and self.police_verification_due is not None
                and self.police_verification_due < timezone.localdate())

    def clean(self):
        from .validators import valid_phone

        errors = {}
        if self.mobile and not valid_phone(self.mobile):
            errors["mobile"] = "Enter a valid mobile number (10–13 digits)."
        if self.whatsapp and not valid_phone(self.whatsapp):
            errors["whatsapp"] = "Enter a valid WhatsApp number (10–13 digits)."
        if not re.sub(r"[^A-Za-z0-9]", "", self.first_name or ""):
            errors["first_name"] = "First name must contain English letters (used in the code)."
        if self.district_id and self.police_station_id and not self.police_station.districts.filter(
                pk=self.district_id).exists():
            errors["police_station"] = "This police station is not in the chosen district."
        if self.needs_police_verification and self.police_verification_status not in ("submitted", "pending"):
            errors["police_verification_status"] = (
                "Police verification is mandatory for %s: upload it now or choose 'Will submit within 1 month'."
                % self.post.title)
        if self.police_verification_status == "submitted" and not self.police_verification_document:
            errors["police_verification_document"] = "Upload the police verification document."
        if self.has_experience == "yes":
            if not self.experience_field.strip():
                errors["experience_field"] = "Enter the field of experience."
            if self.experience_years is None or self.experience_years <= 0:
                errors["experience_years"] = "Enter the years of experience."
        if self.payroll == PAYROLL_VENDOR:
            if not self.vendor_id:
                errors["vendor"] = "Choose the vendor who supplies this person (vendors with 'Manpower' ticked)."
            elif not self.vendor.supplies_manpower:
                errors["vendor"] = "%s does not supply manpower. Tick 'Manpower' for this vendor first." % self.vendor
        if errors:
            raise ValidationError(errors)

    @property
    def on_vendor_payroll(self):
        return self.payroll == PAYROLL_VENDOR

    def save(self, *args, **kwargs):
        if self.payroll != PAYROLL_VENDOR:
            self.vendor = None
        if self.has_experience == "no":
            self.experience_field, self.experience_years = "", None
        if self.police_verification_status == "pending":
            if not self.police_verification_due:
                start = timezone.localdate()
                self.police_verification_due = start + datetime.timedelta(days=catalog.POLICE_VERIFICATION_DAYS)
        else:
            self.police_verification_due = None
        if self.code:
            return super().save(*args, **kwargs)
        for _ in range(5):
            self.number = next_employee_number()
            self.code = f"REDG-EMP-{code_name(self.first_name)}-{self.number}"
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                self.pk = None
                continue
        raise IntegrityError("Could not generate a unique employee code.")


# ---------------------------------------------------------------------------
# Submissions from website visitors
# ---------------------------------------------------------------------------


def _private_name(folder, filename):
    ext = os.path.splitext(filename)[1].lower()
    return f"{folder}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"


def payment_proof_path(instance, filename):
    return _private_name("payment-proofs", filename)


def asset_proof_path(instance, filename):
    return _private_name("asset-payment-proofs", filename)


def cv_path(instance, filename):
    return _private_name("cvs", filename)


def distributor_cv_path(instance, filename):
    return _private_name("distributor-cvs", filename)


def distributor_photo_path(instance, filename):
    return _private_name("distributor-photos", filename)


REFERRAL_FME, REFERRAL_DISTRIBUTOR, REFERRAL_ONLINE = "fme", "distributor", "online"
REFERRAL_CHOICES = [(REFERRAL_FME, "Field Marketing Executive"), (REFERRAL_DISTRIBUTOR, "Distributor"),
                    (REFERRAL_ONLINE, "Nobody — applied online")]

STATUS_CHOICES = [
    ("new", "New"),
    ("in_progress", "In progress"),
    ("done", "Done"),
    ("rejected", "Rejected / spam"),
]


class Submission(models.Model):
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="new")
    admin_notes = models.TextField("Internal notes", blank=True)
    created_at = models.DateTimeField("Received", auto_now_add=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]


class Enquiry(Submission):
    """'Request a security assessment' / quote pop-up form."""

    name = models.CharField(max_length=80)
    phone = models.CharField(max_length=16)
    email = models.EmailField(blank=True)
    location = models.CharField(max_length=120)
    source = models.CharField("Heard about us via", max_length=60, blank=True)
    preferred_plan = models.CharField(max_length=120, blank=True)

    class Meta(Submission.Meta):
        verbose_name = "Enquiry"
        verbose_name_plural = "Enquiries"

    def __str__(self):
        return f"{self.name} ({self.phone})"


class Subscription(Submission):
    """Request a Quote → Subscription form."""

    name = models.CharField(max_length=80)
    phone = models.CharField(max_length=16)
    email = models.EmailField()
    emergency_contact = models.CharField(max_length=16)
    address_line1 = models.CharField(max_length=200)
    address_line2 = models.CharField(max_length=200, blank=True)
    landmark = models.CharField(max_length=120)
    pin_code = models.CharField("PIN code", max_length=6)
    district = models.CharField(max_length=60, blank=True)
    post_office = models.CharField(max_length=80)
    police_station = models.CharField(max_length=80)
    fire_station = models.CharField(max_length=80)
    property_type = models.CharField(max_length=60)
    asset_type = models.CharField("Type of asset", max_length=200)
    plan = models.CharField("Payment plan", max_length=40)
    camera_count = models.PositiveIntegerField()
    # kit chosen in the form: [{"item", "unit", "qty", "rate"}] — rate = price per unit before GST
    kit = models.JSONField("Kit (items and counts)", default=list, blank=True)
    gst_percent = models.PositiveSmallIntegerField("GST (%)", default=0,
                                                   help_text="0 for forms sent before GST was added.")
    amount_before_gst = models.PositiveIntegerField("Subscription before GST (₹)", default=0)
    asset_before_gst = models.PositiveIntegerField("Asset cost before GST (₹)", default=0,
                                                   help_text="Kit + installation fee.")
    installation_fee = models.PositiveIntegerField("Installation fee (₹)", default=0,
                                                   help_text="Included in the asset cost (before GST).")
    amount = models.PositiveIntegerField("Amount payable (₹)", help_text="Subscription, GST included.")
    payment_type = models.CharField(max_length=20)
    payment_date = models.DateField()
    transaction_number = models.CharField(max_length=40, blank=True)
    utr_number = models.CharField("UTR number", max_length=22, blank=True)
    payment_proof = models.FileField(upload_to=payment_proof_path, storage=private_storage, max_length=200, blank=True,
                                     help_text="Empty when the subscription was paid online (confirmed by HDFC).")
    # asset (equipment) cost — paid separately from the subscription
    asset_amount = models.PositiveIntegerField("Asset cost (₹)", default=0, help_text="GST included.")
    asset_payment_type = models.CharField(max_length=20, blank=True)
    asset_payment_date = models.DateField(null=True, blank=True)
    asset_transaction_number = models.CharField(max_length=40, blank=True)
    asset_utr_number = models.CharField("Asset UTR number", max_length=22, blank=True)
    asset_payment_proof = models.FileField(
        upload_to=asset_proof_path, storage=private_storage, max_length=200, blank=True
    )
    upi_reference = models.CharField("UPI QR reference", max_length=24, blank=True,
                                     help_text="The reference written in the UPI QR the client paid with.")
    asset_cheque_number = models.CharField("Asset cheque number", max_length=10, blank=True)
    asset_cheque_bank = models.CharField("Asset cheque bank", max_length=80, blank=True)
    # who brought the client: a Field Marketing Executive, a distributor, or nobody (applied online)
    referral = models.CharField("Came through", max_length=12, choices=REFERRAL_CHOICES, blank=True,
                                help_text="Empty for forms sent before this question was added.")
    distributor = models.ForeignKey("Distributor", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="subscriptions")
    executive = models.ForeignKey(Employee, null=True, blank=True, on_delete=models.SET_NULL, related_name="subscriptions")
    executive_code = models.CharField(max_length=60)
    delivery_date = models.DateField()
    delivery_time = models.CharField(max_length=40)

    class Meta(Submission.Meta):
        verbose_name = "Subscription"
        verbose_name_plural = "Subscriptions"

    def __str__(self):
        return f"#{self.pk} {self.name} — {self.plan}"

    @property
    def total_amount(self):
        return (self.amount or 0) + (self.asset_amount or 0)

    @property
    def gst_lines(self):
        """[(label, before GST, GST, with GST)] for the subscription and the asset; [] for forms sent before
        GST was added (their amounts are shown as they are)."""
        if not self.gst_percent:
            return []
        return [("Subscription", self.amount_before_gst, (self.amount or 0) - self.amount_before_gst, self.amount),
                ("Asset (kit + installation)", self.asset_before_gst, (self.asset_amount or 0) - self.asset_before_gst,
                 self.asset_amount)]

    @property
    def renewal_amount(self):
        """What each next payment of this plan costs: the subscription amount (GST included), the same as the
        first payment; the kit is paid once. {total, base, gst, percent} — base / gst are 0 for older forms."""
        total = self.amount or 0
        if self.gst_percent and self.amount_before_gst:
            return {"total": total, "base": self.amount_before_gst, "gst": total - self.amount_before_gst,
                    "percent": self.gst_percent}
        return {"total": total, "base": 0, "gst": 0, "percent": 0}

    @property
    def kit_lines(self):
        """The kit with the amount of each line: [{item, unit, qty, rate, total}]."""
        return [dict(r, total=int(r.get("qty") or 0) * int(r.get("rate") or 0)) for r in (self.kit or [])]

    @property
    def kit_text(self):
        """'4 × IP Camera, 1 × PoE Switch, …' (empty for forms sent before the kit counts)."""
        return ", ".join("%s × %s" % (r["qty"], r["item"]) for r in (self.kit or []) if r.get("qty"))


class JobApplication(Submission):
    """Careers page → Apply now form."""

    job = models.ForeignKey(JobOpening, null=True, blank=True, on_delete=models.SET_NULL, related_name="applications")
    position = models.CharField(max_length=100)
    name = models.CharField("Full name", max_length=80)
    phone = models.CharField(max_length=16)
    email = models.EmailField()
    experience = models.CharField(max_length=12, choices=EXPERIENCE_CHOICES)
    experience_years = models.DecimalField(
        "Years of experience", max_digits=4, decimal_places=1, null=True, blank=True,
        help_text="Filled in when the applicant is experienced.",
    )
    address = models.CharField(max_length=200)
    district = models.CharField(max_length=60, blank=True)
    pin_code = models.CharField("PIN code", max_length=6, blank=True)
    post_office = models.CharField(max_length=80)
    police_station = models.CharField(max_length=80)
    cv = models.FileField("CV", upload_to=cv_path, storage=private_storage, max_length=200)
    cv_original_name = models.CharField(max_length=200, blank=True)
    reference_name = models.CharField(max_length=80, blank=True)
    reference_phone = models.CharField(max_length=16, blank=True)
    no_criminal_record = models.BooleanField("Declared no criminal record", default=False)

    class Meta(Submission.Meta):
        verbose_name = "Job application"
        verbose_name_plural = "Job applications"

    def __str__(self):
        return f"{self.name} — {self.position}"


# a distributor is a business partner, not an employee: say "meeting" (never interview) and "not moving forward"
# (never not selected). The stored keys stay as they are.
DISTRIBUTOR_STATUS_CHOICES = [
    ("new", "New"),
    ("shortlisted", "Shortlisted"),
    ("interview", "Meeting scheduled"),
    ("approved", "Approved — distributor"),
    ("rejected", "Not moving forward"),
]


class DistributorApplication(Submission):
    """Distributor page → Apply now form."""

    status = models.CharField(max_length=12, choices=DISTRIBUTOR_STATUS_CHOICES, default="new")
    name = models.CharField("Full name", max_length=80)
    age = models.PositiveSmallIntegerField()
    mobile = models.CharField("Mobile number", max_length=16)
    whatsapp = models.CharField("WhatsApp number", max_length=16)
    email = models.EmailField()
    address = models.CharField("Current residential address", max_length=300)
    district = models.CharField("District", max_length=60, blank=True)
    territory = models.CharField("Preferred police station (থানা)", max_length=120)
    police_station_listed = models.BooleanField(
        "Police station chosen from the list", default=True,
        help_text="Unticked when the applicant typed a police station that is not in the list.",
    )
    pin_code = models.CharField("PIN code", max_length=6, blank=True)
    area = models.CharField("Preferred distributor area", max_length=120)
    education = models.CharField("Educational qualification", max_length=40, choices=EDUCATION_CHOICES)
    occupation = models.CharField("Current occupation or business", max_length=300)
    has_experience = models.BooleanField("Has previous sales / marketing experience", default=False)
    experience = models.TextField("Previous sales / marketing experience", blank=True)
    intro = models.TextField("Brief personal introduction", blank=True)
    cv = models.FileField("CV", upload_to=distributor_cv_path, storage=private_storage, max_length=200, blank=True)
    cv_original_name = models.CharField(max_length=200, blank=True)
    photo = models.FileField(
        "Passport-size photo", upload_to=distributor_photo_path, storage=private_storage, max_length=200
    )
    consent_interview = models.BooleanField("Agrees to attend meeting & training", default=False)
    consent_target = models.BooleanField("Agrees to the monthly sales target", default=False)
    # handled in the ERP (HR, Manager, Super Admin)
    interview_at = models.DateTimeField("Meeting on", null=True, blank=True)
    decision_note = models.CharField("Note to the applicant / decision", max_length=300, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   editable=False)
    handled_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta(Submission.Meta):
        verbose_name = "Distributor application"
        verbose_name_plural = "Distributor applications"

    def __str__(self):
        return f"{self.name} — {self.territory}, {self.district}"


DISTRIBUTOR_CODE_START = 101


def next_distributor_number():
    """101, 102, ... for distributor codes (their own sequence; never reused)."""
    with transaction.atomic():
        counter, _ = Counter.objects.select_for_update().get_or_create(
            name="distributor_code", defaults={"value": DISTRIBUTOR_CODE_START - 1})
        highest = Distributor.objects.aggregate(m=Max("number"))["m"] or 0
        counter.value = max(counter.value, highest) + 1
        counter.save(update_fields=["value"])
        return counter.value


class Distributor(models.Model):
    """An approved distributor. The code (REDG-DST-NAME-101) is chosen in the Subscription form under
    'Distributor'; the distributor earns a commission for each new client and each renewal (see the ERP)."""

    number = models.PositiveIntegerField(unique=True, editable=False, null=True)
    code = models.CharField("Distributor code", max_length=60, unique=True, editable=False, blank=True)
    application = models.OneToOneField(DistributorApplication, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="distributor", editable=False)
    name = models.CharField("Full name", max_length=80)
    mobile = models.CharField("Mobile number", max_length=16)
    whatsapp = models.CharField("WhatsApp number", max_length=16, blank=True)
    email = models.EmailField(blank=True)
    district = models.CharField(max_length=60, blank=True)
    territory = models.CharField("Police station (territory)", max_length=120, blank=True)
    area = models.CharField("Area", max_length=120, blank=True)
    pin_code = models.CharField("PIN code", max_length=6, blank=True)
    # bank account the commission is paid into
    account_holder = models.CharField(max_length=100, blank=True)
    account_number = models.CharField(max_length=18, blank=True,
                                      validators=[RegexValidator(r"^\d{9,18}$", "9–18 digits.")])
    ifsc = models.CharField("IFSC", max_length=11, blank=True,
                            validators=[RegexValidator(r"^[A-Z]{4}0[A-Z0-9]{6}$", "11 characters, e.g. SBIN0001234.")])
    bank_name = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField("Active (shown in the Subscription form)", default=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["number"]
        verbose_name = "Distributor"
        verbose_name_plural = "Distributors"

    def __str__(self):
        return f"{self.code} — {self.name}"

    @property
    def account_masked(self):
        return ("•••• " + self.account_number[-4:]) if self.account_number else ""

    def clean(self):
        from .validators import valid_phone

        if not re.sub(r"[^A-Za-z0-9]", "", self.name or ""):
            raise ValidationError({"name": "The name must contain English letters (used in the code)."})
        if self.mobile and not valid_phone(self.mobile):
            raise ValidationError({"mobile": "Enter a valid mobile number (10–13 digits)."})
        self.ifsc = (self.ifsc or "").replace(" ", "").upper()

    def save(self, *args, **kwargs):
        if self.code:
            return super().save(*args, **kwargs)
        for _ in range(5):
            self.number = next_distributor_number()
            self.code = f"REDG-DST-{code_name(self.name.split()[0] if self.name.split() else '')}-{self.number}"
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                self.pk = None
                continue
        raise IntegrityError("Could not generate a unique distributor code.")


class GatewayPayment(models.Model):
    """One online payment through HDFC SmartGateway (website/gateway.py): the subscription amount of a new client
    (linked to the Subscription when the form is sent) or a renewal (the renewal is recorded and approved as soon
    as HDFC confirms it). Its status is always taken from HDFC's order status API, never from the browser."""

    NEW_CLIENT, RENEWAL = "new", "renewal"
    KINDS = [(NEW_CLIENT, "New subscription"), (RENEWAL, "Renewal")]
    CREATED, PENDING, PAID, FAILED = "created", "pending", "paid", "failed"
    STATUSES = [(CREATED, "Started — not paid yet"), (PENDING, "Pending at the bank"), (PAID, "Paid — confirmed by HDFC"),
                (FAILED, "Failed / cancelled")]

    order_id = models.CharField("Order ID", max_length=24, unique=True)
    kind = models.CharField(max_length=8, choices=KINDS)
    mode = models.CharField(max_length=10, help_text="uat / live / simulator")
    amount = models.PositiveIntegerField("Amount (₹)", help_text="Worked out by the website; GST included.")
    status = models.CharField(max_length=8, choices=STATUSES, default=CREATED, db_index=True)
    gateway_status = models.CharField("HDFC status", max_length=40, blank=True)
    gateway_order = models.CharField("HDFC order no.", max_length=60, blank=True)
    txn_id = models.CharField("Transaction ID", max_length=80, blank=True)
    bank_ref = models.CharField("Bank reference (RRN)", max_length=40, blank=True)
    method = models.CharField("Paid with", max_length=40, blank=True)
    error = models.CharField(max_length=300, blank=True)
    name = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=16, blank=True)
    email = models.EmailField(blank=True)
    # new client: the plan and cameras the amount was worked out for; renewal: the verified mobile and the due dates
    details = models.JSONField(default=dict, blank=True)
    subscription = models.ForeignKey(Subscription, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="gateway_payments",
                                     help_text="New client: the form paid with it. Renewal: the subscription renewed.")
    sim_status = models.CharField(max_length=40, blank=True, editable=False)  # the simulator's answer (tests only)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField("Last checked with HDFC", null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Online payment (HDFC)"
        verbose_name_plural = "Online payments (HDFC)"

    def __str__(self):
        return "%s — Rs. %s (%s)" % (self.order_id, self.amount, self.get_status_display())

    @property
    def used(self):
        """A new client's payment already went with a Subscription form."""
        return self.kind == self.NEW_CLIENT and self.subscription_id is not None
