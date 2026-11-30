"""The privacy policy as PDF content — the same text as the web page /privacy-policy/ (website/privacy.py)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def company():
    """The company details from Admin › Site settings (the same values the web page shows)."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "redeye.settings")
    import django

    django.setup()
    from website.models import SiteSettings

    s = SiteSettings.load()
    return {"legal": s.legal_name, "email": s.email, "phone": s.phone, "web": s.website_display,
            "addr1": s.address_line1, "addr2": s.address_line2, "addr3": s.address_line3}


def story(ST, P, bullets, note):
    from reportlab.platypus import Spacer

    from website import privacy

    ctx = privacy.context(company())
    out = [P("Privacy Policy", "chapter"), P("Last updated: %s · %s" % (ctx["updated"], ctx["values"]["web"]),
                                             "small"), Spacer(1, 6)]
    out += note("promise", ctx["promise"])
    for heading, blocks in ctx["sections"]:
        out.append(P(heading, "task"))
        for b in blocks:
            out += bullets(b["items"]) if b["list"] else [P(b["text"])]
    out.append(Spacer(1, 8))
    out.append(P("This policy is also published at %s/privacy-policy/." % ctx["values"]["web"], "small"))
    return out
