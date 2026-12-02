"""Checks for files uploaded by website visitors."""
import os
import re

from django.conf import settings
from PIL import Image

PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
WORD_EXTS = {".doc", ".docx"}

PHONE_DIGITS = re.compile(r"\D")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def digits(value):
    return PHONE_DIGITS.sub("", value or "")


def valid_phone(value):
    n = len(digits(value))
    return 10 <= n <= 13


def valid_email(value):
    return bool(EMAIL_RE.match((value or "").strip()))


def _looks_like_pdf(head):
    return head.startswith(b"%PDF")


def _looks_like_word(ext, head):
    if ext == ".doc":
        return head.startswith(b"\xd0\xcf\x11\xe0")  # OLE2 compound file
    return head.startswith(b"PK\x03\x04")  # .docx is a zip container


def _is_image(upload):
    try:
        upload.seek(0)
        with Image.open(upload) as img:
            img.verify()
            ok = img.format in {"JPEG", "PNG", "WEBP"}
    except Exception:
        ok = False
    upload.seek(0)
    return ok


def check_upload(upload, allow_pdf=False, allow_images=False, allow_word=False):
    """
    Return an error message, or None if the file is acceptable.
    Checks extension, size (UPLOAD_MAX_BYTES) and the real file content.
    """
    if upload is None:
        return "Choose a file to upload."
    ext = os.path.splitext(upload.name or "")[1].lower()
    allowed = set()
    if allow_pdf:
        allowed |= PDF_EXTS
    if allow_images:
        allowed |= IMAGE_EXTS
    if allow_word:
        allowed |= WORD_EXTS
    if ext not in allowed:
        return "This file type is not allowed."
    if upload.size > settings.UPLOAD_MAX_BYTES:
        return "The file must be %d MB or smaller." % (settings.UPLOAD_MAX_BYTES // (1024 * 1024))
    if upload.size == 0:
        return "The file is empty."
    upload.seek(0)
    head = upload.read(8)
    upload.seek(0)
    if ext in PDF_EXTS:
        ok = _looks_like_pdf(head)
    elif ext in WORD_EXTS:
        ok = _looks_like_word(ext, head)
    else:
        ok = _is_image(upload)
    if not ok:
        return "The file looks damaged or is not really a %s file." % ext.lstrip(".").upper()
    return None


# ---------------------------------------------------------------------------
# Indian identity numbers (HR Section)
# ---------------------------------------------------------------------------
_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_ok(number):
    check = 0
    for i, ch in enumerate(reversed(number)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][int(ch)]]
    return check == 0


def clean_aadhaar(value):
    """Return the 12-digit Aadhaar number, or raise ValueError with a message."""
    n = digits(value)
    if len(n) != 12 or n[0] in "01":
        raise ValueError("Enter the 12-digit Aadhaar number.")
    if not verhoeff_ok(n):
        raise ValueError("This Aadhaar number is not valid — please check the digits.")
    return n


def clean_pan(value):
    v = re.sub(r"\s", "", value or "").upper()
    if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", v):
        raise ValueError("Enter a valid PAN, e.g. ABCDE1234F.")
    return v


_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14):
    """The 15th (check) character of a GSTIN, from the first 14 (GSTN's mod-36 rule)."""
    total = 0
    for i, ch in enumerate(first14):
        product = _GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def clean_gstin(value, pan=""):
    """Return the 15-character GSTIN, or raise ValueError with a message. If `pan` is given, the GSTIN must
    contain that PAN (characters 3–12)."""
    v = re.sub(r"[\s-]", "", value or "").upper()
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", v) or not 1 <= int(v[:2]) <= 38:
        raise ValueError("Enter a valid 15-character GST number, e.g. 19ABCDE1234F1ZX.")
    if gstin_check_char(v[:14]) != v[14]:
        raise ValueError("This GST number is not valid — please check the characters.")
    if pan and v[2:12] != pan:
        raise ValueError("The GST number must contain the vendor's PAN (%s)." % pan)
    return v


def clean_voter(value):
    v = re.sub(r"\s", "", value or "").upper()
    if not re.fullmatch(r"[A-Z0-9/]{8,20}", v) or not re.search(r"\d", v):
        raise ValueError("Enter a valid voter card (EPIC) number, e.g. ABC1234567.")
    return v


def clean_passport(value):
    v = re.sub(r"\s", "", value or "").upper()
    if not re.fullmatch(r"[A-Z][0-9]{7}", v):
        raise ValueError("Enter a valid Indian passport number, e.g. A1234567.")
    return v


def valid_wb_pin(value):
    return bool(re.fullmatch(r"7[0-4]\d{4}", value or ""))


def mask_aadhaar(value):
    n = digits(value)
    return ("XXXX XXXX " + n[-4:]) if len(n) == 12 else ""
