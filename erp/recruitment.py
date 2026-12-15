"""
Recruitment for a job application, step by step:

1. Interview invitation email (date, time, online link or office address, documents to bring).
2. Offer letter: a PDF on the company letterhead, emailed with an "Accept / decline" link.
3. The applicant accepts (or HR marks it accepted) -> joining letter PDF with the e-signature, emailed.
4. The Super Admin can still change an accepted offer (salary, joining date, place of work …): the offer stays
   accepted, a revised letter is emailed, and the letters it replaced are kept (OfferRevision).

Emails go out from info@redeyedigiguard.com (settings.DEFAULT_FROM_EMAIL). Every email is kept in EmailLog.
"""
import io
import secrets
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from website.models import Counter

from .models import LetterSettings, OfferRevision, Recruitment

LETTERHEAD = Path(__file__).resolve().parent / "letters" / "letterhead.jpg"


class StepError(Exception):
    """A step that is not allowed now (shown to HR as a message)."""


# ---------------------------------------------------------------------------
# Money in Indian style: 1,30,000 and "One Lakh Thirty Thousand"
# ---------------------------------------------------------------------------

def inr(n):
    s = str(int(n or 0))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_100(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _below_1000(n):
    out = []
    if n >= 100:
        out.append(_ONES[n // 100] + " Hundred")
        n %= 100
    if n:
        out.append(_below_100(n))
    return " ".join(out)


def rupees_in_words(n):
    n = int(n or 0)
    if n == 0:
        return "Rupees Zero Only"
    parts = []
    for size, name in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        if n >= size:
            parts.append("%s %s" % (_below_1000(n // size) if size == 10 ** 7 else _below_100(n // size), name))
            n %= size
    if n:
        parts.append(_below_1000(n))
    return "Rupees %s Only" % " ".join(parts)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def lines(text):
    return [ln.strip(" \t-•") for ln in (text or "").splitlines() if ln.strip(" \t-•")]


def long_date(d):
    return d.strftime("%A, %d %B %Y").replace(" 0", " ") if d else ""


def short_date(d):
    return d.strftime("%d %B %Y").lstrip("0") if d else ""


def clock(t):
    return t.strftime("%I:%M %p").lstrip("0") if t else ""


def next_ref(kind):
    """RDG/HR/OL/2026/0001 (offer) or RDG/HR/JL/2026/0001 (joining) — numbers never reused."""
    year = timezone.localdate().year
    with transaction.atomic():
        c, _ = Counter.objects.select_for_update().get_or_create(name="letter_%s_%d" % (kind, year))
        c.value += 1
        c.save(update_fields=["value"])
    return "RDG/HR/%s/%d/%04d" % (kind, year, c.value)


def recruitment_for(application):
    rec, _ = Recruitment.objects.get_or_create(application=application)
    return rec


def offer_link(rec, request=None):
    path = reverse("offer_response", args=[rec.offer_token])
    return request.build_absolute_uri(path) if request is not None else settings.SITE_URL + path


# ---------------------------------------------------------------------------
# PDF letters on the letterhead
# ---------------------------------------------------------------------------

def _styles():
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_JUSTIFY, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle

    ink = colors.HexColor("#0f172a")
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=10, leading=13.4, textColor=ink)
    return {
        "body": ParagraphStyle("body", parent=base, alignment=TA_JUSTIFY, spaceAfter=4),
        "right": ParagraphStyle("right", parent=base, alignment=TA_RIGHT),
        "plain": ParagraphStyle("plain", parent=base),
        "small": ParagraphStyle("small", parent=base, fontSize=9, leading=12, textColor=colors.HexColor("#475569")),
        "subject": ParagraphStyle("subject", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=15,
                                  textColor=colors.HexColor("#0b2a55"), spaceBefore=5, spaceAfter=5),
        "cell": ParagraphStyle("cell", parent=base, fontSize=9.5, leading=12.5),
        "cellb": ParagraphStyle("cellb", parent=base, fontSize=9.5, leading=12.5, fontName="Helvetica-Bold"),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=14, bulletIndent=2, spaceAfter=2),
    }


def _esc(text):
    from xml.sax.saxutils import escape
    return escape(str(text or ""))


def _build_pdf(story_fn, title):
    """A4 PDF: the letterhead on every page, the letter text inside its blank area."""
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate

    W, H = A4
    left, right, top, bottom = 58, 58, 196, 100  # keeps text clear of the header and the footer waves

    def background(canvas, doc):
        canvas.saveState()
        if LETTERHEAD.exists():
            iw, ih = 1086, 1448  # image size; fill the page height, centre the width
            w = iw * H / ih
            canvas.drawImage(str(LETTERHEAD), (W - w) / 2, 0, width=w, height=H)
        if doc.page > 1:
            canvas.setFont("Helvetica", 8)
            canvas.drawRightString(W - right, bottom - 14, "Page %d" % doc.page)
        canvas.restoreState()

    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, title=title, author="Red Eye Digi Guard Private Limited",
                          leftMargin=left, rightMargin=right, topMargin=top, bottomMargin=bottom)
    frame = Frame(left, bottom, W - left - right, H - top - bottom, id="body", leftPadding=0, rightPadding=0,
                  topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="letter", frames=[frame], onPage=background)])
    doc.build(story_fn(W - left - right))
    return buf.getvalue()


def _head(rec, ref, st, width):
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    a = rec.application
    t = Table([[Paragraph("<b>Ref:</b> %s" % _esc(ref), st["plain"]),
                Paragraph("<b>Date:</b> %s" % short_date(timezone.localdate()), st["right"])]],
              colWidths=[width * 0.62, width * 0.38])
    t.setStyle(TableStyle([("ALIGN", (1, 0), (1, 0), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    to = "To,<br/><b>%s</b><br/>%s<br/>Mobile: %s &nbsp;·&nbsp; Email: %s" % (
        _esc(a.name), _esc(a.address), _esc(a.phone), _esc(a.email))
    return [t, Spacer(1, 6), Paragraph(to, st["plain"])]


def _terms_table(rows, st, width):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    data = [[Paragraph(_esc(k), st["cellb"]), Paragraph(v, st["cell"])] for k, v in rows if v]
    t = Table(data, colWidths=[width * 0.32, width * 0.68])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#c7d2e4")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3fb")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _signature(cfg, st, lead=()):
    """The sign-off; `lead` (the closing paragraph) stays on the same page as the signature."""
    from reportlab.platypus import Image, KeepTogether, Paragraph, Spacer

    parts = list(lead) + [Spacer(1, 4), Paragraph("For <b>%s</b>" % _esc(cfg.company_name), st["plain"])]
    img = None
    if cfg.signature:
        try:
            with cfg.signature.open("rb") as fh:
                data = io.BytesIO(fh.read())
            from reportlab.lib.utils import ImageReader
            iw, ih = ImageReader(data).getSize()
            data.seek(0)
            scale = min(150.0 / iw, 52.0 / ih)
            img = Image(data, width=iw * scale, height=ih * scale, hAlign="LEFT")
        except Exception:  # a broken image must not stop the letter
            img = None
    parts.append(img if img is not None else Spacer(1, 36))
    parts.append(Paragraph("<b>%s</b><br/>%s" % (_esc(cfg.signatory_name), _esc(cfg.signatory_designation)),
                           st["plain"]))
    return KeepTogether(parts)


def _common_terms(rec, joining=False):
    rows = [
        ("Position", _esc(rec.designation)),
        ("Monthly salary (gross)", "Rs. %s/- (%s)" % (inr(rec.monthly_salary), rupees_in_words(rec.monthly_salary))
         if rec.monthly_salary else ""),
        ("Date of joining", short_date(rec.joining_date)),
        ("Place of work", _esc(rec.work_location)),
        ("Working hours / shift", _esc(rec.duty_timing)),
        ("Probation period", "%d month%s" % (rec.probation_months, "" if rec.probation_months == 1 else "s")
         if rec.probation_months else ""),
        ("Reports to", _esc(rec.reporting_to)),
    ]
    if joining:  # the joining date and address are already in the letter's first paragraph
        rows = [r for r in rows if r[0] not in ("Date of joining", "Place of work")]
    return rows


def offer_pdf(rec, ref, revised=None):
    """revised: {"old_ref", "old_date", "changes", "note"} for an accepted offer the Super Admin changed."""
    from reportlab.platypus import Paragraph, Spacer

    cfg = LetterSettings.load()
    st = _styles()
    a = rec.application

    def story(width):
        s = _head(rec, ref, st, width)
        s.append(Paragraph("Subject: %s of Employment — %s" % ("Revised Offer" if revised else "Offer",
                                                               _esc(rec.designation)), st["subject"]))
        s.append(Paragraph("Dear %s," % _esc(a.name), st["plain"]))
        s.append(Spacer(1, 6))
        held = (" and the interview held on %s" % short_date(rec.interview_date)) if rec.interview_date else ""
        if revised:
            s += _what_changed(st, revised)
        else:
            s.append(Paragraph(
                "With reference to your application%s, we are pleased to offer you the position of <b>%s</b> at "
                "<b>%s</b> on the following terms and conditions:" % (
                    held, _esc(rec.designation), _esc(cfg.company_name)), st["body"]))
        s.append(_terms_table(_common_terms(rec), st, width))
        s.append(Spacer(1, 6))
        for ln in lines(rec.other_terms):
            s.append(Paragraph(_esc(ln), st["bullet"], bulletText="•"))
        s.append(Paragraph(
            "This letter replaces your earlier offer letter. Its other conditions (verification, company rules and "
            "confidentiality) stay the same." if revised else
            "This appointment is subject to verification of your documents and, where the post requires it, "
            "police verification. You will be governed by the company's rules and policies in force from time to "
            "time, and you will keep all client and company information strictly confidential.", st["body"]))
        valid = ("This offer is valid until <b>%s</b>. Please confirm your acceptance by clicking <b>Accept offer</b> "
                 "in the email we sent you, or by replying to %s. " % (short_date(rec.offer_valid_until),
                                                                       _esc(cfg.contact_email))
                 if rec.offer_valid_until else "")
        end = "We look forward to welcoming you to the RedEye Digi Guard team."
        if revised:
            valid, end = "", "For any question, call %s or write to %s." % (
                _esc(cfg.contact_phone), _esc(cfg.contact_email))
        closing = Paragraph(valid + end, st["body"])
        s.append(_signature(cfg, st, lead=[closing]))
        return s

    return _build_pdf(story, "Offer letter — %s" % a.name)


def _what_changed(st, revised):
    from reportlab.platypus import Paragraph

    old = ""
    if revised["old_ref"]:
        dated = " dated %s" % short_date(revised["old_date"]) if revised["old_date"] else ""
        old = " (Ref. %s%s)" % (_esc(revised["old_ref"]), dated)
    out = [Paragraph("The offer you accepted%s is revised as follows:" % old, st["body"])]
    joining_only = [label for _, label in REVISE_JOINING_FIELDS]  # these are in the joining letter
    for what, before, after in revised["changes"]:
        if what in joining_only and len(revised["changes"]) > 1:
            continue
        text = ("as listed below" if what == OTHER_TERMS else
                "from %s to <b>%s</b>" % (_esc(before or "not given"), _esc(after or "not given")))
        # the letter's font has no rupee sign
        out.append(Paragraph("<b>%s:</b> %s" % (_esc(what), text.replace("₹", "Rs. ")), st["bullet"], bulletText="•"))
    if revised["note"]:
        out.append(Paragraph(_esc(revised["note"]), st["body"]))
    out.append(Paragraph("From the date of this letter, your terms and conditions are:", st["body"]))
    return out


def joining_pdf(rec, ref, offer=None):
    """offer: (reference, date) of the offer letter it follows; by default the one in force."""
    from reportlab.platypus import Paragraph, Spacer

    cfg = LetterSettings.load()
    st = _styles()
    a = rec.application

    def story(width):
        s = _head(rec, ref, st, width)
        s.append(Paragraph("Subject: Joining Letter — %s" % _esc(rec.designation), st["subject"]))
        s.append(Paragraph("Dear %s," % _esc(a.name), st["plain"]))
        s.append(Spacer(1, 6))
        offer_ref, when = offer or (rec.offer_ref, offer_date(rec))
        when = short_date(when)
        s.append(Paragraph(
            "Thank you for accepting our offer%s. We are pleased to confirm your appointment as <b>%s</b> at <b>%s</b>. "
            "Please report on <b>%s</b> at <b>%s</b> at the address below." % (
                (" (Ref. %s dated %s)" % (_esc(offer_ref), when)) if offer_ref else "", _esc(rec.designation),
                _esc(cfg.company_name), long_date(rec.joining_date), clock(rec.reporting_time)), st["body"]))
        s.append(Paragraph("<b>Reporting address:</b> %s" % _esc(rec.reporting_address), st["body"]))
        s.append(_terms_table(_common_terms(rec, joining=True), st, width))
        docs = lines(rec.joining_documents)
        if docs:
            from reportlab.platypus import Table, TableStyle

            s.append(Spacer(1, 6))
            s.append(Paragraph("<b>Please bring the following on your joining day:</b>", st["plain"]))
            s.append(Spacer(1, 2))
            cells = [Paragraph(_esc(ln), st["bullet"], bulletText="•") for ln in docs]
            if len(cells) % 2:
                cells.append("")
            half = len(cells) // 2  # two columns, read down the left column first
            grid = Table([[cells[i], cells[half + i]] for i in range(half)], colWidths=[width / 2, width / 2])
            grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                      ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                      ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
            s.append(grid)
        s.append(Spacer(1, 6))
        closing = Paragraph(
            "On joining, HR will complete your employee record and issue your employee code. For any question, "
            "call %s or write to %s. Welcome to RedEye Digi Guard — we wish you a long and successful career with "
            "us." % (_esc(cfg.contact_phone), _esc(cfg.contact_email)), st["body"])
        s.append(_signature(cfg, st, lead=[closing]))
        return s

    return _build_pdf(story, "Joining letter — %s" % a.name)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

from .mailer import email_ready  # noqa: E402  (kept here: views import it from this module)


def deliver(rec, kind, subject, template, ctx, user, attachment=None, attachments=()):
    """Send one email to the applicant (HTML + plain text, optional PDFs) and keep a copy in EmailLog."""
    from .mailer import send_logged

    return send_logged(rec.application.email, kind, subject, template,
                       {"a": rec.application, "rec": rec, **ctx}, user,
                       attachments=[attachment] if attachment else attachments, recruitment=rec)


def _sync_application(rec, status, note):
    a = rec.application
    a.status = status
    a.admin_notes = ((a.admin_notes or "") + "\n" + note).strip()
    a.save(update_fields=["status", "admin_notes"])


def _file_name(prefix, rec):
    return "%s-%s.pdf" % (prefix, "-".join(rec.application.name.split())[:50] or rec.pk)


# ---------------------------------------------------------------------------
# The steps
# ---------------------------------------------------------------------------

def send_interview(rec, data, user):
    if rec.stage not in (Recruitment.APPLIED, Recruitment.INTERVIEW):
        raise StepError("The interview can only be scheduled before an offer is sent.")
    for k in ("interview_date", "interview_time", "interview_mode", "meeting_link", "interview_address",
              "interview_documents", "interview_note"):
        setattr(rec, k, data.get(k) or ("" if k not in ("interview_date", "interview_time") else None))
    again = rec.interview_emails > 0
    subject = "%s: %s — RedEye Digi Guard" % ("Interview rescheduled" if again else "Interview invitation",
                                              rec.application.position)
    log = deliver(rec, "interview", subject, "interview", {
        "again": again, "date": long_date(rec.interview_date), "time": clock(rec.interview_time),
        "documents": lines(rec.interview_documents)}, user)
    if log.status != "failed":
        rec.stage = Recruitment.INTERVIEW
        rec.interview_sent_at = timezone.now()
        rec.interview_emails += 1
        rec.save()
        _sync_application(rec, "in_progress", "Interview %s for %s %s (%s)." % (
            "rescheduled" if again else "scheduled", short_date(rec.interview_date), clock(rec.interview_time),
            rec.get_interview_mode_display()))
    return log


OFFER_FIELDS = ("designation", "monthly_salary", "joining_date", "work_location", "duty_timing", "probation_months",
                "reporting_to", "offer_valid_until", "other_terms")


def apply_offer(rec, data):
    for k in OFFER_FIELDS:
        setattr(rec, k, data.get(k))
    rec.other_terms = rec.other_terms or ""
    rec.reporting_to = rec.reporting_to or ""


def send_offer(rec, data, user, request=None):
    if rec.stage not in (Recruitment.INTERVIEW, Recruitment.OFFERED, Recruitment.DECLINED):
        raise StepError("Schedule the interview first; an offer is sent after it.")
    apply_offer(rec, data)
    ref = next_ref("OL")
    pdf = offer_pdf(rec, ref)
    rec.offer_token = secrets.token_urlsafe(32)
    name = _file_name("Offer-Letter", rec)
    log = deliver(rec, "offer", "Offer letter: %s — RedEye Digi Guard" % rec.designation, "offer", {
        "salary": inr(rec.monthly_salary), "salary_words": rupees_in_words(rec.monthly_salary),
        "joining": long_date(rec.joining_date), "valid_until": short_date(rec.offer_valid_until),
        "link": offer_link(rec, request)}, user, attachment=(name, pdf))
    if log.status != "failed":
        rec.offer_ref = ref
        rec.offer_pdf.save(name, ContentFile(pdf), save=False)
        rec.stage = Recruitment.OFFERED
        rec.offer_sent_at = timezone.now()
        rec.offer_response_at, rec.offer_response_note = None, ""
        rec.save()
        _sync_application(rec, "in_progress", "Offer letter %s sent (Rs. %s per month)." % (ref, inr(rec.monthly_salary)))
    else:
        rec.refresh_from_db()  # nothing changes if the email failed
    return log


def respond_offer(rec, accept, note="", by_hr=None):
    if rec.stage != Recruitment.OFFERED:
        raise StepError("This offer has already been answered.")
    if rec.offer_expired and by_hr is None:
        raise StepError("This offer expired on %s." % short_date(rec.offer_valid_until))
    rec.stage = Recruitment.ACCEPTED if accept else Recruitment.DECLINED
    rec.offer_response_at = timezone.now()
    rec.offer_response_note = (note or "")[:300]
    rec.save(update_fields=["stage", "offer_response_at", "offer_response_note", "updated_at"])
    who = "marked by HR" if by_hr else "by the applicant"
    _sync_application(rec, "in_progress", "Offer %s %s%s." % ("accepted" if accept else "declined", who,
                                                               (": " + note) if note else ""))
    a = rec.application
    # an accepted offer also pops up on their screen (views_recruit.offer_popup)
    _tell_hr(by_hr, "%s: %s — %s%s" % ("Offer accepted" if accept else "Offer declined", a.name, rec.designation,
                                       (" · " + note[:80]) if note else ""), a)


def _tell_hr(actor, message, application):
    """The bell of every HR login and the Super Admin, except the person who did it."""
    from django.contrib.auth import get_user_model

    from .workflow import notify, users_with

    users = users_with("manage_hr_records") + list(get_user_model().objects.filter(is_superuser=True, is_active=True))
    notify([u for u in users if u != actor], message, reverse("erp:job_application", args=[application.pk]))


# ---------------------------------------------------------------------------
# The Super Admin changes an accepted offer
# ---------------------------------------------------------------------------

OTHER_TERMS = "Other terms"
REVISE_FIELDS = [("designation", "Position"), ("monthly_salary", "Monthly salary"), ("joining_date", "Date of joining"),
                 ("work_location", "Place of work"), ("duty_timing", "Working hours"),
                 ("probation_months", "Probation"), ("reporting_to", "Reports to"), ("other_terms", OTHER_TERMS)]
REVISE_JOINING_FIELDS = [("reporting_time", "Reporting time"), ("reporting_address", "Report at")]
NOT_TEXT = ("monthly_salary", "joining_date", "probation_months", "reporting_time")


def offer_date(rec):
    """The date on the offer letter in force (the revised one, if it was changed)."""
    last = rec.revisions.first()
    at = last.at if last else rec.offer_sent_at
    return timezone.localtime(at).date() if at else None


def _shown(name, value):
    if value in (None, ""):
        return ""
    if name == "monthly_salary":
        return "₹" + inr(value)
    if name == "joining_date":
        return short_date(value)
    if name == "reporting_time":
        return clock(value)
    if name == "probation_months":
        return "%d month%s" % (value, "" if value == 1 else "s")
    return "; ".join(lines(value)) if name == "other_terms" else str(value)


def apply_revision(rec, data):
    """Put the new terms on rec (not saved) and return what changed: [[what, before, after], …]."""
    changes = []
    for name, label in REVISE_FIELDS + (REVISE_JOINING_FIELDS if rec.stage == Recruitment.JOINING else []):
        new = data.get(name)
        if new is None and name not in NOT_TEXT:
            new = ""
        before, after = _shown(name, getattr(rec, name)), _shown(name, new)
        if before != after:
            changes.append([label, before, after])
            setattr(rec, name, new)
    if not changes:
        raise StepError("Nothing is different from the letter already sent, so nothing was changed.")
    return changes


def _revised(rec, changes, note):
    return {"old_ref": rec.offer_ref, "old_date": offer_date(rec), "changes": changes, "note": note}


def revision_preview(rec, data):
    changes = apply_revision(rec, data)
    return offer_pdf(rec, "DRAFT — not sent", _revised(rec, changes, data.get("note") or ""))


@transaction.atomic
def revise_offer(pk, data, user):
    """Change an accepted offer. It stays accepted; the employee is emailed the revised letter (and the joining
    letter again, if it was already sent). Nothing changes if the email fails."""
    rec = Recruitment.objects.select_for_update().get(pk=pk)
    if rec.stage not in (Recruitment.ACCEPTED, Recruitment.JOINING):
        raise StepError("This offer is not accepted yet: use “Change and send the offer again”.")
    old_salary, note = rec.monthly_salary, (data.get("note") or "").strip()[:300]
    changes = apply_revision(rec, data)
    ref, joining = next_ref("OL"), rec.stage == Recruitment.JOINING
    files = [(_file_name("Revised-Offer-Letter", rec), offer_pdf(rec, ref, _revised(rec, changes, note)))]
    if joining:
        files.append((_file_name("Joining-Letter", rec),
                      joining_pdf(rec, rec.joining_ref, (ref, timezone.localdate()))))
    log = deliver(rec, "offer", "Revised offer letter: %s — RedEye Digi Guard" % rec.designation, "offer_revised", {
        "changes": changes, "note": note, "joining_letter": joining}, user, attachments=files)
    if log.status == "failed":
        return log
    OfferRevision.objects.create(
        recruitment=rec, ref=ref, changes=changes, salary_changed=rec.monthly_salary != old_salary, note=note,
        old_ref=rec.offer_ref, old_offer_pdf=rec.offer_pdf.name or "",
        old_joining_pdf=(rec.joining_pdf.name or "") if joining else "", by=user)
    rec.offer_ref = ref
    rec.offer_pdf.save(files[0][0], ContentFile(files[0][1]), save=False)  # the old file stays, see OfferRevision
    if joining:
        rec.joining_pdf.save(files[1][0], ContentFile(files[1][1]), save=False)
    rec.save()
    what = "; ".join("%s %s → %s" % (w, b or "—", a or "—") for w, b, a in changes)
    _sync_application(rec, rec.application.status, "Offer changed by the Super Admin (%s): %s." % (ref, what))
    _tell_hr(user, "Offer changed: %s — %s" % (rec.application.name, what), rec.application)
    return log


def apply_joining(rec, data):
    for k in ("joining_date", "reporting_time", "reporting_address", "joining_documents"):
        setattr(rec, k, data.get(k) or ("" if k in ("reporting_address", "joining_documents") else None))


def send_joining(rec, data, user):
    if rec.stage not in (Recruitment.ACCEPTED, Recruitment.JOINING):
        raise StepError("The joining letter is sent after the offer is accepted.")
    apply_joining(rec, data)
    ref = rec.joining_ref or next_ref("JL")
    pdf = joining_pdf(rec, ref)
    name = _file_name("Joining-Letter", rec)
    log = deliver(rec, "joining", "Joining letter: %s — RedEye Digi Guard" % rec.designation, "joining", {
        "joining": long_date(rec.joining_date), "time": clock(rec.reporting_time),
        "documents": lines(rec.joining_documents)}, user, attachment=(name, pdf))
    if log.status != "failed":
        rec.joining_ref = ref
        rec.joining_pdf.save(name, ContentFile(pdf), save=False)
        rec.stage = Recruitment.JOINING
        rec.joining_sent_at = timezone.now()
        rec.save()
        _sync_application(rec, "done", "Joining letter %s sent: join on %s at %s." % (
            ref, short_date(rec.joining_date), clock(rec.reporting_time)))
    else:
        rec.refresh_from_db()
    return log


def reject(rec):
    if rec.stage in (Recruitment.ACCEPTED, Recruitment.JOINING):
        raise StepError("The offer was accepted; this applicant can no longer be marked as not selected.")
    rec.stage = Recruitment.REJECTED
    rec.save(update_fields=["stage", "updated_at"])
    _sync_application(rec, "rejected", "Marked as not selected.")
