"""Duty cover (CCTV Observer leave / short time, covered by another or a standby observer): one form for both."""
import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import access, cover as CV, workflow
from .models import DutyCover, StaffMember
from .views import _ctx


def _who(request):
    member = access.staff_of(request.user)
    manage = CV.can_manage(request.user)
    own = bool(member and access.can(request.user, "observe_cameras"))
    if not (manage or own):
        raise PermissionDenied("Your role cannot open duty cover.")
    return member, manage, own


def _date(raw):
    try:
        return datetime.date.fromisoformat((raw or "").strip())
    except ValueError:
        return None


@never_cache
@access.portal_login_required
@require_http_methods(["GET", "POST"])
def cover_list(request):
    member, manage, own = _who(request)
    obs = workflow.observers()
    loads = workflow.observer_loads(obs)
    post = request.POST if request.method == "POST" else None
    if post is not None:
        observer = member if not manage else StaffMember.objects.filter(pk=post.get("observer") or 0).first()
        if not manage and observer is None:
            raise PermissionDenied
        cover_by = StaffMember.objects.filter(pk=post.get("cover_by") or 0).first()
        data = {"date_from": _date(post.get("date_from")), "date_to": _date(post.get("date_to")),
                "night": _date(post.get("night")), "time_from": post.get("time_from"), "time_to": post.get("time_to")}
        try:
            c = CV.create(observer, cover_by, post.get("kind", ""), data, request.user, post.get("reason", ""))
            messages.success(request, "Saved: %s off (%s), covered by %s. Both observers and the managers have been "
                                      "told." % (c.observer.full_name, c.when_text, c.cover_by.full_name))
            return redirect("erp:cover_list")
        except CV.CoverError as e:
            messages.error(request, str(e))
    qs = DutyCover.objects.select_related("observer", "cover_by", "created_by", "cancelled_by")
    if not manage:
        qs = CV.for_member(member).select_related("observer", "cover_by", "created_by", "cancelled_by")
    now = timezone.now()
    tab = request.GET.get("tab", "upcoming")
    if tab == "now":
        qs = qs.filter(cancelled_at__isnull=True, start__lte=now, end__gt=now)
    elif tab == "past":
        qs = qs.filter(cancelled_at__isnull=True, end__lte=now)
    elif tab == "cancelled":
        qs = qs.filter(cancelled_at__isnull=False)
    elif tab == "all":
        pass
    else:
        tab = "upcoming"
        qs = qs.filter(cancelled_at__isnull=True, end__gt=now).order_by("start")
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    today = timezone.localdate()
    from .shift import shift_date_for
    night = shift_date_for(now)
    form = post or {"kind": "leave", "date_from": night.isoformat(), "date_to": night.isoformat(),
                    "night": night.isoformat(), "time_from": "01:30", "time_to": "03:30",
                    "observer": str(member.pk) if (member and own) else ""}
    return render(request, "erp/cover_list.html", _ctx(
        request, page=page, tab=tab, manage=manage, own=own, member=member, form=form, now=now,
        observers=[(m, loads.get(m.pk, 0)) for m in obs], today=today, nav_on="erp:cover_list"))


@access.portal_login_required
@require_POST
def cover_cancel(request, pk):
    member, manage, own = _who(request)
    c = get_object_or_404(DutyCover, pk=pk)
    mine = member is not None and c.observer_id == member.pk
    if not (manage or (mine and c.start > timezone.now())):
        raise PermissionDenied("Only the managers can cancel a cover that has started.")
    try:
        CV.cancel(c.pk, request.user, request.POST.get("note", ""))
        messages.success(request, "Cover cancelled. Both observers have been told.")
    except CV.CoverError as e:
        messages.error(request, str(e))
    return redirect("erp:cover_list")
