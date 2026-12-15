import hashlib
import json
from decimal import Decimal, InvalidOperation
import mimetypes
import re
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import catalog, gateway, seo
from .filepreview import INLINE_EXTS, can_open_private, download_name
from .models import (
    BrandFilm, ContactPerson, Distributor, DistributorApplication, DistributorProgram, District, Employee, Enquiry,
    FireStation, GatewayPayment, JobApplication, JobOpening, Perk, PoliceStation, PostOffice, Sector, ServiceRule,
    SiteSettings, Subscription,
)
from .seo import job_slug
from .upi import UPI_WAIT_SECONDS
from .validators import check_upload, digits, valid_email, valid_phone

MAX_REQUEST_BYTES = 12 * 1024 * 1024  # whole form incl. one 5 MB file
SITE_CACHE_KEY = "website:home-page-data"

# ---------------------------------------------------------------------------
# Website page
# ---------------------------------------------------------------------------

_asset_versions = {}


def _asset_version(path):
    """Short content hash for cache-busting static files (?v=...)."""
    if path not in _asset_versions or settings.DEBUG:
        found = finders.find(path)
        digest = ""
        if found:
            with open(found, "rb") as fh:
                digest = hashlib.md5(fh.read()).hexdigest()[:10]
        _asset_versions[path] = digest
    return _asset_versions[path]


def _url(field):
    return field.url if field else ""


def _versioned(path):
    """Static URL with a content hash, so CloudFront and browsers pick up a changed file at once."""
    return static(path) + "?v=" + _asset_version(path)


def _field_marketing_codes():
    """Codes of active ERP staff logins whose role submits field visits (e.g. REDG-FME-PRIYA-104)."""
    try:
        from erp.models import Role, StaffMember
    except ImportError:  # pragma: no cover - ERP app not installed
        return []
    roles = [r.pk for r in Role.objects.filter(is_active=True) if "submit_visit" in (r.capabilities or [])]
    return list(StaffMember.objects.filter(role_id__in=roles, user__is_active=True)
                .order_by("number").values_list("code", flat=True))


def form_kit():
    """The Type A kit the Subscription form sells: [{item, unit, rate, per, qty, group, fixed}].
    From the ERP kit recipe (Stock › Kit recipes, items with a price), else the default kit."""
    rows = []
    try:
        from erp.models import KitPart
        parts = (KitPart.objects.filter(asset_type="A", unit_price__gt=0).select_related("item")
                 .order_by("order", "id"))
        rows = [{"item": p.item.name, "unit": p.item.unit, "rate": p.unit_price, "per": p.per, "qty": p.qty,
                 "group": p.group_size} for p in parts]
    except ImportError:  # pragma: no cover - ERP app not installed
        pass
    if not rows:
        rows = [{"item": n, "unit": u, "rate": r, "per": per, "qty": q, "group": g}
                for n, u, r, per, q, g in catalog.DEFAULT_KIT_A]
    for r in rows:
        # the cameras themselves always follow the camera count
        r["fixed"] = r["per"] == "camera" and "camera" in r["item"].lower()
    return rows


def kit_suggested(row, cameras):
    """The suggested count of a kit line for this many cameras (same rule as the ERP kit recipe)."""
    if cameras <= 0:
        return 0
    if row["per"] == "camera":
        return row["qty"] * cameras
    if row["per"] == "group":
        return row["qty"] * -(-cameras // max(1, row["group"] or 1))
    return row["qty"]


def _refund_rules():
    """Refund terms shown with the website's refund form (from the ERP)."""
    try:
        from erp.models import REFUND_MAX_PERCENT, REFUND_MIN_MONTHS
    except ImportError:  # pragma: no cover - ERP app not installed
        return {"minMonths": 5, "percent": 60}
    return {"minMonths": REFUND_MIN_MONTHS, "percent": REFUND_MAX_PERCENT}


def build_site_data():
    """Everything the front-end needs, as plain JSON (no private data)."""
    s = SiteSettings.load()
    return {
        "biz": {
            "brand": s.brand_name,
            "legal": s.legal_name,
            "phone": s.phone,
            "tel": s.tel_link,
            "email": s.email,
            "mail": "mailto:" + s.email,
            "web": s.website_display,
            "url": s.website_url.rstrip("/"),
            "addr1": s.address_line1,
            "addr2": s.address_line2,
            "addr3": s.address_line3,
            "team": [[c.label, c.email] for c in ContactPerson.objects.filter(is_active=True)],
        },
        "rate": s.monthly_rate,
        "gst": s.gst_percent,
        "installFee": s.installation_fee,
        "kit": form_kit(),
        "sectors": [
            {"key": "s%d" % x.pk, "icon": x.icon, "title": x.title, "text": x.description, "image": _url(x.image)}
            for x in Sector.objects.filter(is_active=True)
        ],
        "films": [
            {"tag": f.tag, "title": f.title, "text": f.text, "file": _url(f.video),
             "youtube": f.youtube_url, "poster": _url(f.poster),
             "stream": f.stream_url, "preview": f.preview_url, "length": f.length, "popup": f.home_popup}
            for f in BrandFilm.objects.filter(is_active=True)
        ],
        "rules": [[r.icon, r.title, r.text] for r in ServiceRule.objects.filter(is_active=True)],
        "jobs": [
            {"title": j.title, "level": j.level, "dept": j.department, "type": j.job_type,
             "date": j.posted_on.strftime("%d-%m-%Y"), "pdf": _url(j.description_pdf), "about": j.summary,
             "salary": j.monthly_salary or 0, "timing": j.duty_timing, "shift": j.shift,
             "duties": j.responsibility_list, "needs": j.requirement_list,
             "slug": job_slug(j.title),
             "share": s.website_url.rstrip("/") + reverse("job-share", args=[job_slug(j.title)])}
            for j in JobOpening.objects.filter(is_active=True)
        ],
        "careersShare": s.website_url.rstrip("/") + reverse("careers-share"),
        "distributorShare": s.website_url.rstrip("/") + reverse("distributor"),
        # images that used to be embedded in app.js (now cacheable files)
        "img": {
            "logoIcon": _versioned("website/img/logo-icon.webp"),
            "logoFull": _versioned("website/img/logo-full.webp"),
            "logoWord": _versioned("website/img/logo-word.webp"),
            "filmPoster": _versioned("website/img/film-poster.jpg"),
        },
        "perks": [[p.icon, p.title, p.text] for p in Perk.objects.filter(is_active=True)],
        # only the public codes are exposed — never mobile numbers or emails
        "executives": _fme_codes(),
        "distributors": _referral_codes()["distributor"],
        "upi": s.upi_ready,
        "upiWait": UPI_WAIT_SECONDS,
        # online payment through HDFC SmartGateway (subscription and renewals); "test" = the local test checkout
        "gateway": gateway.mode() if gateway.enabled() else "",
        "distributor": _distributor_data(),
        "places": _places_data(),
        "api": {
            "postOffices": reverse("api-post-offices"),
            "enquiry": reverse("api-enquiry"),
            "subscription": reverse("api-subscription"),
            "apply": reverse("api-apply"),
            "distributor": reverse("api-distributor"),
            "refundCode": reverse("api-refund-code"),
            "refundVerify": reverse("api-refund-verify"),
            "refundSubmit": reverse("api-refund-submit"),
            "upiQr": reverse("api-upi-qr"),
            "payStart": reverse("api-pay-start"),
            "payStatus": reverse("api-pay-status"),
            "renewalCode": reverse("api-renewal-code"),
            "renewalVerify": reverse("api-renewal-verify"),
            "renewalSubmit": reverse("api-renewal-submit"),
        },
        "refund": _refund_rules(),
    }


def _nice_date(d):
    return "%d %s %d" % (d.day, d.strftime("%B"), d.year)


def _distributor_data():
    p = DistributorProgram.load()
    return {
        "open": p.enrollment_open,
        "newCommission": p.new_commission,
        "renewalCommission": p.renewal_commission,
        "target": p.monthly_target,
        "maxPerTerritory": p.max_per_territory,
        "trainingStart": _nice_date(p.training_start),
        "launchDate": _nice_date(p.launch_date),
        "contactHours": p.contact_hours,
        "brochures": {"en": _url(p.brochure_english), "bn": _url(p.brochure_bengali)},
        "education": list(catalog.EDUCATION_LEVELS),
        "minEducation": catalog.MIN_EDUCATION,
        "districts": _district_data(),
    }


def _places_data():
    """[{name, police: [...], fire: [...]}] — the District → Police station / Fire station dropdowns of the
    Subscription and job forms (post offices come by PIN code from api_post_offices: there are thousands)."""
    out = {d.pk: {"name": d.name, "police": set(), "fire": []} for d in District.objects.filter(is_active=True)}
    for row in PoliceStation.districts.through.objects.filter(district_id__in=out.keys(),
                                                               policestation__is_active=True).select_related(
            "policestation"):
        out[row.district_id]["police"].add(row.policestation.name)
    for fs in FireStation.objects.filter(is_active=True, district_id__in=out.keys()).order_by("name"):
        out[fs.district_id]["fire"].append(fs.name)
    return [{"name": d["name"], "police": sorted(d["police"]), "fire": d["fire"]} for d in out.values()]


@require_GET
def api_post_offices(request):
    """The post offices of a PIN code: {ok, pin, district, offices: [names]} (public data, cached a day)."""
    pin = (request.GET.get("pin") or "").strip()
    if not re.fullmatch(r"[1-9]\d{5}", pin):
        return JsonResponse({"ok": False, "offices": [], "district": ""}, status=400)
    key = "post-offices:" + pin
    data = cache.get(key)
    if data is None:
        rows = list(PostOffice.objects.filter(pin=pin, is_active=True).select_related("district")
                    .order_by("name"))
        districts = [r.district.name for r in rows if r.district_id]
        data = {"ok": True, "pin": pin, "offices": [r.name for r in rows],
                "district": max(set(districts), key=districts.count) if districts else ""}
        cache.set(key, data, 24 * 3600)
    resp = JsonResponse(data)
    resp["Cache-Control"] = "public, max-age=86400"
    return resp


def _district_data():
    """[{name, units: [{unit, stations: [[id, name], ...]}]}] for the District → Police station dropdowns."""
    districts = {d.pk: {"name": d.name, "units": {}} for d in District.objects.filter(is_active=True)}
    through = PoliceStation.districts.through.objects.filter(
        district_id__in=districts.keys(), policestation__is_active=True
    ).select_related("policestation").order_by("policestation__unit", "policestation__name")
    for row in through:
        ps = row.policestation
        districts[row.district_id]["units"].setdefault(ps.unit, []).append([ps.pk, ps.name])
    return [
        {"name": d["name"], "units": [{"unit": u, "stations": s} for u, s in d["units"].items()]}
        for d in districts.values()
    ]


def _page(request, page, slug=None):
    """The website page. Every URL (/, /careers/, /careers/<job>/, /distributor/) gets the
    same React app with its own title, description, canonical URL, preview image and
    structured data (see website/seo.py); app.js then opens the matching section."""
    # The page content is built once and reused for up to SITE_CACHE_SECONDS.
    # Saving anything in the admin clears it at once (see website/signals.py).
    cached = cache.get(SITE_CACHE_KEY)
    if cached is None:
        cached = {"s": SiteSettings.load(), "site_data": build_site_data()}
        cache.set(SITE_CACHE_KEY, cached, settings.SITE_CACHE_SECONDS)
    s, status, job, program = cached["s"], 200, None, None
    if page == "job":
        job = next((j for j in JobOpening.objects.filter(is_active=True) if job_slug(j.title) == slug), None)
        if job is None:
            # closed or renamed job: show the Careers list, but tell search engines it is gone
            page, status = "careers", 404
    if page == "distributor":
        program = DistributorProgram.load()
    meta = seo.page_meta(s, page, job=job, jobs=cached["site_data"]["jobs"], program=program,
                         sectors=[x.get("name") or x.get("title") or "" for x in cached["site_data"].get("sectors", [])])
    context = {
        **cached,
        "meta": meta,
        "noindex": status != 200,
        "css_v": _asset_version("website/css/site.css"),
        "js_v": _asset_version("website/js/app.js"),
    }
    return render(request, "website/index.html", context, status=status)


@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD"])
def index(request):
    return _page(request, "home")


@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD"])
def careers_page(request):
    return _page(request, "careers")


@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD"])
def job_page(request, slug):
    """One job (/careers/<job-name>/): the link people share on WhatsApp / social media.
    The preview shows the logo, job title and details; visitors land on #careers with
    the job open. Google reads the JobPosting data (Google for Jobs)."""
    return _page(request, "job", slug)


@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD"])
def distributor_page(request):
    return _page(request, "distributor")


@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD"])
def section_page(request, page):
    """/services/, /sectors/, /plans/, /subscribe/, /contact/: their own address, title and content, so Google can
    show them as separate pages (and as sitelinks under the site in its results)."""
    return _page(request, page)


@require_http_methods(["GET", "HEAD"])
def privacy_policy(request):
    """/privacy-policy/: what we do with the data people give us (text in website/privacy.py; linked in the footer)."""
    from . import privacy

    s = SiteSettings.load()
    biz = {"legal": s.legal_name, "email": s.email, "phone": s.phone, "web": s.website_display,
           "addr1": s.address_line1, "addr2": s.address_line2, "addr3": s.address_line3}
    return render(request, "website/privacy.html", {"s": s, "policy": privacy.context(biz),
                                                    "canonical": seo.base_url(s) + reverse("privacy-policy"),
                                                    "pdf": _versioned(privacy.PDF),
                                                    "links": _policy_links("privacy")})


POLICY_DESCRIPTIONS = {
    "terms": "The terms of {brand}'s overnight CCTV monitoring: the service, prices, payments, renewals and "
             "equipment.",
    "refund": "How to cancel a {brand} subscription and get a refund: before installation, after going live, "
              "payment problems, and how refunds are paid.",
    "delivery": "How {brand} delivers and installs the CCTV equipment in West Bengal, and when monitoring starts.",
}


def _policy_links(current):
    from . import policies
    return [(reverse(name), label) for key, name, label in policies.LINKS if key != current] + [("/", "Home")]


@require_http_methods(["GET", "HEAD"])
def policy_page(request, key):
    """/terms-and-conditions/, /refund-policy/, /delivery-policy/ (text in website/policies.py; footer links)."""
    from . import policies

    s = SiteSettings.load()
    name = next(n for k, n, _l in policies.LINKS if k == key)
    return render(request, "website/policy.html", {
        "s": s, "policy": policies.context(key, s), "canonical": seo.base_url(s) + reverse(name),
        "description": POLICY_DESCRIPTIONS[key].format(brand=s.brand_name), "links": _policy_links(key)})


@require_http_methods(["GET", "HEAD"])
def robots_txt(request):
    return HttpResponse(seo.robots_txt(SiteSettings.load(), settings.PRIVATE_MEDIA_URL),
                        content_type="text/plain; charset=utf-8")


@require_http_methods(["GET", "HEAD"])
def sitemap_xml(request):
    s = SiteSettings.load()
    base = seo.base_url(s)
    jobs = list(JobOpening.objects.filter(is_active=True))
    latest_job = max((j.posted_on for j in jobs), default=None)
    updated = timezone.localdate(s.updated_at) if s.updated_at else None
    entries = [
        (base + "/", updated, "1.0"),
    ] + [(base + reverse(name), updated, "0.9") for name, _crumb in seo.SECTION_PAGES.values()] + [
        (base + reverse("careers-share"), latest_job, "0.8"),
        (base + reverse("distributor"), None, "0.8"),
        (base + reverse("privacy-policy"), None, "0.3"),
        (base + reverse("terms"), None, "0.3"),
        (base + reverse("refund-policy"), None, "0.3"),
        (base + reverse("delivery-policy"), None, "0.3"),
    ] + [(base + reverse("job-share", args=[job_slug(j.title)]), j.posted_on, "0.7") for j in jobs]
    return HttpResponse(seo.sitemap_xml(s, entries), content_type="application/xml; charset=utf-8")


_favicon = {}


@require_http_methods(["GET", "HEAD"])
def favicon(request):
    """/favicon.ico — the logo Google shows next to the site in search results."""
    if "data" not in _favicon or settings.DEBUG:
        with open(finders.find("website/icons/favicon.ico"), "rb") as fh:
            _favicon["data"] = fh.read()
    resp = HttpResponse(_favicon["data"], content_type="image/x-icon")
    resp["Cache-Control"] = "public, max-age=604800"
    return resp


# Google Search Console "HTML file" ownership check. Keep the file name here for as long
# as the site should stay verified (removing it un-verifies the owner).
GOOGLE_VERIFICATION_FILES = {"google22182f43515e6d79.html"}


@require_http_methods(["GET", "HEAD"])
def google_verification(request, name):
    if name not in GOOGLE_VERIFICATION_FILES:
        raise Http404
    return HttpResponse("google-site-verification: %s" % name, content_type="text/html; charset=utf-8")


# ---------------------------------------------------------------------------
# Form APIs (called by the website with fetch + CSRF token)
# ---------------------------------------------------------------------------


def _text(post, key, maxlen):
    return (post.get(key) or "").strip()[:maxlen]


def _truthy(post, key):
    return (post.get(key) or "").strip().lower() in {"1", "true", "on", "yes"}


def _bad(errors, message="Please fix the highlighted fields above."):
    return JsonResponse({"ok": False, "errors": errors, "message": message}, status=400)


def _too_big(request):
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0) > MAX_REQUEST_BYTES
    except ValueError:
        return True


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@require_POST
def api_enquiry(request):
    from . import security

    if not security.throttle(request, "enquiry", 20):
        return security.too_many()
    p = request.POST
    name, phone = _text(p, "name", 80), _text(p, "phone", 16)
    email, location = _text(p, "email", 120), _text(p, "location", 120)
    source, plan = _text(p, "source", 60), _text(p, "plan", 120)
    er = {}
    if len(name) < 2:
        er["name"] = "Enter your name."
    if not valid_phone(phone):
        er["phone"] = "Enter a valid phone number with at least 10 digits."
    if email and not valid_email(email):
        er["email"] = "Check the email format, e.g. you@example.com."
    if not location:
        er["location"] = "Enter your city and area."
    if not _truthy(p, "agree"):
        er["agree"] = "Tick the box to let us contact you."
    if er:
        return _bad(er)
    if source not in catalog.ENQUIRY_SOURCES:
        source = ""
    obj = Enquiry.objects.create(
        name=name, phone=phone, email=email, location=location, source=source, preferred_plan=plan
    )
    return JsonResponse({"ok": True, "id": obj.pk})


def _referral_codes():
    """{'fme': [codes], 'distributor': [codes]} offered in the Subscription form (public codes only)."""
    return {"fme": _fme_codes(), "distributor": list(Distributor.objects.filter(is_active=True)
                                                     .order_by("number").values_list("code", flat=True))}


def _fme_codes():
    """Field Marketing Executives only: their staff-login codes, plus HR records of a Field Marketing post that
    have no staff login yet."""
    codes = _field_marketing_codes()
    try:
        from erp.models import StaffMember
        with_login = set(StaffMember.objects.filter(employee__isnull=False).values_list("employee_id", flat=True))
    except ImportError:  # pragma: no cover
        with_login = set()
    codes += [e.code for e in Employee.objects.filter(is_active=True, post__title__icontains="marketing")
              .exclude(pk__in=with_login).order_by("number")]
    return codes


def _subscription_amount(plan_key, cams, site=None):
    site = site or SiteSettings.load()
    base = catalog.plan_total(plan_key, cams, site.monthly_rate)
    return base, catalog.with_gst(base, site.gst_percent)


@require_POST
def api_upi_qr(request):
    """The UPI QR for a payment (amount worked out here). kind=new: planKey + cams; kind=renewal: sub (needs the
    renewal email code first)."""
    from . import security, upi

    if not security.throttle(request, "upi-qr", 60):
        return security.too_many()
    p = request.POST
    kind = p.get("kind", "new")
    if kind == "renewal":
        try:
            from erp.views_renewal import verified_subscription
        except ImportError:  # pragma: no cover
            raise Http404
        sub, why = verified_subscription(request, p.get("sub", ""))
        if sub is None:
            return _bad({"sub": why}, why)
        amount, note, extra = sub.renewal_amount["total"], "RedEye renewal %d" % sub.pk, {"sub": sub.pk}
    else:
        plan_key, cams = p.get("planKey", ""), p.get("cams", "")
        cams = int(cams) if cams.isdigit() else 0
        er = {}
        if plan_key not in catalog.PLANS:
            er["planKey"] = "Choose a payment plan."
        if not 1 <= cams <= 64:
            er["cams"] = "Enter the number of cameras (1–64)."
        if er:
            return _bad(er)
        amount = _subscription_amount(plan_key, cams)[1]
        note, extra = "RedEye subscription", {"planKey": plan_key, "cams": cams}
    try:
        qr = upi.issue(request, kind, amount, note, extra)
    except ValueError as e:
        return _bad({}, str(e))
    return JsonResponse({"ok": True, **qr})


CHEQUE_PAY, CASH_PAY = "Cheque", "Cash"
GATEWAY_PAY = "HDFC online"  # the subscription paid through HDFC SmartGateway
ASSET_PAY_TYPES = [CHEQUE_PAY, CASH_PAY]


@require_POST
def api_subscription(request):
    """New client: customer details → subscription payment (UPI QR) → asset payment (cheque / cash) → delivery →
    who brought the client (Field Marketing Executive / distributor / nobody)."""
    from . import security, upi
    from .models import REFERRAL_DISTRIBUTOR, REFERRAL_FME, REFERRAL_ONLINE

    if _too_big(request):
        return _bad({"file": "The upload is too large (max 5 MB)."}, "The upload is too large.")
    if not security.throttle(request, "subscription", 12):
        return security.too_many()
    p, files = request.POST, request.FILES
    today = timezone.localdate()
    site = SiteSettings.load()
    v = {k: _text(p, k, 200) for k in [
        "name", "phone", "email", "emergency", "addr1", "addr2", "landmark", "district", "pincode", "postOffice",
        "police", "fire", "property", "asset", "planKey", "cams", "payType", "payDate", "txn", "utr", "upiRef",
        "assetPayType", "assetPayDate", "chequeNo", "chequeBank", "referral", "exec", "delDate", "delTime", "payOrder",
    ]}
    er = {}
    if len(v["name"]) < 2:
        er["name"] = "Enter your full name."
    if not valid_phone(v["phone"]):
        er["phone"] = "Enter a valid phone number with at least 10 digits."
    if not valid_email(v["email"]):
        er["email"] = "Enter a valid email, e.g. you@example.com."
    if not valid_phone(v["emergency"]):
        er["emergency"] = "Enter a valid emergency number with at least 10 digits."
    elif digits(v["emergency"])[-10:] == digits(v["phone"])[-10:]:
        er["emergency"] = "Use a different number from your own phone."
    if not v["addr1"]:
        er["addr1"] = "Enter address line 1."
    if not re.fullmatch(r"[1-9]\d{5}", v["pincode"]):
        er["pincode"] = "Enter a valid 6-digit PIN code."
    for key, msg in [("landmark", "Enter a nearby landmark."), ("postOffice", "Enter your post office."),
                     ("police", "Enter your nearest police station."), ("fire", "Enter your nearest fire station.")]:
        if not v[key]:
            er[key] = msg
    if v["property"] not in catalog.PROPERTY_TYPES:
        er["property"] = "Choose the type of property."
    if not v["asset"]:
        v["asset"] = catalog.FORM_ASSET_TYPES[0]  # only one type is sold now
    if v["asset"] not in catalog.FORM_ASSET_TYPES:
        er["asset"] = "Choose the type of asset."
    if v["planKey"] not in catalog.PLANS:
        er["planKey"] = "Choose a payment plan."
    cams = int(v["cams"]) if v["cams"].isdigit() else 0
    if not 1 <= cams <= 64:
        er["cams"] = "Enter the number of cameras (1–64)."
    plan_amount, amount = _subscription_amount(v["planKey"], cams, site) if "planKey" not in er and "cams" not in er \
        else (0, 0)
    # the kit: a count for each item (the cameras follow the camera count)
    try:
        sent = json.loads(p.get("kit") or "{}")
        sent = sent if isinstance(sent, dict) else {}
    except ValueError:
        sent = {}
    kit = []
    for row in form_kit():
        raw = sent.get(row["item"])
        if row["fixed"]:
            qty = cams
        elif raw is None or raw == "":
            qty = kit_suggested(row, cams)
        else:
            qty = int(raw) if str(raw).isdigit() else -1
        if not 0 <= qty <= catalog.KIT_MAX_QTY:
            er["kit"] = "Enter a whole number from 0 to %d for %s." % (catalog.KIT_MAX_QTY, row["item"])
            continue
        kit.append({"item": row["item"], "unit": row["unit"], "qty": qty, "rate": row["rate"]})
    # subscription payment: online through HDFC (confirmed by the bank), else the UPI QR (paid today), or — while
    # neither is set up — how the client paid
    upi_ref, paid_online = "", None
    if gateway.enabled():
        pay_type, pay_date, online = GATEWAY_PAY, today, True
        paid_online = GatewayPayment.objects.filter(order_id=v["payOrder"][:24], kind=GatewayPayment.NEW_CLIENT).first()
        if paid_online is None or not gateway.owns(request, paid_online.order_id):
            er["payOrder"] = "Pay the subscription online first (HDFC Bank secure payment)."
            paid_online = None
        elif paid_online.status != GatewayPayment.PAID:
            er["payOrder"] = "Your online payment is not confirmed by the bank. Please pay again."
            paid_online = None
        elif paid_online.used:
            er["payOrder"] = "This payment was already used for a Subscription form."
            paid_online = None
        elif amount and paid_online.amount != amount:
            er["payOrder"] = ("You paid Rs. %s, but the plan and cameras now come to Rs. %s. Choose the plan and "
                              "cameras you paid for, or call us." % (paid_online.amount, amount))
            paid_online = None
        if paid_online is not None:
            pay_date = timezone.localdate(paid_online.paid_at) if paid_online.paid_at else today
        v["txn"] = ""
    elif site.upi_ready:
        pay_type, pay_date, online = "UPI", today, True
        if not _truthy(p, "paidUpi"):
            er["paidUpi"] = "Pay with the UPI QR, then tick 'I have paid via UPI'."
        elif amount:
            why = upi.check(request, "new", v["upiRef"], amount)
            if why:
                er["paidUpi"] = why
            upi_ref = v["upiRef"]
        if v["utr"] and not re.fullmatch(r"[A-Za-z0-9]{12,22}", v["utr"]):
            er["utr"] = "The UPI transaction ID (UTR) is 12 digits — check it, or leave it empty."
        v["txn"] = ""
    else:
        pay_type = v["payType"]
        if pay_type not in catalog.PAY_TYPES:
            er["payType"] = "Choose how you paid."
        pay_date = _parse_date(v["payDate"])
        if not pay_date:
            er["payDate"] = "Enter the payment date."
        elif pay_date > today:
            er["payDate"] = "The payment date cannot be in the future."
        online = pay_type in catalog.ONLINE_PAY_TYPES
        if online and len(v["txn"]) < 4:
            er["txn"] = "Enter the transaction number."
        if online and not re.fullmatch(r"[A-Za-z0-9]{12,22}", v["utr"]):
            er["utr"] = "Enter the UTR number (12–22 letters or digits)."
    proof = files.get("file")
    file_error = check_upload(proof, allow_pdf=True, allow_images=True)
    if gateway.enabled():
        proof = None  # paid online: HDFC confirmed it, no screenshot needed
    elif file_error:
        er["file"] = file_error if proof else "Upload the payment screenshot or receipt."
    # asset (equipment) cost: by cheque or in cash
    if v["assetPayType"] not in ASSET_PAY_TYPES:
        er["assetPayType"] = "Choose cheque or cash."
    asset_pay_date = _parse_date(v["assetPayDate"])
    if not asset_pay_date:
        er["assetPayDate"] = "Enter the asset payment date."
    elif asset_pay_date > today:
        er["assetPayDate"] = "The payment date cannot be in the future."
    cheque = v["assetPayType"] == CHEQUE_PAY
    if cheque and not re.fullmatch(r"\d{6}", v["chequeNo"]):
        er["chequeNo"] = "Enter the 6-digit cheque number."
    if cheque and len(v["chequeBank"]) < 2:
        er["chequeBank"] = "Enter the bank of the cheque."
    asset_proof = files.get("assetFile")
    asset_file_error = check_upload(asset_proof, allow_pdf=True, allow_images=True)
    if asset_file_error:
        er["assetFile"] = asset_file_error if asset_proof else (
            "Upload a photo of the cheque." if cheque else "Upload a photo of the cash receipt.")
    # who brought the client
    executive, distributor = None, None
    referral = v["referral"]
    codes = _referral_codes()
    if referral == REFERRAL_FME:
        if v["exec"] not in codes["fme"]:
            er["exec"] = "Choose the Field Marketing Executive's code from the list."
        else:
            executive = Employee.objects.filter(code=v["exec"], is_active=True).first()
    elif referral == REFERRAL_DISTRIBUTOR:
        distributor = Distributor.objects.filter(code=v["exec"], is_active=True).first()
        if distributor is None:
            er["exec"] = "Choose the distributor's code from the list."
    elif referral == REFERRAL_ONLINE:
        v["exec"] = catalog.NO_EXECUTIVE
    else:
        er["referral"] = "Tell us who helped you: a Field Marketing Executive, a distributor, or nobody."
    del_date = _parse_date(v["delDate"])
    if not del_date:
        er["delDate"] = "Choose a delivery date."
    elif pay_date and del_date < pay_date + timedelta(days=catalog.DELIVERY_GAP_DAYS):
        er["delDate"] = "Choose a date at least %d days after the payment date." % catalog.DELIVERY_GAP_DAYS
    if v["delTime"] not in catalog.DELIVERY_SLOTS:
        er["delTime"] = "Choose a delivery time."
    if er:
        return _bad(er)

    gst = site.gst_percent
    label, kind, _items = catalog.ASSET_TYPES[v["asset"]]
    install_fee = site.installation_fee
    asset_base = sum(r["qty"] * r["rate"] for r in kit) + install_fee  # kit + installation, before GST
    obj = Subscription(
        name=v["name"][:80], phone=v["phone"][:16], email=v["email"][:120],
        emergency_contact=v["emergency"][:16], address_line1=v["addr1"], address_line2=v["addr2"],
        landmark=v["landmark"][:120], district=v["district"][:60], pin_code=v["pincode"],
        post_office=v["postOffice"][:80], police_station=v["police"][:80], fire_station=v["fire"][:80],
        property_type=v["property"],
        asset_type=("%s (%s)" % (label, ", ".join(r["item"] for r in kit if r["qty"]) or kind))[:200],
        plan=catalog.PLANS[v["planKey"]]["name"], camera_count=cams, kit=kit, gst_percent=gst,
        amount_before_gst=plan_amount, amount=amount,
        payment_type=pay_type, payment_date=pay_date, upi_reference=upi_ref,
        transaction_number=v["txn"][:40] if online else "", utr_number=v["utr"].upper()[:22] if online else "",
        installation_fee=install_fee, asset_before_gst=asset_base, asset_amount=catalog.with_gst(asset_base, gst),
        asset_payment_type=v["assetPayType"], asset_payment_date=asset_pay_date,
        asset_cheque_number=v["chequeNo"] if cheque else "", asset_cheque_bank=v["chequeBank"][:80] if cheque else "",
        referral=referral, distributor=distributor,
        executive=executive, executive_code=v["exec"][:60], delivery_date=del_date, delivery_time=v["delTime"],
    )
    if paid_online is not None:
        obj.upi_reference = paid_online.order_id
        obj.transaction_number = paid_online.txn_id[:40]
        obj.utr_number = paid_online.bank_ref[:22]
    if proof:
        obj.payment_proof = proof
    obj.asset_payment_proof = asset_proof
    with transaction.atomic():
        if paid_online is not None:  # one form per payment, even if sent twice at the same moment
            locked = GatewayPayment.objects.select_for_update().get(pk=paid_online.pk)
            if locked.subscription_id:
                return _bad({"payOrder": "This payment was already used for a Subscription form."})
        obj.save()
        if paid_online is not None:
            locked.subscription = obj
            locked.save(update_fields=["subscription"])
    if upi_ref:
        upi.used(request, upi_ref)
    return JsonResponse({"ok": True, "id": obj.pk, "amount": obj.amount, "assetAmount": obj.asset_amount})


@require_POST
def api_apply(request):
    from . import security

    if _too_big(request):
        return _bad({"cv": "The upload is too large (max 5 MB)."}, "The upload is too large.")
    if not security.throttle(request, "apply", 10):
        return security.too_many()
    p, files = request.POST, request.FILES
    v = {k: _text(p, k, 200) for k in [
        "position", "name", "phone", "email", "exp", "expYears", "address", "district", "pincode", "postOffice",
        "police", "refName", "refPhone",
    ]}
    er = {}
    if len(v["name"]) < 2:
        er["name"] = "Enter your full name."
    if not valid_phone(v["phone"]):
        er["phone"] = "Enter a valid phone number with at least 10 digits."
    if not valid_email(v["email"]):
        er["email"] = "Enter a valid email, e.g. you@example.com."
    job = JobOpening.objects.filter(is_active=True, title=v["position"]).first()
    if not job:
        er["role"] = "Choose the position you are applying for."
    if v["exp"] not in dict(catalog.EXPERIENCE_CHOICES):
        er["exp"] = "Choose fresher or experienced."
    exp_years = None
    if v["exp"] == "Experienced":
        try:
            exp_years = Decimal(v["expYears"]).quantize(Decimal("0.1"))
        except (InvalidOperation, ValueError):
            exp_years = None
        if exp_years is None or not (Decimal("0") < exp_years <= Decimal("60")):
            er["expYears"] = "Enter your years of experience (e.g. 2 or 1.5)."
    if not v["address"]:
        er["address"] = "Enter your address."
    if v["pincode"] and not re.fullmatch(r"[1-9]\d{5}", v["pincode"]):
        er["pincode"] = "Enter a valid 6-digit PIN code."
    if not v["postOffice"]:
        er["postOffice"] = "Enter your post office."
    if not v["police"]:
        er["police"] = "Enter your police station."
    if v["refPhone"] and not valid_phone(v["refPhone"]):
        er["refPhone"] = "Enter a valid phone number, or leave it blank."
    cv = files.get("cv")
    cv_error = check_upload(cv, allow_pdf=True, allow_word=True)
    if cv_error:
        er["cv"] = cv_error if cv else "Upload your CV (PDF or Word, up to 5 MB)."
    if not _truthy(p, "clean"):
        er["clean"] = "Tick the declaration to continue."
    if er:
        return _bad(er)
    obj = JobApplication(
        job=job, position=job.title, name=v["name"][:80], phone=v["phone"][:16], email=v["email"][:120],
        experience=v["exp"], experience_years=exp_years, address=v["address"], district=v["district"][:60],
        pin_code=v["pincode"][:6], post_office=v["postOffice"][:80],
        police_station=v["police"][:80], reference_name=v["refName"][:80], reference_phone=v["refPhone"][:16],
        no_criminal_record=True, cv_original_name=(cv.name or "")[:200],
    )
    obj.cv = cv
    obj.save()
    return JsonResponse({"ok": True, "id": obj.pk})


@require_POST
def api_distributor(request):
    """Distributor page → Apply now form."""
    from . import security

    if _too_big(request):
        return _bad({"photo": "The upload is too large (max 5 MB per file)."}, "The upload is too large.")
    if not security.throttle(request, "distributor", 6):
        return security.too_many()
    if not DistributorProgram.load().enrollment_open:
        return _bad({}, "Distributor applications are closed at the moment. Please call us for details.")
    p, files = request.POST, request.FILES
    v = {k: _text(p, k, 300) for k in [
        "name", "age", "mobile", "whatsapp", "email", "address", "district", "psId", "psOther", "pincode", "area",
        "education", "occupation",
    ]}
    experience = (p.get("experience") or "").strip()[:1500]
    intro = (p.get("intro") or "").strip()[:1500]
    er = {}
    if len(v["name"]) < 2:
        er["name"] = "Enter your full name."
    age = int(v["age"]) if v["age"].isdigit() else 0
    if age < 18:
        er["age"] = "You must be 18 years or older." if v["age"] else "Enter your age."
    elif age > 99:
        er["age"] = "Enter a valid age."
    if not valid_phone(v["mobile"]):
        er["mobile"] = "Enter a valid mobile number with at least 10 digits."
    if not valid_phone(v["whatsapp"]):
        er["whatsapp"] = "Enter a valid WhatsApp number with at least 10 digits."
    if not valid_email(v["email"]):
        er["email"] = "Enter a valid email, e.g. you@example.com."
    if len(v["address"]) < 5:
        er["address"] = "Enter your current residential address."
    district = District.objects.filter(is_active=True, name=v["district"]).first()
    station_name, station_listed = "", True
    if not district:
        er["district"] = "Choose your district."
    elif v["psId"] == "other":
        station_name, station_listed = v["psOther"][:120], False
        if len(station_name) < 2:
            er["psOther"] = "Type the name of your police station."
    else:
        station = PoliceStation.objects.filter(
            pk=v["psId"] if v["psId"].isdigit() else 0, is_active=True, districts=district
        ).first()
        if station:
            station_name = station.name
        else:
            er["territory"] = "Choose your police station."
    if not re.fullmatch(r"7[0-4]\d{4}", v["pincode"]):
        er["pincode"] = "Enter a valid 6-digit West Bengal PIN code (starts with 70–74)."
    if len(v["area"]) < 2:
        er["area"] = "Enter your preferred distributor area."
    if v["education"] not in catalog.EDUCATION_LEVELS:
        er["education"] = "Choose your qualification (minimum: %s)." % catalog.MIN_EDUCATION
    if len(v["occupation"]) < 2:
        er["occupation"] = "Describe your current occupation or business."
    has_exp = (p.get("hasExperience") or "").strip().lower()
    if has_exp not in {"yes", "no"}:
        er["hasExperience"] = "Choose Yes or No."
    elif has_exp == "yes" and len(experience) < 5:
        er["experience"] = "Describe your sales or marketing experience."
    if has_exp == "no":
        experience = ""
    cv = files.get("cv")
    if cv:
        cv_error = check_upload(cv, allow_pdf=True, allow_word=True)
        if cv_error:
            er["cv"] = cv_error
    elif len(intro) < 20:
        er["intro"] = "Upload your CV, or write a brief introduction about yourself (at least 20 characters)."
    photo = files.get("photo")
    photo_error = check_upload(photo, allow_images=True)
    if photo_error:
        er["photo"] = photo_error if photo else "Upload a recent passport-size photo."
    if not _truthy(p, "consentInterview"):
        er["consentInterview"] = "Please agree to attend the meeting and training."
    if not _truthy(p, "consentTarget"):
        er["consentTarget"] = "Please agree to the monthly sales target."
    if er:
        return _bad(er)
    obj = DistributorApplication(
        name=v["name"][:80], age=age, mobile=v["mobile"][:16], whatsapp=v["whatsapp"][:16],
        email=v["email"][:120], address=v["address"], district=district.name, territory=station_name,
        police_station_listed=station_listed, pin_code=v["pincode"], area=v["area"][:120],
        education=v["education"], occupation=v["occupation"], has_experience=has_exp == "yes",
        experience=experience, intro=intro,
        cv_original_name=(cv.name if cv else "")[:200], consent_interview=True, consent_target=True,
    )
    if cv:
        obj.cv = cv
    obj.photo = photo
    obj.save()
    return JsonResponse({"ok": True, "id": obj.pk})


# ---------------------------------------------------------------------------
# File serving
# ---------------------------------------------------------------------------

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _resolve(root, path):
    root = Path(root).resolve()
    full = (root / path).resolve()
    if root != full and root not in full.parents:
        raise Http404("Not found")
    if not full.is_file():
        raise Http404("Not found")
    return full


def _file_iter(fh, length, chunk=64 * 1024):
    try:
        while length > 0:
            data = fh.read(min(chunk, length))
            if not data:
                break
            length -= len(data)
            yield data
    finally:
        fh.close()


def _send_file(request, full, cache_control, extra_headers=None, attachment=False, filename=None):
    """Serve a file with HTTP Range support (needed for video seeking / iPhone Safari)."""
    size = full.stat().st_size
    ctype = mimetypes.guess_type(full.name)[0] or "application/octet-stream"
    match = _RANGE_RE.match(request.headers.get("Range", "").strip())
    if match and (match.group(1) or match.group(2)):
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:
            start = max(0, size - int(last))
            end = size - 1
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = "bytes */%d" % size
            return resp
        fh = open(full, "rb")
        fh.seek(start)
        resp = StreamingHttpResponse(_file_iter(fh, end - start + 1), status=206, content_type=ctype)
        resp["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
        resp["Content-Length"] = str(end - start + 1)
    else:
        resp = FileResponse(open(full, "rb"), content_type=ctype, as_attachment=attachment,
                            filename=filename or full.name)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = cache_control
    for key, value in (extra_headers or {}).items():
        resp[key] = value
    return resp


@xframe_options_sameorigin  # the admin preview page embeds PDFs/videos from here
@require_http_methods(["GET", "HEAD"])
def serve_public_media(request, path):
    """Public uploads (sector photos, films, job PDFs). ?download=1 saves instead of showing."""
    full = _resolve(settings.MEDIA_ROOT, path)
    attachment = request.GET.get("download") == "1"
    return _send_file(request, full, "public, max-age=86400", attachment=attachment)


@staff_member_required
@xframe_options_sameorigin  # shown inside the admin preview page
@require_http_methods(["GET", "HEAD"])
def private_media(request, path):
    """
    CVs and payment proofs — only for logged-in staff (admin users).
    Images, PDFs and videos are shown in the browser; everything else (Word files)
    and any ?download=1 request is sent as a download with a readable file name.
    """
    full = _resolve(settings.PRIVATE_MEDIA_ROOT, path)
    rel = full.relative_to(Path(settings.PRIVATE_MEDIA_ROOT).resolve()).as_posix()
    if not can_open_private(request.user, rel):
        raise PermissionDenied("HR documents can only be opened by an administrator.")
    inline_ok = full.suffix.lower() in INLINE_EXTS
    attachment = request.GET.get("download") == "1" or not inline_ok
    headers = {"X-Content-Type-Options": "nosniff"}
    if not inline_ok or full.suffix.lower() != ".pdf":
        # an uploaded file can never run anything in the admin's browser (PDFs: Chrome's viewer needs no sandbox)
        headers["Content-Security-Policy"] = "sandbox"
    return _send_file(
        request, full, "private, no-store", extra_headers=headers, attachment=attachment,
        filename=download_name(rel, full, True) if attachment else None,
    )
