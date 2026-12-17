"""The West Bengal map: who may open it, and where each employee, distributor, client and vendor is shown."""
import json
import re

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.urls import reverse

from website.models import Distributor, District, Employee

from . import geo
from .models import ClientJob, Vendor
from .tests_updates import GSTIN, PAN, pdf
from .tests_workflow import WorkflowBase


class PlaceTests(SimpleTestCase):
    def test_district_names(self):
        for typed, name in (("Coochbehar", "Cooch Behar"), ("north 24-parganas", "North 24 Parganas"),
                            ("Hugli", "Hooghly"), ("Maldah district", "Malda"), ("Ranchi", ""), ("", "")):
            self.assertEqual(geo.district_name(typed), name, typed)
        self.assertEqual(geo.district_in("4 Station Road, Siliguri, Darjiling"), "Darjeeling")
        self.assertEqual(geo.district_in("Howrah and Kolkata"), "")  # two districts: do not guess

    def test_pin_in_an_address(self):
        self.assertEqual(geo.find_pin("12 College St, Kolkata – 700 073"), "700073")
        self.assertEqual(geo.find_pin("Call 9830700073, Patna 800001"), "")

    def test_locate(self):
        barasat = geo.locate("North 24 Parganas", "700124", "Barasat")
        self.assertEqual((barasat[0], barasat[3]), ("North 24 Parganas", True))
        self.assertEqual(geo.locate("North 24 Parganas", "", "Vill. X", "Barasat PS"), barasat)  # by police station
        self.assertEqual(geo.locate("Malda", "", "Englishbazar")[1:], geo.locate("Malda", "", "English Bazar")[1:])
        only_pin = geo.locate("", "700124")
        self.assertEqual((only_pin[0], only_pin[3]), ("North 24 Parganas", False))
        self.assertIsNotNone(only_pin[1])
        # the PIN code is in another district: the chosen district wins and the position is not used
        self.assertEqual(geo.locate("Malda", "700124"), ("Malda", None, None, False))
        self.assertEqual(geo.locate("Ranchi", "834001"), ("", None, None, False))
        self.assertEqual(geo.locate("", ""), ("", None, None, False))

    def test_towns_are_where_they_should_be(self):
        """Habra is north-east of Barasat, Bongaon north of Habra, Siliguri in the far north (y grows to the south)."""
        at = lambda d, t: geo.locate(d, "", t)[1:3]
        barasat, habra, bongaon = (at("North 24 Parganas", t) for t in ("Barasat", "Habra", "Bongaon"))
        self.assertTrue(barasat[0] < habra[0] < bongaon[0] and barasat[1] > habra[1] > bongaon[1])
        self.assertLess(at("Darjeeling", "Siliguri")[1], 120)

    def test_every_district_has_a_shape(self):
        self.assertEqual(len(geo.districts()), 23)


class MapTests(WorkflowBase):
    def setUp(self):
        super().setUp()
        self.n24 = District.objects.get_or_create(name="North 24 Parganas")[0]
        self.malda = District.objects.get_or_create(name="Malda")[0]

    def data(self, client, url=None):
        r = client.get(url or reverse("erp:dashboard"))
        self.assertEqual(r.status_code, 200)
        page = r.content.decode()
        return json.loads(re.search(r'<script id="wb-data" type="application/json">(.*?)</script>', page, re.S)[1]), page

    def find(self, d, name):
        return next(((p["d"], p["n"], p["exact"], i) for p in d["places"] for i in p["items"] if i["n"] == name), None)

    def test_who_sees_it(self):
        for m in (self.hr, self.acc, self.tech, self.sys, self.obs1, self.fit, self.fme):
            r = self.login(m).get(reverse("erp:dashboard"))
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, "wb-data")
        self.data(self.login(self.mgr))

    def test_all_four_kinds_at_their_place(self):
        Employee.objects.create(first_name="Rita", last_name="Pal", district=self.n24, village_town="Barasat",
                                pin_code="700124", mobile="9830000777", address_line="SECRET LANE 9")
        Distributor.objects.create(number=901, code="REDG-DST-KAMAL-901", name="Kamal Das", mobile="9830000778",
                                   district="Malda", territory="English Bazar", area="Rathbari")
        job = self.submit_form()
        self.vendor.address = "4 Jessore Road, Barasat 700124"
        self.vendor.save()
        Vendor.objects.create(name="Malda Cables", mobile="9830000198", home_district=self.malda, home_town="Gazole",
                              address="Kolkata 700073")
        d, page = self.data(self.login(self.mgr))
        self.assertEqual(self.find(d, "Rita Pal")[:3], ("North 24 Parganas", "Barasat", True))
        self.assertEqual(self.find(d, "Kamal Das")[:3], ("Malda", "Rathbari", True))
        self.assertEqual(self.find(d, "Sen & Sons Jewellers")[:3], ("Kolkata", "Bowbazar", True))
        self.assertEqual(self.find(d, "Kolkata CCTV Supply")[0], "North 24 Parganas")  # PIN code in the address
        self.assertEqual(self.find(d, "Malda Cables")[:2], ("Malda", "Gazole"))  # its own place comes first
        self.assertEqual((d["totals"]["client"], d["totals"]["distributor"], d["totals"]["vendor"]), (1, 1, 2))
        # no private data, and no link to HR records or vendors, which the Manager may not open
        for private in ("SECRET LANE", "9830000777", "9830000778", "Jessore"):
            self.assertNotIn(private, page)
        self.assertEqual((self.find(d, "Rita Pal")[3]["h"], self.find(d, "Malda Cables")[3]["h"]), ("", ""))
        self.assertTrue(self.find(d, "Sen & Sons Jewellers")[3]["h"])
        # a rejected client, a former employee and an inactive vendor leave the map
        ClientJob.objects.filter(pk=job.pk).update(status=ClientJob.REJECTED)
        Employee.objects.update(is_active=False)
        Vendor.objects.update(is_active=False)
        d, _ = self.data(self.login(self.mgr))
        for name in ("Rita Pal", "Sen & Sons Jewellers", "Malda Cables"):
            self.assertIsNone(self.find(d, name))

    def test_vendor_with_its_address_in_the_areas_served(self):
        v = Vendor.objects.create(name="Traders", mobile="9830000197", towns="14 Princep Street, Kolkata",
                                  pin_codes="700072")
        v.districts.add(self.n24, self.malda)
        mgr = self.login(self.mgr)
        self.assertEqual(self.find(self.data(mgr)[0], "Traders")[0], "Kolkata")  # the only PIN code
        Vendor.objects.filter(pk=v.pk).update(pin_codes="700072, 732101")
        self.assertEqual(self.find(self.data(mgr)[0], "Traders")[0], "Kolkata")  # the district in the typed address
        Vendor.objects.filter(pk=v.pk).update(towns="Barasat, Malda town, Kolkata")
        d = self.data(mgr)[0]  # several places: do not guess
        self.assertIsNone(self.find(d, "Traders"))
        self.assertIn("Traders", [m["n"] for m in d["missing"]["vendor"]])

    def test_records_without_a_place_are_listed(self):
        Distributor.objects.create(number=902, code="REDG-DST-BIRSA-902", name="Birsa Oraon", mobile="9830000779",
                                   district="Ranchi", pin_code="834001")
        d, page = self.data(self.login(self.mgr))
        self.assertIn("Outside West Bengal", d["missing"]["distributor"][0]["why"])
        self.assertIn("Birsa Oraon", page)
        self.assertTrue(any(m["n"] == "Mina Kar" for m in d["missing"]["employee"]))  # a login without an HR record
        for kind, total in d["totals"].items():
            self.assertEqual(total, len(d["missing"][kind]) + sum(i["k"] == kind for p in d["places"] for i in p["items"]))

    def test_admin_panel_is_for_the_super_admin(self):
        c = self.client_class()
        c.force_login(get_user_model().objects.create_superuser("mapadmin", "m@example.com", "x-Long-Pass-91"))
        d, page = self.data(c, reverse("admin:index"))
        self.assertIn("Kolkata CCTV Supply", page)
        self.data(c)  # and on the Super Admin's dashboard
        staff = get_user_model().objects.create_user("office", password="x-Long-Pass-91", is_staff=True)
        c.force_login(staff)
        self.assertNotIn("wb-data", c.get(reverse("admin:index")).content.decode())

    def test_vendor_form_saves_where_the_firm_is_from(self):
        hr = self.login(self.hr)
        post = {"name": "Barasat Electricals", "mobile": "9830000188", "email": "o@barasat.example", "supplies_material": "on", "towns": "Barasat",
                "is_active": "on", "pan_number": PAN, "gst_number": GSTIN, "home_district": self.n24.pk,
                "home_town": "Barasat", "home_pin": "834001"}
        r = hr.post(reverse("erp:vendor_new"), {**post, "pan_document": pdf(), "gst_document": pdf()})
        self.assertIn("home_pin", r.context["form"].errors)
        r = hr.post(reverse("erp:vendor_new"), {**post, "home_pin": "700 124", "pan_document": pdf(), "gst_document": pdf()})
        self.assertEqual(r.status_code, 302, r.context and r.context["form"].errors)
        v = Vendor.objects.get(name="Barasat Electricals")
        self.assertEqual((v.home_district, v.home_town, v.home_pin), (self.n24, "Barasat", "700124"))
