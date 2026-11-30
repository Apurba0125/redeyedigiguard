"""HR Section: job openings (Careers page) and job applications."""
from django.urls import reverse

from website.models import Employee, JobApplication, JobOpening
from website.tests import PDF, hr_form_data, upload

from .models import Notification
from .services import create_staff
from .tests import Base


class JobsTests(Base):
    def setUp(self):
        super().setUp()
        self.acc = create_staff(full_name="Mina Kar", mobile="9830000005", role=self.role["ACC"])
        self._set_own_password(self.acc)
        self.job = JobOpening.objects.create(title="Field Marketing Executive", department="Sales",
                                             monthly_salary=12000, shift="Day Shift")

    def apply(self, **over):
        data = {"job": self.job, "position": self.job.title, "name": "Sourav Ghosh", "phone": "9876511111",
                "email": "sourav@example.com", "experience": "Experienced", "experience_years": 2,
                "address": "4 Lake Road, Barasat", "post_office": "Barasat", "police_station": "Barasat PS",
                "cv": upload("cv.pdf", PDF, "application/pdf"), "cv_original_name": "Sourav CV.pdf",
                "no_criminal_record": True}
        data.update(over)
        return JobApplication.objects.create(**data)

    def test_only_hr_and_super_admin(self):
        a = self.apply()
        urls = [reverse("erp:job_openings"), reverse("erp:job_opening_new"), reverse("erp:job_applications"),
                reverse("erp:job_application", args=[a.pk]), reverse("erp:job_application_cv", args=[a.pk])]
        hr, boss = self.login(self.hr), self.boss_client()
        for url in urls:
            self.assertEqual(hr.get(url).status_code, 200, url)
            self.assertEqual(boss.get(url).status_code, 200, url)
        for m in (self.mgr, self.acc, self.fme):
            c = self.login(m)
            for url in urls:
                self.assertEqual(c.get(url).status_code, 403, (m.role.code, url))

    def test_tabs_on_every_hr_page(self):
        self.apply()
        c = self.login(self.hr)
        for url in (reverse("erp:hr_list"), reverse("erp:hr_new"), reverse("erp:job_openings"),
                    reverse("erp:job_applications")):
            page = c.get(url).content.decode()
            self.assertIn('class="hr-tabs"', page, url)
            self.assertIn("1 new</b>", page, url)  # new applications count on the tab
        self.assertIn('title="New job applications">1<', c.get(reverse("erp:dashboard")).content.decode())

    def test_add_edit_hide_and_delete_opening(self):
        c = self.login(self.hr)
        r = c.post(reverse("erp:job_opening_new"), {
            "title": "CCTV Monitoring Executive", "department": "Operations", "job_type": "Full-Time", "level": "Both",
            "posted_on": "2026-11-29", "summary": "Watch client cameras overnight", "monthly_salary": "13000",
            "duty_timing": "10:30 PM – 6:30 AM", "shift": "Night Shift", "responsibilities": "Watch cameras\nCall police",
            "requirements": "Graduate", "order": "1", "is_active": "on",
            "description_pdf": upload("jd.pdf", PDF, "application/pdf")})
        self.assertRedirects(r, reverse("erp:job_openings"), fetch_redirect_response=False)
        j = JobOpening.objects.get(title="CCTV Monitoring Executive")
        self.assertTrue(j.description_pdf)
        self.assertIn("CCTV Monitoring Executive", Client_get_site(self))  # shown on the website
        page = c.get(reverse("erp:job_openings")).content.decode()
        self.assertIn("₹13,000 per month", page)
        # a fake PDF is refused
        r = c.post(reverse("erp:job_opening_edit", args=[j.pk]), {
            "title": j.title, "department": "Operations", "job_type": "Full-Time", "level": "Both",
            "posted_on": "2026-11-29", "order": "1", "is_active": "on",
            "description_pdf": upload("jd.pdf", b"nope", "application/pdf")})
        self.assertEqual(r.status_code, 200)
        # hide -> gone from the website, still listed here
        c.post(reverse("erp:job_opening_action", args=[j.pk, "toggle"]))
        j.refresh_from_db()
        self.assertFalse(j.is_active)
        self.assertNotIn("CCTV Monitoring Executive", Client_get_site(self))
        self.assertContains(c.get(reverse("erp:job_openings") + "?show=hidden"), j.title)
        # an opening with applications cannot be deleted; an unused one can
        self.apply()
        c.post(reverse("erp:job_opening_action", args=[self.job.pk, "delete"]))
        self.assertTrue(JobOpening.objects.filter(pk=self.job.pk).exists())
        c.post(reverse("erp:job_opening_action", args=[j.pk, "delete"]))
        self.assertFalse(JobOpening.objects.filter(pk=j.pk).exists())

    def test_application_flow_notification_status_cv(self):
        a = self.apply()
        n = Notification.objects.get(user=self.hr.user)
        self.assertEqual(n.kind["label"], "Job application")
        self.assertEqual(n.link, reverse("erp:job_application", args=[a.pk]))
        self.assertFalse(Notification.objects.filter(user=self.acc.user).exists())  # HR only
        c = self.login(self.hr)
        lst = c.get(reverse("erp:job_applications")).content.decode()
        self.assertIn("Sourav Ghosh", lst)
        self.assertIn('class="tag-new"', lst)
        page = c.get(reverse("erp:job_application", args=[a.pk])).content.decode()
        a.refresh_from_db()
        self.assertEqual(a.status, "in_progress")  # opened = picked up
        self.assertIn("Barasat PS", page)
        self.assertIn("Create HR record", page)
        n.refresh_from_db()
        self.assertTrue(n.is_read)  # visiting the page clears the bell alert
        r = c.post(reverse("erp:job_application", args=[a.pk]), {"status": "rejected", "admin_notes": "No reply"})
        self.assertEqual(r.status_code, 302)
        a.refresh_from_db()
        self.assertEqual((a.status, a.admin_notes), ("rejected", "No reply"))
        self.assertContains(c.get(reverse("erp:job_applications") + "?status=rejected"), "Sourav Ghosh")
        main = c.get(reverse("erp:job_applications") + "?status=new").content.decode().split('<main class="content">')[1]
        self.assertNotIn("Sourav Ghosh", main)  # (the bell dropdown may still list the alert)
        self.assertContains(c.get(reverse("erp:job_applications") + "?q=98765+11111"), "Sourav Ghosh")
        cv = c.get(reverse("erp:job_application_cv", args=[a.pk]))
        self.assertEqual(b"".join(cv.streaming_content), PDF)
        self.assertIn("inline", cv["Content-Disposition"])
        self.assertIn("CV-Sourav-Ghosh.pdf", c.get(reverse("erp:job_application_cv", args=[a.pk]) + "?download=1")["Content-Disposition"])

    def test_create_hr_record_from_application(self):
        a = self.apply(name="Rakesh Mondal", phone="9876500011", email="rakesh@example.com")
        c = self.login(self.hr)
        url = reverse("erp:hr_new") + "?from_application=%d" % a.pk
        page = c.get(url).content.decode()
        self.assertIn('value="Rakesh"', page)
        self.assertIn('value="Mondal"', page)
        self.assertIn('value="9876500011"', page)
        self.assertIn("Filled in from the job application", page)
        r = c.post(url, hr_form_data(post=str(self.job.pk)))
        e = Employee.objects.get()
        self.assertRedirects(r, reverse("erp:hr_detail", args=[e.pk]), fetch_redirect_response=False)
        a.refresh_from_db()
        self.assertEqual(a.status, "done")
        self.assertIn(e.code, a.admin_notes)
        # the application now links to the HR record instead of offering a new one
        page = c.get(reverse("erp:job_application", args=[a.pk])).content.decode()
        self.assertIn("HR record %s" % e.code, page)
        self.assertNotIn("Create HR record", page)


def Client_get_site(test):
    from django.core.cache import cache
    from django.test import Client

    cache.clear()
    return Client().get("/careers/").content.decode()
