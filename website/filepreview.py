"""
Admin file preview: every file link in the admin opens this page in a new tab.
The page shows the file (image / PDF / video / Word text) with a Download button,
so nothing downloads straight away.
"""
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlencode
from xml.etree import ElementTree

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXTS = {".mp4", ".webm"}
INLINE_EXTS = IMAGE_EXTS | VIDEO_EXTS | {".pdf"}  # types a browser can show safely
DOCX_TEXT_LIMIT = 60_000  # characters shown in the Word preview
DOCX_XML_LIMIT = 15 * 1024 * 1024  # refuse to unpack anything bigger (zip bombs)
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def preview_url(field):
    """Admin preview page URL for a FileField value ('' if empty)."""
    if not field:
        return ""
    return reverse("file-preview") + "?" + urlencode({"f": field.url})


def _roots():
    return [
        (settings.PRIVATE_MEDIA_URL, Path(settings.PRIVATE_MEDIA_ROOT), True),
        (settings.MEDIA_URL, Path(settings.MEDIA_ROOT), False),
    ]


def locate(url):
    """Map a /media/... or /private-media/... URL to (relative path, full path, is_private) or raise 404."""
    for prefix, root, private in _roots():
        if url.startswith(prefix):
            rel = unquote(url[len(prefix):])
            root = root.resolve()
            full = (root / rel).resolve()
            if (root == full or root in full.parents) and full.is_file():
                return rel.replace("\\", "/"), full, private
            break
    raise Http404("File not found")


HR_PREFIX = "hr/"
HR_FIELDS = {
    "photo": "photo", "education_document": "education", "pan_document": "pan", "voter_document": "voter-card",
    "aadhaar_document": "aadhaar", "passport_document": "passport", "police_verification_document": "police-verification",
}


def hr_section_allowed(user):
    """HR Section (employee records + identity documents): Super Admin, and ERP HR logins."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    if user.is_superuser:
        return True
    try:
        from erp.access import can
    except ImportError:  # pragma: no cover - ERP app not installed
        return False
    return bool(user.is_staff and can(user, "manage_hr_records"))


def can_open_private(user, rel):
    """HR documents (personal identity papers): Super Admin + ERP HR; other private files for staff."""
    if rel.startswith(HR_PREFIX):
        return hr_section_allowed(user)
    if rel.startswith("erp/"):  # ERP visit / installation photos open through the staff portal only
        return bool(user and user.is_active and user.is_superuser)
    return bool(user and user.is_active and user.is_staff and not _is_hr_only(user))


def _is_hr_only(user):
    """An ERP HR login is admin staff only for the HR Section; it must not open CVs or payment proofs."""
    if user.is_superuser:
        return False
    return getattr(user, "staff", None) is not None if hasattr(user, "staff") else False


def _safe_filename(name):
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip(" .")
    return name or "file"


def describe(rel, full, private):
    """Friendly name + which record the file belongs to."""
    from .models import (
        BrandFilm, DistributorApplication, DistributorProgram, JobApplication, JobOpening, Sector, Subscription,
    )

    ext = full.suffix.lower()
    info = {"name": full.name, "title": full.name, "owner": "", "owner_url": ""}

    def owner(obj, label):
        meta = obj._meta
        info["owner"] = label
        info["owner_url"] = reverse("admin:%s_%s_change" % (meta.app_label, meta.model_name), args=[obj.pk])

    if private and rel.startswith(HR_PREFIX):
        from django.db.models import Q

        from .models import Employee

        query = Q()
        for field in HR_FIELDS:
            query |= Q(**{field: rel})
        emp = Employee.objects.filter(query).first()
        if emp:
            kind = next(label for field, label in HR_FIELDS.items() if getattr(emp, field).name == rel)
            info["name"] = _safe_filename("%s-%s%s" % (emp.code or "employee", kind, ext))
            info["title"] = "HR %s — %s" % (kind.replace("-", " "), emp.full_name)
            owner(emp, "HR record: %s (%s)" % (emp.full_name, emp.code))
        return info
    if private:
        app = JobApplication.objects.filter(cv=rel).first()
        if app:
            info["name"] = _safe_filename(app.cv_original_name or "CV-%s%s" % (app.name, ext))
            info["title"] = "CV — %s" % app.name
            owner(app, "Job application: %s (%s)" % (app.name, app.position))
            return info
        sub = Subscription.objects.filter(payment_proof=rel).first()
        if sub:
            info["name"] = _safe_filename("subscription-%d-payment-proof%s" % (sub.pk, ext))
            info["title"] = "Subscription payment proof — %s" % sub.name
            owner(sub, "Subscription #%d: %s" % (sub.pk, sub.name))
            return info
        sub = Subscription.objects.filter(asset_payment_proof=rel).first()
        if sub:
            info["name"] = _safe_filename("subscription-%d-asset-payment-proof%s" % (sub.pk, ext))
            info["title"] = "Asset payment proof — %s" % sub.name
            owner(sub, "Subscription #%d: %s" % (sub.pk, sub.name))
            return info
        dist = DistributorApplication.objects.filter(cv=rel).first()
        if dist:
            info["name"] = _safe_filename(dist.cv_original_name or "distributor-%d-cv%s" % (dist.pk, ext))
            info["title"] = "Distributor CV — %s" % dist.name
            owner(dist, "Distributor application: %s (%s)" % (dist.name, dist.territory))
            return info
        dist = DistributorApplication.objects.filter(photo=rel).first()
        if dist:
            info["name"] = _safe_filename("distributor-%d-photo-%s%s" % (dist.pk, dist.name, ext))
            info["title"] = "Distributor photo — %s" % dist.name
            owner(dist, "Distributor application: %s (%s)" % (dist.name, dist.territory))
            return info
        return info

    for model, field, label in [
        (Sector, "image", "Sector: %s"),
        (BrandFilm, "video", "Brand film: %s"),
        (BrandFilm, "poster", "Brand film poster: %s"),
        (JobOpening, "description_pdf", "Job opening: %s"),
        (DistributorProgram, "brochure_english", "Distributor brochure (English)%.0s"),
        (DistributorProgram, "brochure_bengali", "Distributor brochure (বাংলা)%.0s"),
    ]:
        obj = model.objects.filter(**{field: rel}).first()
        if obj:
            info["title"] = label % obj
            owner(obj, label % obj)
            break
    return info


def download_name(rel, full, private):
    return describe(rel, full, private)["name"]


def docx_text(full):
    """Plain text of a .docx file (paragraphs), or None if it cannot be read."""
    try:
        with zipfile.ZipFile(full) as zf:
            item = zf.getinfo("word/document.xml")
            if item.file_size > DOCX_XML_LIMIT:
                return None
            root = ElementTree.fromstring(zf.read(item))
    except Exception:
        return None
    lines = []
    for para in root.iter(W_NS + "p"):
        parts = []
        for node in para.iter():
            if node.tag == W_NS + "t" and node.text:
                parts.append(node.text)
            elif node.tag == W_NS + "tab":
                parts.append("\t")
            elif node.tag in (W_NS + "br", W_NS + "cr"):
                parts.append("\n")
        lines.append("".join(parts))
    text = "\n".join(lines).strip()
    if len(text) > DOCX_TEXT_LIMIT:
        text = text[:DOCX_TEXT_LIMIT] + "\n\n… (preview shortened — download the file to see everything)"
    return text


def _size(n):
    for unit in ["bytes", "KB", "MB", "GB"]:
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0


@staff_member_required
def file_preview(request):
    url = request.GET.get("f", "")
    rel, full, private = locate(url)
    if private and not can_open_private(request.user, rel):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("HR documents can only be opened by an administrator.")
    ext = full.suffix.lower()
    info = describe(rel, full, private)
    if ext in IMAGE_EXTS:
        kind = "image"
    elif ext == ".pdf":
        kind = "pdf"
    elif ext in VIDEO_EXTS:
        kind = "video"
    elif ext == ".docx":
        kind = "docx"
    else:
        kind = "none"
    stat = full.stat()
    context = {
        "title": info["title"],
        "info": info,
        "kind": kind,
        "file_url": url,
        "download_url": url + ("&" if "?" in url else "?") + "download=1",
        "ext": ext.lstrip(".").upper() or "FILE",
        "size": _size(stat.st_size),
        "modified": timezone.localtime(datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)),
        "private": private,
        "docx_text": docx_text(full) if kind == "docx" else None,
        # admin template context
        "site_header": "RedEye Digi Guard — Admin",
        "site_title": "RedEye Digi Guard Admin",
        "has_permission": True,
        "is_popup": False,
        "is_nav_sidebar_enabled": False,
    }
    response = render(request, "admin/website/file_preview.html", context)
    response["Cache-Control"] = "private, no-store"
    return response
