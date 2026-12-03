from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path

from erp import (views_client as erp_client, views_live as erp_live, views_purchase as erp_purchase,
                 views_recruit as erp_recruit, views_refund as erp_refund, views_renewal as erp_renewal)
from website.filepreview import file_preview
from website.views import serve_public_media


def admin_login(request, extra_context=None):
    """The admin's login page with the staff portal's lock: after repeated wrong passwords for a user name (or from
    one address) further tries are refused for 15 minutes."""
    from django.http import HttpResponse

    from erp import services
    from website.security import client_ip

    if request.method != "POST":
        return admin.site.login(request, extra_context)
    ident, ip = request.POST.get("username", ""), client_ip(request)
    if services.login_locked(ident, ip):
        return HttpResponse("Too many wrong passwords. Please wait 15 minutes and try again.", status=429,
                            content_type="text/plain; charset=utf-8")
    response = admin.site.login(request, extra_context)
    if request.user.is_authenticated and request.user.is_staff:
        services.login_succeeded(ident, ip)
    else:
        services.login_failed(ident, ip)
    return response


admin.site.site_header = "RedEye Digi Guard — Admin"
admin.site.site_title = "RedEye Digi Guard Admin"
admin.site.index_title = "Website management"

urlpatterns = [
    # must come before admin/ so the admin does not treat it as a missing page
    path("admin/file-preview/", file_preview, name="file-preview"),
    path("admin/login/", admin_login),
    path("admin/", admin.site.urls),
    path("erp/", include("erp.urls")),
    # job applicant's offer letter page (link in the offer email; no login)
    path("offer/<str:token>/", erp_recruit.offer_response, name="offer_response"),
    path("offer/<str:token>/letter.pdf", erp_recruit.offer_letter_public, name="offer_letter_public"),
    # vendor's proposal page (link in the proposal email; no login)
    path("vendor-proposal/<str:token>/", erp_purchase.vendor_proposal, name="vendor_proposal"),
    path("vendor-proposal/<str:token>/bill.pdf", erp_purchase.vendor_proposal_pdf, name="vendor_proposal_pdf"),
    # client portal: log in with the Subscription form's mobile number
    path("client/", erp_client.client_home, name="client_home"),
    path("client/login/", erp_client.client_login, name="client_login"),
    path("client/logout/", erp_client.client_logout, name="client_logout"),
    path("client/password/", erp_client.client_password, name="client_password"),
    path("client/forgot/", erp_client.client_forgot, name="client_forgot"),
    path("client/reset/<str:uidb64>/<str:token>/", erp_client.client_reset, name="client_reset"),
    path("client/live/", erp_live.client_live_status, name="client_live_status"),
    path("client/live/join/", erp_live.client_live_join, name="client_live_join"),
    path("client/live/ping/", erp_live.client_live_ping, name="client_live_ping"),
    # refund request form in the website footer (code emailed to the Subscription form's email first)
    path("api/refund/code/", erp_refund.api_refund_code, name="api-refund-code"),
    path("api/refund/verify/", erp_refund.api_refund_verify, name="api-refund-verify"),
    path("api/refund/submit/", erp_refund.api_refund_submit, name="api-refund-submit"),
    # Subscription form → Renewal (code emailed to the Subscription form's email first) and the UPI QR
    path("api/renewal/code/", erp_renewal.api_renewal_code, name="api-renewal-code"),
    path("api/renewal/verify/", erp_renewal.api_renewal_verify, name="api-renewal-verify"),
    path("api/renewal/submit/", erp_renewal.api_renewal_submit, name="api-renewal-submit"),
    # the streaming server (MediaMTX) asks here who may send / watch the live picture
    path("live/auth/", erp_live.media_auth, name="live_media_auth"),
    path("", include("website.urls")),
]

if settings.SERVE_MEDIA:
    urlpatterns += [
        re_path(r"^media/(?P<path>.+)$", serve_public_media, name="public-media"),
    ]
