"""Refund requests: email code before any detail is shown, 5 months after going live, up to 60% of the asset
payment, Manager approves → Accounts pays, notifications and emails, who can open the ERP section."""
import datetime
import re

from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from website.catalog import add_months
from website.models import Subscription

from . import workflow
from .models import ClientJob, Notification, RefundCode, RefundRequest
from .tests_workflow import WorkflowBase

BANK = {"holder": "Amit Roy", "account": "123456789012", "account2": "123456789012", "ifsc": "sbin0001234",
        "bank": "State Bank of India", "branch": "Baguiati", "branchCode": "1234", "reason": "Moving house",
        "agree": "1"}


class RefundTests(WorkflowBase):
    def setUp(self):
        super().setUp()
        self.job = self.quick_job(2)  # phone 9876500000, email c@example.com
        workflow.onboard(self.job.pk, self.mgr.user)
        Subscription.objects.filter(pk=self.job.subscription_id).update(asset_amount=20000)
        self.web = Client()

    def months_live(self, months):
        ClientJob.objects.filter(pk=self.job.pk).update(
            live_since=add_months(timezone.localdate(), -months))

    def code(self):
        """Ask for a code and read it from the email."""
        r = self.web.post("/api/refund/code/", {"phone": "98765 00000"})
        self.assertEqual(r.status_code, 200, r.content)
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)

    def verified(self):
        RefundCode.objects.all().delete()
        code = self.code()
        r = self.web.post("/api/refund/verify/", {"phone": "9876500000", "code": code})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_details_only_after_the_email_code(self):
        r = self.web.post("/api/refund/code/", {"phone": "9000000000"})
        self.assertIn("could not find", r.json()["errors"]["phone"])
        r = self.web.post("/api/refund/code/", {"phone": "9876500000"})
        self.assertEqual(r.json()["email"], "c•@example.com")
        self.assertEqual(mail.outbox[-1].to, ["c@example.com"])
        self.assertNotIn("Client 2", r.content.decode())  # no details before the code
        # a second code needs a minute's wait
        self.assertIn("wait a minute", self.web.post("/api/refund/code/", {"phone": "9876500000"}).json()["message"])
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)
        wrong = "%06d" % ((int(code) + 1) % 1000000)
        r = self.web.post("/api/refund/verify/", {"phone": "9876500000", "code": wrong})
        self.assertIn("not right", r.json()["errors"]["code"])
        # submitting without the code is refused
        self.assertEqual(self.web.post("/api/refund/submit/", dict(BANK, sub=self.job.subscription_id)).status_code, 403)
        r = self.web.post("/api/refund/verify/", {"phone": "9876500000", "code": code})
        sub = r.json()["subs"][0]
        self.assertEqual((sub["name"], sub["email"], sub["emergency"], sub["assetPaid"], sub["maxRefund"]),
                         ("Client 2", "c@example.com", "9876500001", 20000, 12000))
        self.assertIn("PIN 700001", sub["address"])
        self.assertNotIn("utr", str(sub).lower())
        # the code works once
        r = Client().post("/api/refund/verify/", {"phone": "9876500000", "code": code})
        self.assertIn("expired", r.json()["errors"]["code"])

    def test_wrong_codes_lock_after_five_tries(self):
        code = self.code()
        wrong = "%06d" % ((int(code) + 1) % 1000000)
        for _ in range(5):
            self.web.post("/api/refund/verify/", {"phone": "9876500000", "code": wrong})
        r = self.web.post("/api/refund/verify/", {"phone": "9876500000", "code": code})
        self.assertIn("Too many wrong tries", r.json()["errors"]["code"])

    def test_not_before_five_months_after_going_live(self):
        self.months_live(3)
        data = self.verified()
        self.assertFalse(data["subs"][0]["canRequest"])
        self.assertIn("You can ask for a refund from", data["subs"][0]["why"])
        r = self.web.post("/api/refund/submit/", dict(BANK, sub=self.job.subscription_id))
        self.assertIn("sub", r.json()["errors"])
        self.assertFalse(RefundRequest.objects.exists())

    def test_full_flow_manager_approves_accounts_pays(self):
        self.months_live(6)
        self.assertTrue(self.verified()["subs"][0]["canRequest"])
        sub_id = self.job.subscription_id
        r = self.web.post("/api/refund/submit/", dict(BANK, sub=sub_id, account2="999", agree=""))
        self.assertEqual(set(r.json()["errors"]), {"account2", "agree"})
        r = self.web.post("/api/refund/submit/", dict(BANK, sub=sub_id, ifsc="BAD"))
        self.assertIn("ifsc", r.json()["errors"])
        mail.outbox.clear()
        r = self.web.post("/api/refund/submit/", dict(BANK, sub=sub_id))
        self.assertEqual(r.status_code, 200, r.content)
        req = RefundRequest.objects.get()
        self.assertEqual((req.status, req.max_refund, req.ifsc, req.account_number, req.name),
                         ("new", 12000, "SBIN0001234", "123456789012", "Client 2"))
        self.assertEqual(mail.outbox[-1].to, ["c@example.com"])  # the client's copy
        for m in (self.mgr, self.acc):
            self.assertTrue(Notification.objects.filter(user=m.user, message__startswith="Refund request").exists())
        # one open request per subscription
        self.verified()
        r = self.web.post("/api/refund/submit/", dict(BANK, sub=sub_id))
        self.assertIn("already", r.json()["errors"]["sub"])
        # Accounts cannot approve; the Manager approves up to 60%
        url = reverse("erp:refund_detail", args=[req.pk])
        acc, mgr = self.login(self.acc), self.login(self.mgr)
        self.assertEqual(acc.post(url, {"action": "approve", "amount": "5000"}).status_code, 403)
        mgr.post(url, {"action": "approve", "amount": "15000"})
        req.refresh_from_db()
        self.assertEqual(req.status, "new")  # over 60%
        mgr.post(url, {"action": "approve", "amount": "10000", "note": "Equipment returned"})
        req.refresh_from_db()
        self.assertEqual((req.status, req.approved_amount, req.decided_by), ("approved", 10000, self.mgr.user))
        self.assertTrue(Notification.objects.filter(user=self.acc.user, message__startswith="Refund approved").exists())
        self.assertIn("Pay the refund", acc.get(url).content.decode())
        # Accounts pays and records the UTR
        self.assertEqual(mgr.post(url, {"action": "paid", "paid_on": timezone.localdate().isoformat(),
                                        "paid_mode": "NEFT", "paid_reference": "UTR1234"}).status_code, 403)
        acc.post(url, {"action": "paid", "paid_on": timezone.localdate().isoformat(), "paid_mode": "NEFT",
                       "paid_reference": "utr 998877"})
        req.refresh_from_db()
        self.assertEqual((req.status, req.paid_reference, req.paid_by), ("paid", "UTR998877", self.acc.user))
        self.assertIn("has been paid", mail.outbox[-1].subject)
        self.assertTrue(Notification.objects.filter(user=self.mgr.user, message__startswith="Refund paid").exists())

    def test_reject_needs_a_reason(self):
        self.months_live(7)
        self.verified()
        self.web.post("/api/refund/submit/", dict(BANK, sub=self.job.subscription_id))
        req = RefundRequest.objects.get()
        mgr = self.login(self.mgr)
        url = reverse("erp:refund_detail", args=[req.pk])
        mgr.post(url, {"action": "reject", "note": ""})
        req.refresh_from_db()
        self.assertEqual(req.status, "new")
        mgr.post(url, {"action": "reject", "note": "Cameras damaged"})
        req.refresh_from_db()
        self.assertEqual((req.status, req.decision_note), ("rejected", "Cameras damaged"))
        self.assertIn("Cameras damaged", mail.outbox[-1].body)

    def test_who_can_open_the_erp_section(self):
        self.months_live(6)
        self.verified()
        self.web.post("/api/refund/submit/", dict(BANK, sub=self.job.subscription_id))
        req = RefundRequest.objects.get()
        for m in (self.mgr, self.acc):
            c = self.login(m)
            page = c.get(reverse("erp:refunds")).content.decode()
            self.assertIn("Refund requests", page)
            self.assertEqual(c.get(reverse("erp:refund_detail", args=[req.pk])).status_code, 200)
        self.assertIn("123456789012", self.login(self.acc).get(reverse("erp:refund_detail", args=[req.pk])).content.decode())
        for m in (self.fme, self.hr, self.obs1, self.tech):
            self.assertEqual(self.login(m).get(reverse("erp:refunds")).status_code, 403, m.role.code)
        boss = self.boss_client()
        self.assertEqual(boss.get(reverse("erp:refunds")).status_code, 200)
        self.assertEqual(boss.get(reverse("admin:erp_refundrequest_changelist")).status_code, 200)
        self.assertEqual(boss.get(reverse("admin:erp_refundrequest_change", args=[req.pk])).status_code, 200)
        # the sidebar count for the Manager
        self.assertIn('title="Waiting for you">1<', self.login(self.mgr).get(reverse("erp:dashboard")).content.decode())

    def test_site_data_has_the_refund_form(self):
        from website.views import build_site_data
        data = build_site_data()
        self.assertEqual(data["api"]["refundCode"], "/api/refund/code/")
        self.assertEqual(data["refund"], {"minMonths": 5, "percent": 60})
