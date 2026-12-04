"""Stock by Type A / Type B kit, vendor proposals (prices per vendor, vendor's own prices, Technical Head +
System Admin approval, work order, Accounts pays), salary sheets with the Field Marketing incentive."""
import datetime

from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from website.models import Subscription

from . import purchase as PU, salary as SA, stock as S, workflow
from .models import (ClientJob, KitPart, Notification, SalarySheet, StockItem, StockMovement, Vendor,
                     VendorProposal as P)
from .tests_workflow import WorkflowBase


def notes(member):
    return list(Notification.objects.filter(user=member.user).values_list("message", flat=True))


class StockKitTests(WorkflowBase):
    def test_sets_the_store_can_build_and_what_limits_it(self):
        for item in StockItem.objects.all():
            S.move(item.pk, StockMovement.RECEIVED, 40, self.mgr.user, reference="B-1")
        a = S.buildable("A", 4)  # 4 cameras: 4 IP cameras, 1 PoE switch, 1 external speaker, 4 wire
        self.assertEqual(a["sets"], 10)
        self.assertEqual(a["limit"], ["IP Camera", "Wire"])
        b = S.buildable("B", 4)  # 4 Wi-Fi cameras + 4 memory cards + 1 wire roll
        self.assertEqual(b["sets"], 10)
        self.assertEqual(sorted(b["limit"]), ["Memory card", "Wi-Fi Camera"])
        # 9 cameras need 3 PoE switches ("1 for every 4 cameras")
        need = {r["item"]: r["qty"] for r in S.requirement("A", 9)}
        self.assertEqual((need["IP Camera"], need["PoE Switch"], need["External Speaker"], need["Wire"]),
                         (9, 3, 1, 9))
        # editing the recipe changes the count
        KitPart.objects.filter(asset_type="A", item__name="PoE Switch").update(per=KitPart.PER_CAMERA)
        self.assertEqual(S.buildable("A", 8)["sets"], 5)
        # the page shows it (Type A only: Type B is no longer sold)
        page = self.login(self.mgr).get(reverse("erp:stock") + "?cams_a=4").content.decode()
        for text in ("What the store can build now", "Type A", "Limited by", "Kit recipe &amp; prices",
                     "Update stock"):
            self.assertIn(text, page, text)

    def test_stock_changes_are_checked_and_kept_in_history(self):
        item = StockItem.objects.get(name="NVR")
        mgr = self.login(self.mgr)
        r = mgr.post(reverse("erp:stock"), {"form": "move", "item": item.pk, "kind": "received", "quantity": "5"})
        self.assertContains(r, "Enter the bill / challan number")
        mgr.post(reverse("erp:stock"), {"form": "move", "item": item.pk, "kind": "received", "quantity": "5",
                                        "reference": "INV-77", "vendor": self.vendor.pk})
        r = mgr.post(reverse("erp:stock"), {"form": "move", "item": item.pk, "kind": "damaged", "quantity": "9",
                                            "note": "dropped"})
        self.assertContains(r, "Only 5 pcs of NVR in stock")
        mgr.post(reverse("erp:stock"), {"form": "move", "item": item.pk, "kind": "damaged", "quantity": "2",
                                        "note": "dropped"})
        item.refresh_from_db()
        self.assertEqual(item.quantity, 3)
        self.assertEqual(list(item.movements.values_list("change", "balance")), [(-2, 3), (5, 5)])
        hist = mgr.get(reverse("erp:stock_history") + "?item=%d" % item.pk).content.decode()
        self.assertIn("INV-77", hist)
        self.assertIn("Kolkata CCTV Supply", hist)
        csv = mgr.get(reverse("erp:stock_history") + "?export=csv").content.decode("utf-8-sig")
        self.assertIn("Damaged / lost", csv)
        # using stock for a client writes "Used for a client" lines
        job = self.submit_form(cams=2)
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        for it in StockItem.objects.all():
            S.move(it.pk, StockMovement.RECEIVED, 10, self.mgr.user, reference="B-2")
        workflow.use_stock(job.pk, self.mgr.user, {m["item"]: m["qty"] for m in workflow.required_materials(job)},
                           self.fit)
        used = StockMovement.objects.filter(kind=StockMovement.USED, job=job)
        self.assertEqual(used.get(item__name="IP Camera").change, -2)
        # other roles cannot open the stock
        for m in (self.hr, self.acc, self.tech):
            self.assertEqual(self.login(m).get(reverse("erp:stock_history")).status_code, 403)


@override_settings(EMAIL_CONFIGURED=True)
class VendorProposalTests(WorkflowBase):
    def setUp(self):
        super().setUp()
        self.near = Vendor.objects.create(name="Bowbazar Security", mobile="9830000188", email="bb@vendor.example",
                                          pin_codes="700073", supplies_material=True, does_installation=True)
        self.vendor.email = "kcs@vendor.example"
        self.vendor.save()
        self.job = self.submit_form(cams=4)
        workflow.approve_payment(self.job.pk, self.acc.user)
        workflow.forward(self.job.pk, self.mgr.user)
        mail.outbox.clear()

    def form(self, vendor, rates, **extra):
        items = workflow.required_materials(self.job)
        today = timezone.localdate()
        data = {"vendor": vendor.pk, "gst_percent": "18", "installation_charge": "2000", "transport_charge": "",
                "complete_by": (today + datetime.timedelta(days=10)).isoformat(),
                "reply_by": (today + datetime.timedelta(days=2)).isoformat(), "message": "4 MP cameras", "do": "send"}
        for n, m in enumerate(items):
            data.update({"item-%d" % n: m["item"], "unit-%d" % n: m["unit"], "qty-%d" % n: m["qty"],
                         "rate-%d" % n: rates.get(m["item"], 1000)})
        data.update(extra)
        return data

    def test_full_flow_with_vendor_prices_approvals_work_order_and_payment(self):
        mgr = self.login(self.mgr)
        page = mgr.get(reverse("erp:client_detail", args=[self.job.pk])).content.decode()
        self.assertIn('<optgroup label="Serve this client\'s area">', page)
        self.assertIn("Bowbazar Security — PIN 700073", page)
        # preview, then send
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]),
                     self.form(self.near, {"IP Camera": 2500}, do="preview"))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertEqual(P.objects.count(), 0)
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]),
                     self.form(self.near, {"IP Camera": 2500}), follow=True)
        self.assertContains(r, "emailed to bb@vendor.example")
        p = P.objects.get()
        self.assertEqual((p.status, p.vendor, p.ref[:7]), (P.SENT, self.near, "RDG/PR/"))
        # 4 x 2500 + 6 other items... totals with GST
        self.assertEqual(p.total, p.totals()["total"])
        msg = mail.outbox[-1]
        self.assertEqual(msg.to, ["bb@vendor.example"])
        self.assertTrue(msg.attachments[0][0].endswith(".pdf"))
        self.assertIn(reverse("vendor_proposal", args=[p.token]), msg.body)
        self.assertNotIn("9876543210", msg.body)  # client's phone only goes with the work order
        self.assertNotIn("12 College Street", msg.body)
        # a second proposal cannot be sent while this one is open
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]), self.form(self.vendor, {}), follow=True)
        self.assertContains(r, "already open")
        # the vendor sends their own prices (prices may differ)
        public = self.client.get(reverse("vendor_proposal", args=[p.token])).content.decode()
        self.assertIn("Send my prices", public)
        self.assertNotIn("9876543210", public)
        data = {"choice": "counter", "note": "PoE switch price went up", "installation": "2500", "transport": "300"}
        for n, i in enumerate(p.items):
            data["rate-%d" % n] = i["rate"] + (200 if i["item"] == "PoE Switch" else 0)
        self.client.post(reverse("vendor_proposal", args=[p.token]), data)
        p.refresh_from_db()
        self.assertEqual(p.status, P.COUNTER)
        self.assertGreater(p.vendor_total, p.total)
        self.assertTrue(any("Vendor sent new prices: Bowbazar Security" in n for n in notes(self.mgr)))
        page = mgr.get(reverse("erp:client_detail", args=[self.job.pk])).content.decode()
        self.assertIn("sent their own prices", page)
        self.assertIn("PoE switch price went up", page)
        # Manager accepts the vendor's prices -> re-issued bill, approvers asked
        first = p.total
        mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "counter_accept"]), {"proposal": p.pk})
        p.refresh_from_db()
        self.assertEqual((p.status, p.total, p.first_total, p.revisions), (P.ACCEPTED, p.vendor_total, first, 2))
        self.assertEqual(p.installation_charge, 2500)
        c = p.compare()  # approvers see the first offer next to the agreed prices
        self.assertEqual((c["our_total"], c["their_total"], c["our_install"]), (first, p.total, 2000))
        self.assertEqual([r["item"] for r in c["rows"] if r["changed"]], ["PoE Switch"])
        for m in (self.tech, self.sys):
            self.assertTrue(any("Approve vendor proposal: Bowbazar Security" in n for n in notes(m)), m)
        # the Manager cannot approve; the Technical Head and the System Admin each approve
        self.assertEqual(mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "tech_yes"]),
                                  {"proposal": p.pk}).status_code, 403)
        tech, sysa = self.login(self.tech), self.login(self.sys)
        self.assertIn("Technical Head: approve this vendor proposal?",
                      tech.get(reverse("erp:client_detail", args=[self.job.pk])).content.decode())
        self.assertEqual(sysa.post(reverse("erp:proposal_action", args=[self.job.pk, "tech_yes"]),
                                   {"proposal": p.pk}).status_code, 403)  # not the System Admin's approval
        tech.post(reverse("erp:proposal_action", args=[self.job.pk, "tech_yes"]), {"proposal": p.pk})
        p.refresh_from_db()
        self.assertEqual((p.status, p.tech_decision), (P.ACCEPTED, "yes"))
        sysa.post(reverse("erp:proposal_action", args=[self.job.pk, "sys_yes"]), {"proposal": p.pk, "note": "OK"})
        p.refresh_from_db()
        self.assertEqual(p.status, P.APPROVED)
        self.assertTrue(any("Proposal approved: Bowbazar Security" in n for n in notes(self.mgr)))
        # Accounts cannot pay before the work order
        acc = self.login(self.acc)
        self.assertNotIn("Pay the vendor", acc.get(reverse("erp:client_detail", args=[self.job.pk])).content.decode())
        # work order -> vendor gets the address and phone; job to installation by the vendor; Accounts told
        mail.outbox.clear()
        mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "order"]), {"proposal": p.pk})
        p.refresh_from_db()
        self.job.refresh_from_db()
        self.assertEqual((p.status, p.payment_status, p.order_ref[:7]), (P.ORDERED, P.PAY_REQUESTED, "RDG/WO/"))
        self.assertEqual((self.job.status, self.job.material_source, self.job.vendor),
                         (ClientJob.INSTALLATION, "vendor", self.near))
        wo = mail.outbox[-1]
        self.assertIn("9876543210", wo.body)
        self.assertIn("12 College Street", wo.body)
        self.assertTrue(wo.attachments[0][0].startswith("Work-Order"))
        self.assertTrue(any("Vendor payment to make" in n and "Bowbazar Security" in n for n in notes(self.acc)))
        self.assertTrue(any("Installation by vendor Bowbazar Security" in n for n in notes(self.tech)))
        # Accounts pays
        listing = acc.get(reverse("erp:proposals") + "?tab=topay").content.decode()
        self.assertIn(p.ref, listing)
        r = acc.post(reverse("erp:proposal_action", args=[self.job.pk, "pay"]),
                     {"proposal": p.pk, "paid_amount": str(p.total + 1), "paid_on": timezone.localdate().isoformat(),
                      "paid_mode": "UPI", "paid_reference": "UTR123"}, follow=True)
        self.assertContains(r, "more than the work order total")
        mail.outbox.clear()
        acc.post(reverse("erp:proposal_action", args=[self.job.pk, "pay"]),
                 {"proposal": p.pk, "paid_amount": str(p.total), "paid_on": timezone.localdate().isoformat(),
                  "paid_mode": "Bank Transfer", "paid_reference": "UTR998877", "tell_vendor": "1"})
        p.refresh_from_db()
        self.assertEqual((p.payment_status, p.paid_amount, p.paid_by), (P.PAY_PAID, p.total, self.acc.user))
        self.assertEqual(mail.outbox[-1].to, ["bb@vendor.example"])
        self.assertIn("UTR998877", mail.outbox[-1].body)
        self.assertTrue(any("Vendor paid: Bowbazar Security" in n for n in notes(self.mgr)))
        # files: the Manager / Accounts open the PDFs; a Field Marketing Executive cannot
        self.assertEqual(acc.get(reverse("erp:proposal_file", args=[p.pk, "order"]))["Content-Type"], "application/pdf")
        self.assertEqual(self.login(self.fme).get(reverse("erp:proposal_file", args=[p.pk, "bill"])).status_code, 403)
        self.assertEqual(self.login(self.fme).get(reverse("erp:proposals")).status_code, 403)
        self.assertEqual(self.login(self.hr).get(reverse("erp:proposals")).status_code, 403)
        # HR's Letters & email page never lists the Manager's vendor emails, and cannot open them
        hr = self.login(self.hr)
        self.assertNotIn("Work order", hr.get(reverse("erp:letter_settings")).content.decode())
        vendor_mail = p.emails.first()
        self.assertEqual(hr.get(reverse("erp:email_view", args=[vendor_mail.pk])).status_code, 404)

    def test_prices_are_remembered_per_vendor_and_rejection_and_cancel(self):
        mgr = self.login(self.mgr)
        mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]), self.form(self.near, {"IP Camera": 2500}))
        p = P.objects.get()
        self.client.post(reverse("vendor_proposal", args=[p.token]), {"choice": "accept"})
        p.refresh_from_db()
        self.assertEqual(p.status, P.ACCEPTED)
        # not approved without a reason; with a reason -> Manager told
        tech = self.login(self.tech)
        r = tech.post(reverse("erp:proposal_action", args=[self.job.pk, "tech_no"]), {"proposal": p.pk}, follow=True)
        self.assertContains(r, "Write why")
        tech.post(reverse("erp:proposal_action", args=[self.job.pk, "tech_no"]),
                  {"proposal": p.pk, "note": "NVR has only 4 channels"})
        p.refresh_from_db()
        self.assertEqual(p.status, P.NOT_APPROVED)
        self.assertTrue(any("Proposal not approved" in n and "NVR has only 4 channels" in n for n in notes(self.mgr)))
        # a new proposal to another vendor: its own prices; the first vendor's prices are remembered for them
        self.assertEqual(PU.last_rates(self.near)["IP Camera"], 2500)
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]),
                     self.form(self.vendor, {"IP Camera": 2300}), follow=True)
        self.assertContains(r, "emailed to kcs@vendor.example")
        q = P.objects.get(vendor=self.vendor)
        self.assertEqual(next(i["rate"] for i in q.items if i["item"] == "IP Camera"), 2300)
        self.assertEqual(PU.last_rates(self.vendor)["IP Camera"], 2300)
        # cancel -> vendor is told
        mail.outbox.clear()
        mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "cancel"]),
                 {"proposal": q.pk, "note": "Client changed plan", "tell_vendor": "1"})
        q.refresh_from_db()
        self.assertEqual(q.status, P.CANCELLED)
        self.assertIn("withdrawn", mail.outbox[-1].subject)
        # the vendor link no longer accepts answers
        self.client.post(reverse("vendor_proposal", args=[q.token]), {"choice": "accept"})
        q.refresh_from_db()
        self.assertEqual(q.status, P.CANCELLED)

    def test_vendor_without_email_and_missing_prices_are_refused(self):
        self.near.email = ""
        self.near.save()
        mgr = self.login(self.mgr)
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]), self.form(self.near, {}), follow=True)
        self.assertContains(r, "has no email address")
        data = self.form(self.vendor, {})
        data["rate-0"] = ""
        r = mgr.post(reverse("erp:proposal_action", args=[self.job.pk, "send"]), data, follow=True)
        self.assertContains(r, "Enter this vendor&#x27;s price for: IP Camera")
        self.assertEqual(P.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)


class SalaryTests(WorkflowBase):
    def _approved_client(self, exec_code, name):
        job = self.submit_form(cams=1, exec_code=exec_code, name=name)
        workflow.approve_payment(job.pk, self.acc.user)
        # a successful client: cameras live (given to an observer) — set directly here
        ClientJob.objects.filter(pk=job.pk).update(status=ClientJob.LIVE, live_since=timezone.localdate())
        return job

    def test_incentive_is_250_per_approved_client_not_per_visit(self):
        self._approved_client(self.fme.code, "Client One")
        self._approved_client(self.fme.code, "Client Two")
        rejected = self.submit_form(cams=1, name="Rejected Client")
        workflow.reject_payment(rejected.pk, self.acc.user, "UTR wrong")
        self.submit_form(cams=1, name="Not yet checked")  # payment not approved yet: no incentive
        self._approved_client(self.fme2.code, "Other Exec Client")
        # visits never count
        fme = self.login(self.fme)
        for _ in range(3):
            self.visit_post(fme)
        # last month's approval does not count this month
        old = self._approved_client(self.fme.code, "Last Month Client")
        ClientJob.objects.filter(pk=old.pk).update(
            payment_checked_at=timezone.now() - datetime.timedelta(days=40),
            live_since=timezone.localdate() - datetime.timedelta(days=40))
        month = SA.month_start(timezone.localdate())
        sheet, added = SA.prepare(month, self.hr.user)
        line = sheet.lines.get(staff=self.fme)
        # below the target (15): Rs. 881 × payment-completed clients, no salary
        self.assertEqual((line.is_fme, line.clients_closed, line.incentive), (True, 2, 1762))
        self.assertEqual(sheet.lines.get(staff=self.fme2).incentive, 881)
        self.assertEqual(sheet.lines.get(staff=self.mgr).incentive, 0)  # not Field Marketing
        self.assertIn("₹1,762", fme.get(reverse("erp:dashboard")).content.decode())  # their own pay so far
        # HR sets salaries and days, approves; net = salary for days + incentive + allowance - deductions
        hr = self.login(self.hr)
        post = {"do": "save", "incentive_rate": "250"}
        for ln in sheet.lines.all():
            post.update({"l%d-salary" % ln.pk: "15000", "l%d-days" % ln.pk: str(sheet.days), "l%d-allowance" % ln.pk: "0",
                         "l%d-deduction" % ln.pk: "0"})
        post["l%d-days" % line.pk] = str(sheet.days - 3)
        post["l%d-deduction" % line.pk] = "200"
        hr.post(reverse("erp:salary_sheet", args=[sheet.pk]), post)
        line.refresh_from_db()
        # Field Marketing below the target: the incentive only (the salary is the Super Admin's, not HR's)
        self.assertEqual((line.target_met, line.earned, line.net_pay), (False, 0, 1762 - 200))
        mgr_line = sheet.lines.get(staff=self.mgr)
        post["l%d-days" % mgr_line.pk] = str(sheet.days - 3)
        hr.post(reverse("erp:salary_sheet", args=[sheet.pk]), post)
        mgr_line.refresh_from_db()
        self.assertEqual(mgr_line.net_pay, round(15000 * (sheet.days - 3) / sheet.days))
        # Accounts sees nothing until HR approves
        acc = self.login(self.acc)
        self.assertEqual(acc.get(reverse("erp:salary_sheet", args=[sheet.pk])).status_code, 404)
        hr.post(reverse("erp:salary_sheet", args=[sheet.pk]), dict(post, do="approve"))
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, SalarySheet.APPROVED)
        self.assertTrue(any("Salary sheet approved: %s" % sheet.label in n for n in notes(self.acc)))
        page = acc.get(reverse("erp:salary_sheet", args=[sheet.pk])).content.decode()
        self.assertIn("Pay the salaries", page)
        self.assertIn("Client One", page)  # the clients counted are listed
        # approved sheets are locked
        hr.post(reverse("erp:salary_sheet", args=[sheet.pk]), dict(post, **{"l%d-salary" % mgr_line.pk: "99999"}))
        mgr_line.refresh_from_db()
        self.assertEqual(mgr_line.monthly_salary, 15000)
        # Accounts pays; HR and the executive are told
        acc.post(reverse("erp:salary_sheet", args=[sheet.pk]),
                 {"do": "paid", "paid_on": timezone.localdate().isoformat(), "paid_mode": "Bank Transfer",
                  "paid_reference": "BATCH-11"})
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, SalarySheet.PAID)
        self.assertTrue(any(n.startswith("Salary paid: %s" % sheet.label) for n in notes(self.hr)))
        self.assertTrue(any("incentive for 2 client(s)" in n for n in notes(self.fme)))
        csv = hr.get(reverse("erp:salary_csv", args=[sheet.pk])).content.decode("utf-8-sig")
        self.assertIn(self.fme.code, csv)
        # who may open salary sheets
        for m in (self.mgr, self.fme, self.tech):
            self.assertEqual(self.login(m).get(reverse("erp:salary_list")).status_code, 403, m)

    def test_approve_needs_every_salary(self):
        sheet, _ = SA.prepare(timezone.localdate(), self.hr.user)
        with self.assertRaisesMessage(SA.SalaryError, "Enter the monthly salary for"):
            SA.approve(sheet.pk, self.hr.user)
        self.assertEqual(SalarySheet.objects.get().status, SalarySheet.DRAFT)

    def test_next_month_starts_from_last_months_salary(self):
        last = SA.month_start(timezone.localdate()) - datetime.timedelta(days=1)
        sheet, _ = SA.prepare(last, self.hr.user)
        sheet.lines.filter(staff=self.mgr).update(monthly_salary=32000)
        new, _ = SA.prepare(timezone.localdate(), self.hr.user)
        self.assertEqual(new.lines.get(staff=self.mgr).monthly_salary, 32000)


class NewAdminPagesTests(WorkflowBase):
    PAGES = ["erp_kitpart", "erp_stockmovement", "erp_vendorproposal", "erp_salarysheet", "erp_emaillog"]

    def test_super_admin_opens_them_and_staff_cannot(self):
        job = self.submit_form(cams=2)
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        self.vendor.email = "v@example.com"
        self.vendor.save()
        items = [{"item": r["item"], "unit": r["unit"], "qty": r["qty"], "rate": 100}
                 for r in workflow.required_materials(job)]
        p, _ = PU.send_proposal(job.pk, self.vendor, {"items": items, "gst_percent": 18}, self.mgr.user)
        SA.prepare(timezone.localdate(), self.hr.user)
        boss = self.boss_client()
        for name in self.PAGES:
            self.assertEqual(boss.get(reverse("admin:%s_changelist" % name)).status_code, 200, name)
        self.assertEqual(boss.get(reverse("admin:erp_vendorproposal_change", args=[p.pk])).status_code, 200)
        self.assertEqual(boss.get(reverse("admin:erp_salarysheet_change",
                                          args=[SalarySheet.objects.get().pk])).status_code, 200)
        # a stock movement added in the admin changes the stock and is kept in the history
        item = StockItem.objects.get(name="Speaker")
        r = boss.post(reverse("admin:erp_stockmovement_add"), {"item": item.pk, "kind": "received", "quantity": "6",
                                                                "reference": "ADM-1", "note": ""})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 6)
        self.assertEqual(item.movements.get().reference, "ADM-1")
        for m in (self.hr, self.mgr, self.acc):
            c = self.login(m)
            for name in self.PAGES:
                self.assertIn(c.get(reverse("admin:%s_changelist" % name)).status_code, (302, 403), (m, name))
        self.assertTrue(Subscription.objects.exists())
