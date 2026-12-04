"""Client portal (/client/): log in with the Subscription form's mobile number; see plan, cameras, status,
the CCTV Observer watching, and the night messages."""
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import login, logout, password_validation, update_session_auth_hash
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.gateway import enabled as gateway_on

from . import client_portal as CP, services
from .forms import LoginForm
from .models import CLIENT_MESSAGES_PER_NIGHT, LetterSettings
from website.security import client_ip


class ClientPasswordForm(forms.Form):
    current = forms.CharField(label="Current password", max_length=128, required=False,
                              widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    password1 = forms.CharField(label="New password", max_length=128,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Type it again", max_length=128,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, acc, *args, **kwargs):
        self.acc = acc
        super().__init__(*args, **kwargs)
        if acc.must_change_password:
            del self.fields["current"]  # first login: they just typed the default password

    def clean(self):
        data = super().clean()
        user = self.acc.user
        if "current" in self.fields and not user.check_password(data.get("current") or ""):
            self.add_error("current", "Your current password is not correct.")
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "The two passwords do not match.")
            elif services.is_default_password(p1):
                self.add_error("password1", "Choose a password of your own, not the default first password.")
            elif user.check_password(p1):
                self.add_error("password1", "Choose a password different from your current one.")
            else:
                try:
                    password_validation.validate_password(p1, user)
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return data


def client_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        acc = CP.account_of(request.user)
        if acc is None or not request.user.is_active:
            return redirect("%s?next=%s" % ("/client/login/", request.get_full_path()))
        request.client = acc
        if acc.must_change_password and view.__name__ != "client_password":
            return redirect("client_password")
        return view(request, *args, **kwargs)
    return wrapper


@never_cache
@require_http_methods(["GET", "POST"])
def client_login(request):
    if request.method == "GET" and CP.account_of(request.user):
        return redirect("client_home")
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        ident, pw, ip = form.cleaned_data["mobile"], form.cleaned_data["password"], client_ip(request)
        key = "client:" + ident
        if services.login_locked(key, ip):
            error = "Too many wrong attempts. Please wait 15 minutes and try again."
        else:
            acc = CP.ensure_account(ident)
            if acc is not None and acc.login_blocked and acc.user.check_password(pw):
                error = "This login is blocked. Please call %s." % LetterSettings.load().contact_phone
            elif acc is not None and acc.user.is_active and acc.user.check_password(pw):
                services.login_succeeded(key, ip)
                login(request, acc.user, backend="django.contrib.auth.backends.ModelBackend")
                nxt = request.POST.get("next", "")
                if url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()) \
                        and nxt.startswith("/client/"):
                    return redirect(nxt)
                return redirect("client_home")
            else:
                services.login_failed(key, ip)
                error = "Mobile number or password is wrong. Use the mobile number you gave in the Subscription form."
    return render(request, "erp/client/login.html", {"form": form, "error": error, "next": request.GET.get("next", ""),
                                                     "cfg": LetterSettings.load()})


@require_POST
def client_logout(request):
    logout(request)
    return redirect("client_login")


@never_cache
@client_required
@require_http_methods(["GET", "POST"])
def client_password(request):
    acc = request.client
    if not acc.must_change_password:
        messages.info(request, "Your password is already set. If you forget it, call us and we will reset it.")
        return redirect("client_home")
    form = ClientPasswordForm(acc, request.POST or None)
    if request.method == "POST" and form.is_valid():
        CP.set_password(acc, form.cleaned_data["password1"])
        update_session_auth_hash(request, acc.user)
        messages.success(request, "Your new password is saved.")
        return redirect("client_home")
    return render(request, "erp/client/password.html", {"form": form, "acc": acc, "first": acc.must_change_password,
                                                        "cfg": LetterSettings.load()})


@never_cache
@client_required
def client_home(request):
    acc = request.client
    view = CP.client_view(acc)
    CP.mark_seen(acc)
    from website.models import SiteSettings

    from . import live as LV
    site = SiteSettings.load()
    return render(request, "erp/client/home.html", {"acc": acc, "cfg": LetterSettings.load(),
                                                    "per_night": CLIENT_MESSAGES_PER_NIGHT,
                                                    "company_tel": site.tel_link, "renew_online": site.upi_ready or gateway_on(), "renew_gateway": gateway_on(),
                                                    "live": LV.client_status(acc), **view})


# ---------------------------------------------------------------------------
# Forgot password: a reset link to the email of the Subscription form
# ---------------------------------------------------------------------------

def _mask(email):
    name, _, domain = (email or "").partition("@")
    return (name[:2] + "•" * max(1, len(name) - 2) + "@" + domain) if domain else ""


@never_cache
@require_http_methods(["GET", "POST"])
def client_forgot(request):
    from django.conf import settings
    from django.contrib.auth.tokens import default_token_generator
    from django.http import Http404
    from django.urls import reverse
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    if not getattr(settings, "CLIENT_EMAIL_RESET", True):
        raise Http404
    cfg = LetterSettings.load()
    sent_to, error = "", ""
    if request.method == "POST":
        ident, ip = request.POST.get("mobile", ""), client_ip(request)
        key = "client-reset:" + ident
        if services.login_locked(key, ip):
            error = "Too many tries. Please wait 15 minutes, or call %s." % cfg.contact_phone
        else:
            services.login_failed(key, ip)  # counts tries, so the form cannot be used to send many emails
            acc = CP.ensure_account(ident)
            email = CP.reset_email(acc) if acc else ""  # only an Accounts-approved form's email
            if acc is not None and email and acc.user.is_active and not acc.login_blocked:
                uid = urlsafe_base64_encode(force_bytes(acc.user.pk))
                link = settings.SITE_URL + reverse("client_reset", args=[uid,
                                                                         default_token_generator.make_token(acc.user)])
                from .mailer import send_logged
                send_logged(email, "other", "Reset your RedEye client portal password", "client_reset",
                            {"acc": acc, "link": link}, None, redact=True)  # the log never keeps the link
                sent_to = _mask(email)
            else:
                error = "We could not send a link for this number. Please call %s." % cfg.contact_phone
    return render(request, "erp/client/forgot.html", {"cfg": cfg, "sent_to": sent_to, "error": error,
                                                      "mobile": request.POST.get("mobile", "")})


@never_cache
@require_http_methods(["GET", "POST"])
def client_reset(request, uidb64, token):
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.contrib.auth.tokens import default_token_generator
    from django.http import Http404
    from django.utils.http import urlsafe_base64_decode

    if not getattr(settings, "CLIENT_EMAIL_RESET", True):
        raise Http404
    try:
        user = get_user_model().objects.get(pk=urlsafe_base64_decode(uidb64).decode())
        acc = user.client_account
    except Exception:
        user, acc = None, None
    valid = acc is not None and default_token_generator.check_token(user, token) and user.is_active \
        and not acc.login_blocked
    form = None
    if valid:
        acc.must_change_password = True  # no "current password" field on this form
        form = ClientPasswordForm(acc, request.POST or None)
        if request.method == "POST" and form.is_valid():
            CP.set_password(acc, form.cleaned_data["password1"])
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Your new password is saved.")
            return redirect("client_home")
    return render(request, "erp/client/reset.html", {"cfg": LetterSettings.load(), "form": form, "valid": valid,
                                                     "acc": acc})
