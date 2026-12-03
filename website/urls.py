from django.conf import settings
from django.urls import path, re_path

from . import views

private_prefix = settings.PRIVATE_MEDIA_URL.strip("/")

urlpatterns = [
    path("", views.index, name="index"),
    path("careers/", views.careers_page, name="careers-share"),
    path("careers/<slug:slug>/", views.job_page, name="job-share"),
    path("distributor/", views.distributor_page, name="distributor"),
    path("services/", views.section_page, {"page": "services"}, name="services-page"),
    path("sectors/", views.section_page, {"page": "sectors"}, name="sectors-page"),
    path("plans/", views.section_page, {"page": "plans"}, name="plans-page"),
    path("subscribe/", views.section_page, {"page": "subscribe"}, name="subscribe-page"),
    path("contact/", views.section_page, {"page": "contact"}, name="contact-page"),
    path("privacy-policy/", views.privacy_policy, name="privacy-policy"),
    path("robots.txt", views.robots_txt, name="robots-txt"),
    path("sitemap.xml", views.sitemap_xml, name="sitemap"),
    path("favicon.ico", views.favicon, name="favicon"),
    re_path(r"^(?P<name>google[0-9a-f]{16}\.html)$", views.google_verification, name="google-verification"),
    path("api/enquiry/", views.api_enquiry, name="api-enquiry"),
    path("api/subscription/", views.api_subscription, name="api-subscription"),
    path("api/upi-qr/", views.api_upi_qr, name="api-upi-qr"),
    path("api/post-offices/", views.api_post_offices, name="api-post-offices"),
    path("api/apply/", views.api_apply, name="api-apply"),
    path("api/distributor/", views.api_distributor, name="api-distributor"),
    re_path(r"^%s/(?P<path>.+)$" % private_prefix, views.private_media, name="private-media"),
]
