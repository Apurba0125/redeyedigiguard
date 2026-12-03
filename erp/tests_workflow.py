"""Client workflow: Subscription form -> Accounts -> Manager -> ... -> CCTV Observer -> HR, and sales by executive."""
import datetime
import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from website import catalog
from website.models import SiteSettings, Subscription

from . import services, workflow
from .models import ClientJob, Notification, StockItem, Vendor
from .services import create_staff
from .tests import Base, jpeg

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def vendor_tax(pan="ABCDE1234F", gstin="19ABCDE1234F1ZX"):
    """The PAN and GST numbers and documents every vendor form needs (fresh files for each request)."""
    return {"pan_number": pan, "gst_number": gstin,
            "pan_document": SimpleUploadedFile("pan.pdf", PDF, content_type="application/pdf"),
            "gst_document": SimpleUploadedFile("gst.pdf", PDF, content_type="application/pdf")}


def png():
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (255, 0, 0)).save(buf, "PNG")
    return SimpleUploadedFile("proof.png", buf.getvalue(), content_type="image/png")


class WorkflowBase(Base):
    def setUp(self):
        super().setUp()

        def mk(name, mob, code):
            m = create_staff(full_name=name, mobile=mob, role=self.role[code])
            self._set_own_password(m)
            return m

        self.acc, self.tech, self.sys = mk("Mina Kar", "9830000101", "ACC"), mk("Tapan Dey", "9830000102", "TECH"), \
            mk("Suman Ray", "9830000103", "SYS")
        self.fit = mk("Bablu Shaw", "9830000104", "FIT")
        self.obs1, self.obs2 = mk("Ozzy One", "9830000105", "OBS"), mk("Omar Two", "9830000106", "OBS")
        self.vendor = Vendor.objects.create(name="Kolkata CCTV Supply", mobile="9830000199", supplies_material=True,
                                            does_installation=True)

    def notes(self, member):
        return list(Notification.objects.filter(user=member.user).values_list("message", flat=True))

    def submit_form(self, cams=4, exec_code=None, name="Sen & Sons Jewellers"):
        today = timezone.localdate()
        data = {"name": name, "phone": "9876543210", "email": "sen@example.com",
                "emergency": "9123456780", "addr1": "12 College Street", "addr2": "", "landmark": "Near Medical College",
                "pincode": "700073", "postOffice": "Bowbazar", "police": "Bowbazar", "fire": "Central",
                "property": "Jewellery / Electronics / Mobile Shop", "asset": "A", "planKey": "quarterly",
                "cams": str(cams), "payType": "UPI", "payDate": today.isoformat(), "txn": "TXN12345",
                "utr": "abc123def456", "assetPayType": "Cheque", "assetPayDate": today.isoformat(),
                "chequeNo": "123456", "chequeBank": "State Bank of India",
                "referral": "online" if exec_code == catalog.NO_EXECUTIVE else "fme",
                "exec": exec_code or self.fme.code,
                "delDate": (today + datetime.timedelta(days=15)).isoformat(), "delTime": catalog.DELIVERY_SLOTS[0],
                "file": png(), "assetFile": SimpleUploadedFile("receipt.pdf", PDF, content_type="application/pdf")}
        r = Client().post("/api/subscription/", data)
        self.assertEqual(r.status_code, 200, r.content)
        return ClientJob.objects.get(subscription_id=r.json()["id"])

    def client_login(self, mobile, password="Sunrise-Shop-91"):
        """A client who has set their own portal password (through the emailed link)."""
        from .client_portal import ensure_account
        from .models import ClientAccount
        acc = ensure_account(mobile)
        acc.user.set_password(password)
        acc.user.save()
        ClientAccount.objects.filter(pk=acc.pk).update(must_change_password=False)
        c = Client()
        c.post(reverse("client_login"), {"mobile": mobile, "password": password})
        return c

    def quick_job(self, cams):
        """A client already at 'photos uploaded' (for the observer rules)."""
        sub = Subscription.objects.create(
            name="Client %d" % cams, phone="9876500000", email="c@example.com", emergency_contact="9876500001",
            address_line1="1 Road", landmark="L", pin_code="700001", post_office="PO", police_station="PS",
            fire_station="FS", property_type="Office", asset_type="Type B (Wi-Fi Camera, Memory card, Wire)",
            plan="Monthly", camera_count=cams, amount=1, payment_type="Cash", payment_date=timezone.localdate(),
            payment_proof=png(), executive_code=self.fme.code, delivery_date=timezone.localdate(),
            delivery_time=catalog.DELIVERY_SLOTS[0])
        job = sub.erp_job
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        workflow.request_vendor(job.pk, self.mgr.user, self.vendor)
        workflow.upload_photos(job.pk, self.tech.user, [services.process_photo(jpeg())])
        return job


class WorkflowTests(WorkflowBase):
    def test_full_flow_with_notifications(self):
        job = self.submit_form(cams=4)
        self.assertEqual(job.status, ClientJob.NEW)
        self.assertEqual(job.executive, self.fme)
        # 1. Accounts told, with details; sees every form field and both files
        self.assertTrue(any("New client: Sen & Sons Jewellers" in n and "4 camera" in n for n in self.notes(self.acc)))
        acc = self.login(self.acc)
        page = acc.get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        for text in ("12 College Street", "Near Medical College", "700073", "ABC123DEF456", "State Bank of India",
                     "Open payment proof", "Open asset payment proof", "Approve payment", "Bowbazar"):
            self.assertIn(text, page, text)
        self.assertEqual(acc.get(reverse("erp:client_file", args=[job.pk, "payment"])).status_code, 200)
        self.assertEqual(acc.get(reverse("erp:client_file", args=[job.pk, "asset"])).status_code, 200)
        # others whose turn it is not cannot act / see money
        fme = self.login(self.fme)
        self.assertEqual(fme.post(reverse("erp:client_action", args=[job.pk, "approve"])).status_code, 403)
        self.assertNotIn("Open payment proof", fme.get(reverse("erp:client_detail", args=[job.pk])).content.decode())
        self.assertEqual(fme.get(reverse("erp:client_file", args=[job.pk, "payment"])).status_code, 404)
        self.assertEqual(self.login(self.obs1).get(reverse("erp:client_detail", args=[job.pk])).status_code, 404)
        # 2. Accounts approves -> Manager + executive
        acc.post(reverse("erp:client_action", args=[job.pk, "approve"]), {"note": "UPI matched"})
        job.refresh_from_db()
        self.assertEqual(job.status, ClientJob.APPROVED)
        self.assertTrue(any("Payment granted for Sen & Sons Jewellers" in n for n in self.notes(self.mgr)))
        self.assertTrue(any("Payment approved for your client" in n for n in self.notes(self.fme)))
        r = acc.post(reverse("erp:client_action", args=[job.pk, "approve"]), follow=True)  # twice: refused
        self.assertContains(r, "already done")
        # 3. Manager forwards -> System Admin + Technical Head
        mgr = self.login(self.mgr)
        mgr.post(reverse("erp:client_action", args=[job.pk, "forward"]))
        for m in (self.sys, self.tech):
            self.assertTrue(any("New client: Sen & Sons Jewellers" in n for n in self.notes(m)), m)
        # 4. Manager: stock short -> refused; stock filled -> reserved + fitter told
        page = mgr.get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        self.assertIn("IP Camera", page)
        self.assertIn("Some items are short", page)
        r = mgr.post(reverse("erp:client_action", args=[job.pk, "stock"]),
                     {"qty-IP Camera": "4", "fitter": self.fit.pk}, follow=True)
        self.assertContains(r, "Not enough stock")
        for name in catalog.ASSET_TYPES["A"][2]:
            StockItem.objects.filter(name=name).update(quantity=10, min_level=6)
        data = {"qty-" + n: ("4" if "Camera" in n else "1") for n in catalog.ASSET_TYPES["A"][2]}
        r = mgr.post(reverse("erp:client_action", args=[job.pk, "stock"]), dict(data, fitter=self.fit.pk), follow=True)
        self.assertContains(r, "Stock reserved")
        job.refresh_from_db()
        self.assertEqual((job.status, job.material_source, job.fitter), (ClientJob.INSTALLATION, "stock", self.fit))
        self.assertEqual(StockItem.objects.get(name="IP Camera").quantity, 6)
        self.assertTrue(any("Installation job: Sen & Sons Jewellers" in n for n in self.notes(self.fit)))
        self.assertTrue(any("Low stock: IP Camera" in n for n in self.notes(self.mgr)))
        self.assertEqual(self.login(self.fit).get(reverse("erp:client_detail", args=[job.pk])).status_code, 200)
        # 5. Technical Head uploads photos -> Manager asked to onboard
        tech = self.login(self.tech)
        r = tech.post(reverse("erp:client_action", args=[job.pk, "photos"]),
                      {"photos": [jpeg(), jpeg(color=(10, 200, 10))], "note": "All 4 cameras working"}, follow=True)
        self.assertContains(r, "Photos saved")
        job.refresh_from_db()
        self.assertEqual((job.status, job.photos.count()), (ClientJob.PHOTOS, 2))
        self.assertTrue(any("Please check the details and onboard the client: Sen & Sons Jewellers" in n
                            for n in self.notes(self.mgr)))
        photo = job.photos.first()
        self.assertEqual(mgr.get(reverse("erp:client_file", args=[job.pk, photo.pk]))["Content-Type"], "image/jpeg")
        # 6. Manager onboards -> observer gets the cameras + notice; executive told it is live
        mgr.post(reverse("erp:client_action", args=[job.pk, "onboard"]))
        job.refresh_from_db()
        self.assertEqual(job.status, ClientJob.LIVE)
        a = job.assignments.get()
        self.assertEqual((a.observer, a.cameras), (self.obs1, 4))
        self.assertTrue(any("New customer added today: Sen & Sons Jewellers — 4 camera" in n
                            for n in self.notes(self.obs1)))
        self.assertTrue(any("is now live" in n for n in self.notes(self.fme)))
        self.assertIn("4 / 20", self.login(self.obs1).get(reverse("erp:dashboard")).content.decode())
        self.assertEqual(self.login(self.obs1).get(reverse("erp:client_detail", args=[job.pk])).status_code, 200)
        self.assertEqual(self.login(self.obs2).get(reverse("erp:client_detail", args=[job.pk])).status_code, 404)
        self.assertGreaterEqual(job.events.count(), 6)

    def test_twenty_camera_rule_and_hiring_alert(self):
        j1 = self.quick_job(4)
        workflow.onboard(j1.pk, self.mgr.user)
        j2 = self.quick_job(16)
        workflow.onboard(j2.pk, self.mgr.user)  # obs1: 4 + 16 = 20
        self.assertEqual(list(j2.assignments.values_list("observer_id", "cameras")), [(self.obs1.pk, 16)])
        j3 = self.quick_job(8)
        workflow.onboard(j3.pk, self.mgr.user)  # obs1 full -> obs2: 8
        self.assertEqual(list(j3.assignments.values_list("observer_id", "cameras")), [(self.obs2.pk, 8)])
        self.assertFalse(any("Hire a CCTV Observer" in n for n in self.notes(self.hr)))
        j4 = self.quick_job(2)
        workflow.onboard(j4.pk, self.mgr.user)  # the last observer (obs2) hits 10 -> HR told to hire
        self.assertTrue(any("Hire a CCTV Observer" in n and "10 of 20" in n for n in self.notes(self.hr)))
        loads = workflow.observer_loads(workflow.observers())
        self.assertEqual((loads[self.obs1.pk], loads[self.obs2.pk]), (20, 10))
        self.assertIn("Hiring needed", self.login(self.hr).get(reverse("erp:dashboard")).content.decode())
        # 11 cameras do not fit in obs2's 10 free places -> waiting, HR + Manager told
        j5 = self.quick_job(11)
        workflow.onboard(j5.pk, self.mgr.user)
        j5.refresh_from_db()
        self.assertEqual(j5.status, ClientJob.WAITING)
        self.assertTrue(any("Urgent" in n for n in self.notes(self.hr)))
        self.assertTrue(any("Urgent" in n for n in self.notes(self.mgr)))
        # HR cannot open client pages, so HR's alert links to Staff; the Manager's to the client
        from .models import Notification
        hr_note = Notification.objects.filter(user=self.hr.user, message__startswith="Urgent").latest("id")
        mgr_note = Notification.objects.filter(user=self.mgr.user, message__startswith="Urgent").latest("id")
        self.assertEqual(hr_note.link, reverse("erp:staff"))
        self.assertEqual(mgr_note.link, reverse("erp:client_detail", args=[j5.pk]))
        hr_c = self.login(self.hr)
        self.assertRedirects(hr_c.post(reverse("erp:notification_open", args=[hr_note.pk])), reverse("erp:staff"))
        # a new observer joins -> the waiting client goes to them automatically
        with self.captureOnCommitCallbacks(execute=True):
            obs3 = create_staff(full_name="Olu Three", mobile="9830000107", role=self.role["OBS"])
        j5.refresh_from_db()
        self.assertEqual(j5.status, ClientJob.LIVE)
        self.assertEqual(list(j5.assignments.values_list("observer_id", "cameras")), [(obs3.pk, 11)])
        self.assertLessEqual(max(workflow.observer_loads(workflow.observers()).values()), 20)

    def test_big_client_is_split(self):
        j = self.quick_job(30)
        workflow.onboard(j.pk, self.mgr.user)
        self.assertEqual(sorted(j.assignments.values_list("cameras", flat=True)), [10, 20])

    def test_vendor_path_send_back_and_reject(self):
        job = self.submit_form(cams=2)
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        mgr = self.login(self.mgr)
        # no shortcut any more: a vendor gets the job only through an approved proposal (tests_purchase.py)
        self.assertEqual(mgr.post(reverse("erp:client_action", args=[job.pk, "vendor"]),
                                  {"vendor": self.vendor.pk}).status_code, 403)
        workflow.request_vendor(job.pk, self.mgr.user, self.vendor, "by Friday")
        job.refresh_from_db()
        self.assertEqual((job.status, job.material_source, job.vendor),
                         (ClientJob.INSTALLATION, "vendor", self.vendor))
        self.assertTrue(any("Installation by vendor Kolkata CCTV Supply" in n for n in self.notes(self.tech)))
        workflow.upload_photos(job.pk, self.tech.user, [services.process_photo(jpeg())])
        mgr.post(reverse("erp:client_action", args=[job.pk, "sendback"]), {"note": "Cam 2 facing the wall"})
        job.refresh_from_db()
        self.assertEqual(job.status, ClientJob.INSTALLATION)
        self.assertTrue(any("Redo for Sen & Sons Jewellers: Cam 2 facing the wall" in n for n in self.notes(self.tech)))
        job2 = self.submit_form(cams=1)
        acc = self.login(self.acc)
        self.assertContains(acc.post(reverse("erp:client_action", args=[job2.pk, "reject"]), {"note": ""}, follow=True),
                            "Write why")
        acc.post(reverse("erp:client_action", args=[job2.pk, "reject"]), {"note": "UTR not found"})
        job2.refresh_from_db()
        self.assertEqual(job2.status, ClientJob.REJECTED)
        self.assertTrue(any("Payment rejected for Sen & Sons Jewellers: UTR not found" in n
                            for n in self.notes(self.fme)))
        acc.post(reverse("erp:client_action", args=[job2.pk, "reopen"]))
        job2.refresh_from_db()
        self.assertEqual(job2.status, ClientJob.NEW)

    def test_bell_notifications_page(self):
        self.submit_form(cams=1)
        acc = self.login(self.acc)
        self.assertIn('class="dot"', acc.get(reverse("erp:dashboard")).content.decode())
        n = Notification.objects.filter(user=self.acc.user).first()
        r = acc.post(reverse("erp:notification_open", args=[n.pk]))
        self.assertEqual(r["Location"], n.link)
        n.refresh_from_db()
        self.assertTrue(n.is_read)
        other = Notification.objects.create(user=self.mgr.user, message="x", link="/erp/")
        self.assertEqual(acc.post(reverse("erp:notification_open", args=[other.pk])).status_code, 404)
        acc.post(reverse("erp:notifications_read_all"))
        self.assertFalse(Notification.objects.filter(user=self.acc.user, is_read=False).exists())

    def test_new_tag_until_seen(self):
        job = self.submit_form(cams=1)
        acc = self.login(self.acc)
        n = Notification.objects.filter(user=self.acc.user).latest("id")
        self.assertEqual(n.link, reverse("erp:client_detail", args=[job.pk]))
        # unread: blinking NEW tag on the list and the dashboard; neither page clears it
        page = acc.get(reverse("erp:notifications")).content.decode()
        self.assertIn('class="new"', page)
        self.assertIn('class="tag-new"', page)
        self.assertIn('class="kind tone-blue">New client<', page)  # tag instead of "New client: …" text
        dash = acc.get(reverse("erp:dashboard")).content.decode()
        self.assertIn('class="tag-new"', dash)
        self.assertIn("?kind=new_client", dash)  # round count tag per category
        Notification.objects.create(user=self.acc.user, message="Low stock: NVR (1 left)", link="/erp/stock/", is_read=True)
        only = acc.get(reverse("erp:notifications") + "?kind=stock").content.decode()
        self.assertIn("NVR (1 left)", only)
        self.assertNotIn(">New client<", only.split('class="notes"')[1])
        n.refresh_from_db()
        self.assertFalse(n.is_read)
        # visiting the client page it points to (without clicking the alert) marks it as seen
        self.assertEqual(acc.get(n.link).status_code, 200)
        n.refresh_from_db()
        self.assertTrue(n.is_read)
        page = acc.get(reverse("erp:notifications")).content.decode()
        self.assertIn('class="seen"', page)
        self.assertNotIn('class="tag-new"', page)
        # someone else's alert for the same page is untouched
        other = Notification.objects.create(user=self.mgr.user, message="x", link=n.link)
        acc.get(n.link)
        other.refresh_from_db()
        self.assertFalse(other.is_read)

    def test_hr_manages_vendors_manager_stock(self):
        hr = self.login(self.hr)
        data = {"name": "New Vendor", "mobile": "+91 98300 00198", "supplies_material": "on", "is_active": "on"}
        r = hr.post(reverse("erp:vendor_new"), {**data, "pin_codes": "700124"})
        self.assertContains(r, "Enter the vendor&#x27;s email")  # proposals and work orders are emailed
        r = hr.post(reverse("erp:vendor_new"), {**data, "pin_codes": "700124", "email": "not-an-email"})
        self.assertContains(r, "Enter a valid email address")
        data["email"] = " Orders@NewVendor.Example "
        r = hr.post(reverse("erp:vendor_new"), data)
        self.assertContains(r, "Add at least one area this vendor serves")  # an area served is required
        r = hr.post(reverse("erp:vendor_new"), {**data, "pin_codes": "700124, 110001"})
        self.assertContains(r, "Not a valid 6-digit West Bengal PIN code: 110001")
        r = hr.post(reverse("erp:vendor_new"), {**data, "towns": " Barasat ,madhyamgram;  Barasat",
                                                 "localities": "Champadali", "pin_codes": "700124,700124",
                                                 **vendor_tax()})
        self.assertEqual(r.status_code, 302, r.content[-800:])
        v = Vendor.objects.get(name="New Vendor")
        self.assertEqual(v.mobile, "9830000198")
        self.assertEqual((v.towns, v.localities, v.pin_codes), ("Barasat, madhyamgram", "Champadali", "700124"))
        self.assertEqual(v.email, "orders@newvendor.example")  # tidied
        page = hr.get(reverse("erp:vendors")).content.decode()
        self.assertIn('href="mailto:orders@newvendor.example"', page)
        self.assertIn("No email — add it", page)  # the older vendor in setUp has no email
        missing = hr.get(reverse("erp:vendors") + "?email=missing").content.decode().split('class="job-grid"')[1]
        self.assertIn("Kolkata CCTV Supply", missing)
        self.assertNotIn("New Vendor", missing)
        self.assertIn("New Vendor", hr.get(reverse("erp:vendors") + "?q=newvendor.example").content.decode())
        # manpower-only vendors never get proposals, so no email is needed
        r = hr.post(reverse("erp:vendor_new"), {"name": "Guards Co", "mobile": "9830000197", "supplies_manpower": "on",
                                                 "is_active": "on", "towns": "Barasat", **vendor_tax()})
        self.assertEqual(r.status_code, 302, r.content[-800:])
        page = hr.get(reverse("erp:vendors") + "?q=madhyam").content.decode()
        self.assertIn("New Vendor", page)
        self.assertIn('class="pin">700124</span>', page)  # area chips, grouped
        self.assertIn("Champadali", hr.get(reverse("erp:vendors") + "?q=700124").content.decode())
        self.assertEqual(self.login(self.fme).get(reverse("erp:vendors")).status_code, 403)
        mgr = self.login(self.mgr)
        item = StockItem.objects.get(name="NVR")
        mgr.post(reverse("erp:stock"), {"form": "move", "item": item.pk, "kind": "count", "quantity": "7",
                                        "note": "Counted in the store"})
        item.refresh_from_db()
        self.assertEqual(item.quantity, 7)
        self.assertEqual(item.movements.get().change, 7)  # kept in the stock history
        self.assertEqual(hr.get(reverse("erp:stock")).status_code, 403)

    def test_customer_form_never_fails_because_of_erp(self):
        get_user_model().objects.filter(staff__role__code="ACC").update(is_active=False)
        job = self.submit_form(cams=1, exec_code=catalog.NO_EXECUTIVE)
        self.assertEqual(job.status, ClientJob.NEW)
        self.assertIsNone(job.executive)

    def test_older_subscription_started_by_super_admin(self):
        sub = Subscription.objects.create(
            name="Old Client", phone="9876500000", email="o@example.com", emergency_contact="9876500001",
            address_line1="1 Road", landmark="L", pin_code="700001", post_office="PO", police_station="PS",
            fire_station="FS", property_type="Office", asset_type="Type B (Wi-Fi Camera, Memory card, Wire)",
            plan="Monthly", camera_count=2, amount=1, payment_type="Cash", payment_date=timezone.localdate(),
            payment_proof=png(), executive_code=self.fme.code, delivery_date=timezone.localdate(),
            delivery_time=catalog.DELIVERY_SLOTS[0])
        ClientJob.objects.filter(subscription=sub).delete()  # as if it came before the ERP
        boss = self.boss_client()
        self.assertContains(boss.get(reverse("erp:clients")), "Old Client")
        boss.post(reverse("erp:client_start", args=[sub.pk]))
        self.assertEqual(ClientJob.objects.get(subscription=sub).status, ClientJob.NEW)
        self.assertEqual(self.login(self.mgr).post(reverse("erp:client_start", args=[sub.pk])).status_code, 403)


class RoleSeparationTests(WorkflowBase):
    def test_hr_sees_only_hr_work_never_accounts_work(self):
        job = self.submit_form(cams=2)
        workflow.approve_payment(job.pk, self.acc.user)
        hr = self.login(self.hr)
        page = hr.get(reverse("erp:dashboard")).content.decode()
        for accounts_work in ("Payments to check", "Yearly turnover", "Monthly turnover", "Sales closed per month",
                              "Approved payments", "Visited vs payment completed", "Top executives", "Client pipeline",
                              "Sales by executive", "Subscriptions this month"):
            self.assertNotIn(accounts_work, page, accounts_work)
        for hr_work in ("Staff logins", "Vendors", "HR Section", "CCTV Observer load"):
            self.assertIn(hr_work, page, hr_work)
        for url in (reverse("erp:clients"), reverse("erp:executive_sales"), reverse("erp:stock"), reverse("erp:visits")):
            self.assertEqual(hr.get(url).status_code, 403, url)
        self.assertEqual(hr.get(reverse("erp:client_detail", args=[job.pk])).status_code, 403)
        self.assertEqual(hr.get(reverse("erp:client_file", args=[job.pk, "payment"])).status_code, 403)
        self.assertEqual(hr.post(reverse("erp:client_action", args=[job.pk, "forward"])).status_code, 403)
        self.assertNotIn("turnover", str(hr.get(reverse("erp:dashboard") + "?format=json").json()).lower())
        # and Accounts does not get HR work
        acc_page = self.login(self.acc).get(reverse("erp:dashboard")).content.decode()
        for hr_work in ("Create a staff login", "HR Section", "CCTV Observer load", "Vendors"):
            self.assertNotIn(hr_work, acc_page, hr_work)
        self.assertEqual(self.login(self.acc).get(reverse("erp:staff")).status_code, 403)


    def _page(self, member):
        return self.login(member).get(reverse("erp:dashboard")).content.decode()

    def _codes(self, member, urls):
        c = self.login(member)
        return {u: c.get(u).status_code for u in urls}

    def test_accounts_sees_only_accounts_work(self):
        page = self._page(self.acc)
        for own in ("Payments to check", "Yearly turnover", "Sales closed per month", "Monthly turnover", "Clients"):
            self.assertIn(own, page, own)
        for other in ("Create a staff login", "Vendors", "HR Section", "CCTV Observer load", "All visits",
                      "Stock", "Field Marketing today", "Arrange material", "Check and onboard", "Roles"):
            self.assertNotIn(other, page, other)
        codes = self._codes(self.acc, [reverse("erp:staff"), reverse("erp:vendors"), reverse("erp:stock"),
                                       reverse("erp:visits"), reverse("erp:roles")])
        self.assertTrue(all(v == 403 for v in codes.values()), codes)

    def test_manager_sees_only_manager_work(self):
        job = self.submit_form(cams=2)
        page = self._page(self.mgr)
        for own in ("Payment granted", "Arrange material", "Check and onboard", "Stock", "All visits",
                    "Client pipeline", "Field Marketing today"):
            self.assertIn(own, page, own)
        for other in ("Payments to check", "Create a staff login", "HR Section", "Roles"):
            self.assertNotIn(other, page, other)
        mgr = self.login(self.mgr)
        self.assertEqual(mgr.post(reverse("erp:client_action", args=[job.pk, "approve"])).status_code, 403)  # Accounts' job
        codes = self._codes(self.mgr, [reverse("erp:staff"), reverse("erp:vendors"), reverse("erp:roles")])
        self.assertTrue(all(v == 403 for v in codes.values()), codes)

    def test_technical_head_sees_only_technical_head_work(self):
        early = self.submit_form(cams=2, name="Not yet approved")
        started = self.submit_form(cams=3, name="Started client")
        workflow.approve_payment(started.pk, self.acc.user)
        workflow.forward(started.pk, self.mgr.user)
        page = self._page(self.tech)
        self.assertIn("Installations", page)
        for other in ("Payments to check", "Yearly turnover", "Sales by executive", "Stock", "All visits",
                      "Create a staff login", "Vendors", "HR Section", "Arrange material", "CCTV Observer load"):
            self.assertNotIn(other, page, other)
        tech = self.login(self.tech)
        listing = tech.get(reverse("erp:clients")).content.decode()
        self.assertIn("Started client", listing)
        self.assertNotIn("Not yet approved", listing)  # their work starts when the Manager sends the job
        self.assertEqual(tech.get(reverse("erp:client_detail", args=[early.pk])).status_code, 404)
        detail = tech.get(reverse("erp:client_detail", args=[started.pk])).content.decode()
        self.assertNotIn("Open payment proof", detail)
        self.assertEqual(tech.get(reverse("erp:client_file", args=[started.pk, "payment"])).status_code, 404)
        codes = self._codes(self.tech, [reverse("erp:executive_sales"), reverse("erp:stock"), reverse("erp:staff"),
                                        reverse("erp:vendors"), reverse("erp:visits")])
        self.assertTrue(all(v == 403 for v in codes.values()), codes)

    def test_observer_sees_only_own_cameras(self):
        mine = self.quick_job(4)
        workflow.onboard(mine.pk, self.mgr.user)
        other = self.submit_form(cams=2, name="Someone else's client")
        page = self._page(self.obs1)
        self.assertIn("My cameras", page)
        self.assertIn("4 / 20", page)
        for other_work in ("Payments to check", "Yearly turnover", "Sales", "Stock", "All visits", "Staff logins",
                           "Vendors", "HR Section", "Client pipeline", "Business insights"):
            self.assertNotIn(other_work, page, other_work)
        obs = self.login(self.obs1)
        listing = obs.get(reverse("erp:clients")).content.decode()
        self.assertIn(mine.subscription.name, listing)
        self.assertNotIn("Someone else", listing)
        self.assertEqual(obs.get(reverse("erp:client_detail", args=[other.pk])).status_code, 404)
        self.assertNotIn("Open payment proof", obs.get(reverse("erp:client_detail", args=[mine.pk])).content.decode())
        codes = self._codes(self.obs1, [reverse("erp:executive_sales"), reverse("erp:stock"), reverse("erp:staff"),
                                        reverse("erp:vendors"), reverse("erp:visits")])
        self.assertTrue(all(v == 403 for v in codes.values()), codes)
        self.assertEqual(self.login(self.obs2).get(reverse("erp:client_detail", args=[mine.pk])).status_code, 404)


    def test_super_admin_can_open_and_do_everything(self):
        boss = self.boss_client()
        job = self.submit_form(cams=3)
        pages = [reverse(n) for n in ("erp:dashboard", "erp:clients", "erp:executive_sales", "erp:visits", "erp:stock",
                                      "erp:vendors", "erp:staff", "erp:staff_new", "erp:roles", "erp:role_new",
                                      "erp:notifications", "erp:vendor_new")]
        pages += [reverse("erp:client_detail", args=[job.pk]), reverse("erp:client_file", args=[job.pk, "payment"]),
                  reverse("erp:executive_clients", args=[self.fme.code]), "/admin/",
                  reverse("admin:website_employee_changelist"), reverse("admin:erp_staffmember_add"),
                  reverse("admin:erp_fieldexecutivesales_changelist"), reverse("admin:website_subscription_changelist")]
        codes = {u: boss.get(u).status_code for u in pages}
        self.assertTrue(all(v == 200 for v in codes.values()), codes)
        page = boss.get(reverse("erp:dashboard")).content.decode()
        for everything in ("Payments to check", "Arrange material", "Yearly turnover", "Visited vs payment completed",
                           "Client pipeline", "CCTV Observer load", "Field Marketing today", "Roles", "Admin panel"):
            self.assertIn(everything, page, everything)
        # every workflow step, as Super Admin
        for name in catalog.ASSET_TYPES["A"][2]:
            StockItem.objects.filter(name=name).update(quantity=10)
        steps = [("approve", {}), ("forward", {}),
                 ("stock", dict({"qty-" + n: ("3" if "Camera" in n else "1") for n in catalog.ASSET_TYPES["A"][2]},
                                fitter=self.fit.pk)),
                 ("photos", {"photos": [jpeg()]}), ("onboard", {})]
        for action, data in steps:
            boss.post(reverse("erp:client_action", args=[job.pk, action]), data)
        job.refresh_from_db()
        self.assertEqual(job.status, ClientJob.LIVE)


class ObserverAssignmentTests(WorkflowBase):
    def test_who_watches_which_client_and_camera_names(self):
        small = self.quick_job(4)
        workflow.onboard(small.pk, self.mgr.user)  # obs1: Client 4 – Cam 01..04
        big = self.quick_job(30)
        workflow.onboard(big.pk, self.mgr.user)  # split: obs1 gets 16 (Cam 01..16), obs2 gets 14 (Cam 17..30)
        for c in (self.boss_client(), self.login(self.mgr), self.login(self.sys)):
            page = c.get(reverse("erp:observers")).content.decode()
            for text in ("Ozzy One", "Omar Two", "Client 4 – Cam 01", "Client 4 – Cam 04", "Client 30 – Cam 01",
                         "Client 30 – Cam 16", "Client 30 – Cam 17", "Client 30 – Cam 30", "20 / 20",
                         "Shared with another observer"):
                self.assertIn(text, page, text)
            self.assertNotIn("Client 4 – Cam 05", page)
            found = c.get(reverse("erp:observers") + "?q=Cam 17").content.decode()
            self.assertIn("Omar Two", found)
        # each observer sees only their own clients and cameras
        o2 = self.login(self.obs2).get(reverse("erp:observers")).content.decode()
        self.assertIn("Client 30 – Cam 17", o2)
        self.assertNotIn("Client 30 – Cam 16", o2)
        self.assertNotIn("Client 4 –", o2)
        self.assertNotIn("Ozzy One", o2)
        self.assertIn("My cameras", o2)
        # not for HR, Accounts, Field Marketing
        for m in (self.hr, self.acc, self.fme):
            self.assertEqual(self.login(m).get(reverse("erp:observers")).status_code, 403, m)


class SalesByExecutiveTests(WorkflowBase):
    def test_counts_and_details_per_executive(self):
        self.submit_form(cams=4, name="Sen & Sons Jewellers")
        self.submit_form(cams=2, name="Roy Medicals")
        self.submit_form(cams=1, exec_code=self.fme2.code, name="Paul Garments")
        live = self.quick_job(3)
        workflow.onboard(live.pk, self.mgr.user)
        for c in (self.login(self.mgr), self.login(self.acc), self.boss_client()):
            page = c.get(reverse("erp:executive_sales")).content.decode()
            self.assertIn("Priya Roy", page)
            self.assertIn("Sayan Paul", page)
            self.assertIn(self.fme.code, page)
            detail = c.get(reverse("erp:executive_clients", args=[self.fme.code])).content.decode()
            for text in ("Sen &amp; Sons Jewellers", "Roy Medicals", "12 College Street", "700073", "4 cameras"):
                self.assertIn(text, detail, text)
            # (the page itself; the bell dropdown in the top bar may list the viewer's own alerts)
            self.assertNotIn("Paul Garments", detail.split('<main class="content">')[1])
            csv = c.get(reverse("erp:executive_clients", args=[self.fme.code]) + "?export=csv").content.decode("utf-8-sig")
            self.assertIn("Roy Medicals", csv)
        # an executive sees only their own clients
        fme = self.login(self.fme)
        mine = fme.get(reverse("erp:executive_sales")).content.decode()
        self.assertIn("My sales", mine)
        self.assertNotIn("Sayan Paul", mine)
        self.assertEqual(fme.get(reverse("erp:executive_clients", args=[self.fme2.code])).status_code, 404)
        # observers / fitters have no access
        self.assertEqual(self.login(self.obs1).get(reverse("erp:executive_sales")).status_code, 403)
        # admin panel: summary with counts, and the Subscriptions list filtered by the code
        boss = self.boss_client()
        admin_page = boss.get(reverse("admin:erp_fieldexecutivesales_changelist")).content.decode()
        self.assertIn(self.fme.code, admin_page)
        self.assertIn("View 3 client(s)", admin_page)  # 2 forms + 1 quick job
        subs = boss.get(reverse("admin:website_subscription_changelist") + "?executive_code=" + self.fme.code)
        self.assertEqual(subs.status_code, 200)
        self.assertContains(subs, "Roy Medicals")
        self.assertNotContains(subs, "Paul Garments")


class NotificationTagTests(SimpleTestCase):
    def test_every_message_type_gets_a_tag(self):
        from .models import Notification
        cases = {
            "Hire a CCTV Observer — the last observer (A) now has 10 of 20 cameras.": "Hiring",
            "Urgent: Sen (11 cameras) is waiting for a CCTV Observer — hire or free up an observer.": "Urgent",
            "New client: Sen · ₹4,000 to check · by REDG-FME-X-1": "New client",
            "New customer added today: Sen — 4 camera(s). Address: a, b.": "New customer",
            "Payment granted for Sen — please start the job.": "Payment approved",
            "Payment approved for your client Sen.": "Payment approved",
            "Payment rejected for Sen: wrong UTR": "Payment rejected",
            "Payment to check again: Sen": "Payment to check",
            "Installation job: Sen — a, b. Call 98.": "Installation",
            "Please check the details and onboard the client: Sen (3 photo(s)).": "Ready to onboard",
            "Redo for Sen: blurry photos": "Redo",
            "Your client Sen is now live.": "Client live",
            "Low stock: NVR (1 left)": "Low stock",
            "Something else": "Update",
        }
        for msg, label in cases.items():
            self.assertEqual(Notification(message=msg).kind["label"], label, msg)
        # the words the tag already says are dropped from the text
        self.assertEqual(Notification(message="New client: Sen · ₹4,000").text, "Sen · ₹4,000")
        self.assertEqual(Notification(message="Urgent: Sen waits").text, "Sen waits")
        self.assertEqual(Notification(message="Payment granted for Sen — please start the job.").text,
                         "Sen — please start the job.")
        self.assertEqual(Notification(message="Hire a CCTV Observer — the last observer (A) now has 10 of 20 cameras.").text,
                         "The last observer (A) now has 10 of 20 cameras.")
        self.assertEqual(Notification(message="Your client Sen is now live.").text, "Your client Sen is now live.")


class BellDropdownTests(WorkflowBase):
    def test_bell_lists_own_alerts_with_tags_unread_first(self):
        self.submit_form(cams=1)
        acc = self.login(self.acc)
        old = Notification.objects.create(user=self.acc.user, message="Low stock: NVR (1 left)", link="/erp/stock/", is_read=True)
        page = acc.get(reverse("erp:clients")).content.decode()
        bell = page.split('id="bell-panel"')[1].split('class="bp-all"')[0]
        self.assertIn('class="kind tone-blue">New client<', bell)
        self.assertIn('class="tag-new">New<', bell)
        self.assertIn("?kind=new_client", bell)  # round count tags
        self.assertLess(bell.index("New client<"), bell.index("Low stock<"))  # unread first
        # other people's alerts never appear in my bell
        Notification.objects.create(user=self.mgr.user, message="Secret manager alert", link="/erp/")
        self.assertNotIn("Secret manager alert", acc.get(reverse("erp:clients")).content.decode())
        self.assertTrue(old.pk)

    def test_bell_empty_state(self):
        hr = self.login(self.hr)
        Notification.objects.filter(user=self.hr.user).delete()
        self.assertIn("No notifications yet.", hr.get(reverse("erp:dashboard")).content.decode())
