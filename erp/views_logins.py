"""Super Admin: one table of every login (staff and client portal) — reset password, edit, block, deactivate."""
from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.models import Subscription

from . import access, client_portal as CP, logins as L
from .models import ClientAccount, Role, StaffMember, normalize_mobile
from .views import _ctx, first_pw_note


class ClientAccountForm(forms.ModelForm):
    mobile = forms.CharField(label="Mobile number (login)", max_length=20,
                             help_text="The client sees every Subscription form with this mobile number.")

    class Meta:
        model = ClientAccount
        fields = ["name", "mobile", "email"]

    def clean_mobile(self):
        m = normalize_mobile(self.cleaned_data.get("mobile"))
        if not m:
            raise forms.ValidationError("Enter a valid 10-digit Indian mobile number.")
        if ClientAccount.objects.filter(mobile=m).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another client login already uses this mobile number.")
        return m


def _obj(kind, pk):
    if kind == "staff":
        return get_object_or_404(StaffMember.objects.select_related("user", "role"), pk=pk)
    if kind == "client":
        return get_object_or_404(ClientAccount.objects.select_related("user"), pk=pk)
    raise Http404


@never_cache
@access.super_admin_only
def logins(request):
    kind = request.GET.get("kind", "staff")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if kind == "client":
        qs = ClientAccount.objects.select_related("user").order_by("name")
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(mobile__icontains=q) | Q(email__icontains=q))
    else:
        kind = "staff"
        qs = StaffMember.objects.select_related("user", "role").order_by("role__order", "full_name")
        if q:
            qs = qs.filter(Q(full_name__icontains=q) | Q(mobile__icontains=q) | Q(code__icontains=q)
                           | Q(email__icontains=q))
        role = request.GET.get("role", "")
        if role.isdigit():
            qs = qs.filter(role_id=int(role))
    if status == "blocked":
        qs = qs.filter(login_blocked=True)
    elif status == "inactive":
        qs = qs.filter(user__is_active=False)
    elif status == "first":
        qs = qs.filter(must_change_password=True, user__is_active=True)
    elif status == "active":
        qs = qs.filter(user__is_active=True, login_blocked=False)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    for o in page.object_list:
        o.state = L.state(o)
    missing = 0
    if kind == "client":
        have = set(ClientAccount.objects.values_list("mobile", flat=True))
        mobiles = {normalize_mobile(p) for p in Subscription.objects.values_list("phone", flat=True)}
        missing = len({m for m in mobiles if m} - have)
    counts = {"staff": StaffMember.objects.count(), "client": ClientAccount.objects.count(),
              "blocked": StaffMember.objects.filter(login_blocked=True).count()
              + ClientAccount.objects.filter(login_blocked=True).count()}
    return render(request, "erp/logins.html", _ctx(
        request, page=page, kind=kind, q=q, status=status, role=request.GET.get("role", ""),
        roles=Role.objects.all(), missing=missing, counts=counts))


@access.super_admin_only
@require_POST
def login_action(request, kind, pk, action):
    obj = _obj(kind, pk)
    name = obj.full_name if kind == "staff" else obj.name
    if kind == "staff" and obj.user.is_superuser:
        raise Http404
    if action == "reset":
        raw, sent = L.reset_password(obj, request.user)
        messages.success(request, format_html("{}: password reset. {}", name, first_pw_note(raw, sent)))
    elif action == "block":
        L.block(obj, request.POST.get("reason", ""))
        messages.success(request, "%s: login blocked (signed out now). The account and its data stay." % name)
    elif action == "unblock":
        L.unblock(obj)
        messages.success(request, "%s: login unblocked." % name)
    elif action == "deactivate":
        L.set_active(obj, False)
        messages.success(request, "%s: account deactivated." % name)
    elif action == "activate":
        L.set_active(obj, True)
        messages.success(request, "%s: account active again." % name)
    else:
        raise Http404
    back = request.POST.get("back", "")
    return redirect(back if back.startswith("/erp/logins/") else "erp:logins")


@never_cache
@access.super_admin_only
@require_http_methods(["GET", "POST"])
def client_login_edit(request, pk):
    acc = _obj("client", pk)
    form = ClientAccountForm(request.POST or None, instance=acc)
    if request.method == "POST" and form.is_valid():
        acc = form.save()
        user = acc.user
        user.username, user.email, user.first_name = "client-%s" % acc.mobile, acc.email, acc.name[:150]
        user.save(update_fields=["username", "email", "first_name"])
        messages.success(request, "Saved: %s." % acc)
        return redirect("/erp/logins/?kind=client")
    subs = CP.subscriptions_for(acc.mobile)
    return render(request, "erp/client_login_edit.html", _ctx(request, form=form, acc=acc, subs=subs,
                                                              state=L.state(acc), nav_on="erp:logins"))


@access.super_admin_only
@require_POST
def client_logins_create(request):
    """Makes a client portal login for every Subscription form mobile number that has none yet."""
    n = 0
    have = set(ClientAccount.objects.values_list("mobile", flat=True))
    for phone in Subscription.objects.values_list("phone", flat=True):
        m = normalize_mobile(phone)
        if m and m not in have:
            if CP.ensure_account(m):
                n += 1
            have.add(m)
    messages.success(request, "%d client login(s) created (Accounts-approved forms only). Each client sets the "
                              "password with 'First time / forgot password' on the client login page — the link "
                              "goes to the email of their approved Subscription form." % n)
    return redirect("/erp/logins/?kind=client")
