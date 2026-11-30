from django.contrib.auth.backends import ModelBackend

from .services import find_member_by_mobile


class MobileNumberBackend(ModelBackend):
    """Staff log in with their mobile number + password (Super Admins keep using their username)."""

    def authenticate(self, request, mobile=None, password=None, **kwargs):
        if mobile is None:
            # the admin panel's login form sends "username": HR can type their mobile number there
            username = kwargs.get("username") or ""
            if username and not any(c.isalpha() for c in username):
                mobile = username
        if mobile is None or password is None:
            return None
        member = find_member_by_mobile(mobile)
        if member is None:
            # run the hasher anyway so a wrong number takes as long as a wrong password
            from django.contrib.auth import get_user_model
            get_user_model()().set_password(password)
            return None
        user = member.user
        if member.login_blocked:  # blocked by the Super Admin
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
