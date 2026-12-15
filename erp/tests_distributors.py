"""Field Marketing pay rules (Super Admin), vendor manpower off the salary sheet, online renewals with the UPI QR,
distributors from application to monthly commission."""
import datetime
import re

from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from website import catalog
from website.models import (PAYROLL_VENDOR, Distributor, DistributorApplication, Employee, SiteSettings,
                            Subscription)

from . import distributors as DS, renewals as RN, salary as SA, services, workflow
from .models import ClientJob, CommissionSheet, VendorProposal, PaySettings, RenewalPayment, SalarySheet
from .tests import jpeg
from .tests_workflow import WorkflowBase, png


class LiveClientMixin:
    def live_client(self, code, cams=1, name="Client", distributor=None, plan="monthly"):
        """A client whose payment Accounts approved and whose cameras are live (a successful client)."""
        sub = Subscription.objects.create(
            name=name, phone="9876500000", email="c@example.com", emergency_contact="9876500001",
            address_line1="1 Road", landmark="L", pin_code="700001", post_office="PO", police_station="PS",
            fire_station="FS", property_type="Office", asset_type="Type B (Wi-Fi Camera, Memory card, Wire)",
            plan=catalog.PLANS[plan]["name"], camera_count=cams, amount=1, payment_type="Cash",
            payment_date=timezone.localdate(), payment_proof=png(), executive_code=code,
            referral="distributor" if distributor else "fme", distributor=distributor,
            delivery_date=timezone.localdate(), delivery_time=catalog.DELIVERY_SLOTS[0])
        job = sub.erp_job
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        workflow.request_vendor(job.pk, self.mgr.user, self.vendor)
        workflow.upload_photos(job.pk, self.tech.user, [services.process_photo(jpeg())])
        workflow.onboard(job.pk, self.mgr.user)
        return ClientJob.objects.get(pk=job.pk)


class PayRulesTests(LiveClientMixin, WorkflowBase):
    def set_rules(self, salary=12000, target=2, rate=250, below=881):
        r = self.boss_client().post(reverse("erp:pay_rules"), {"fme_salary": salary, "fme_target": target,
                                                                "fme_incentive": rate, "fme_below_rate": below})
        self.assertEqual(r.status_code, 302, r.content.decode()[-800:])

    def test_only_the_super_admin_sets_the_field_marketing_pay(self):
        for m in (self.hr, self.acc, self.mgr, self.fme):
            self.assertEqual(self.login(m).get(reverse("erp:pay_rules")).status_code, 403, m)
        self.assertEqual(self.boss_client().get(reverse("erp:pay_rules")).status_code, 200)
        r = self.boss_client().post(reverse("erp:pay_rules"), {"fme_salary": 9000, "fme_target": 0,
                                                                "fme_incentive": 250, "fme_below_rate": 881})
        self.assertContains(r, "at least 1 client")
        self.set_rules(9000, 15, 250)
        p = PaySettings.load()
        self.assertEqual((p.fme_salary, p.fme_target, p.fme_incentive, p.fme_below_rate), (9000, 15, 250, 881))

    def test_salary_only_when_the_target_is_reached(self):
        self.set_rules(salary=12000, target=2, rate=250)
        self.live_client(self.fme.code, name="One")
        self.live_client(self.fme.code, name="Two")
        self.live_client(self.fme2.code, name="Three")
        # payment approved but cameras not live yet: not a successful client
        pending = self.submit_form(cams=1, exec_code=self.fme2.code, name="Not live yet")
        workflow.approve_payment(pending.pk, self.acc.user)
        sheet, _ = SA.prepare(SA.month_start(timezone.localdate()), self.hr.user)
        a, b = sheet.lines.get(staff=self.fme), sheet.lines.get(staff=self.fme2)
        self.assertEqual((a.clients_closed, a.target_met, a.earned, a.incentive, a.net_pay), (2, True, 12000, 500, 12500))
        # below the target: Rs. 881 × payment-completed clients only, no salary
        self.assertEqual((b.clients_closed, b.target_met, b.earned, b.incentive, b.net_pay), (1, False, 0, 881, 881))
        # the rules change: the draft follows, an approved sheet would keep its own
        self.set_rules(salary=15000, target=1, rate=300)
        b.refresh_from_db()
        self.assertEqual((b.target_met, b.net_pay), (True, 15000 + 300))
        # the FME sees their progress
        page = self.login(self.fme).get(reverse("erp:dashboard")).content.decode()
        self.assertIn("₹15,600", page)  # 2 clients × ₹300 + the salary (target reached)

    def test_hr_cannot_change_an_fme_salary_on_the_sheet(self):
        self.set_rules(salary=12000, target=15, rate=250)
        sheet, _ = SA.prepare(SA.month_start(timezone.localdate()), self.hr.user)
        line = sheet.lines.get(staff=self.fme)
        post = {}
        for ln in sheet.lines.all():
            post.update({"l%d-salary" % ln.pk: "99999", "l%d-days" % ln.pk: str(sheet.days),
                         "l%d-allowance" % ln.pk: "0", "l%d-deduction" % ln.pk: "0", "l%d-note" % ln.pk: ""})
        self.login(self.hr).post(reverse("erp:salary_sheet", args=[sheet.pk]), post)
        line.refresh_from_db()
        self.assertEqual(line.monthly_salary, 12000)

    def set_role_salaries(self, **by_code):
        """Super Admin's monthly salary by role; roles not named are set to 0."""
        data = {"rules": "roles"}
        for r in SA.salary_roles():
            data["role-%d" % r.pk] = str(by_code.get(r.code, 0))
        return self.boss_client().post(reverse("erp:pay_rules"), data)

    def hr_saves(self, sheet, salary):
        post = {"do": "save"}
        for ln in sheet.lines.all():
            post.update({"l%d-salary" % ln.pk: str(salary), "l%d-days" % ln.pk: str(sheet.days),
                         "l%d-allowance" % ln.pk: "0", "l%d-deduction" % ln.pk: "0"})
        self.login(self.hr).post(reverse("erp:salary_sheet", args=[sheet.pk]), post)

    def test_super_admin_sets_a_monthly_salary_for_each_role(self):
        acc_code, mgr_code = self.acc.role.code, self.mgr.role.code
        # only the Super Admin; Field Marketing is not in the list (it has its own rules)
        self.assertEqual(self.login(self.hr).post(reverse("erp:pay_rules"), {"rules": "roles"}).status_code, 403)
        self.assertNotIn(self.fme.role, SA.salary_roles())
        page = self.boss_client().get(reverse("erp:pay_rules")).content.decode()
        self.assertIn("Monthly salary by role", page)
        self.assertIn(self.acc.role.name, page)
        # a wrong number: nothing is saved
        bad = {"rules": "roles", "role-%d" % self.acc.role.pk: "12,000.50"}
        self.assertContains(self.boss_client().post(reverse("erp:pay_rules"), bad), "whole number of rupees")
        self.acc.role.refresh_from_db()
        self.assertEqual(self.acc.role.monthly_salary, 0)
        self.assertEqual(self.set_role_salaries(**{acc_code: 20000}).status_code, 302)

        # the sheet uses it, and HR cannot change it; a role without a salary stays HR's
        sheet, _ = SA.prepare(SA.month_start(timezone.localdate()), self.hr.user)
        acc, mgr = sheet.lines.get(staff=self.acc), sheet.lines.get(staff=self.mgr)
        self.assertEqual((acc.monthly_salary, acc.salary_by_role, mgr.salary_by_role), (20000, True, False))
        self.hr_saves(sheet, 31000)
        acc.refresh_from_db(), mgr.refresh_from_db()
        self.assertEqual((acc.monthly_salary, acc.net_pay, mgr.monthly_salary), (20000, 20000, 31000))
        self.assertIn("set for the role by the Super Admin",
                      self.login(self.hr).get(reverse("erp:salary_sheet", args=[sheet.pk])).content.decode())

        # a change follows the draft; an approved sheet keeps the salary it was approved with
        self.set_role_salaries(**{acc_code: 22000, mgr_code: 40000})
        acc.refresh_from_db(), mgr.refresh_from_db()
        self.assertEqual((acc.monthly_salary, mgr.monthly_salary, mgr.salary_by_role), (22000, 40000, True))
        self.hr_saves(sheet, 15000)  # everyone else (no role salary) gets HR's figure
        SA.approve(sheet.pk, self.hr.user)
        self.set_role_salaries(**{acc_code: 50000})
        acc.refresh_from_db()
        self.assertEqual(acc.monthly_salary, 22000)

        # set back to 0 on a new draft: HR may type the salary again
        sheet.month = sheet.month.replace(year=sheet.month.year - 1)
        draft, _ = SA.prepare(sheet.month, self.hr.user)
        self.assertTrue(draft.lines.get(staff=self.acc).salary_by_role)
        self.set_role_salaries()
        self.hr_saves(draft, 18000)
        line = draft.lines.get(staff=self.acc)
        self.assertEqual((line.salary_by_role, line.monthly_salary), (False, 18000))

    def test_an_hr_record_without_a_login_gets_the_salary_of_the_role_named_like_its_post(self):
        self.set_role_salaries(**{self.tech.role.code: 16000})
        table = SA._role_salaries()
        self.assertEqual(SA.role_salary(None, self.tech.role.name.upper(), table), 16000)
        self.assertEqual(SA.role_salary(None, "Some other post", table), 0)
        self.assertEqual(SA.role_salary(self.tech, "", table), 16000)


class VendorManpowerTests(WorkflowBase):
    def test_vendor_manpower_is_not_on_the_company_salary_sheet(self):
        self.vendor.supplies_manpower = True
        self.vendor.save()
        direct = Employee.objects.create(first_name="Dipa", last_name="Ghosh", mobile="9830011111", email="d@x.example")
        guard = Employee.objects.create(first_name="Gopal", last_name="Mondal", mobile="9830022222",
                                        email="g@x.example", payroll=PAYROLL_VENDOR, vendor=self.vendor)
        sheet, _ = SA.prepare(SA.month_start(timezone.localdate()), self.hr.user)
        names = set(sheet.lines.values_list("name", flat=True))
        self.assertIn(direct.full_name, names)
        self.assertNotIn(guard.full_name, names)
        # moved to vendor manpower later: taken off the draft
        Employee.objects.filter(pk=direct.pk).update(payroll=PAYROLL_VENDOR, vendor=self.vendor)
        SA.prepare(sheet.month, self.hr.user)
        self.assertNotIn(direct.full_name, set(sheet.lines.values_list("name", flat=True)))
        # the vendor page lists its manpower
        page = self.boss_client().get(reverse("erp:vendor_edit", args=[self.vendor.pk])).content.decode()
        self.assertIn("Gopal", page)

    def test_vendor_manpower_needs_a_manpower_vendor(self):
        from django.core.exceptions import ValidationError
        e = Employee(first_name="Kiran", last_name="Das", mobile="9830033333", email="k@x.example",
                     payroll=PAYROLL_VENDOR, vendor=self.vendor)  # this vendor does not supply manpower
        with self.assertRaises(ValidationError):
            e.full_clean()


class OnlineRenewalTests(LiveClientMixin, WorkflowBase):
    def setUp(self):
        super().setUp()
        site = SiteSettings.load()
        site.upi_id, site.upi_payee_name = "redeye@okicici", "RedEye Digi Guard"
        site.save()
        self.job = self.live_client(self.fme.code, cams=2, name="Lake Pharmacy")
        self.web = Client()

    def verified(self):
        from .models import RefundCode
        RefundCode.objects.all().delete()  # a new code may be asked only once a minute
        r = self.web.post("/api/renewal/code/", {"phone": "98765 00000"})
        self.assertEqual(r.status_code, 200, r.content)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)
        r = self.web.post("/api/renewal/verify/", {"phone": "9876500000", "code": code})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["subs"]

    def qr(self):
        res = self.web.post("/api/upi-qr/", {"kind": "renewal", "sub": self.job.subscription_id}).json()
        self.assertTrue(res["ok"], res)
        session = self.web.session
        store = session["upi_qr"]
        store[res["ref"]]["at"] -= 200  # the 2 minutes have passed
        session["upi_qr"] = store
        session.save()
        return res

    def submit(self, ref, **extra):
        return self.web.post("/api/renewal/submit/", dict({"sub": self.job.subscription_id, "paidUpi": "1",
                                                           "upiRef": ref, "file": png()}, **extra))

    def test_client_renews_online_and_accounts_approves(self):
        # no QR and no submit before the email code
        self.assertEqual(self.web.post("/api/upi-qr/", {"kind": "renewal", "sub": self.job.subscription_id})
                         .status_code, 400)
        subs = self.verified()
        self.assertEqual(subs[0]["amount"], self.job.subscription.renewal_amount["total"])
        self.assertTrue(subs[0]["canPay"])
        res = self.qr()
        self.assertEqual(res["amount"], self.job.subscription.renewal_amount["total"])
        self.assertIn("am=%d.00" % res["amount"], res["uri"])
        r = self.submit(res["ref"], utr="bad")
        self.assertIn("utr", r.json()["errors"])
        r = self.submit(res["ref"])
        self.assertEqual(r.status_code, 200, r.content)
        rp = RenewalPayment.objects.get()
        self.assertEqual((rp.status, rp.amount, rp.source), (RenewalPayment.NEW, res["amount"], RenewalPayment.WEBSITE))
        # the QR is used once; a second renewal waits for Accounts
        self.assertEqual(self.submit(res["ref"]).status_code, 400)
        self.assertIn("being checked", self.verified()[0]["why"])
        # Accounts approves: one more period, and the client is emailed
        before = self.job.paid_until
        acc = self.login(self.acc)
        self.assertContains(acc.get(reverse("erp:renewals")), "Lake Pharmacy")
        acc.post(reverse("erp:renewal_detail", args=[rp.pk]), {"action": "approve"})
        rp.refresh_from_db()
        self.job.refresh_from_db()
        self.assertEqual(rp.status, RenewalPayment.APPROVED)
        self.assertEqual(self.job.paid_until, catalog.add_months(before, 1))
        self.assertIn("approved", mail.outbox[-1].subject)
        # observers and FMEs cannot open renewals
        for m in (self.obs1, self.fme):
            self.assertIn(self.login(m).get(reverse("erp:renewals")).status_code, (403, 404), m)

    def test_rejected_renewal_keeps_the_date(self):
        self.verified()
        res = self.qr()
        self.submit(res["ref"])
        rp = RenewalPayment.objects.get()
        with self.assertRaises(RN.RenewalError):
            RN.reject(rp.pk, self.acc.user, "")
        RN.reject(rp.pk, self.acc.user, "No such UPI payment")
        before = self.job.paid_until
        self.job.refresh_from_db()
        self.assertEqual(self.job.paid_until, before)
        with self.assertRaises(RN.RenewalError):
            RN.approve(rp.pk, self.acc.user)  # decided once

    def test_renewal_only_for_live_clients(self):
        pending = self.quick_job(1)  # photos uploaded, not live yet
        sub = pending.subscription
        self.assertFalse(RN.details(sub)["canPay"])


class DistributorFlowTests(LiveClientMixin, WorkflowBase):
    def application(self, **changes):
        data = dict(name="Rana Pal", age=30, mobile="9830012345", whatsapp="9830012345", email="rana@example.com",
                    address="5 Station Road", district="North 24 Parganas", territory="Barasat", area="Barasat town",
                    pin_code="700124", education="Graduate", occupation="Shop owner", consent_interview=True,
                    consent_target=True)
        data.update(changes)
        return DistributorApplication.objects.create(**data)

    def test_hr_and_manager_handle_applications_others_cannot(self):
        app = self.application()
        for m in (self.hr, self.mgr):
            self.assertContains(self.login(m).get(reverse("erp:distributor_applications")), "Rana Pal")
        for m in (self.acc, self.fme, self.obs1, self.tech):
            self.assertIn(self.login(m).get(reverse("erp:distributor_application", args=[app.pk])).status_code,
                          (403, 404), m)
        hr = self.login(self.hr)
        hr.post(reverse("erp:distributor_application", args=[app.pk]), {"action": "shortlist"})
        app.refresh_from_db()
        self.assertEqual(app.status, "shortlisted")
        at = timezone.localtime(timezone.now() + datetime.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        hr.post(reverse("erp:distributor_application", args=[app.pk]), {"action": "interview", "at": at})
        app.refresh_from_db()
        self.assertEqual(app.status, "interview")
        # a distributor is a partner: "meeting", never "interview" or "not selected"
        sent = mail.outbox[-1]
        self.assertIn("Distributor meeting", sent.subject)
        self.assertNotIn("interview", (sent.subject + sent.body + str(sent.alternatives)).lower())
        for url in (reverse("erp:distributor_applications"), reverse("erp:distributor_application", args=[app.pk])):
            page = re.sub(r"<[^>]*>", " ", hr.get(url).content.decode()).lower()
            self.assertIn("meeting", page)
            self.assertNotIn("interview", page)
            self.assertNotIn("not selected", page)
        hr.post(reverse("erp:distributor_application", args=[app.pk]), {"action": "approve"})
        app.refresh_from_db()
        self.assertEqual(app.status, "approved")
        d = Distributor.objects.get(application=app)
        self.assertTrue(d.code)
        self.assertIn(d.code, mail.outbox[-1].subject)
        # decided once
        with self.assertRaises(DS.DistributorError):
            DS.reject(app.pk, self.hr.user, "Changed our mind")

    def test_reject_needs_a_reason(self):
        app = self.application()
        with self.assertRaises(DS.DistributorError):
            DS.reject(app.pk, self.hr.user, "")
        DS.reject(app.pk, self.hr.user, "Area already covered")
        self.assertEqual(DistributorApplication.objects.get(pk=app.pk).status, "rejected")
        self.assertFalse(Distributor.objects.exists())

    def test_commission_500_per_new_client_200_per_renewal(self):
        d = DS.approve(self.application().pk, self.hr.user)
        other = DS.approve(self.application(name="Sima Kar", mobile="9830054321", territory="Habra").pk,
                           self.hr.user)
        one = self.live_client(d.code, name="New One", distributor=d)
        self.live_client(d.code, name="New Two", distributor=d)
        self.live_client(self.fme.code, name="FME client")  # not a distributor's client
        RN.record_office(one.pk, self.acc.user, "cash at office")  # a renewal approved this month
        # payment approved but not live: not counted
        sub = Subscription.objects.get(pk=one.subscription_id)
        sub.pk = None
        sub.name = "Not live"
        sub.save()
        month = DS.month_start(timezone.localdate())
        hr = self.login(self.hr)
        r = hr.post(reverse("erp:commission_prepare"), {"month": month.strftime("%Y-%m")})
        sheet = CommissionSheet.objects.get(month=month)
        self.assertRedirects(r, reverse("erp:commission_sheet", args=[sheet.pk]), fetch_redirect_response=False)
        line = sheet.lines.get(distributor=d)
        self.assertEqual((line.new_clients, line.renewals, line.new_amount, line.renewal_amount, line.total),
                         (2, 1, 1000, 200, 1200))
        self.assertEqual(sheet.lines.get(distributor=other).total, 0)
        # Accounts sees nothing until HR sends it
        acc = self.login(self.acc)
        self.assertEqual(acc.get(reverse("erp:commission_sheet", args=[sheet.pk])).status_code, 404)
        hr.post(reverse("erp:commission_sheet", args=[sheet.pk]), {"do": "send"})
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, CommissionSheet.SENT)
        # HR cannot approve; Accounts sends back, then approves
        hr.post(reverse("erp:commission_sheet", args=[sheet.pk]), {"do": "approve"})
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, CommissionSheet.SENT)
        acc.post(reverse("erp:commission_sheet", args=[sheet.pk]), {"do": "sendback", "note": "Check renewals"})
        sheet.refresh_from_db()
        self.assertEqual((sheet.status, sheet.note), (CommissionSheet.DRAFT, "Check renewals"))
        hr.post(reverse("erp:commission_sheet", args=[sheet.pk]), {"do": "send"})
        acc.post(reverse("erp:commission_sheet", args=[sheet.pk]), {"do": "approve"})
        mail.outbox.clear()
        acc.post(reverse("erp:commission_sheet", args=[sheet.pk]),
                 {"do": "paid", "paid_on": timezone.localdate().isoformat(), "paid_mode": VendorProposal.PAY_MODES[0],
                  "paid_reference": "NEFT77"})
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, CommissionSheet.PAID)
        self.assertEqual([m.to for m in mail.outbox], [["rana@example.com"]])  # only who earned something
        self.assertIn("1,200", mail.outbox[0].body)
        csv = hr.get(reverse("erp:commission_csv", args=[sheet.pk])).content.decode("utf-8-sig")
        self.assertIn(d.code, csv)
        # a paid sheet is never recounted
        self.live_client(d.code, name="New Three", distributor=d)
        DS.prepare(month, self.hr.user)
        self.assertEqual(sheet.lines.get(distributor=d).total, 1200)

    def test_inactive_distributor_is_not_offered_in_the_form(self):
        d = DS.approve(self.application().pk, self.hr.user)
        Distributor.objects.filter(pk=d.pk).update(is_active=False)
        today = timezone.localdate()
        r = Client().post("/api/subscription/", {
            "name": "Amit Roy", "phone": "9876543210", "email": "amit@example.com", "emergency": "9123456780",
            "addr1": "12 Lake Road", "landmark": "Near park", "pincode": "700157", "postOffice": "Noapara",
            "police": "Baguiati", "fire": "Salt Lake", "property": "Retail Shop", "asset": "A", "planKey": "monthly",
            "cams": "1", "payType": "Cash", "payDate": today.isoformat(), "assetPayType": "Cash",
            "assetPayDate": today.isoformat(), "referral": "distributor", "exec": d.code,
            "delDate": (today + datetime.timedelta(days=15)).isoformat(), "delTime": catalog.DELIVERY_SLOTS[0],
            "file": png(), "assetFile": png()})
        self.assertEqual(r.status_code, 400)
        self.assertIn("exec", r.json()["errors"])

    def test_salary_sheet_is_not_the_commission_sheet(self):
        self.assertFalse(SalarySheet.objects.exists())
        self.assertEqual(self.login(self.fme).get(reverse("erp:commission_list")).status_code, 403)
