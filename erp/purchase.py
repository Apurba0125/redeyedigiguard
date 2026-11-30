"""
Vendor proposals for a client job (Manager), step by step:

1. The Manager picks a vendor (those serving the client's area come first), checks the material list
   from the Subscription form's Type A / Type B kit, types the prices for THIS vendor and sends the
   proposal: an email with the bill PDF and an "Accept / send your prices / decline" link.
2. The vendor accepts, declines, or sends their own prices. Own prices go back to the Manager, who
   accepts them (the bill is re-issued at the agreed prices) or sends a fresh proposal.
3. An accepted proposal goes to the Technical Head and the System Admin; both must approve it.
4. The Manager sends the work order (the "go ahead" email with the full site address) and Accounts is
   asked to pay. The client job moves to installation by the vendor.
5. Accounts records the payment; the vendor gets a payment advice email.

Prices can differ for every vendor and every proposal; each proposal keeps its own bill, the first
total offered and the agreed total.
"""
import datetime
import secrets

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from website.models import Counter

from . import workflow
from .mailer import send_logged
from .models import ClientJob, JobEvent, LetterSettings, VendorProposal, bill_totals
from .recruitment import _build_pdf, _esc, _styles, inr, long_date, rupees_in_words, short_date
from .stock import asset_key, kit_label

P = VendorProposal


class ProposalError(ValueError):
    """Shown to the user; nothing was changed."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def next_ref(kind):
    """RDG/PR/2026/0001 (proposal) or RDG/WO/2026/0001 (work order); numbers are never reused."""
    year = timezone.localdate().year
    with transaction.atomic():
        c, _ = Counter.objects.select_for_update().get_or_create(name="vendor_%s_%d" % (kind, year))
        c.value += 1
        c.save(update_fields=["value"])
    return "RDG/%s/%d/%04d" % (kind, year, c.value)


def open_proposal(job):
    return job.proposals.filter(status__in=P.OPEN).select_related("vendor").first()


def link(p, request=None):
    path = reverse("vendor_proposal", args=[p.token])
    return request.build_absolute_uri(path) if request is not None else settings.SITE_URL + path


def last_rates(vendor):
    """{item: rate} last agreed with this vendor, then (for items never bought from them) with anyone."""
    rates = {}
    for qs in (P.objects.filter(vendor=vendor), P.objects.all()):
        for p in qs.exclude(status=P.CANCELLED).order_by("-created_at")[:30]:
            for i in p.items or []:
                if int(i.get("rate") or 0) > 0:
                    rates.setdefault(i.get("item"), int(i["rate"]))
    return rates


def site_area(sub):
    import re

    ps, po = (sub.police_station or "").strip(), (sub.post_office or "").strip()
    if ps and not re.search(r"\b(ps|p\.s\.|police station|thana)$", ps, re.I):
        ps += " PS"
    if po and not re.search(r"^(po|p\.o\.)\b|\b(po|p\.o\.|post office)$", po, re.I):
        po = "PO " + po
    return ", ".join(b for b in [ps, po, sub.pin_code and ("PIN %s" % sub.pin_code)] if b)


def site_address(sub):
    return ", ".join(x for x in [sub.address_line1, sub.address_line2, "Landmark: " + sub.landmark if sub.landmark
                                 else "", site_area(sub)] if x)


def system_text(job):
    key = asset_key(job.subscription)
    label = kit_label(key) if key else job.subscription.asset_type
    return "%s · %d camera%s" % (label, job.cameras, "" if job.cameras == 1 else "s")


def _event(job, user, text):
    JobEvent.objects.create(job=job, actor=user if getattr(user, "is_authenticated", False) else None, text=text[:300])


def _locked(pk, expected):
    p = P.objects.select_for_update().select_related("job__subscription", "vendor").get(pk=pk)
    if p.status not in expected:
        raise ProposalError("This proposal is now: %s. Refresh the page." % p.get_status_display())
    return p


def _who(user):
    if user is None:
        return ""
    member = getattr(user, "staff", None)
    return getattr(member, "full_name", "") or user.get_full_name() or user.get_username()


def clean_items(rows):
    """[{item, unit, qty, rate}] with whole numbers; lines with quantity 0 are dropped."""
    out = []
    for r in rows:
        try:
            qty, rate = int(r.get("qty") or 0), int(r.get("rate") or 0)
        except (TypeError, ValueError):
            raise ProposalError("Quantities and prices must be whole numbers.")
        if qty < 0 or rate < 0:
            raise ProposalError("Quantities and prices cannot be negative.")
        if qty:
            out.append({"item": str(r.get("item", ""))[:80], "unit": str(r.get("unit") or "pcs")[:20], "qty": qty,
                        "rate": rate})
    return out


# ---------------------------------------------------------------------------
# PDFs on the letterhead
# ---------------------------------------------------------------------------

def _head(p, ref, st, width, title):
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    v = p.vendor
    lines = ["To,", "<b>%s</b>" % _esc(v.name)]
    if v.contact_person:
        lines.append("Attn: %s" % _esc(v.contact_person))
    if v.address:
        lines.append(_esc(v.address))
    lines.append("Mobile: %s%s" % (_esc(v.mobile), (" · %s" % _esc(v.email)) if v.email else ""))
    t = Table([[Paragraph("<br/>".join(lines), st["plain"]),
                Paragraph("<b>%s</b><br/>%s<br/><b>Date:</b> %s" % (title, _esc(ref), short_date(timezone.localdate())),
                          st["right"])]], colWidths=[width * 0.6, width * 0.4])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    return [t, Spacer(1, 2)]


def _site_table(rows, st, width):
    """Compact two-column details table (like the HR letters', with tighter rows)."""
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    data = [[Paragraph(_esc(k), st["cellb"]), Paragraph(v, st["cell"])] for k, v in rows if v]
    t = Table(data, colWidths=[width * 0.28, width * 0.72])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#c7d2e4")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3fb")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def _bill_table(p, st, width):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    rows = [[Paragraph("<b>#</b>", st["cell"]), Paragraph("<b>Item</b>", st["cell"]), Paragraph("<b>Qty</b>", st["cell"]),
             Paragraph("<b>Rate (Rs.)</b>", st["cell"]), Paragraph("<b>Amount (Rs.)</b>", st["cell"])]]
    for n, ln in enumerate(p.lines(), 1):
        rows.append([str(n), Paragraph(_esc(ln["item"]), st["cell"]), "%d %s" % (ln["qty"], ln["unit"]),
                     inr(ln["rate"]), inr(ln["amount"])])
    t = p.totals()
    extra = [("Installation charge", p.installation_charge), ("Transport / other charges", p.transport_charge)]
    first_total_row = len(rows)
    for label, amount in extra:
        if amount:
            rows.append(["", Paragraph(label, st["cell"]), "", "", inr(amount)])
    rows.append(["", Paragraph("<b>Sub-total</b>", st["cell"]), "", "", inr(t["subtotal"])])
    if p.gst_percent:
        rows.append(["", Paragraph("GST @ %d%%" % p.gst_percent, st["cell"]), "", "", inr(t["gst"])])
    rows.append(["", Paragraph("<b>Total payable</b>", st["cellb"]), "", "", Paragraph("<b>%s</b>" % inr(t["total"]),
                                                                                     st["right"])])
    table = Table(rows, colWidths=[width * 0.06, width * 0.44, width * 0.14, width * 0.16, width * 0.20],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#c7d2e4")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef3fb")),
        ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), colors.HexColor("#eef3fb")),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONTSIZE", (0, 1), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
        ("LINEABOVE", (0, first_total_row), (-1, first_total_row), 1.1, colors.HexColor("#0b2a55")),
    ]))
    return table


def _sign(p, st, user, terms, width):
    """Terms (left, small) and the sign-off (right), side by side so the bill stays on one page."""
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    cfg = LetterSettings.load()
    sign = [Paragraph("For <b>%s</b>" % _esc(cfg.company_name), st["plain"]), Spacer(1, 10),
            Paragraph("<b>%s</b><br/>Manager — Operations &amp; Purchase<br/>"
                      "<font size=7.5 color='#64748b'>Computer-generated document.</font>" % _esc(_who(user) or "Manager"),
                      st["small"])]
    t = Table([[Paragraph(terms, st["small"]), sign]], colWidths=[width * 0.58, width * 0.42])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (0, 0), 14), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _note(p, st):
    from reportlab.platypus import Paragraph

    from .recruitment import lines as text_lines
    parts = text_lines(p.message)
    return Paragraph("<b>Note:</b> %s" % _esc(" · ".join(parts)), st["plain"]) if parts else None


def proposal_pdf(p, ref, user=None, revised=False):
    from reportlab.platypus import Paragraph, Spacer

    st = _styles()
    sub = p.job.subscription

    def story(width):
        s = _head(p, ref, st, width, "Proposal no.")
        s.append(Paragraph("Subject: %sPurchase proposal — CCTV material &amp; installation" %
                           ("Revised " if revised else ""), st["subject"]))
        s.append(Paragraph("Dear %s," % _esc(p.vendor.contact_person or p.vendor.name), st["plain"]))
        s.append(Spacer(1, 5))
        s.append(Paragraph(
            ("As agreed, these are the final prices for the supply and installation below. " if revised else
             "We would like you to supply and install the CCTV system below for our client. ")
            + "The full site address and the client's contact details are sent with the work order, after approval.",
            st["body"]))
        s.append(_site_table([
            ("Site area", _esc(site_area(sub))), ("System", "%s · %s" % (_esc(system_text(p.job)), _esc(sub.property_type))),
            ("Supply & install by", "%s%s" % (long_date(p.complete_by), (" · " + _esc(sub.delivery_time))
                                              if sub.delivery_time else "") if p.complete_by else ""),
            ("Please reply by", short_date(p.reply_by) if p.reply_by and not revised else ""),
        ], st, width))
        s.append(Spacer(1, 6))
        s.append(_bill_table(p, st, width))
        s.append(Spacer(1, 3))
        s.append(Paragraph("Amount in words: <b>%s</b>" % rupees_in_words(p.totals()["total"]), st["small"]))
        note = _note(p, st)
        if note:
            s += [Spacer(1, 4), note]
        terms = ("<b>Terms:</b> all material must be new and genuine, with the maker's warranty. Rates include "
                 "delivery to the site. Work starts only after our written work order. Red Eye Digi Guard's Accounts "
                 "team pays the agreed amount after the work order."
                 + (" Please accept, send your own prices, or decline using the link in our email."
                    if not revised else ""))
        s += [Spacer(1, 8), _sign(p, st, user, terms, width)]
        return s

    return _build_pdf(story, "Vendor proposal %s" % ref)


def work_order_pdf(p, ref, user=None):
    from reportlab.platypus import Paragraph, Spacer

    st = _styles()
    sub = p.job.subscription

    def story(width):
        s = _head(p, ref, st, width, "Work order no.")
        s.append(Paragraph("Subject: Work order — please proceed with supply &amp; installation", st["subject"]))
        s.append(Paragraph("Dear %s," % _esc(p.vendor.contact_person or p.vendor.name), st["plain"]))
        s.append(Spacer(1, 5))
        s.append(Paragraph(
            "With reference to our proposal <b>%s</b>%s, which you accepted, and after approval by our Technical "
            "Head and System Administrator, you are requested to <b>proceed</b> with the supply and installation "
            "below at the agreed total of <b>Rs. %s/-</b>." % (
                _esc(p.ref), (" dated %s" % short_date(timezone.localtime(p.sent_at).date())) if p.sent_at else "",
                inr(p.totals()["total"])), st["body"]))
        s.append(_site_table([
            ("Client", _esc(sub.name)), ("Client phone", _esc(sub.phone)),
            ("Site address", _esc(site_address(sub))), ("System", "%s · %s" % (_esc(system_text(p.job)), _esc(sub.property_type))),
            ("Supply & install by", "%s%s" % (long_date(p.complete_by), (" · " + _esc(sub.delivery_time))
                                              if sub.delivery_time else "") if p.complete_by else ""),
        ], st, width))
        s.append(Spacer(1, 6))
        s.append(_bill_table(p, st, width))
        s.append(Spacer(1, 3))
        s.append(Paragraph("Amount in words: <b>%s</b>" % rupees_in_words(p.totals()["total"]), st["small"]))
        note = _note(p, st)
        if note:
            s += [Spacer(1, 4), note]
        terms = ("<b>Please:</b> call the client before visiting, carry this work order, and share the installation "
                 "photos with our Technical Head on completion. Our Accounts team will release the payment for the "
                 "agreed amount and email you the payment advice.")
        s += [Spacer(1, 8), _sign(p, st, user, terms, width)]
        return s

    return _build_pdf(story, "Work order %s" % ref)


def file_name(prefix, p, ref=None):
    return "%s-%s.pdf" % (prefix, (ref or p.ref or "draft").replace("/", "-"))


# ---------------------------------------------------------------------------
# the steps
# ---------------------------------------------------------------------------

def build(job, vendor, data):
    """An unsaved proposal from the Manager's form (used for the preview and for sending)."""
    items = clean_items(data.get("items") or [])
    if not items:
        raise ProposalError("Add at least one item with a quantity.")
    p = P(job=job, vendor=vendor, items=items, installation_charge=data.get("installation_charge") or 0,
          transport_charge=data.get("transport_charge") or 0, gst_percent=data.get("gst_percent") or 0,
          complete_by=data.get("complete_by"), reply_by=data.get("reply_by"),
          message=(data.get("message") or "").strip())
    if bill_totals(items, p.installation_charge, p.transport_charge, p.gst_percent)["total"] <= 0:
        raise ProposalError("Enter the prices: the total is Rs. 0.")
    return p


def _check_vendor(vendor):
    if vendor is None or not vendor.is_active or not (vendor.supplies_material or vendor.does_installation):
        raise ProposalError("Choose an active vendor from the vendor list.")
    if not vendor.email:
        raise ProposalError("%s has no email address. HR can add it under Vendors." % vendor.name)


def _can_propose(job):
    if job.status != ClientJob.FORWARDED:
        raise ProposalError("Material can only be arranged while the client is waiting for material.")
    if open_proposal(job):
        raise ProposalError("A proposal is already open for this client. Cancel it first to ask another vendor.")


def send_proposal(job_pk, vendor, data, user, request=None):
    """Emails the proposal; it is saved only if the email went out (or was saved while email is not set up)."""
    job = ClientJob.objects.select_related("subscription").get(pk=job_pk)
    _can_propose(job)
    _check_vendor(vendor)
    p = build(job, vendor, data)
    ref = next_ref("PR")
    p.ref, p.token, p.sent_by, p.status = ref, secrets.token_urlsafe(32), user, P.SENT
    p.total = p.totals()["total"]
    pdf = proposal_pdf(p, ref, user)
    name = file_name("Proposal", p, ref)
    log = send_logged(vendor.email, "proposal", "Purchase proposal %s — RedEye Digi Guard" % ref,
                      "vendor_proposal", {"p": p, "v": vendor, "sub": job.subscription, "area": site_area(job.subscription),
                                          "system": system_text(job), "total": inr(p.total),
                                          "words": rupees_in_words(p.total), "link": link(p, request),
                                          "reply_by": short_date(p.reply_by), "complete_by": long_date(p.complete_by)},
                      user, attachments=[(name, pdf)])
    if log.status == "failed":
        return None, log
    with transaction.atomic():
        job = ClientJob.objects.select_for_update().select_related("subscription").get(pk=job_pk)
        _can_propose(job)
        p.job, p.sent_at = job, timezone.now()
        p.pdf.save(name, ContentFile(pdf), save=False)
        p.save()
        log.proposal = p
        log.save(update_fields=["proposal"])
        _event(job, user, "Proposal %s sent to vendor %s — Rs. %s (with GST)." % (ref, vendor.name, inr(p.total)))
    return p, log


def _approvers():
    return workflow.users_with("approve_vendor_technical") + workflow.users_with("approve_vendor_system")


def _client_link(p):
    return reverse("erp:client_detail", args=[p.job_id])


@transaction.atomic
def vendor_respond(pk, choice, note="", prices=None):
    """The vendor's answer from the public page: accept / decline / counter (their own prices)."""
    p = _locked(pk, {P.SENT})
    if p.reply_expired:
        raise ProposalError("The reply date (%s) has passed. Please call us." % short_date(p.reply_by))
    note = (note or "").strip()[:300]
    sub = p.job.subscription
    p.vendor_note, p.vendor_response_at = note, timezone.now()
    managers = workflow.users_with("manage_clients")
    if choice == "accept":
        p.status = P.ACCEPTED
        p.save()
        _event(p.job, None, "Vendor %s accepted proposal %s (Rs. %s)." % (p.vendor.name, p.ref, inr(p.total))
               + (" Note: " + note if note else ""))
        workflow.notify(managers, "Vendor accepted: %s — %s, Rs. %s. Waiting for the Technical Head and the System "
                                  "Admin." % (p.vendor.name, sub.name, inr(p.total)), _client_link(p))
        workflow.notify(_approvers(), "Approve vendor proposal: %s for %s — Rs. %s (%s)." % (
            p.vendor.name, sub.name, inr(p.total), system_text(p.job)), _client_link(p))
    elif choice == "decline":
        p.status = P.DECLINED
        p.save()
        _event(p.job, None, "Vendor %s declined proposal %s." % (p.vendor.name, p.ref) + (" Note: " + note if note else ""))
        workflow.notify(managers, "Vendor declined: %s — %s%s. Ask another vendor." % (
            p.vendor.name, sub.name, (" · " + note[:80]) if note else ""), _client_link(p))
    elif choice == "counter":
        prices = prices or {}
        items = []
        for i in p.items:
            raw = str(prices.get("rate", {}).get(i["item"], i["rate"])).strip()
            if not raw.isdigit():
                raise ProposalError("Prices must be whole rupees, e.g. 2450.")
            items.append(dict(i, rate=int(raw)))
        extra = {}
        for k in ("installation", "transport"):
            raw = str(prices.get(k, "") or "0").strip()
            if not raw.isdigit():
                raise ProposalError("Charges must be whole rupees.")
            extra[k] = int(raw)
        t = bill_totals(items, extra["installation"], extra["transport"], p.gst_percent)
        if t["total"] == p.total:
            raise ProposalError("These are the same prices as ours — please press Accept instead.")
        if t["total"] <= 0:
            raise ProposalError("Enter your prices.")
        p.vendor_items, p.vendor_installation, p.vendor_transport = items, extra["installation"], extra["transport"]
        p.vendor_total, p.status = t["total"], P.COUNTER
        p.save()
        _event(p.job, None, "Vendor %s sent their own prices for %s: Rs. %s instead of Rs. %s." % (
            p.vendor.name, p.ref, inr(t["total"]), inr(p.total)) + (" Note: " + note if note else ""))
        workflow.notify(managers, "Vendor sent new prices: %s — %s, Rs. %s instead of Rs. %s. Accept or ask "
                                  "another vendor." % (p.vendor.name, sub.name, inr(t["total"]), inr(p.total)),
                        _client_link(p))
    else:
        raise ProposalError("Choose accept, send prices, or decline.")
    return p


def accept_counter(pk, user, request=None):
    """Manager accepts the vendor's own prices: the bill is re-issued at those prices and goes for approval."""
    with transaction.atomic():
        p = _locked(pk, {P.COUNTER})
        old = p.total
        p.items = p.vendor_items
        p.installation_charge, p.transport_charge = p.vendor_installation or 0, p.vendor_transport or 0
        p.revisions += 1
        p.status = P.ACCEPTED
        p.total = p.totals()["total"]  # the PDF's total and amount in words must use the agreed prices
        pdf = proposal_pdf(p, p.ref + " (Rev. %d)" % p.revisions, user, revised=True)
        name = file_name("Proposal-rev%d" % p.revisions, p)
        p.pdf.save(name, ContentFile(pdf), save=False)
        p.save()
        log = send_logged(p.vendor.email, "proposal", "Your prices accepted — proposal %s — RedEye Digi Guard" % p.ref,
                          "vendor_revised", {"p": p, "v": p.vendor, "total": inr(p.total),
                                             "words": rupees_in_words(p.total), "system": system_text(p.job),
                                             "area": site_area(p.job.subscription)},
                          user, attachments=[(name, pdf)], proposal=p)
        sub = p.job.subscription
        _event(p.job, user, "Manager accepted the vendor's prices for %s: Rs. %s (was Rs. %s)." % (
            p.ref, inr(p.total), inr(old)))
        workflow.notify(_approvers(), "Approve vendor proposal: %s for %s — Rs. %s (%s; vendor's own prices, first "
                                      "offer Rs. %s)." % (p.vendor.name, sub.name, inr(p.total), system_text(p.job),
                                                          inr(p.first_total)), _client_link(p))
    return p, log


@transaction.atomic
def decide(pk, user, side, approve, note=""):
    """side: 'tech' (Technical Head) or 'sys' (System Admin)."""
    if side not in ("tech", "sys"):
        raise ProposalError("Unknown approval.")
    p = _locked(pk, {P.ACCEPTED})
    if getattr(p, side + "_decision"):
        raise ProposalError("This approval was already given.")
    note = (note or "").strip()[:300]
    if not approve and not note:
        raise ProposalError("Write why the proposal is not approved.")
    setattr(p, side + "_decision", "yes" if approve else "no")
    setattr(p, side + "_by", user)
    setattr(p, side + "_at", timezone.now())
    setattr(p, side + "_note", note)
    who = "Technical Head" if side == "tech" else "System Admin"
    sub = p.job.subscription
    managers = workflow.users_with("manage_clients")
    if not approve:
        p.status = P.NOT_APPROVED
        p.save()
        _event(p.job, user, "%s did not approve proposal %s: %s" % (who, p.ref, note))
        workflow.notify(managers, "Proposal not approved: %s for %s — %s: %s" % (p.vendor.name, sub.name, who, note),
                        _client_link(p))
        return p
    _event(p.job, user, "%s approved proposal %s." % (who, p.ref) + (" Note: " + note if note else ""))
    if p.tech_decision == "yes" and p.sys_decision == "yes":
        p.status = P.APPROVED
        p.save()
        workflow.notify(managers, "Proposal approved: %s for %s — Rs. %s. Send the work order to the vendor." % (
            p.vendor.name, sub.name, inr(p.total)), _client_link(p))
    else:
        p.save()
    return p


def send_order(pk, user, request=None):
    """Work order email to the vendor, job to installation by the vendor, Accounts asked to pay."""
    with transaction.atomic():
        p = _locked(pk, {P.APPROVED})
        if p.job.status != ClientJob.FORWARDED:
            raise ProposalError("This client is no longer waiting for material (now: %s)."
                                % p.job.get_status_display())
        ref = next_ref("WO")
        pdf = work_order_pdf(p, ref, user)
        name = file_name("Work-Order", p, ref)
        log = send_logged(p.vendor.email, "work_order", "Work order %s — please proceed — RedEye Digi Guard" % ref,
                          "vendor_order", {"p": p, "v": p.vendor, "sub": p.job.subscription, "ref": ref,
                                           "address": site_address(p.job.subscription), "system": system_text(p.job),
                                           "total": inr(p.total), "complete_by": long_date(p.complete_by)},
                          user, attachments=[(name, pdf)], proposal=p)
        if log.status == "failed":
            return None, log
        p.order_ref, p.ordered_by, p.ordered_at = ref, user, timezone.now()
        p.order_pdf.save(name, ContentFile(pdf), save=False)
        p.status, p.payment_status, p.payment_requested_at = P.ORDERED, P.PAY_REQUESTED, timezone.now()
        p.save()
        workflow.request_vendor(p.job_id, user, p.vendor, "Work order %s · Rs. %s" % (ref, inr(p.total)),
                                materials=[{"item": i["item"], "qty": i["qty"]} for i in p.items])
        sub = p.job.subscription
        workflow.notify(workflow.users_with("pay_vendors"),
                        "Vendor payment to make: Rs. %s to %s for %s (work order %s)." % (
                            inr(p.total), p.vendor.name, sub.name, ref), _client_link(p))
    return p, log


def record_payment(pk, user, data, proof=None):
    with transaction.atomic():
        p = _locked(pk, {P.ORDERED})
        if p.payment_status != P.PAY_REQUESTED:
            raise ProposalError("This vendor has already been paid.")
        p.paid_amount, p.paid_on = data["paid_amount"], data["paid_on"]
        p.paid_mode, p.paid_reference = data["paid_mode"], data.get("paid_reference", "").strip()
        p.paid_note = (data.get("paid_note") or "").strip()[:300]
        if proof is not None:
            p.payment_proof.save(proof.name, proof, save=False)
        p.paid_by, p.paid_at, p.payment_status = user, timezone.now(), P.PAY_PAID
        p.save()
        sub = p.job.subscription
        _event(p.job, user, "Accounts paid vendor %s Rs. %s (%s %s) on %s." % (
            p.vendor.name, inr(p.paid_amount), p.paid_mode, p.paid_reference, short_date(p.paid_on)))
        workflow.notify(workflow.users_with("manage_clients"), "Vendor paid: %s — Rs. %s for %s (%s)." % (
            p.vendor.name, inr(p.paid_amount), sub.name, p.paid_mode), _client_link(p))
    log = None
    if data.get("tell_vendor", True):
        log = send_logged(p.vendor.email, "vendor_payment", "Payment advice — work order %s — RedEye Digi Guard"
                          % p.order_ref, "vendor_payment",
                          {"p": p, "v": p.vendor, "amount": inr(p.paid_amount), "words": rupees_in_words(p.paid_amount),
                           "paid_on": short_date(p.paid_on), "total": inr(p.total)}, user, proposal=p)
    return p, log


def cancel(pk, user, note="", tell_vendor=True):
    with transaction.atomic():
        p = _locked(pk, set(P.OPEN) | {P.DECLINED, P.NOT_APPROVED})
        was_open = p.status in P.OPEN
        p.status, p.cancel_note, p.cancelled_at = P.CANCELLED, (note or "").strip()[:300], timezone.now()
        p.save()
        _event(p.job, user, "Proposal %s to %s closed." % (p.ref, p.vendor.name) + (" Note: " + note if note else ""))
    log = None
    if tell_vendor and was_open and p.vendor.email:
        log = send_logged(p.vendor.email, "proposal_cancel", "Proposal %s withdrawn — RedEye Digi Guard" % p.ref,
                          "vendor_cancel", {"p": p, "v": p.vendor}, user, proposal=p)
    return p, log


def default_dates(job):
    today = timezone.localdate()
    complete = job.subscription.delivery_date if job.subscription.delivery_date and \
        job.subscription.delivery_date > today else today + datetime.timedelta(days=7)
    return complete, min(complete, today + datetime.timedelta(days=3))
