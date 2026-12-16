"""HDFC SmartGateway: the subscription amount and renewals paid online (website/gateway.py), renewals approved by
themselves when HDFC confirms them, the renewal schedule and the payment reminders."""
import base64
import datetime
import hashlib
import hmac
import re
from io import StringIO
from unittest import mock
from urllib.parse import quote_plus

from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from website import catalog, gateway
from website.models import GatewayPayment, SiteSettings, Subscription

from . import renewals as RN
from .models import AlertLog, ClientJob, RenewalPayment
from .tests_distributors import LiveClientMixin
from .tests_workflow import WorkflowBase, png

SIM = override_settings(HDFC_SG_MODE="simulator", DEBUG=True)


def new_client_data(exec_code, cams=2):
    today = timezone.localdate()
    return {"name": "Amit Roy", "phone": "9876543210", "email": "amit@example.com", "emergency": "9123456780",
            "addr1": "12 Lake Road", "landmark": "Near park", "district": "North 24 Parganas", "pincode": "700157",
            "postOffice": "Noapara", "police": "Baguiati", "fire": "Salt Lake", "property": "Retail Shop",
            "asset": "A", "planKey": "quarterly", "cams": str(cams), "assetPayType": "Cheque",
            "assetPayDate": today.isoformat(), "chequeNo": "123456", "chequeBank": "State Bank of India",
            "referral": "fme", "exec": exec_code, "delDate": (today + datetime.timedelta(days=15)).isoformat(),
            "delTime": catalog.DELIVERY_SLOTS[0]}


class ModeTests(WorkflowBase):
    def test_mode(self):
        with override_settings(HDFC_SG_MODE="simulator", DEBUG=False):
            self.assertEqual(gateway.mode(), "off")  # the test checkout never runs without DEBUG
        with override_settings(HDFC_SG_MODE="", DEBUG=False):
            self.assertEqual(gateway.mode(), "off")
        with override_settings(HDFC_SG_MODE="uat", HDFC_SG_MERCHANT_ID="", HDFC_SG_API_KEY="k", HDFC_SG_CLIENT_ID="c"):
            self.assertEqual(gateway.mode(), "off")  # keys missing
        with override_settings(HDFC_SG_MODE="uat", HDFC_SG_MERCHANT_ID="m", HDFC_SG_API_KEY="k", HDFC_SG_CLIENT_ID="c"):
            self.assertEqual(gateway.mode(), "uat")
            self.assertEqual(gateway.base_url(), "https://smartgateway.hdfcuat.bank.in")
        # off: the start API refuses, the simulator page does not exist
        self.assertEqual(self.client.post("/api/pay/start/", {"kind": "new"}).status_code, 400)
        self.assertEqual(self.client.get("/pay/test/RDGS000000AAAAAA/").status_code, 404)


@SIM
class NewClientOnlineTests(WorkflowBase):
    def setUp(self):
        super().setUp()
        self.web = Client()

    def start(self, cams=2, client=None):
        return (client or self.web).post("/api/pay/start/", {"kind": "new", "planKey": "quarterly", "cams": cams,
                                                             "name": "Amit Roy", "phone": "9876543210",
                                                             "email": "amit@example.com"})

    def pay(self, order, answer="success", client=None):
        c = client or self.web
        r = c.post("/pay/test/%s/" % order, {"answer": answer})
        self.assertEqual(r.status_code, 302)
        back = c.get(r["Location"])  # /pay/return/ → checks with "HDFC" → back to the form
        self.assertEqual(back.status_code, 302)
        self.assertIn("/subscribe/?paid=%s&k=new" % order, back["Location"])
        return c.get("/api/pay/status/", {"order": order}).json()

    def submit(self, order, client=None, **extra):
        return (client or self.web).post("/api/subscription/", dict(
            new_client_data(self.fme.code), payOrder=order, assetFile=png(), **extra))

    def test_pay_online_then_send_the_form(self):
        self.assertIn("email", self.web.post("/api/pay/start/", {"kind": "new", "planKey": "quarterly",
                                                                  "cams": 2}).json()["errors"])
        res = self.start().json()
        self.assertTrue(res["ok"] and res["test"])
        gp = GatewayPayment.objects.get(order_id=res["order"])
        self.assertEqual(gp.amount, 30267)  # 4500 × 3 × 2 − 5% + 18% GST, worked out on the server
        # not paid yet: the form is refused
        self.assertIn("payOrder", self.submit(res["order"]).json()["errors"])
        st = self.pay(res["order"])
        self.assertEqual((st["status"], st["amount"]), ("paid", 30267))
        # another browser cannot use this payment
        other = Client()
        self.assertEqual(other.get("/api/pay/status/", {"order": res["order"]}).status_code, 404)
        self.assertIn("payOrder", self.submit(res["order"], client=other).json()["errors"])
        # more cameras than paid for: refused
        self.assertIn("payOrder", self.submit(res["order"], cams="3").json()["errors"])
        r = self.submit(res["order"])  # no payment screenshot needed
        self.assertEqual(r.status_code, 200, r.content)
        sub = Subscription.objects.get(pk=r.json()["id"])
        self.assertEqual((sub.payment_type, sub.upi_reference, sub.amount, sub.asset_payment_type),
                         ("HDFC online", res["order"], 30267, "Cheque"))
        self.assertFalse(sub.payment_proof)
        gp.refresh_from_db()
        self.assertEqual(gp.subscription, sub)
        # used once
        self.assertIn("payOrder", self.submit(res["order"]).json()["errors"])
        # Accounts sees it confirmed by HDFC
        page = self.login(self.acc).get(reverse("erp:client_detail", args=[sub.erp_job.pk])).content.decode()
        self.assertIn("Confirmed by HDFC", page)
        page = self.login(self.acc).get(reverse("erp:online_payments")).content.decode()
        self.assertIn(res["order"], page)

    def test_form_limits_can_be_raised_for_the_bank(self):
        cache.clear()
        bad = {"kind": "new"}  # refused by the form, but counted
        codes = [self.web.post("/api/pay/start/", bad).status_code for _ in range(31)]
        self.assertEqual((codes[29], codes[30]), (400, 429))
        with override_settings(FORM_LIMIT_TIMES=20):
            self.assertEqual(self.web.post("/api/pay/start/", bad).status_code, 400)
        cache.clear()

    def test_failed_payment(self):
        res = self.start().json()
        st = self.pay(res["order"], "fail")
        self.assertEqual(st["status"], "failed")
        self.assertIn("payOrder", self.submit(res["order"]).json()["errors"])

    def test_paid_but_form_not_sent_is_listed_for_accounts(self):
        res = self.start().json()
        self.pay(res["order"])
        page = self.login(self.acc).get(reverse("erp:online_payments") + "?tab=unlinked").content.decode()
        self.assertIn(res["order"], page)
        self.assertIn("Form not sent yet", page)


@SIM
class RenewalOnlineTests(LiveClientMixin, WorkflowBase):
    def setUp(self):
        super().setUp()
        self.job = self.live_client(self.fme.code, cams=2, name="Lake Pharmacy")
        self.web = Client()

    def verified(self):
        from .models import RefundCode
        RefundCode.objects.all().delete()
        self.web.post("/api/renewal/code/", {"phone": "98765 00000"})
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)
        r = self.web.post("/api/renewal/verify/", {"phone": "9876500000", "code": code})
        self.assertEqual(r.status_code, 200, r.content)

    def test_renewal_paid_online_is_approved_by_itself(self):
        sub_id = self.job.subscription_id
        # not before the email code
        self.assertEqual(self.web.post("/api/pay/start/", {"kind": "renewal", "sub": sub_id}).status_code, 400)
        self.verified()
        res = self.web.post("/api/pay/start/", {"kind": "renewal", "sub": sub_id}).json()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["amount"], self.job.subscription.renewal_amount["total"])
        before = self.job.paid_until
        mail.outbox.clear()
        r = self.web.post("/pay/test/%s/" % res["order"], {"answer": "success"})
        back = self.web.get(r["Location"])
        self.assertIn("k=renewal", back["Location"])
        rp = RenewalPayment.objects.get(gateway_payment__order_id=res["order"])
        self.job.refresh_from_db()
        self.assertEqual(rp.status, RenewalPayment.APPROVED)
        self.assertIsNone(rp.checked_by)
        self.assertEqual((rp.pay_mode, rp.due_before, rp.due_after), ("HDFC online", before, self.job.paid_until))
        self.assertGreater(self.job.paid_until, before)
        self.assertTrue(any("renewal" in m.subject.lower() for m in mail.outbox))
        st = self.web.get("/api/pay/status/", {"order": res["order"]}).json()
        self.assertEqual((st["status"], st["renewal"]), ("paid", rp.pk))
        self.assertEqual(st["newDue"], self.job.paid_until.strftime("%d %b %Y"))
        # checking again (return page reloaded, webhook) never adds a second period
        gateway.sync(GatewayPayment.objects.get(order_id=res["order"]))
        self.assertEqual(RenewalPayment.objects.filter(job=self.job).count(), 1)
        self.job.refresh_from_db()
        self.assertEqual(self.job.paid_until, rp.due_after)
        # the ERP shows it as confirmed by HDFC
        page = self.login(self.acc).get(reverse("erp:renewal_detail", args=[rp.pk])).content.decode()
        self.assertIn("confirmed by HDFC", page)
        self.assertIn("automatically", page)

    @override_settings(HDFC_SG_WEBHOOK_USER="hdfc", HDFC_SG_WEBHOOK_PASSWORD="s3cret-pass")
    def test_webhook_checks_with_hdfc(self):
        self.verified()
        res = self.web.post("/api/pay/start/", {"kind": "renewal", "sub": self.job.subscription_id}).json()
        GatewayPayment.objects.filter(order_id=res["order"]).update(sim_status="CHARGED")
        body = '{"event_name": "ORDER_SUCCEEDED", "content": {"order": {"order_id": "%s", "status": "CHARGED"}}}' \
            % res["order"]
        self.assertEqual(Client().post("/pay/webhook/", body, content_type="application/json").status_code, 401)
        bad = "Basic " + base64.b64encode(b"hdfc:wrong").decode()
        self.assertEqual(Client().post("/pay/webhook/", body, content_type="application/json",
                                       HTTP_AUTHORIZATION=bad).status_code, 401)
        good = "Basic " + base64.b64encode(b"hdfc:s3cret-pass").decode()
        r = Client().post("/pay/webhook/", body, content_type="application/json", HTTP_AUTHORIZATION=good)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(RenewalPayment.objects.filter(gateway_payment__order_id=res["order"],
                                                      status=RenewalPayment.APPROVED).exists())

    def test_webhook_body_is_not_trusted(self):
        with override_settings(HDFC_SG_WEBHOOK_USER="hdfc", HDFC_SG_WEBHOOK_PASSWORD="s3cret-pass"):
            self.verified()
            res = self.web.post("/api/pay/start/", {"kind": "renewal", "sub": self.job.subscription_id}).json()
            body = '{"content": {"order": {"order_id": "%s", "status": "CHARGED"}}}' % res["order"]
            good = "Basic " + base64.b64encode(b"hdfc:s3cret-pass").decode()
            Client().post("/pay/webhook/", body, content_type="application/json", HTTP_AUTHORIZATION=good)
        # HDFC itself still says NEW: nothing is approved
        self.assertNotEqual(GatewayPayment.objects.get(order_id=res["order"]).status, GatewayPayment.PAID)
        self.assertFalse(RenewalPayment.objects.filter(job=self.job).exists())


class HdfcApiTests(LiveClientMixin, WorkflowBase):
    """The real API calls (uat / live), with HDFC's answers faked."""

    KEYS = dict(HDFC_SG_MODE="uat", HDFC_SG_MERCHANT_ID="m1", HDFC_SG_API_KEY="key1", HDFC_SG_CLIENT_ID="hdfcmaster")

    def test_session_and_status(self):
        calls = []

        def fake(method, path, body=None, cust=""):
            calls.append((method, path, body, cust))
            if path == "/session":
                return {"id": "ordeh_1", "status": "NEW", "payment_links": {"web": "https://smartgateway.hdfcuat.bank.in/p/x"}}
            return {"order_id": body_order[0], "status": "CHARGED", "amount": "30267.00", "txn_id": "T1",
                    "payment_method_type": "UPI", "payment_method": "GOOGLEPAY",
                    "payment_gateway_response": {"rrn": "412345678901"}}

        body_order = []
        with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", side_effect=fake):
            web = Client()
            res = web.post("/api/pay/start/", {"kind": "new", "planKey": "quarterly", "cams": 2, "name": "Amit Roy",
                                               "phone": "+91 98765 43210", "email": "amit@example.com"}).json()
            self.assertEqual(res["url"], "https://smartgateway.hdfcuat.bank.in/p/x")
            method, path, body, cust = calls[0]
            self.assertEqual((method, path, body["amount"], body["customer_phone"], body["payment_page_client_id"]),
                             ("POST", "/session", "30267.00", "9876543210", "hdfcmaster"))
            self.assertTrue(body["return_url"].endswith("/pay/return/"))
            body_order.append(res["order"])
            st = web.get("/api/pay/status/", {"order": res["order"]}).json()
            self.assertEqual((st["status"], st["ref"], st["method"]), ("paid", "412345678901", "UPI GOOGLEPAY"))
            self.assertEqual(calls[-1][:2], ("GET", "/orders/%s" % res["order"]))

    def test_request_follows_hdfc_guide(self):
        """The headers and fields HDFC's API guide asks for."""
        keys = dict(self.KEYS, HDFC_SG_CLIENT_ID="")
        with override_settings(**keys):
            h = gateway._headers("rdg1")
            self.assertEqual(h["Authorization"], "Basic " + base64.b64encode(b"key1").decode())
            self.assertEqual((h["x-merchantid"], h["x-resellerid"], h["x-customerid"]), ("m1", "hdfc_reseller", "rdg1"))
            self.assertEqual(gateway.client_id(), "hdfcmaster")
        with override_settings(**dict(keys, HDFC_SG_MODE="live")):
            self.assertEqual((gateway.mode(), gateway.client_id()), ("live", "m1"))
        self.assertEqual(gateway._plain_name("M/s Roy & Sons, (Kolkata)"), "M s Roy Sons (Kolkata)")
        self.assertEqual(gateway._plain_name("অমিত"), "Customer")

    def test_hdfc_check_command(self):
        def run(answer, *args):
            out = StringIO()
            with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", side_effect=answer) as call:
                call_command("hdfc_check", *args, stdout=out)
            self.assertNotIn("key1", out.getvalue())  # the key is never shown
            return out.getvalue(), call

        out, call = run([{"payment_links": {"web": "https://smartgateway.hdfcuat.bank.in/p/x"}}], "--pay")
        self.assertIn("https://smartgateway.hdfcuat.bank.in/p/x", out)
        self.assertEqual(call.call_args[0][2]["amount"], "1.00")
        self.assertFalse(GatewayPayment.objects.exists())  # never becomes a client's payment
        out, call = run([{"order_id": "RDGT1", "status": "CHARGED", "amount": 1}], "--order", "RDGT1")
        self.assertIn("CHARGED", out)
        with self.assertRaises(CommandError):
            run(gateway.GatewayError("access_denied"))

    def test_amount_mismatch_is_not_paid(self):
        gp = GatewayPayment.objects.create(order_id="RDGS261203TEST01", kind="new", mode="uat", amount=5310)
        with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", return_value={
                "order_id": gp.order_id, "status": "CHARGED", "amount": "1.00"}):
            gp = gateway.sync(gp)
        self.assertEqual(gp.status, GatewayPayment.FAILED)
        self.assertIn("Amount", gp.error)

    def test_transaction_number_is_used_once(self):
        first = GatewayPayment.objects.create(order_id="RDGS261203TEST04", kind="new", mode="uat", amount=5310)
        second = GatewayPayment.objects.create(order_id="RDGS261203TEST05", kind="new", mode="uat", amount=5310)
        for gp, status in ((first, GatewayPayment.PAID), (second, GatewayPayment.FAILED),
                           (first, GatewayPayment.PAID)):  # asking again about the first one changes nothing
            with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", return_value={
                    "order_id": gp.order_id, "status": "CHARGED", "amount": "5310.00", "txn_id": "TXN-1"}):
                got = gateway.sync(gp)
            self.assertEqual(got.status, status)
        second.refresh_from_db()
        self.assertIn("already used for order RDGS261203TEST04", second.error)
        shown = gateway.public(second)  # the client is told to call, never to pay again, and sees no other order
        self.assertTrue(shown["check"])
        self.assertIn("do not pay again", shown["message"])
        self.assertNotIn("TEST04", shown["message"])
        self.assertEqual(second.txn_id, "")

    def test_timer_settles_payments_left_open(self):
        now = timezone.now()

        def order(no, status=GatewayPayment.CREATED, age=10, **kw):
            gp = GatewayPayment.objects.create(order_id="RDGS261203TIME%02d" % no, kind="new", mode=kw.pop("mode", "uat"),
                                               amount=5310, status=status, **kw)
            GatewayPayment.objects.filter(pk=gp.pk).update(created_at=now - datetime.timedelta(minutes=age))
            return gp

        failed, paid = order(1), order(2, status=GatewayPayment.PENDING)
        late = order(3, status=GatewayPayment.FAILED, gateway_status="NEW", age=90)  # "closed", but paid after all
        order(4, age=1)  # just started
        order(5, status=GatewayPayment.FAILED, gateway_status="AUTHORIZATION_FAILED")  # settled
        order(6, age=5 * 24 * 60)  # too old
        order(7, mode="live")  # another system's order
        says = {failed.order_id: "AUTHORIZATION_FAILED", paid.order_id: "CHARGED", late.order_id: "CHARGED"}

        def hdfc(method, path, body=None, cust=""):
            oid = path.split("/")[-1]
            return {"order_id": oid, "status": says[oid], "amount": "5310.00", "txn_id": "T-" + oid}

        with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", side_effect=hdfc) as call:
            call_command("erp_alerts", stdout=StringIO())
            self.assertEqual(call.call_count, 3)
            call_command("erp_alerts", stdout=StringIO())  # all settled: HDFC is not asked again
            self.assertEqual(call.call_count, 3)
        got = [GatewayPayment.objects.get(pk=g.pk).status for g in (failed, paid, late)]
        self.assertEqual(got, [GatewayPayment.FAILED, GatewayPayment.PAID, GatewayPayment.PAID])
        with mock.patch.object(gateway, "_call") as call:  # online payment off (the live site today)
            self.assertEqual(gateway.settle_open(), 0)
            call.assert_not_called()

    @staticmethod
    def signed(key, **params):
        """The query HDFC sends the browser back with (worked out here apart from the site's own code)."""
        text = quote_plus("&".join("%s=%s" % (k, quote_plus(params[k])) for k in sorted(params)))
        sig = base64.b64encode(hmac.new(key.encode(), text.encode(), hashlib.sha256).digest()).decode()
        return dict(params, signature=sig, signature_algorithm="HMAC-SHA256")

    def test_return_signature(self):
        gp = GatewayPayment.objects.create(order_id="RDGS261203TEST06", kind="new", mode="uat", amount=5310)
        older = GatewayPayment.objects.create(order_id="RDGS261203TEST07", kind="new", mode="uat", amount=5310,
                                              status=GatewayPayment.PAID)
        answer = {"order_id": gp.order_id, "status": "CHARGED", "amount": "5310.00", "txn_id": "TXN-2"}
        good = self.signed("resp-key", order_id=gp.order_id, status="CHARGED", status_id="21")
        bad = [dict(good, status="AUTHORIZATION_FAILED"), dict(good, order_id=older.order_id),
               {k: v for k, v in good.items() if k != "signature"}, dict(good, signature_algorithm="NONE"),
               self.signed("another-key", order_id=gp.order_id, status="CHARGED", status_id="21")]
        with override_settings(HDFC_SG_RESPONSE_KEY="resp-key", **self.KEYS), \
                mock.patch.object(gateway, "_call", return_value=answer):
            for q in bad:
                self.assertIn("payerr=1", self.client.get("/pay/return/", q)["Location"], q)
            # the payment itself is still confirmed with HDFC, so the client's money is never lost
            gp.refresh_from_db()
            self.assertEqual(gp.status, GatewayPayment.PAID)
            for r in (self.client.get("/pay/return/", good), self.client.post("/pay/return/", good),
                      self.client.get("/pay/return/", dict(good, signature=quote_plus(good["signature"])))):
                self.assertIn("paid=" + gp.order_id, r["Location"])
        with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", return_value=answer):
            self.assertIn("paid=", self.client.get("/pay/return/", bad[2])["Location"])  # no key set: not checked

    def test_failed_payment_is_told_in_plain_words(self):
        gp = GatewayPayment.objects.create(order_id="RDGS261203TEST03", kind="new", mode="uat", amount=5310)
        for said, shown in (("AUTHORIZATION_FAILED", "The bank did not accept"), ("Insufficient funds", "Insufficient")):
            with override_settings(**self.KEYS), mock.patch.object(gateway, "_call", return_value={
                    "order_id": gp.order_id, "status": "AUTHORIZATION_FAILED", "amount": 5310,
                    "txn_detail": {"error_message": said}}):
                gp = gateway.sync(gp)
            self.assertEqual(gp.status, GatewayPayment.FAILED)
            self.assertTrue(gp.error.startswith(shown), gp.error)

    def test_bank_down_keeps_the_status(self):
        gp = GatewayPayment.objects.create(order_id="RDGS261203TEST02", kind="new", mode="uat", amount=5310)
        with override_settings(**self.KEYS), mock.patch.object(gateway, "_call",
                                                               side_effect=gateway.GatewayError("down")):
            gp = gateway.sync(gp)
        self.assertEqual((gp.status, gp.error), (GatewayPayment.CREATED, "down"))


class ReminderAndScheduleTests(LiveClientMixin, WorkflowBase):
    def setUp(self):
        super().setUp()
        self.job = self.live_client(self.fme.code, cams=1, name="Lake Pharmacy")

    def at(self, days_before, hour=10):
        today = timezone.localdate()
        ClientJob.objects.filter(pk=self.job.pk).update(paid_until=today + datetime.timedelta(days=days_before))
        return timezone.make_aware(datetime.datetime.combine(today, datetime.time(hour, 0)))

    def test_reminders_once_per_stage_in_the_day_time(self):
        mail.outbox.clear()
        self.assertEqual(RN.send_reminders(self.at(7, hour=22)), 0)  # not at night
        self.assertEqual(RN.send_reminders(self.at(7)), 1)
        m = mail.outbox[-1]
        self.assertIn("next RedEye payment is due", m.subject)
        self.assertIn("/subscribe/?renew=1", m.body)
        self.assertIn(self.job.subscription.plan, m.body)
        self.assertEqual(RN.send_reminders(self.at(7)), 0)  # once
        self.assertEqual(RN.send_reminders(self.at(5)), 0)  # not a reminder day
        self.assertEqual(RN.send_reminders(self.at(0)), 1)
        self.assertIn("due today", mail.outbox[-1].subject)
        self.assertEqual(RN.send_reminders(self.at(-3)), 1)
        self.assertIn("overdue", mail.outbox[-1].subject)
        self.assertTrue(AlertLog.objects.filter(key__startswith="renew-remind:%d:" % self.job.pk).exists())

    def test_schedule_page(self):
        self.at(3)
        page = self.login(self.acc).get(reverse("erp:renewal_schedule")).content.decode()
        self.assertIn("Lake Pharmacy", page)
        self.assertIn("In 3 days", page)
        self.assertEqual(self.login(self.fme).get(reverse("erp:renewal_schedule")).status_code, 403)
        self.assertEqual(self.boss_client().get("/admin/erp/renewalschedule/").status_code, 200)
        self.assertEqual(self.boss_client().get("/admin/website/gatewaypayment/").status_code, 200)
