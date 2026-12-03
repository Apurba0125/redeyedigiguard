"""Creating staff logins, passwords, login throttling and visit photos."""
import hashlib
import hmac
import secrets
import io

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import transaction
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import StaffMember, normalize_mobile

PHOTO_MAX_BYTES = 12 * 1024 * 1024  # phones send big photos; the browser shrinks them first
PHOTO_MAX_SIDE = 1600

LOGIN_FAIL_LIMIT = 5
LOGIN_LOCK_SECONDS = 15 * 60


_FIRST_PW_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"


def new_first_password():
    """A random one-time first password (e.g. Rd-k7Qm-4xZp-9Twa), shown once to whoever made or reset the login.
    Every login gets its own; the person must choose their own password at the first login."""
    part = lambda: "".join(secrets.choice(_FIRST_PW_CHARS) for _ in range(4))  # noqa: E731
    return "Rd-%s-%s-%s" % (part(), part(), part())


def default_password():
    """The default first password (ERP_DEFAULT_PASSWORD in the server's .env — never written in the code)."""
    return getattr(settings, "ERP_DEFAULT_PASSWORD", "") or ""


def first_password():
    """The first password of a new or reset login (staff and clients): the default one, emailed to the person with
    their user ID (mobile number). They must choose their own at the first login. Without a default in .env, a
    random one-time password."""
    return default_password() or new_first_password()


def is_default_password(raw):
    """True for the default first password (nobody may keep it as their own)."""
    old = default_password()
    return bool(old) and hmac.compare_digest(str(raw or "").encode(), old.encode())


def attach_new_user(member):
    """Creates the login (Django user) for a not-yet-saved, validated StaffMember: default password,
    no admin-panel access. The caller saves the member afterwards (inside the same transaction)."""
    User = get_user_model()
    user = User(username="staff-" + member.mobile, first_name=member.first_name[:150],
                last_name=" ".join(member.full_name.split()[1:])[:150], email=member.email,
                is_staff=False, is_superuser=False, is_active=True)
    raw = first_password()
    user.set_password(raw)
    user.save()
    member.user = user
    member.must_change_password = True
    member.first_password = raw  # emailed to them by the caller (logins.email_first_login)
    return user


def sync_user(member):
    """Keeps the login's name, email and username in step after the staff record is edited."""
    u = member.user
    u.first_name = member.first_name[:150]
    u.last_name = " ".join(member.full_name.split()[1:])[:150]
    u.email = member.email
    u.username = "staff-" + member.mobile
    u.save(update_fields=["first_name", "last_name", "email", "username"])


@transaction.atomic
def create_staff(*, full_name, mobile, role, email="", employee=None, created_by=None):
    """Creates the Django user + staff login with the default password (must be changed at first login)."""
    member = StaffMember(full_name=full_name.strip(), mobile=mobile, role=role, email=(email or "").strip(),
                         employee=employee, created_by=created_by)
    member.full_clean(exclude=["user"])
    attach_new_user(member)
    member.save()
    return member


HR_ADMIN_GROUP = "ERP: HR Section (admin panel)"
# what the HR Section's form needs to look up (police-station search, districts, posts)
HR_ADMIN_VIEW_PERMS = ["view_district", "view_policestation", "view_jobopening"]


def _hr_admin_group():
    from django.contrib.auth.models import Group, Permission

    group, _ = Group.objects.get_or_create(name=HR_ADMIN_GROUP)
    perms = Permission.objects.filter(content_type__app_label="website", codename__in=HR_ADMIN_VIEW_PERMS)
    if group.permissions.count() != perms.count():
        group.permissions.set(perms)
    return group


def sync_admin_access(member):
    """A role with 'manage_hr_records' gets into the admin panel — only the HR Section shows for it
    (website/admin.py). Everyone else stays out. Never touches Super Admin accounts."""
    user = member.user
    if user.is_superuser:
        return
    needs = bool(user.is_active and member.role.has("manage_hr_records"))
    if user.is_staff != needs:
        user.is_staff = needs
        user.save(update_fields=["is_staff"])
    group = _hr_admin_group()
    if needs:
        user.groups.add(group)
    else:
        user.groups.remove(group)


def reset_password(member):
    """Back to the first password (returned); the person sets their own at the next login."""
    raw = first_password()
    member.user.set_password(raw)
    member.user.save(update_fields=["password"])
    StaffMember.objects.filter(pk=member.pk).update(must_change_password=True)
    member.must_change_password = True
    return raw


def set_new_password(member, raw):
    member.user.set_password(raw)
    member.user.save(update_fields=["password"])
    StaffMember.objects.filter(pk=member.pk).update(must_change_password=False)
    member.must_change_password = False


# ---- login throttling (shared file cache, works across all server processes) ----

def _keys(identifier, ip):
    # the same number typed differently ("98300 00003", "+91 9830000003") counts as one
    ident = normalize_mobile(identifier) or (identifier or "").strip().lower()
    ident = hashlib.sha256(ident.encode()).hexdigest()[:24]
    return ["erp-login-fail:id:" + ident, "erp-login-fail:ip:" + (ip or "?")]


def login_locked(identifier, ip):
    id_key, ip_key = _keys(identifier, ip)
    return (cache.get(id_key, 0) >= LOGIN_FAIL_LIMIT) or (cache.get(ip_key, 0) >= LOGIN_FAIL_LIMIT * 4)


def login_failed(identifier, ip):
    # cache.set (not incr): incr would keep the cache's default 5-minute expiry instead of the lock time
    for key in _keys(identifier, ip):
        cache.set(key, cache.get(key, 0) + 1, LOGIN_LOCK_SECONDS)


def login_succeeded(identifier, ip):
    cache.delete(_keys(identifier, ip)[0])


def find_member_by_mobile(identifier):
    mobile = normalize_mobile(identifier)
    if not mobile:
        return None
    return StaffMember.objects.select_related("user", "role").filter(mobile=mobile).first()


# ---- visit photos ----

class PhotoError(ValueError):
    pass


def process_photo(upload):
    """Checks the upload really is a photo, turns it upright, shrinks it and saves it as JPEG
    without location/camera data. Returns a ContentFile."""
    if upload is None:
        raise PhotoError("Take a photo of the shop / property.")
    if upload.size > PHOTO_MAX_BYTES:
        raise PhotoError("The photo is too large (max 12 MB).")
    if upload.size == 0:
        raise PhotoError("The photo is empty. Please take it again.")
    try:
        upload.seek(0)
        with Image.open(upload) as probe:
            probe.verify()
        upload.seek(0)
        with Image.open(upload) as img:
            if img.format not in {"JPEG", "PNG", "WEBP", "HEIF", "MPO"}:
                raise PhotoError("Use a JPG or PNG photo.")
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            img.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=82, optimize=True)
    except PhotoError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise PhotoError("This file is not a readable photo. Please take the photo again.")
    return ContentFile(out.getvalue(), name="visit.jpg")
