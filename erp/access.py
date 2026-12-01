"""Who may do what in the staff portal. Every view checks through these helpers."""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .models import CAPABILITY_KEYS


def staff_of(user):
    """The StaffMember of a user, or None (Super Admins usually have none)."""
    if not (user and user.is_authenticated):
        return None
    try:
        return user.staff
    except Exception:
        return None


def is_super_admin(user):
    return bool(user and user.is_authenticated and user.is_active and user.is_superuser)


def can(user, capability):
    """Super Admin: everything. Staff: only the capabilities of their (active) role."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    if user.is_superuser:
        return True
    member = staff_of(user)
    return bool(member and member.role.has(capability))


def capabilities(user):
    return {c for c in CAPABILITY_KEYS if can(user, c)}


def portal_user(user):
    """May this user open the portal at all?"""
    return bool(user and user.is_authenticated and user.is_active and (user.is_superuser or staff_of(user)))


def portal_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("%s?next=%s" % ("/erp/login/", request.get_full_path()))
        if not portal_user(request.user):
            # e.g. this browser is signed in to the client portal (one login per browser): explain, and offer the
            # staff login instead of a bare "403 Forbidden"
            if request.method == "GET" and request.user.is_active:
                from urllib.parse import urlencode
                return redirect("/erp/login/?" + urlencode({"other": "1", "next": request.get_full_path()}))
            raise PermissionDenied("This account has no staff portal access.")
        return view(request, *args, **kwargs)
    return wrapper


def require(capability):
    def deco(view):
        @wraps(view)
        @portal_login_required
        def wrapper(request, *args, **kwargs):
            if not can(request.user, capability):
                raise PermissionDenied("Your role cannot open this page.")
            return view(request, *args, **kwargs)
        return wrapper
    return deco


def super_admin_only(view):
    @wraps(view)
    @portal_login_required
    def wrapper(request, *args, **kwargs):
        if not is_super_admin(request.user):
            raise PermissionDenied("Only the Super Admin can open this page.")
        return view(request, *args, **kwargs)
    return wrapper


def assignable_roles(user):
    """Roles this user may give when creating or editing a staff login."""
    from .models import Role

    if is_super_admin(user):
        return Role.objects.filter(is_active=True)
    if can(user, "manage_staff"):
        return Role.objects.filter(is_active=True, hr_can_assign=True)
    return Role.objects.none()


CLIENT_CAPS = ("approve_payments", "manage_clients", "view_clients", "upload_installation")


def sees_all_clients(user):
    return any(can(user, c) for c in CLIENT_CAPS)


def can_open_clients(user):
    return sees_all_clients(user) or any(can(user, c) for c in ("submit_visit", "install_jobs", "observe_cameras"))


def client_jobs_for(user):
    """Client jobs this user may see: everyone's for office roles, only their own for field roles."""
    from django.db.models import Q

    from .models import ClientJob

    qs = ClientJob.objects.select_related("subscription", "executive", "fitter", "vendor")
    if is_super_admin(user) or can(user, "approve_payments") or can(user, "manage_clients"):
        return qs  # Accounts and Manager: every client from the first step
    if sees_all_clients(user):
        # Technical Head / System Admin: their work starts when the Manager sends the job to them
        return qs.exclude(status__in=[ClientJob.NEW, ClientJob.REJECTED, ClientJob.APPROVED])
    member = staff_of(user)
    if member is None:
        return qs.none()
    q = Q(pk__in=[])
    if can(user, "submit_visit"):
        q |= Q(executive=member)
    if can(user, "install_jobs"):
        q |= Q(fitter=member)
    if can(user, "observe_cameras"):
        q |= Q(assignments__observer=member)
    return qs.filter(q).distinct()


def sees_sales(user):
    """Sales by executive (all executives): Accounts, Manager, Super Admin. An executive sees only their own."""
    return is_super_admin(user) or can(user, "approve_payments") or can(user, "manage_clients") \
        or can(user, "view_all_visits")


def sees_payments(user):
    """Payment amounts, UTR numbers and proof files: Accounts, Manager, Super Admin."""
    return can(user, "approve_payments") or can(user, "manage_clients")


def can_manage_member(user, member):
    """HR may only touch logins of roles HR can assign (never other HR / Manager logins)."""
    if is_super_admin(user):
        return not member.user.is_superuser or member.user_id == user.pk
    return can(user, "manage_staff") and member.role.hr_can_assign and member.user_id != user.pk
