from django.conf import settings
from django.core.exceptions import DisallowedHost

PRIVATE_PATHS = ("/admin/", "/api/", "/erp/", "/offer/", "/vendor-proposal/", "/client/", "/live/")


class RobotsTagMiddleware:
    """Keeps search engines to the real website address.

    The same site also answers on origin.redeyedigiguard.com (CloudFront's origin) and on
    the server's IP address; those copies get "noindex" so Google lists only
    www.redeyedigiguard.com. The admin and form APIs are never indexed either."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.private = PRIVATE_PATHS + ("/" + settings.PRIVATE_MEDIA_URL.strip("/") + "/",)

    def __call__(self, request):
        response = self.get_response(request)
        try:
            host = request.get_host().split(":")[0].lower()
        except DisallowedHost:
            return response
        if host != settings.CANONICAL_HOST or request.path.startswith(self.private):
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response


def _origin(url):
    from urllib.parse import urlsplit

    p = urlsplit(url or "")
    return "%s://%s" % (p.scheme, p.netloc) if p.scheme in ("http", "https") and p.netloc else ""


class SecurityHeadersMiddleware:
    """A Content-Security-Policy for every page (unless the view set its own, e.g. "sandbox" on uploaded files),
    and Permissions-Policy. The policy allows only this site's own scripts (plus the hls.js player from cdnjs),
    no plugins, no <base> tricks, forms posting only to this site, and no framing by other sites.
    DJANGO_CSP in .env replaces the policy; DJANGO_CSP_REPORT_ONLY=1 only reports (for trying a stricter one)."""

    def __init__(self, get_response):
        import os

        self.get_response = get_response
        live = " ".join(sorted({o for o in (_origin(getattr(settings, "LIVE_HLS_URL", "")),
                                            _origin(getattr(settings, "LIVE_WEBRTC_URL", ""))) if o}))
        self.policy = os.environ.get("DJANGO_CSP", "").strip() or "; ".join([
            "default-src 'self'",
            "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com",
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
            "font-src 'self' data: https://fonts.gstatic.com",
            "img-src 'self' data: blob: https:",
            "media-src 'self' blob: https: " + live,
            "connect-src 'self' https: " + live,
            "frame-src 'self' https://www.youtube-nocookie.com https://www.youtube.com",
            "worker-src 'self' blob:",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
        ])
        self.header = ("Content-Security-Policy-Report-Only" if os.environ.get("DJANGO_CSP_REPORT_ONLY") == "1"
                       else "Content-Security-Policy")

    def __call__(self, request):
        response = self.get_response(request)
        # pages only: a PDF with its own policy would not open in Chrome's viewer (files get "sandbox" in views)
        html = response.get("Content-Type", "").startswith("text/html")
        if html and "Content-Security-Policy" not in response:
            same = response.get("X-Frame-Options", "").upper() == "SAMEORIGIN"
            response[self.header] = "%s; frame-ancestors %s" % (self.policy, "'self'" if same else "'none'")
        response.setdefault("Permissions-Policy", "geolocation=(self), camera=(self), microphone=(self), "
                                                  "payment=(), usb=(), interest-cohort=()")
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        return response
