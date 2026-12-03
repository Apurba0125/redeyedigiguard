"""Sending ERP emails (HTML + plain text + PDF attachments) from info@redeyedigiguard.com, with a copy
of every email kept in EmailLog — sent, saved (email not set up) or failed."""
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import EmailLog, LetterSettings


def email_ready():
    return bool(getattr(settings, "EMAIL_CONFIGURED", False))


REDACTED = "(Not kept: this email held a one-time code, a password or a password link.)"


def send_logged(to, kind, subject, template, ctx, user, attachments=(), recruitment=None, proposal=None,
                log_subject=None, redact=False):
    """redact: the email carries a one-time code or a password link — the log keeps who / when / status only,
    never the code or the link (staff can read the log)."""
    cfg = LetterSettings.load()
    ctx = {"cfg": cfg, **ctx}
    html = render_to_string("erp/emails/%s.html" % template, ctx)
    text = render_to_string("erp/emails/%s.txt" % template, ctx)
    msg = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [to],
                                 reply_to=[getattr(settings, "EMAIL_REPLY_TO", cfg.contact_email)])
    msg.attach_alternative(html, "text/html")
    for name, data in attachments:
        msg.attach(name, data, "application/pdf")
    status, error = ("sent" if email_ready() else "saved"), ""
    try:
        msg.send(fail_silently=False)
    except Exception as exc:  # network / login problems: tell the user, keep the record
        status, error = "failed", str(exc)[:300] or exc.__class__.__name__
    if redact:
        html = text = REDACTED
    return EmailLog.objects.create(recruitment=recruitment, proposal=proposal, kind=kind, to=to,
                                   subject=(log_subject or subject)[:200], body_html=html, body_text=text,
                                   attachment=", ".join(n for n, _ in attachments)[:120], status=status,
                                   error=error, sent_by=user if getattr(user, "is_authenticated", False) else None)
