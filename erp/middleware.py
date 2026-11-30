from django.contrib.auth import logout
from django.shortcuts import redirect

ALLOWED_WHILE_CHANGING = ("/erp/password/", "/erp/logout/", "/static/", "/favicon.ico")
# Before checking in (and after checking out) staff can VIEW their pages but not change anything: every
# GET works, every POST is refused — except these (check in / out, password, logout, marking notifications read).
# Live stream: stopping it is a safety switch, and watching the picture changes nothing — both always work.
ALLOWED_WITHOUT_CHECK_IN = ("/erp/attendance/", "/erp/password/", "/erp/logout/", "/erp/login/",
                            "/erp/notifications/", "/erp/live/stop/", "/erp/live/watch/", "/static/", "/favicon.ico")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


class ForcePasswordChangeMiddleware:
    """A staff login still on the default password can only open the 'set new password' page.
    A login the Super Admin has blocked is signed out at once (staff and client portal)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not user.is_superuser:
            from .logins import blocked_user

            if blocked_user(user):
                is_client = hasattr(user, "client_account")
                logout(request)
                return redirect("/client/login/" if is_client else "/erp/login/?blocked=1")
            member = getattr(user, "staff", None) if hasattr(user, "staff") else None
            if member is not None and not member.must_change_password \
                    and request.path.startswith(("/erp/", "/admin/", "/private-media/")):
                from .attendance import gate_open
                if not gate_open(user):
                    request.erp_view_only = True  # pages show a "view only — check in" banner
                    if request.method not in SAFE_METHODS and not request.path.startswith(ALLOWED_WITHOUT_CHECK_IN):
                        from django.contrib import messages
                        messages.error(request, "Nothing was saved: check in first to do any work. Until then you "
                                                "can only view.")
                        return redirect("/erp/attendance/?closed=1")
            if member is not None and member.must_change_password \
                    and request.path.startswith(("/erp/", "/admin/", "/private-media/")) \
                    and not request.path.startswith(ALLOWED_WHILE_CHANGING):
                return redirect("erp:password")
        return self.get_response(request)


class AlertsTickMiddleware:
    """Runs the automatic alerts from normal web traffic, at most once every 5 minutes, after the response —
    so the alerts work even when no server timer is set up."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(("/erp/", "/client/")):
            from .alerts import tick
            tick()
        return response
