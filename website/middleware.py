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
