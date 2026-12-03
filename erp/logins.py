"""
Login control (Super Admin only), for staff logins and client portal logins:
- reset the password: a new random one-time first password is shown once to the Super Admin; the person must set
  their own at the next login. After that first change nobody can change it again except by this reset;
- block / unblock the login (cannot log in; the account, its work and its data stay);
- deactivate / activate the account (staff: left the company — code reserved; client: service ended).
"""
from django.contrib.sessions.models import Session
from django.utils import timezone

from . import client_portal as CP, services
from .models import ClientAccount, StaffMember


def _end_sessions(user):
    """Logs the person out everywhere (their open sessions)."""
    uid = str(user.pk)
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        try:
            if s.get_decoded().get("_auth_user_id") == uid:
                s.delete()
        except Exception:
            continue


def reset_password(obj, user=None):
    """Back to the first password, signed out everywhere, and the login details emailed.
    Returns (password, the email it went to — "" if none)."""
    raw = services.reset_password(obj) if isinstance(obj, StaffMember) else CP.reset_password(obj)
    _end_sessions(obj.user)
    return raw, email_first_login(obj, raw, user)


def email_first_login(obj, raw, user=None):
    """Emails a staff member or a client their user ID (mobile number) and first password; they must choose their
    own at the first login. The email log never keeps the password. Returns the address ("" if none)."""
    from django.conf import settings
    from django.urls import reverse

    from .mailer import send_logged

    staff = isinstance(obj, StaffMember)
    # a client: the account's email (from the Accounts-approved form; only the Super Admin can change it)
    to = (obj.email if staff else (obj.email or CP.reset_email(obj)) or "").strip()
    if not to:
        return ""
    send_logged(to, "other", "Your RedEye Digi Guard %s login" % ("staff portal" if staff else "client portal"),
                "first_login", {"name": obj.full_name if staff else obj.name, "mobile": obj.mobile, "password": raw,
                                "staff": staff,
                                "link": settings.SITE_URL + reverse("erp:login" if staff else "client_login")},
                user, redact=True)
    return to


def block(obj, reason=""):
    obj.login_blocked, obj.blocked_reason, obj.blocked_at = True, (reason or "").strip()[:200], timezone.now()
    type(obj).objects.filter(pk=obj.pk).update(login_blocked=True, blocked_reason=obj.blocked_reason,
                                               blocked_at=obj.blocked_at)
    _end_sessions(obj.user)
    from .live import forget_passes
    forget_passes()  # a blocked client stops watching the live stream at once


def unblock(obj):
    obj.login_blocked, obj.blocked_reason, obj.blocked_at = False, "", None
    type(obj).objects.filter(pk=obj.pk).update(login_blocked=False, blocked_reason="", blocked_at=None)


def set_active(obj, active):
    """Saved normally so the signals run (admin-panel access for HR, a returning observer takes waiting clients)."""
    user = obj.user
    user.is_active = active
    user.save(update_fields=["is_active"])
    if not active:
        _end_sessions(user)
        from .live import forget_passes
        forget_passes()


def blocked_user(user):
    """True if this signed-in user's login is blocked (checked on every request by the middleware)."""
    member = getattr(user, "staff", None) if hasattr(user, "staff") else None
    if member is not None and member.login_blocked:
        return True
    try:
        return bool(user.client_account.login_blocked)
    except ClientAccount.DoesNotExist:
        return False
    except AttributeError:
        return False


def state(obj):
    if not obj.user.is_active:
        return ("Deactivated", "red")
    if obj.login_blocked:
        return ("Blocked", "amber")
    if obj.must_change_password:
        return ("First password — not changed yet", "blue")
    return ("Active", "green")
