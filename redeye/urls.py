from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path

from erp import (views_client as erp_client, views_live as erp_live, views_purchase as erp_purchase,
                 views_recruit as erp_recruit)
from website.filepreview import file_preview
from website.views import serve_public_media

admin.site.site_header = "RedEye Digi Guard — Admin"
admin.site.site_title = "RedEye Digi Guard Admin"
admin.site.index_title = "Website management"

urlpatterns = [
    # must come before admin/ so the admin does not treat it as a missing page
    path("admin/file-preview/", file_preview, name="file-preview"),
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
    # the streaming server (MediaMTX) asks here who may send / watch the live picture
    path("live/auth/", erp_live.media_auth, name="live_media_auth"),
    path("", include("website.urls")),
]

if settings.SERVE_MEDIA:
    urlpatterns += [
        re_path(r"^media/(?P<path>.+)$", serve_public_media, name="public-media"),
    ]
