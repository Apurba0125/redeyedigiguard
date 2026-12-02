"""Vendor areas, dashboard counts, and: everything in the ERP is also in the admin panel for the Super Admin."""
from django.urls import reverse

from website.models import District, JobApplication, JobOpening, PoliceStation
from website.tests import PDF, upload

from . import workflow
from .models import ClientJob, Vendor
from .tests_workflow import WorkflowBase, vendor_tax


def station(name, district):
    ps, _ = PoliceStation.objects.get_or_create(name=name, unit="Kolkata Police")
    ps.districts.add(district)
    return ps


class VendorAreaTests(WorkflowBase):
    def setUp(self):
        super().setUp()
        self.kolkata = District.objects.create(name="Kolkata")
        self.n24 = District.objects.create(name="North 24 Parganas")
        self.bowbazar = station("Bowbazar PS", self.kolkata)
        self.barasat = station("Barasat", self.n24)

    def test_split_list_and_matching(self):
        self.assertEqual(Vendor.split_list(" College Street ; college street,, Salt Lake\nBowbazar"),
                         ["College Street", "Salt Lake", "Bowbazar"])
        job = self.submit_form()  # 12 College Street, PO Bowbazar, PS Bowbazar, PIN 700073
        v = Vendor.objects.create(name="Near", mobile="9830000181", localities="College Street, Salt Lake",
                                  pin_codes="700073, 700091")
        v.police_stations.add(self.bowbazar)
        self.assertEqual(v.matching_areas(job.subscription), ["Bowbazar PS", "College Street", "PIN 700073"])
        far = Vendor.objects.create(name="Far", mobile="9830000182", towns="Habra", pin_codes="700091")
        far.police_stations.add(self.barasat)
        self.assertEqual(far.matching_areas(job.subscription), [])

    def test_form_police_stations_follow_districts(self):
        hr = self.login(self.hr)
        page = hr.get(reverse("erp:vendor_new")).content.decode()
        self.assertIn('data-districts="%d"' % self.kolkata.pk, page)  # picker knows each station's district
        self.assertIn("data-tags=\"pin\"", page)
        base = {"name": "PS Vendor", "mobile": "9830000183", "email": "ps@vendor.example", "does_installation": "on",
                "is_active": "on"}
        # a police station outside the ticked districts is refused
        r = hr.post(reverse("erp:vendor_new"), {**base, "districts": [self.n24.pk],
                                                 "police_stations": [self.bowbazar.pk]})
        self.assertContains(r, "Not in the districts ticked above: Bowbazar PS")
        r = hr.post(reverse("erp:vendor_new"), {**base, "districts": [self.kolkata.pk],
                                                 "police_stations": [self.bowbazar.pk], **vendor_tax()})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        v = Vendor.objects.get(name="PS Vendor")
        self.assertEqual(v.station_list, ["Bowbazar PS"])  # a police station alone is enough as an area
        self.assertContains(hr.get(reverse("erp:vendors") + "?q=bowbazar"), "PS Vendor")

    def test_manager_sees_vendors_for_the_clients_area_first(self):
        near = Vendor.objects.create(name="Bowbazar Fitters", mobile="9830000188", does_installation=True,
                                     pin_codes="700073")
        near.police_stations.add(self.bowbazar)
        self.vendor.towns = "Salt Lake"
        self.vendor.save()
        job = self.submit_form()
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        page = self.login(self.mgr).get(reverse("erp:client_detail", args=[job.pk])).content.decode()
        self.assertIn("<optgroup label=\"Serve this client's area\">", page)
        first, rest = page.split("Other vendors", 1)
        self.assertIn("Bowbazar Fitters — Bowbazar PS, PIN 700073", first)
        self.assertIn("Kolkata CCTV Supply", rest)
        self.assertIn("1 vendor serves this client", page)

    def test_hr_does_not_see_client_names_on_vendor_page(self):
        job = self.submit_form(name="Secret Client Ltd")
        workflow.approve_payment(job.pk, self.acc.user)
        workflow.forward(job.pk, self.mgr.user)
        workflow.request_vendor(job.pk, self.mgr.user, self.vendor)
        page = self.login(self.hr).get(reverse("erp:vendor_edit", args=[self.vendor.pk])).content.decode()
        self.assertIn("Client job #%d" % job.pk, page)
        self.assertNotIn("Secret Client Ltd", page.split('<main class="content">')[1])


class DashboardCountTests(WorkflowBase):
    def test_hr_and_super_admin_see_vendor_job_and_application_counts(self):
        job = JobOpening.objects.create(title="Telecaller", department="Sales")
        JobOpening.objects.create(title="Old post", department="Sales", is_active=False)
        for i in range(3):
            JobApplication.objects.create(job=job, position="Telecaller", name="A%d" % i, phone="98765000%02d" % i,
                                          email="a%d@example.com" % i, experience="Fresher", address="X",
                                          post_office="Y", police_station="Z", cv=upload("cv.pdf", PDF, "application/pdf"),
                                          status="new" if i < 2 else "done")
        for c in (self.login(self.hr), self.boss_client()):
            page = c.get(reverse("erp:dashboard")).content.decode()
            self.assertIn("Active vendors", page)
            self.assertIn('href="%s"' % reverse("erp:vendors"), page)
            self.assertIn("Job openings on website", page)
            self.assertIn("Job applications · 2 new", page)
        # other roles do not get HR / vendor counts
        for m in (self.acc, self.mgr):
            page = self.login(m).get(reverse("erp:dashboard")).content.decode()
            self.assertNotIn("Job applications", page)
            self.assertNotIn("Active vendors", page)


class AdminParityTests(WorkflowBase):
    """Every ERP record type opens in /admin/ for the Super Admin, and not for other staff."""

    ADMIN_PAGES = [
        "erp_role", "erp_staffmember", "erp_fieldexecutivesales", "erp_fieldvisit", "erp_vendor", "erp_stockitem",
        "erp_clientjob", "erp_observerassignment", "erp_notification",
        "website_employee", "website_jobopening", "website_jobapplication", "website_subscription",
    ]

    def test_super_admin_opens_every_erp_record_in_admin(self):
        job = self.submit_form()
        workflow.approve_payment(job.pk, self.acc.user)
        JobApplication.objects.create(job=JobOpening.objects.create(title="Telecaller", department="Sales"),
                                      position="Telecaller", name="Asha", phone="9876500001", email="a@example.com",
                                      experience="Fresher", address="X", post_office="Y", police_station="Z",
                                      cv=upload("cv.pdf", PDF, "application/pdf"))
        boss = self.boss_client()
        for name in self.ADMIN_PAGES:
            self.assertEqual(boss.get(reverse("admin:%s_changelist" % name)).status_code, 200, name)
        page = boss.get(reverse("admin:erp_clientjob_change", args=[job.pk])).content.decode()
        self.assertIn("Timeline", page)
        self.assertIn(reverse("erp:client_detail", args=[job.pk]), page)
        # vendors: add with areas in the admin too
        self.assertContains(boss.get(reverse("admin:erp_vendor_add")), "Police stations served")
        r = boss.post(reverse("admin:erp_vendor_add"), {
            "name": "Admin Vendor", "mobile": "9830000177", "email": "admin@vendor.example", "supplies_material": "on",
            "towns": "Habra, Ashoknagar",
            "pin_codes": "743263", "is_active": "on", **vendor_tax()})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        v = Vendor.objects.get(name="Admin Vendor")
        self.assertEqual((v.towns, v.pin_codes), ("Habra, Ashoknagar", "743263"))
        self.assertContains(boss.get(reverse("admin:erp_vendor_changelist") + "?q=habra"), "Towns: Habra, Ashoknagar")
        self.assertEqual(boss.get(reverse("admin:erp_stockitem_add")).status_code, 200)

    def test_other_staff_cannot_open_erp_admin_pages(self):
        for m in (self.hr, self.mgr, self.acc):
            c = self.login(m)
            for name in ("erp_vendor", "erp_clientjob", "erp_notification", "erp_stockitem"):
                r = c.get(reverse("admin:%s_changelist" % name))
                self.assertIn(r.status_code, (302, 403), (m.role.code, name))
        self.assertEqual(ClientJob.objects.count(), 0)
