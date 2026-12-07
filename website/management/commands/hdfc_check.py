"""Checks the HDFC SmartGateway keys in .env by asking HDFC for a Rs. 1 payment page:
    python manage.py hdfc_check                 are the keys accepted? (nothing is charged)
    python manage.py hdfc_check --pay           also shows the Rs. 1 payment link, to try a real payment
    python manage.py hdfc_check --order RDGT…   the status of that payment at HDFC
It never shows the key, and the Rs. 1 order is never a client's subscription or renewal."""
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from website import gateway

CUSTOMER = "rdgtest"


class Command(BaseCommand):
    help = "Checks the HDFC SmartGateway keys (nothing is charged unless you pay the Rs. 1 link yourself)."

    def add_arguments(self, parser):
        parser.add_argument("--pay", action="store_true", help="show the Rs. 1 payment link")
        parser.add_argument("--order", default="", help="show the status of this test order")

    def handle(self, *args, **o):
        m = gateway.mode()
        if m not in gateway.HOSTS:
            raise CommandError("HDFC is not switched on: set HDFC_SG_MODE (uat or live), HDFC_SG_MERCHANT_ID and "
                               "HDFC_SG_API_KEY in .env.")
        self.stdout.write("Mode: %s   Merchant ID: %s   Client ID: %s" % (
            m, settings.HDFC_SG_MERCHANT_ID, gateway.client_id()))
        try:
            if o["order"]:
                res = gateway._call("GET", "/orders/%s" % o["order"], cust=CUSTOMER)
                self.stdout.write("%s: %s, Rs. %s" % (res.get("order_id"), res.get("status"), res.get("amount")))
                return
            order = "RDGT" + timezone.localdate().strftime("%y%m%d") + secrets.token_hex(3).upper()
            res = gateway._call("POST", "/session", {
                "order_id": order, "amount": "1.00", "customer_id": CUSTOMER, "customer_email": "info@redeyedigiguard.com",
                "customer_phone": "9999999999", "payment_page_client_id": gateway.client_id(), "action": "paymentPage",
                "return_url": "https://www.redeyedigiguard.com/pay/return/", "description": "RedEye test payment",
                "first_name": "Test"}, CUSTOMER)
        except gateway.GatewayError as e:
            raise CommandError("HDFC did not accept it: %s" % e)
        link = str((res.get("payment_links") or {}).get("web") or "")
        if not link.startswith("https://"):
            raise CommandError("HDFC answered, but without a payment page.")
        self.stdout.write("HDFC accepted the keys. Test order: %s" % order)
        if o["pay"]:
            self.stdout.write("Pay Rs. 1 here: %s" % link)
        self.stdout.write("Webhook username / password in .env: %s" % (
            "set" if settings.HDFC_SG_WEBHOOK_USER and settings.HDFC_SG_WEBHOOK_PASSWORD else "NOT set yet"))
