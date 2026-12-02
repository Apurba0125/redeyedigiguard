"""Search-engine optimisation: per-page title / description / canonical URL,
structured data (JSON-LD for Google), robots.txt and sitemap.xml.

The website is one React page. Search engines get real URLs for its sections:
    /                     home
    /services/            Our services (+ protection layers, how it works)
    /sectors/             Sectors we protect
    /plans/               Plans & pricing (+ service rules)
    /subscribe/           Online subscription form
    /contact/             Contact / site assessment
    /careers/             Careers (job list)
    /careers/<job-name>/  one job (Google for Jobs: JobPosting)
    /distributor/         Distributor programme
Each URL is served the same page with its own meta tags; app.js shows only that section (so each address has
its own content — Google can list them as separate pages / sitelinks)."""
import json
import re

from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import escape
from django.utils.text import slugify

LEVEL_TEXT = {"Both": "Freshers & experienced welcome", "Freshers": "Freshers welcome", "Experienced": "Experienced candidates"}

# Job type (Admin › Job openings) -> Google employmentType
EMPLOYMENT_TYPES = {
    "Full-Time": ["FULL_TIME"],
    "Full-Time / Contractual / Case-to-case contract": ["FULL_TIME", "CONTRACTOR"],
    "Part-Time": ["PART_TIME"],
    "Contract": ["CONTRACTOR"],
    "Internship": ["INTERN"],
    "Commission-Based": ["OTHER"],
}

SERVICE_TEXT = ("live remote CCTV monitoring from 11 PM to 6 AM with instant alerts for shops, "
                "jewellery stores, banks, offices, factories and homes")


def job_slug(title):
    """URL name of a job opening, e.g. "CCTV Technician / CCTV Fitter" -> "cctv-technician-cctv-fitter"."""
    return slugify(title)[:80].strip("-") or "job"


def base_url(s):
    return s.website_url.rstrip("/")


def absolute_static(s, path):
    return base_url(s) + static(path)


def script_json(data):
    """JSON that is safe inside <script> (same escaping as Django's json_script)."""
    raw = json.dumps(data, ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _clip(text, limit=160):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:—-") + "…"


def postal_address(s):
    full = " ".join([s.address_line1, s.address_line2, s.address_line3])
    pin = re.search(r"\b(7\d{5})\b", full)
    addr = {
        "@type": "PostalAddress",
        "streetAddress": ", ".join(x for x in [s.address_line1, s.address_line2] if x),
        "addressLocality": "Kolkata",
        "addressRegion": "West Bengal",
        "addressCountry": "IN",
    }
    if pin:
        addr["postalCode"] = pin.group(1)
    return addr


def _organization(s):
    base = base_url(s)
    return {
        "@type": "LocalBusiness",
        "@id": base + "/#organization",
        "name": s.legal_name,
        "alternateName": [s.brand_name, "RedEye DigiGuard"],
        "url": base + "/",
        "logo": {"@type": "ImageObject", "url": absolute_static(s, "website/icons/icon-512.png"), "width": 512, "height": 512},
        "image": absolute_static(s, "website/share/site-card.jpg"),
        "telephone": re.sub(r"[^\d+]", "", s.phone),
        "email": s.email,
        "address": postal_address(s),
        "areaServed": [{"@type": "City", "name": "Kolkata"}, {"@type": "State", "name": "West Bengal"}],
        "openingHours": "Mo-Su 23:00-06:00",
        "priceRange": "From ₹{:,} per camera per month".format(s.monthly_rate),
        "description": "Overnight remote CCTV monitoring: " + SERVICE_TEXT + ".",
    }


def _website(s):
    base = base_url(s)
    return {
        "@type": "WebSite",
        "@id": base + "/#website",
        "url": base + "/",
        "name": s.brand_name,
        "alternateName": ["RedEye DigiGuard", s.legal_name],
        "inLanguage": "en-IN",
        "publisher": {"@id": base + "/#organization"},
    }


def _breadcrumbs(s, trail):
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": url}
            for i, (name, url) in enumerate([("Home", base_url(s) + "/")] + trail, start=1)
        ],
    }


def job_description_html(s, job):
    rows = [
        ("Employment type", job.job_type),
        ("Department", job.department),
        ("Monthly salary", job.salary_text),
        ("Duty timing", job.duty_timing),
        ("Shift", job.shift),
        ("Freshers / experienced", LEVEL_TEXT.get(job.level, "")),
        ("Location", "Kolkata, West Bengal"),
    ]
    parts = ["<p><strong>%s</strong> at %s, Kolkata.</p>" % (escape(job.title), escape(s.legal_name))]
    if job.summary:
        parts.append("<p>%s</p>" % escape(job.summary))
    parts.append("<ul>%s</ul>" % "".join("<li>%s: %s</li>" % (escape(k), escape(v)) for k, v in rows if v))
    for heading, items in [("Responsibilities", job.responsibility_list), ("Required qualities", job.requirement_list)]:
        if items:
            parts.append("<p><strong>%s</strong></p><ul>%s</ul>" % (
                heading, "".join("<li>%s</li>" % escape(i) for i in items)))
    parts.append("<p>%s provides %s.</p>" % (escape(s.brand_name), escape(SERVICE_TEXT)))
    parts.append("<p>How to apply: fill in the short application form on our Careers page and upload your CV "
                 "(PDF or Word).</p>")
    return "".join(parts)


def job_posting(s, job, url):
    base = base_url(s)
    extra = {}
    if job.monthly_salary:
        extra["baseSalary"] = {
            "@type": "MonetaryAmount", "currency": "INR",
            "value": {"@type": "QuantitativeValue", "value": job.monthly_salary, "unitText": "MONTH"},
        }
    if job.duty_timing or job.shift:
        extra["workHours"] = " ".join(x for x in [job.duty_timing, "(%s)" % job.shift if job.shift else ""] if x)
    if job.responsibility_list:
        extra["responsibilities"] = "; ".join(job.responsibility_list)
    if job.requirement_list:
        extra["qualifications"] = "; ".join(job.requirement_list)
    return {
        **extra,
        "@type": "JobPosting",
        "title": job.title,
        "description": job_description_html(s, job),
        "datePosted": job.posted_on.isoformat(),
        "employmentType": EMPLOYMENT_TYPES.get(job.job_type, ["OTHER"]),
        "hiringOrganization": {
            "@type": "Organization",
            "@id": base + "/#organization",
            "name": s.legal_name,
            "sameAs": base + "/",
            "logo": absolute_static(s, "website/icons/icon-512.png"),
        },
        "jobLocation": {"@type": "Place", "address": postal_address(s)},
        "identifier": {"@type": "PropertyValue", "name": s.brand_name, "value": "JOB-%d" % job.pk},
        "directApply": True,
        "url": url,
    }


# the section pages: page -> (URL name, breadcrumb name)
SECTION_PAGES = {
    "services": ("services-page", "Our Services"),
    "sectors": ("sectors-page", "Sectors We Protect"),
    "plans": ("plans-page", "Plans & Pricing"),
    "subscribe": ("subscribe-page", "Subscribe Online"),
    "contact": ("contact-page", "Contact Us"),
}


def _section_text(s, page, sectors):
    """(title, description, heading) of a section page."""
    rate = "₹{:,}".format(s.monthly_rate)
    brand = s.brand_name
    if page == "services":
        return ("Overnight CCTV Monitoring Services in Kolkata | %s" % brand,
                "Trained observers watch your CCTV cameras live from 11 PM to 6 AM, spot threats early, record "
                "incidents and alert your contacts at once. See our protection layers and how it works.",
                "Overnight CCTV monitoring services")
    if page == "sectors":
        names = ", ".join(sectors[:6])
        return ("CCTV Monitoring for Shops, Banks, Jewellery & More | %s" % brand,
                "Overnight remote CCTV monitoring for every kind of property in Kolkata%s." % (
                    (": " + names) if names else ""),
                "Sectors we protect")
    if page == "plans":
        return ("CCTV Monitoring Plans & Prices | %s" % brand,
                "Overnight CCTV monitoring in Kolkata from %s per camera per month, 11 PM to 6 AM. Compare plans, "
                "see what is included and the service rules, then subscribe online." % rate,
                "Plans & pricing")
    if page == "subscribe":
        return ("Subscribe Online — Overnight CCTV Monitoring | %s" % brand,
                "Start overnight CCTV monitoring in Kolkata: fill in the online subscription form with your "
                "property, cameras, plan and payment details. Plans from %s per camera per month." % rate,
                "Subscribe online")
    return ("Contact Us — CCTV Monitoring in Kolkata | %s" % brand,
            "Call %s or email %s for a free site assessment and a quote for overnight CCTV monitoring in Kolkata." % (
                s.phone, s.email),
            "Contact us")


def page_meta(s, page, job=None, jobs=(), program=None, sectors=()):
    """Title, description, canonical URL, preview image, JSON-LD and a plain-text
    summary (shown to visitors without JavaScript) for one page."""
    base = base_url(s)
    careers_url = base + reverse("careers-share")
    graph = [_organization(s), _website(s)]
    image = "website/share/site-card.jpg"
    job_links = [(j["title"], j["share"]) for j in jobs]

    if page == "job":
        url = base + reverse("job-share", args=[job_slug(job.title)])
        level = LEVEL_TEXT.get(job.level, "")
        title = "%s Job in Kolkata | %s" % (job.title, s.brand_name)
        bits = [job.salary_text, job.job_type, job.shift and job.shift + (" (%s)" % job.duty_timing if job.duty_timing else ""),
                job.department, level]
        desc = " · ".join(b for b in bits if b) + "."
        if job.summary:
            desc += " " + job.summary.rstrip(".") + "."
        desc += " Apply online."
        image = "website/share/careers-card.jpg"
        graph += [job_posting(s, job, url),
                  _breadcrumbs(s, [("Careers", careers_url), (job.title, url)])]
        heading, intro = job.title, desc
    elif page == "careers":
        url = careers_url
        title = "Careers at %s | CCTV Monitoring Jobs in Kolkata" % s.brand_name
        names = ", ".join(t for t, _ in job_links[:3])
        desc = "Join %s in Kolkata. %sFreshers and experienced candidates welcome — apply online with your CV." % (
            s.brand_name, ("Open positions: %s. " % names) if names else "")
        image = "website/share/careers-card.jpg"
        graph.append(_breadcrumbs(s, [("Careers", url)]))
        heading, intro = "Careers at %s" % s.brand_name, desc
    elif page == "distributor":
        url = base + reverse("distributor")
        title = "Become a CCTV Monitoring Distributor in West Bengal | %s" % s.brand_name
        desc = ("No investment required. Become an Authorized Area Distributor of %s and earn ₹%s on every new "
                "subscription and ₹%s on every monthly renewal in your police-station area. Apply online.") % (
            s.brand_name, "{:,}".format(program.new_commission), "{:,}".format(program.renewal_commission))
        image = "website/share/distributor-card.jpg"
        graph.append(_breadcrumbs(s, [("Distributor programme", url)]))
        heading, intro = "Authorized Area Distributor Programme", desc
    elif page in SECTION_PAGES:
        url_name, crumb = SECTION_PAGES[page]
        url = base + reverse(url_name)
        title, desc, heading = _section_text(s, page, list(sectors))
        graph.append(_breadcrumbs(s, [(crumb, url)]))
        intro = desc
    else:
        url = base + "/"
        title = s.page_title
        desc = s.meta_description
        heading = "%s — Overnight Remote CCTV Monitoring in Kolkata" % s.brand_name
        intro = "%s provides %s. Plans from ₹%s per camera per month." % (
            s.brand_name, SERVICE_TEXT, "{:,}".format(s.monthly_rate))

    return {
        "page": page,
        "title": title,
        "description": _clip(desc),
        "canonical": url,
        "image": absolute_static(s, image),
        "json_ld": script_json({"@context": "https://schema.org", "@graph": graph}),
        "heading": heading,
        "intro": intro,
        "jobs": job_links,
        "careers_url": careers_url,
        "distributor_url": base + reverse("distributor"),
        "section_links": [(crumb, base + reverse(name)) for name, crumb in SECTION_PAGES.values()],
    }


def robots_txt(s, private_prefix):
    return "\n".join([
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /api/",
        "Disallow: /erp/",
        "Disallow: /offer/",
        "Disallow: /vendor-proposal/",
        "Disallow: /client/",
        "Disallow: /live/",
        "Disallow: /%s/" % private_prefix.strip("/"),
        "",
        "Sitemap: %s/sitemap.xml" % base_url(s),
        "",
    ])


def sitemap_xml(s, entries):
    """entries: [(absolute url, date or None, priority)]"""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lastmod, priority in entries:
        out.append("  <url><loc>%s</loc>%s<priority>%s</priority></url>" % (
            escape(loc), "<lastmod>%s</lastmod>" % lastmod.isoformat() if lastmod else "", priority))
    out.append("</urlset>")
    return "\n".join(out) + "\n"
