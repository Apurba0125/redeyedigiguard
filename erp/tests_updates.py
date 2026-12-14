"""December 2026 updates: vendor PAN / GST and "Other" supplies, the renewal date and the client portal's
countdown, the observer's one-click client details, the Type A kit counts in the ERP and the ₹250 incentive."""
import datetime
import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from website import catalog
from website.models import Subscription

from . import workflow
from .models import ClientJob, SalarySheet, Vendor
from .tests_workflow import PDF, WorkflowBase, png

PAN, GSTIN = "ABCDE1234F", "19ABCDE1234F1ZX"


def pdf(name="doc.pdf"):
    return SimpleUploadedFile(name, PDF, content_type="application/pdf")


class VendorTaxTests(WorkflowBase):
    def data(self, **changes):
        d = {"name": "Barasat Electricals", "mobile": "9830000188", "email": "orders@barasat.example",
             "supplies_material": "on", "towns": "Barasat", "is_active": "on",
             "pan_number": PAN.lower(), "gst_number": GSTIN, "pan_document": pdf("pan.pdf"),
             "gst_document": pdf("gst.pdf")}
        d.update(changes)
        return {k: v for k, v in d.items() if v is not None}

    def test_pan_and_gst_with_documents_are_required(self):
        hr = self.login(self.hr)
        page = hr.get(reverse("erp:vendor_new")).content.decode()
        self.assertIn('enctype="multipart/form-data"', page)
        self.assertIn("PAN card document", page)
        r = hr.post(reverse("erp:vendor_new"), self.data(pan_number="", gst_number="", pan_document=None,
                                                        gst_document=None))
        self.assertEqual(r.status_code, 200)
        errors = r.context["form"].errors
        self.assertEqual({"pan_number", "gst_number", "pan_document", "gst_document"} - set(errors), set())
        self.assertFalse(Vendor.objects.filter(name="Barasat Electricals").exists())
        # the GST number must contain the PAN
        r = hr.post(reverse("erp:vendor_new"), self.data(pan_number="PQRSX6789K"))
        self.assertIn("must contain the vendor", str(r.context["form"].errors["gst_number"]))
        # a fake document is refused
        r = hr.post(reverse("erp:vendor_new"), self.data(pan_document=SimpleUploadedFile(
            "pan.pdf", b"not a pdf", content_type="application/pdf")))
        self.assertIn("pan_document", r.context["form"].errors)
        r = hr.post(reverse("erp:vendor_new"), self.data())
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        v = Vendor.objects.get(name="Barasat Electricals")
        self.assertEqual((v.pan_number, v.gst_number, v.tax_complete), (PAN, GSTIN, True))
        self.assertTrue(v.pan_document.name.startswith("vendors/pan/"))
        # the files open for HR (inline) and download; not for other staff
        url = reverse("erp:vendor_file", args=[v.pk, "pan"])
        self.assertEqual(hr.get(url).status_code, 200)
        self.assertIn("attachment", hr.get(url + "?download=1")["Content-Disposition"])
        self.assertEqual(self.login(self.fme).get(url).status_code, 403)
        # editing keeps the saved files without uploading them again
        r = hr.post(reverse("erp:vendor_edit", args=[v.pk]), self.data(pan_document=None, gst_document=None,
                                                                      notes="ok"))
        self.assertEqual(r.status_code, 302)
        listing = hr.get(reverse("erp:vendors")).content.decode()
        self.assertIn(GSTIN, listing)
        # the older vendor (no PAN / GST yet) is listed as missing them
        self.assertIn("Need PAN / GST details", listing)
        self.assertIn(self.vendor.name, hr.get(reverse("erp:vendors") + "?tax=missing").content.decode())

    def test_other_supplies_needs_its_text(self):
        hr = self.login(self.hr)
        r = hr.post(reverse("erp:vendor_new"), self.data(supplies_material=None, supplies_other="on"))
        self.assertIn("other_supplies", r.context["form"].errors)
        r = hr.post(reverse("erp:vendor_new"), self.data(supplies_material=None, supplies_other="on",
                                                        other_supplies="  Electrical   work "))
        self.assertEqual(r.status_code, 302)
        v = Vendor.objects.get(name="Barasat Electricals")
        self.assertEqual((v.supplies_other, v.other_supplies, v.kinds), (True, "Electrical work", "Electrical work"))
        self.assertIn("Electrical work", hr.get(reverse("erp:vendors") + "?kind=supplies_other").content.decode())

    def test_loudspeaker_kit_vendor_is_easy_to_find(self):
        from .views_stock import MovementForm

        hr = self.login(self.hr)
        page = hr.get(reverse("erp:vendor_new")).content.decode()
        self.assertIn("Loudspeaker kit", page)
        self.assertIn("All West Bengal", page)  # one click: every district and police station
        r = hr.post(reverse("erp:vendor_new"), self.data(supplies_material=None, supplies_speaker_kit="on"))
        self.assertEqual(r.status_code, 302)
        v = Vendor.objects.get(name="Barasat Electricals")
        self.assertEqual((v.supplies_speaker_kit, v.kinds), (True, "Loudspeaker kit"))
        listing = hr.get(reverse("erp:vendors") + "?kind=supplies_speaker_kit").content.decode()
        self.assertIn("Barasat Electricals", listing)
        self.assertNotIn(self.vendor.name, listing)  # supplies CCTV material, not the loudspeaker kit
        self.assertIn("Supply loudspeaker kit", listing)
        # stock in: offered as "Bought from", with what it supplies
        labels = [label for _, label in MovementForm().fields["vendor"].choices]
        self.assertIn("Barasat Electricals — Loudspeaker kit", labels)

    def test_long_area_lists_are_short_with_read_more(self):
        from website.models import District, PoliceStation

        ds = [District.objects.create(name="Test District %02d" % i) for i in range(30)]
        self.vendor.districts.set(District.objects.filter(is_active=True))
        for i in range(12):
            ps = PoliceStation.objects.create(name="Test PS %02d" % i, unit="Test Police")
            ps.districts.add(ds[0])
            self.vendor.police_stations.add(ps)
        n = District.objects.filter(is_active=True).count()
        page = self.login(self.hr).get(reverse("erp:vendors")).content.decode()
        self.assertIn("All West Bengal", page)
        self.assertIn("%d districts" % n, page)
        self.assertIn('class="more-link"', page)  # "Read more" opens the full list
        self.assertIn("12 police stations", page)
        self.assertIn("Test PS 11", page)  # still there, inside the Read more list
        # a few districts: short line with "+N more"
        self.vendor.districts.set(ds[:5])
        page = self.login(self.hr).get(reverse("erp:vendors")).content.decode()
        self.assertIn("+2 more", page)
        # admin: the same buttons and short columns
        boss = self.boss_client()
        self.assertContains(boss.get(reverse("admin:erp_vendor_add")), "erp/admin_vendor.js")
        self.assertContains(boss.get(reverse("admin:erp_vendor_changelist")), "12 police stations")

    def test_admin_shows_and_requires_pan_and_gst(self):
        boss = self.boss_client()
        self.assertContains(boss.get(reverse("admin:erp_vendor_add")), "PAN &amp; GST (required)")
        base = {"name": "Admin Vendor", "mobile": "9830000177", "email": "admin@vendor.example",
                "supplies_material": "on", "towns": "Habra", "is_active": "on"}
        r = boss.post(reverse("admin:erp_vendor_add"), base)
        self.assertEqual(r.status_code, 200)
        r = boss.post(reverse("admin:erp_vendor_add"), dict(base, pan_number=PAN, gst_number=GSTIN,
                                                           pan_document=pdf(), gst_document=pdf()))
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])


class FormKeepTests(WorkflowBase):
    """erp/form_keep.js keeps what is typed until it is sent; it needs to know who is signed in and what happened."""

    def tag(self, response):
        page = response.content.decode()
        self.assertEqual(page.count("erp/form_keep.js"), 1)
        return page[page.index("erp/form_keep.js"):].split(">")[0], page

    def test_every_page_carries_it(self):
        hr = self.login(self.hr)
        tag, page = self.tag(hr.get(reverse("erp:vendor_new")))
        self.assertIn('data-user="%d"' % self.hr.user.pk, tag)  # another person on the same tab never sees it
        self.assertNotIn("data-post", tag)
        self.assertNotIn("data-hold", tag)
        self.assertLess(page.index("erp/form_keep.js"), page.index("erp/tags.js"))  # before the page's own scripts
        # a refused form: the answer to the POST says so, and the typed data stays
        tag, _ = self.tag(hr.post(reverse("erp:vendor_new"), {"name": "X"}))
        self.assertIn("data-post", tag)
        tag, _ = self.tag(self.boss_client().get(reverse("admin:erp_vendor_add")))
        self.assertNotIn("data-hold", tag)

    def test_login_pages_hold_the_typed_data(self):
        for url in (reverse("erp:login"), reverse("client_login"), reverse("admin:login")):
            tag, _ = self.tag(self.client.get(url))
            self.assertIn("data-hold", tag, url)
            self.assertIn('data-user=""', tag, url)

    def test_private_numbers_are_never_kept(self):
        from django.contrib.staticfiles import finders

        with open(finders.find("erp/form_keep.js"), encoding="utf-8") as f:
            secret = next(line for line in f if "var SECRET" in line)
        for name in ("pass", "otp", "csrf", "aadhaar", "voter_number", "passport_number", "account_number"):
            self.assertIn(name, secret)


class RenewalTests(WorkflowBase):
    def live_job(self, plan="quarterly"):
        job = self.quick_job(2)
        Subscription.objects.filter(pk=job.subscription_id).update(plan=catalog.PLANS[plan]["name"])
        workflow.onboard(job.pk, self.mgr.user)
        return ClientJob.objects.get(pk=job.pk)

    def test_going_live_starts_the_first_paid_period(self):
        job = self.live_job("quarterly")
        today = timezone.localdate()
        self.assertEqual(job.status, ClientJob.LIVE)
        self.assertEqual(job.live_since, today)
        self.assertEqual(job.paid_until, catalog.add_months(today, 3))
        self.assertEqual(job.renewal(today)["state"], "ok")
        self.assertEqual(job.renewal(job.paid_until)["state"], "today")
        self.assertEqual(job.renewal(job.paid_until + datetime.timedelta(days=2))["late"], 2)
        self.assertIn("Next payment due", job.events.last().text)

    def test_accounts_renews_and_changes_the_date_observers_cannot(self):
        job = self.live_job("monthly")
        first = job.paid_until
        acc = self.login(self.acc)
        page = acc.get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        self.assertIn("Renewal paid — add 1 month", page)
        acc.post(reverse("erp:client_action", args=[job.pk, "renewal"]), {"extend": "1"})
        job.refresh_from_db()
        self.assertEqual(job.paid_until, catalog.add_months(first, 1))
        new = timezone.localdate() + datetime.timedelta(days=45)
        acc.post(reverse("erp:client_action", args=[job.pk, "renewal"]), {"due": new.isoformat(), "note": "UPI 99"})
        job.refresh_from_db()
        self.assertEqual(job.paid_until, new)
        self.assertIn("UPI 99", job.events.last().text)
        # an observer sees the client but cannot change the date
        obs = self.login(job.assignments.first().observer)
        self.assertNotIn("Renewal paid — add", obs.get(reverse("erp:client_detail", args=[job.pk])).content.decode())
        obs.post(reverse("erp:client_action", args=[job.pk, "renewal"]), {"extend": "1"})
        job.refresh_from_db()
        self.assertEqual(job.paid_until, new)

    def test_client_portal_counts_down_to_the_next_payment(self):
        job = self.live_job("monthly")
        from .client_portal import ensure_account
        acc = ensure_account(job.subscription.phone)
        c = self.client_class()
        c.force_login(acc.user)
        from .models import ClientAccount
        ClientAccount.objects.filter(pk=acc.pk).update(must_change_password=False)
        page = c.get(reverse("client_home")).content.decode()
        self.assertIn("Next payment", page)
        self.assertIn(job.paid_until.strftime("%d %b %Y"), page)
        self.assertIn('role="timer"', page)
        # the amount of the next payment: the plan's amount with GST, as the first payment
        sub = job.subscription
        from .templatetags.erp_money import inr
        self.assertIn("Amount payable <b>₹%s</b>" % inr(sub.amount), page)
        ClientJob.objects.filter(pk=job.pk).update(paid_until=timezone.localdate() - datetime.timedelta(days=3))
        page = c.get(reverse("client_home")).content.decode()
        self.assertIn("3 days late", page)
        self.assertIn("Call us to renew", page)

    def test_renewal_amount_is_the_subscription_with_gst(self):
        job = self.submit_form(cams=2)  # quarterly, 2 cameras: 25,650 + 18% GST
        amt = job.subscription.renewal_amount
        self.assertEqual((amt["total"], amt["base"], amt["gst"], amt["percent"]), (30267, 25650, 4617, 18))
        page = self.login(self.acc).get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        self.assertNotIn("Amount payable: <b>", page)  # no renewal card before the cameras go live

    def test_admin_can_change_only_the_renewal_date(self):
        job = self.live_job("monthly")
        boss = self.boss_client()
        url = reverse("admin:erp_clientjob_change", args=[job.pk])
        page = boss.get(url).content.decode()
        self.assertIn('name="paid_until"', page)
        self.assertNotIn('name="status"', page)
        new = timezone.localdate() + datetime.timedelta(days=20)
        r = boss.post(url, {"paid_until": new.isoformat(), "_save": "Save"})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        job.refresh_from_db()
        self.assertEqual(job.paid_until, new)
        self.assertIn("admin panel", job.events.last().text)


class ObserverClientCardTests(WorkflowBase):
    def test_observer_opens_client_details_without_payments_and_can_call(self):
        job = self.quick_job(2)
        workflow.onboard(job.pk, self.mgr.user)
        obs = job.assignments.first().observer
        page = self.login(obs).get(reverse("erp:shift_my")).content.decode()
        s = job.subscription
        self.assertIn('id="cc-%d"' % job.pk, page)
        self.assertIn('data-card="cc-%d"' % job.pk, page)
        self.assertIn('href="tel:%s"' % s.phone, page)
        self.assertIn('href="tel:%s"' % s.emergency_contact, page)
        self.assertIn(s.police_station, page)
        self.assertNotIn("UTR", page)
        self.assertNotIn("Amount payable", page)


class KitAndIncentiveTests(WorkflowBase):
    def test_form_kit_counts_are_the_material_the_client_needs(self):
        job = self.submit_form(cams=5)
        sub = job.subscription
        self.assertEqual(sub.kit_text, "5 × IP Camera, 2 × PoE Switch, 1 × External Speaker, 5 × Wire")
        need = {m["item"]: m["qty"] for m in workflow.required_materials(job)}
        self.assertEqual(need, {"IP Camera": 5, "PoE Switch": 2, "External Speaker": 1, "Wire": 5})
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        page = self.login(self.mgr).get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        self.assertIn("5 × IP Camera, 2 × PoE Switch", page)
        self.assertIn("GST", page)  # the Manager sees the payments with GST

    def test_stock_page_edits_kit_prices_and_hides_type_b(self):
        mgr = self.login(self.mgr)
        page = mgr.get(reverse("erp:stock")).content.decode()
        self.assertIn("Kit recipe &amp; prices", page)
        self.assertNotIn("Type B", page)
        from .models import KitPart
        part = KitPart.objects.get(asset_type="A", item__name="External Speaker")
        post = {"form": "kit"}
        for p in KitPart.objects.filter(asset_type="A"):
            post.update({"p%d-qty" % p.pk: p.qty, "p%d-per" % p.pk: p.per, "p%d-group" % p.pk: p.group_size,
                         "p%d-price" % p.pk: p.unit_price})
        post["p%d-price" % part.pk] = "1600"
        mgr.post(reverse("erp:stock"), post)
        part.refresh_from_db()
        self.assertEqual(part.unit_price, 1600)
        from website.views import form_kit
        self.assertIn(("External Speaker", 1600), [(r["item"], r["rate"]) for r in form_kit()])

    def test_new_salary_sheets_pay_250_per_client(self):
        self.assertEqual(SalarySheet._meta.get_field("incentive_rate").default, 250)
        page = self.login(self.hr).get(reverse("erp:salary_list")).content.decode()
        self.assertIn("₹881 per client only, no salary", page)  # below the target
        self.assertIn("₹250 per client", page)  # at the target, with the salary
        self.assertNotIn("₹500", page)
