"""HR Section inside the ERP: who can open it, adding / editing records, documents, filters."""
from django.urls import reverse

from website.models import District, Employee, JobOpening, PoliceStation
from website.tests import PDF, hr_form_data, png_bytes, upload

from .services import create_staff
from .tests import Base


class HrSectionTests(Base):
    def setUp(self):
        super().setUp()
        self.acc = create_staff(full_name="Mina Kar", mobile="9830000005", role=self.role["ACC"])
        self._set_own_password(self.acc)

    def add(self, c, **changes):
        return c.post(reverse("erp:hr_new"), hr_form_data(**changes))

    def test_only_hr_and_super_admin(self):
        self.assertEqual(self.login(self.hr).get(reverse("erp:hr_list")).status_code, 200)
        self.assertEqual(self.boss_client().get(reverse("erp:hr_list")).status_code, 200)
        for m in (self.mgr, self.acc, self.fme):
            c = self.login(m)
            for url in (reverse("erp:hr_list"), reverse("erp:hr_new")):
                self.assertEqual(c.get(url).status_code, 403, (m.role.code, url))
        # sidebar: HR Section opens the ERP page, not the admin panel
        page = self.login(self.hr).get(reverse("erp:dashboard")).content.decode()
        self.assertIn('href="%s"' % reverse("erp:hr_list"), page)
        self.assertNotIn(">Manager<", page)  # sanity: HR dashboard

    def test_add_record_with_documents(self):
        c = self.login(self.hr)
        self.assertContains(c.get(reverse("erp:hr_new")), "Identity documents")
        r = self.add(c)
        e = Employee.objects.get()
        self.assertRedirects(r, reverse("erp:hr_detail", args=[e.pk]), fetch_redirect_response=False)
        self.assertTrue(e.code.startswith("REDG-EMP-RAKESH-"))
        self.assertEqual((e.pan_number, e.aadhaar_number), ("ABCDE1234F", "234567890124"))
        page = c.get(reverse("erp:hr_detail", args=[e.pk])).content.decode()
        self.assertIn(e.code, page)
        self.assertIn("5 of 5 required", page)
        # documents open only through the HR Section
        r = c.get(reverse("erp:hr_file", args=[e.pk, "pan_document"]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), PDF)
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn("inline", r["Content-Disposition"])
        r = c.get(reverse("erp:hr_file", args=[e.pk, "pan_document"]) + "?download=1")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertIn(e.code, r["Content-Disposition"])
        self.assertEqual(c.get(reverse("erp:hr_file", args=[e.pk, "passport_document"])).status_code, 404)
        self.assertEqual(c.get(reverse("erp:hr_file", args=[e.pk, "first_name"])).status_code, 404)
        for m in (self.mgr, self.acc, self.fme):
            self.assertEqual(self.login(m).get(reverse("erp:hr_file", args=[e.pk, "photo"])).status_code, 403)

    def test_same_checks_as_admin(self):
        c = self.login(self.hr)
        r = self.add(c, pan_number="12345", aadhaar_number="1111 2222 3333", pin_code="110001", first_name="",
                     pan_document=None, has_experience="yes")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Employee.objects.exists())
        page = r.content.decode()
        self.assertIn("Please correct the highlighted fields", page)
        self.assertIn("West Bengal PIN", page)
        self.assertIn("Enter the field of experience.", page)
        self.assertEqual(page.count('class="errorlist'), 7)  # pan, aadhaar, pin, first name, pan doc, field, years
        # a fake "PDF" is refused by content
        r = self.add(c, pan_document=upload("pan.pdf", b"not a pdf at all", "application/pdf"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Employee.objects.exists())
        # police station must belong to the district
        other = District.objects.create(name="Nadia")
        r = self.add(c, district=str(other.pk))
        self.assertContains(r, "not in the chosen district")

    def test_police_verification_rules(self):
        c = self.login(self.hr)
        job = JobOpening.objects.create(title="CCTV Monitoring Executive", department="Operations")
        r = self.add(c, post=str(job.pk), police_verification_status="not_required")
        self.assertContains(r, "Police verification is mandatory")
        r = self.add(c, post=str(job.pk), police_verification_status="pending")
        e = Employee.objects.get()
        self.assertIsNotNone(e.police_verification_due)
        page = c.get(reverse("erp:hr_list")).content.decode()
        self.assertIn("days left", page)
        self.assertIn(e.full_name, c.get(reverse("erp:hr_list") + "?pv=pending").content.decode())
        self.assertNotIn(e.full_name, c.get(reverse("erp:hr_list") + "?pv=overdue").content.decode())

    def test_edit_keeps_files_and_can_replace_and_remove(self):
        c = self.login(self.hr)
        self.add(c, passport_number="K1234567", passport_document=upload("pp.pdf", PDF, "application/pdf"))
        e = Employee.objects.get()
        old_pan = e.pan_document.name
        edit = reverse("erp:hr_edit", args=[e.pk])
        page = c.get(edit).content.decode()
        self.assertIn("Uploaded", page)
        self.assertIn("Remove this file", page)  # optional passport only
        data = hr_form_data(mobile="9876500099", photo=None, education_document=None, pan_document=None,
                            voter_document=None, aadhaar_document=None, passport_number="K1234567")
        data.pop("passport_document", None)
        r = c.post(edit, data)
        self.assertRedirects(r, reverse("erp:hr_detail", args=[e.pk]), fetch_redirect_response=False)
        e.refresh_from_db()
        self.assertEqual(e.mobile, "9876500099")
        self.assertEqual(e.pan_document.name, old_pan)  # untouched documents are kept
        self.assertTrue(e.passport_document)
        # replace PAN, remove passport (and its number)
        data.update({"pan_document": upload("pan2.png", png_bytes(), "image/png"), "passport_document-remove": "1",
                     "passport_number": ""})
        r = c.post(edit, data)
        self.assertEqual(r.status_code, 302, r.content.decode()[-3000:])
        e.refresh_from_db()
        self.assertNotEqual(e.pan_document.name, old_pan)
        self.assertFalse(e.passport_document)

    def test_mark_left_search_and_csv(self):
        c = self.login(self.hr)
        self.add(c)
        e = Employee.objects.get()
        self.assertContains(c.get(reverse("erp:hr_list") + "?q=rakesh+mondal"), e.code)
        self.assertContains(c.get(reverse("erp:hr_list") + "?q=98765+00011"), e.code)
        self.assertNotContains(c.get(reverse("erp:hr_list") + "?q=nobody"), e.code)
        c.post(reverse("erp:hr_toggle", args=[e.pk]))
        e.refresh_from_db()
        self.assertFalse(e.is_active)
        self.assertNotContains(c.get(reverse("erp:hr_list")), e.code)  # list shows active by default
        self.assertContains(c.get(reverse("erp:hr_list") + "?status=left"), e.code)
        csv = c.get(reverse("erp:hr_list") + "?status=all&export=csv").content.decode("utf-8-sig")
        self.assertIn(e.code, csv)
        self.assertIn("XXXX XXXX 0124", csv)
        self.assertNotIn("234567890124", csv)  # Aadhaar is masked in exports
        self.assertEqual(self.login(self.acc).post(reverse("erp:hr_toggle", args=[e.pk])).status_code, 403)

    def test_police_station_picker_data(self):
        c = self.login(self.hr)
        hr_form_data()  # creates North 24 Parganas + Barasat PS
        nadia = District.objects.create(name="Nadia")
        ps = PoliceStation.objects.create(name="Kotwali PS", unit="Krishnanagar Police District")
        ps.districts.add(nadia)
        page = c.get(reverse("erp:hr_new")).content.decode()
        self.assertIn('id="police-map"', page)
        self.assertIn("Kotwali PS", page.split('id="police-map"')[1])
