from django.conf import settings
from django.urls import path, re_path

from . import views, views_pay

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
    path("terms-and-conditions/", views.policy_page, {"key": "terms"}, name="terms"),
    path("refund-policy/", views.policy_page, {"key": "refund"}, name="refund-policy"),
    path("delivery-policy/", views.policy_page, {"key": "delivery"}, name="delivery-policy"),
    path("robots.txt", views.robots_txt, name="robots-txt"),
    path("sitemap.xml", views.sitemap_xml, name="sitemap"),
    path("favicon.ico", views.favicon, name="favicon"),
    re_path(r"^(?P<name>google[0-9a-f]{16}\.html)$", views.google_verification, name="google-verification"),
    path("api/enquiry/", views.api_enquiry, name="api-enquiry"),
    path("api/subscription/", views.api_subscription, name="api-subscription"),
    path("api/upi-qr/", views.api_upi_qr, name="api-upi-qr"),
    path("api/pay/start/", views_pay.api_pay_start, name="api-pay-start"),
    path("api/pay/status/", views_pay.api_pay_status, name="api-pay-status"),
    path("pay/return/", views_pay.pay_return, name="pay-return"),
    path("pay/webhook/", views_pay.pay_webhook, name="pay-webhook"),
    path("pay/test/<str:order>/", views_pay.pay_simulator, name="pay-simulator"),
    path("api/post-offices/", views.api_post_offices, name="api-post-offices"),
    path("api/apply/", views.api_apply, name="api-apply"),
    path("api/distributor/", views.api_distributor, name="api-distributor"),
    re_path(r"^%s/(?P<path>.+)$" % private_prefix, views.private_media, name="private-media"),
]
