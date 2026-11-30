"""Vendor proposals: the Manager's proposal form on the client page, the approvals (Technical Head,
System Admin), the work order, the vendor payment (Accounts), the list page, and the vendor's public
reply page (link in the proposal email; no login)."""
import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from website.validators import check_upload

from . import access, purchase as PU
from .models import EmailLog, LetterSettings, Vendor, VendorProposal
from .recruitment import inr, rupees_in_words, short_date
from .views import PAGE_SIZE, _ctx

P = VendorProposal
DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
BILL_CAPS = ("manage_clients", "approve_vendor_technical", "approve_vendor_system", "pay_vendors")


def sees_bills(user):
    return any(access.can(user, c) for c in BILL_CAPS)


def list_label(user):
    if access.is_super_admin(user) or access.can(user, "manage_clients"):
        return "Vendor proposals"
    if access.can(user, "pay_vendors"):
        return "Vendor payments"
    return "Vendor approvals"


# ---------------------------------------------------------------------------
# what the client page shows
# ---------------------------------------------------------------------------

def card_context(request, job):
    """Proposal section of the client page (only for the Manager, the approvers, Accounts, Super Admin)."""
    u = request.user
    if not sees_bills(u):
        return {}
    props = list(job.proposals.select_related("vendor", "sent_by", "tech_by", "sys_by", "paid_by"))
    current = next((p for p in props if p.is_open), None) or next(
        (p for p in props if p.status == P.ORDERED), None)
    older = [p for p in props if p is not current]
    manage = access.can(u, "manage_clients")
    act = {}
    if current is not None:
        st = current.status
        act = {
            "counter": st == P.COUNTER and manage,
            "tech": st == P.ACCEPTED and not current.tech_decision and access.can(u, "approve_vendor_technical"),
            "sys": st == P.ACCEPTED and not current.sys_decision and access.can(u, "approve_vendor_system"),
            "order": st == P.APPROVED and manage,
            "pay": st == P.ORDERED and current.payment_status == P.PAY_REQUESTED and access.can(u, "pay_vendors"),
            "cancel": st in P.OPEN and manage,
        }
    ctx = {"proposal": current, "older_proposals": older, "prop_act": act, "sees_bills": True,
           "can_propose": manage and job.status == job.FORWARDED and (current is None or not current.is_open),
           "pay_modes": P.PAY_MODES, "today": timezone.localdate(),
           "prop_emails": current.emails.all()[:10] if current is not None and manage else []}
    if current is not None:
        ctx["prop_totals"] = current.totals()
        ctx["prop_vendor_totals"] = current.vendor_totals()
        ctx["prop_compare"] = current.compare()
    if ctx["can_propose"]:
        draft = request.session.pop(_draft_key(job), None) if request.method == "GET" else None
        ctx.update(form_context(job, draft))
    return ctx


def _draft_key(job):
    return "erp_proposal_draft_%d" % job.pk


def form_context(job, data=None):
    """The Manager's proposal form: vendors near the client first, the kit's items, last prices per vendor."""
    from . import workflow

    vs = (Vendor.objects.filter(is_active=True).filter(Q(supplies_material=True) | Q(does_installation=True))
          .prefetch_related("police_stations"))
    ranked = [(v, v.matching_areas(job.subscription)) for v in vs]
    near = [(v, hits) for v, hits in ranked if hits]
    other = [v for v, hits in ranked if not hits]
    rates = {str(v.pk): PU.last_rates(v) for v, _ in ranked}
    items = workflow.required_materials(job)
    if data:  # the Manager's typed values after an error
        for n, m in enumerate(items):
            m["qty"] = data.get("qty-%d" % n, m["qty"])
            m["rate"] = data.get("rate-%d" % n, "")
    complete, reply = PU.default_dates(job)
    return {"vendors_near": near, "vendors_other": other, "bill_items": items,
            "vendor_rates": rates, "gst_choices": P.GST_CHOICES,
            "pf": data or {"complete_by": complete.isoformat(), "reply_by": reply.isoformat(), "gst_percent": "18",
                           "installation_charge": "", "transport_charge": "", "message": "", "vendor": ""}}


def _int(raw, label):
    raw = (raw or "").strip().replace(",", "")
    if raw == "":
        return 0
    if not raw.isdigit():
        raise PU.ProposalError("%s must be a whole number of rupees." % label)
    return int(raw)


def _date(raw, label):
    try:
        return datetime.date.fromisoformat((raw or "").strip())
    except ValueError:
        raise PU.ProposalError("Choose the date: %s." % label)


def parse_form(post):
    n = 0
    items = []
    while "item-%d" % n in post and n < 40:
        items.append({"item": post.get("item-%d" % n), "unit": post.get("unit-%d" % n, "pcs"),
                      "qty": _int(post.get("qty-%d" % n), "Quantity"), "rate": _int(post.get("rate-%d" % n), "Price")})
        n += 1
    gst = _int(post.get("gst_percent"), "GST")
    if gst not in dict(P.GST_CHOICES):
        raise PU.ProposalError("Choose the GST rate.")
    complete, reply = _date(post.get("complete_by"), "supply & install by"), _date(post.get("reply_by"), "reply by")
    today = timezone.localdate()
    if complete < today or reply < today:
        raise PU.ProposalError("Dates must be today or later.")
    if reply > complete:
        raise PU.ProposalError("The vendor must reply before the installation date.")
    missing = [i["item"] for i in items if i["qty"] and not i["rate"]]
    if missing:
        raise PU.ProposalError("Enter this vendor's price for: %s." % ", ".join(missing))
    return {"items": items, "installation_charge": _int(post.get("installation_charge"), "Installation charge"),
            "transport_charge": _int(post.get("transport_charge"), "Transport charge"), "gst_percent": gst,
            "complete_by": complete, "reply_by": reply, "message": post.get("message", "")[:1500]}


# ---------------------------------------------------------------------------
# actions (POST from the client page)
# ---------------------------------------------------------------------------

def _report(request, log, what):
    if log is None:
        return
    if log.status == "sent":
        messages.success(request, "%s emailed to %s." % (what, log.to))
    elif log.status == "saved":
        messages.warning(request, "%s prepared for %s — email is not set up on this server, so it was saved, not "
                                  "sent." % (what, log.to))
    else:
        messages.error(request, "%s could not be emailed to %s: %s" % (what, log.to, log.error))


def _pdf(data, name, inline=True):
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = '%s; filename="%s"' % ("inline" if inline else "attachment", name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@access.portal_login_required
@require_POST
def proposal_action(request, pk, action):
    job = access.client_jobs_for(request.user).filter(pk=pk).first()
    if job is None:
        raise Http404
    u = request.user
    note = request.POST.get("note", "").strip()
    prop = None
    if action != "send":
        prop = get_object_or_404(P, pk=request.POST.get("proposal") or 0, job=job)
    try:
        if action == "send" and access.can(u, "manage_clients"):
            vendor = Vendor.objects.filter(pk=request.POST.get("vendor") or 0).first()
            data = parse_form(request.POST)
            if request.POST.get("do") == "preview":
                if vendor is None:
                    raise PU.ProposalError("Choose the vendor first.")
                p = PU.build(job, vendor, data)
                p.total = p.totals()["total"]
                return _pdf(PU.proposal_pdf(p, "DRAFT — not sent", u), "Proposal-preview.pdf")
            p, log = PU.send_proposal(job.pk, vendor, data, u, request)
            _report(request, log, "Proposal %s" % (p.ref if p else ""))
        elif action == "counter_accept" and access.can(u, "manage_clients"):
            p, log = PU.accept_counter(prop.pk, u, request)
            messages.success(request, "The vendor's prices are accepted (Rs. %s). The Technical Head and the System "
                                      "Admin have been asked to approve." % inr(p.total))
            _report(request, log, "The revised bill")
        elif action in ("tech_yes", "tech_no") and access.can(u, "approve_vendor_technical"):
            p = PU.decide(prop.pk, u, "tech", action.endswith("yes"), note)
            messages.success(request, "Your decision is saved." + (" Both approvals are in — the Manager can send "
                                                                  "the work order." if p.status == P.APPROVED else ""))
        elif action in ("sys_yes", "sys_no") and access.can(u, "approve_vendor_system"):
            p = PU.decide(prop.pk, u, "sys", action.endswith("yes"), note)
            messages.success(request, "Your decision is saved." + (" Both approvals are in — the Manager can send "
                                                                  "the work order." if p.status == P.APPROVED else ""))
        elif action == "order" and access.can(u, "manage_clients"):
            p, log = PU.send_order(prop.pk, u, request)
            _report(request, log, "Work order")
            if p is not None:
                messages.success(request, "The vendor will supply and install; Accounts has been asked to pay Rs. %s."
                                 % inr(p.total))
        elif action == "pay" and access.can(u, "pay_vendors"):
            data, proof = _payment(request, prop)
            p, log = PU.record_payment(prop.pk, u, data, proof)
            messages.success(request, "Payment of Rs. %s to %s recorded." % (inr(p.paid_amount), p.vendor.name))
            _report(request, log, "Payment advice")
        elif action == "cancel" and access.can(u, "manage_clients"):
            p, log = PU.cancel(prop.pk, u, note, tell_vendor=request.POST.get("tell_vendor") == "1")
            messages.success(request, "Proposal %s closed. You can ask another vendor now." % p.ref)
            _report(request, log, "Withdrawal notice")
        else:
            raise PermissionDenied
    except PU.ProposalError as e:
        messages.error(request, str(e))
        if action == "send":  # keep what the Manager typed
            request.session[_draft_key(job)] = {k: v for k, v in request.POST.items()
                                                if k not in ("csrfmiddlewaretoken", "do")}
    return redirect(reverse("erp:client_detail", args=[job.pk]) + ("#proposal" if action != "send" else "#prop-form"))


def _payment(request, prop):
    post = request.POST
    amount = _int(post.get("paid_amount"), "The amount")
    if amount <= 0:
        raise PU.ProposalError("Enter the amount paid.")
    if amount > prop.total:
        raise PU.ProposalError("The amount is more than the work order total (Rs. %s)." % inr(prop.total))
    paid_on = _date(post.get("paid_on"), "paid on")
    if paid_on > timezone.localdate():
        raise PU.ProposalError("The payment date cannot be in the future.")
    mode = post.get("paid_mode", "")
    if mode not in P.PAY_MODES:
        raise PU.ProposalError("Choose how the vendor was paid.")
    ref = post.get("paid_reference", "").strip()[:40]
    if mode != "Cash" and not ref:
        raise PU.ProposalError("Enter the UTR / cheque / transaction number.")
    proof = request.FILES.get("payment_proof")
    if proof is not None:
        error = check_upload(proof, allow_images=True)
        if error:
            raise PU.ProposalError("Payment proof: %s" % error)
    return {"paid_amount": amount, "paid_on": paid_on, "paid_mode": mode, "paid_reference": ref,
            "paid_note": post.get("paid_note", ""), "tell_vendor": post.get("tell_vendor") == "1"}, proof


# ---------------------------------------------------------------------------
# files and the list page
# ---------------------------------------------------------------------------

def _proposal_for(request, pk):
    if not sees_bills(request.user):
        raise PermissionDenied("Your role cannot open vendor bills.")
    p = get_object_or_404(P.objects.select_related("job__subscription", "vendor"), pk=pk)
    if not access.client_jobs_for(request.user).filter(pk=p.job_id).exists():
        raise Http404
    return p


@never_cache
@access.portal_login_required
def proposal_file(request, pk, which):
    p = _proposal_for(request, pk)
    f = {"bill": p.pdf, "order": p.order_pdf, "proof": p.payment_proof}.get(which)
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    name = f.name.rsplit("/", 1)[-1]
    if which != "proof":
        name = PU.file_name("Work-Order" if which == "order" else "Proposal", p,
                            p.order_ref if which == "order" else None)
    resp = FileResponse(fh, as_attachment=request.GET.get("download") == "1", filename=name)
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox"
    return resp


@never_cache
@access.portal_login_required
def proposal_email(request, pk):
    log = get_object_or_404(EmailLog.objects.select_related("proposal"), pk=pk, proposal__isnull=False)
    if not (access.is_super_admin(request.user) or access.can(request.user, "manage_clients")):
        raise PermissionDenied
    if request.GET.get("raw") == "1":
        resp = HttpResponse(log.body_html or "<pre>%s</pre>" % log.body_text)
        resp["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src https: data:; style-src 'unsafe-inline'"
        resp["X-Frame-Options"] = "SAMEORIGIN"
        return resp
    return render(request, "erp/email_view.html", _ctx(request, log=log, back=("erp:client_detail", log.proposal.job_id),
                                                       nav_on="erp:proposals"))


@never_cache
@access.portal_login_required
def proposals(request):
    u = request.user
    if not sees_bills(u):
        raise PermissionDenied("Your role cannot open vendor proposals.")
    jobs = access.client_jobs_for(u).values("pk")
    qs = P.objects.filter(job__in=jobs).select_related("job__subscription", "vendor")
    manage = access.can(u, "manage_clients")
    tabs = []
    if manage:
        tabs.append(("open", "Open", qs.filter(status__in=P.OPEN).count()))
    if access.can(u, "approve_vendor_technical") or access.can(u, "approve_vendor_system"):
        mine = Q()
        if access.can(u, "approve_vendor_technical"):
            mine |= Q(tech_decision="")
        if access.can(u, "approve_vendor_system"):
            mine |= Q(sys_decision="")
        tabs.append(("approve", "To approve", qs.filter(mine, status=P.ACCEPTED).count()))
    if access.can(u, "pay_vendors") or manage:
        tabs.append(("topay", "To pay", qs.filter(status=P.ORDERED, payment_status=P.PAY_REQUESTED).count()))
        tabs.append(("paid", "Paid", qs.filter(payment_status=P.PAY_PAID).count()))
    tabs.append(("all", "All", qs.count()))
    keys = [t[0] for t in tabs]
    tab = request.GET.get("tab") or keys[0]
    if tab not in keys:
        tab = keys[0]
    if tab == "open":
        qs = qs.filter(status__in=P.OPEN)
    elif tab == "approve":
        qs = qs.filter(mine, status=P.ACCEPTED)
    elif tab == "topay":
        qs = qs.filter(status=P.ORDERED, payment_status=P.PAY_REQUESTED)
    elif tab == "paid":
        qs = qs.filter(payment_status=P.PAY_PAID)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(vendor__name__icontains=q) | Q(job__subscription__name__icontains=q) | Q(ref__icontains=q)
                       | Q(order_ref__icontains=q))
    sums = {"to_pay": P.objects.filter(job__in=jobs, status=P.ORDERED, payment_status=P.PAY_REQUESTED)
            .aggregate(s=Sum("total"))["s"] or 0,
            "paid_month": P.objects.filter(job__in=jobs, payment_status=P.PAY_PAID,
                                           paid_on__gte=timezone.localdate().replace(day=1))
            .aggregate(s=Sum("paid_amount"))["s"] or 0}
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "erp/proposal_list.html", _ctx(request, page=page, tabs=tabs, tab=tab, q=q, sums=sums,
                                                          title=list_label(u)))


# ---------------------------------------------------------------------------
# Public: the vendor's reply page (link in the proposal email; no login)
# ---------------------------------------------------------------------------

def _by_token(token):
    if not token or len(token) < 20:
        raise Http404
    return get_object_or_404(P.objects.select_related("job__subscription", "vendor"), token=token)


@never_cache
@require_http_methods(["GET", "POST"])
def vendor_proposal(request, token):
    p = _by_token(token)
    error = ""
    if request.method == "POST" and p.status == P.SENT:
        choice = request.POST.get("choice")
        prices = {"rate": {i["item"]: request.POST.get("rate-%d" % n, "") for n, i in enumerate(p.items)},
                  "installation": request.POST.get("installation", ""), "transport": request.POST.get("transport", "")}
        try:
            PU.vendor_respond(p.pk, choice, request.POST.get("note", ""), prices if choice == "counter" else None)
            return redirect("vendor_proposal", token)
        except PU.ProposalError as e:
            error = str(e)
    sub = p.job.subscription
    lines = p.lines()
    for n, ln in enumerate(lines):  # the vendor's own price (what they typed, if the page is shown again)
        ln["mine"] = request.POST.get("rate-%d" % n, ln["rate"])
    return render(request, "erp/vendor_public.html", {
        "p": p, "v": p.vendor, "cfg": LetterSettings.load(), "error": error, "lines": lines, "t": p.totals(),
        "area": PU.site_area(sub), "system": PU.system_text(p.job), "words": rupees_in_words(p.total),
        "reply_by": short_date(p.reply_by), "complete_by": short_date(p.complete_by),
        "mine_install": request.POST.get("installation", p.installation_charge),
        "mine_transport": request.POST.get("transport", p.transport_charge)})


@never_cache
def vendor_proposal_pdf(request, token):
    p = _by_token(token)
    f = p.order_pdf if request.GET.get("doc") == "order" and p.order_pdf else p.pdf
    if not f:
        raise Http404
    try:
        fh = f.open("rb")
    except (FileNotFoundError, ValueError, OSError):
        raise Http404
    resp = FileResponse(fh, filename=PU.file_name("Proposal", p), content_type="application/pdf")
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["X-Robots-Tag"] = "noindex, nofollow"
    return resp
