"""Recruitment: interview email -> offer letter PDF -> applicant accepts -> joining letter PDF."""
import datetime

from django.core import mail
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from website.models import JobApplication, JobOpening
from website.tests import PDF, upload

from . import recruitment as R
from .models import EmailLog, LetterSettings, Notification, Recruitment
from .services import create_staff
from .tests import Base


class MoneyWordsTests(SimpleTestCase):
    def test_indian_format_and_words(self):
        self.assertEqual([R.inr(n) for n in (500, 13000, 130000, 12345678)], ["500", "13,000", "1,30,000", "1,23,45,678"])
        self.assertEqual(R.rupees_in_words(13000), "Rupees Thirteen Thousand Only")
        self.assertEqual(R.rupees_in_words(130500), "Rupees One Lakh Thirty Thousand Five Hundred Only")
        self.assertEqual(R.rupees_in_words(21), "Rupees Twenty One Only")


@override_settings(EMAIL_CONFIGURED=False)  # as if no mail server is set (the local .env may have one)
class RecruitmentTests(Base):
    def setUp(self):
        super().setUp()
        self.acc = create_staff(full_name="Mina Kar", mobile="9830000005", role=self.role["ACC"])
        self._set_own_password(self.acc)
        self.job = JobOpening.objects.create(title="CCTV Monitoring Executive", department="Operations",
                                             monthly_salary=13000, duty_timing="10:30 PM – 6:30 AM", shift="Night Shift")
        self.app = JobApplication.objects.create(
            job=self.job, position=self.job.title, name="Rakesh Mondal", phone="9876500011", email="rakesh@example.com",
            experience="Fresher", address="12 Station Road, Barasat", post_office="Barasat", police_station="Barasat PS",
            cv=upload("cv.pdf", PDF, "application/pdf"))
        self.hr_c = self.login(self.hr)
        self.day = timezone.localdate() + datetime.timedelta(days=3)
        mail.outbox = []

    def step(self, step, data, c=None):
        return (c or self.hr_c).post(reverse("erp:recruit_step", args=[self.app.pk, step]), data)

    def interview(self, **over):
        data = {"iv-interview_date": self.day.isoformat(), "iv-interview_time": "11:30", "iv-interview_mode": "offline",
                "iv-interview_address": "Unique Pearl, Noapara, PIN 700157", "iv-meeting_link": "",
                "iv-interview_documents": "Aadhaar card\nPAN card", "iv-interview_note": "Ask for Mr. Das"}
        data.update(over)
        return self.step("interview", data)

    def offer_data(self, **over):
        data = {"of-designation": "CCTV Monitoring Executive", "of-monthly_salary": "13000",
                "of-joining_date": (self.day + datetime.timedelta(days=7)).isoformat(),
                "of-work_location": "Noapara office", "of-duty_timing": "10:30 PM – 6:30 AM", "of-probation_months": "3",
                "of-reporting_to": "Operations Manager", "of-offer_valid_until": (self.day + datetime.timedelta(days=4)).isoformat(),
                "of-other_terms": "Night allowance Rs. 500", "do": "send"}
        data.update(over)
        return data

    def joining_data(self, **over):
        data = {"jn-joining_date": (self.day + datetime.timedelta(days=7)).isoformat(), "jn-reporting_time": "10:00",
                "jn-reporting_address": "Unique Pearl, Noapara", "jn-joining_documents": "Aadhaar card\n4 photographs",
                "do": "send"}
        data.update(over)
        return data

    def test_only_hr_and_super_admin(self):
        for m in (self.mgr, self.acc, self.fme):
            c = self.login(m)
            self.assertEqual(self.step("interview", {}, c).status_code, 403)
            self.assertEqual(c.get(reverse("erp:letter_settings")).status_code, 403)
        self.assertEqual(self.boss_client().get(reverse("erp:letter_settings")).status_code, 200)

    def test_interview_email_offline_and_online(self):
        page = self.hr_c.get(reverse("erp:job_application", args=[self.app.pk])).content.decode()
        self.assertIn("Step 1 — Send the interview invitation", page)
        self.assertIn("Email not set up — saved only", page)  # tests run without a mail server set up
        r = self.interview()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["rakesh@example.com"])
        self.assertIn("info@redeyedigiguard.com", m.from_email)
        self.assertIn("Interview invitation: CCTV Monitoring Executive", m.subject)
        html = m.alternatives[0][0]
        for text in ("Rakesh Mondal", self.day.strftime("%B"), "11:30 AM", "Unique Pearl, Noapara, PIN 700157",
                     "Aadhaar card", "PAN card", "Ask for Mr. Das", "Please bring these documents"):
            self.assertIn(text, html, text)
            self.assertIn(text, m.body, text)
        rec = Recruitment.objects.get(application=self.app)
        self.assertEqual(rec.stage, Recruitment.INTERVIEW)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "in_progress")
        self.assertEqual(EmailLog.objects.get().status, "saved")
        # online: the meeting link is required, and goes in the email
        r = self.interview(**{"iv-interview_mode": "online"})
        self.assertContains(r, "Paste the meeting link")
        self.interview(**{"iv-interview_mode": "online", "iv-meeting_link": "https://meet.google.com/abc-defg-hij"})
        m = mail.outbox[-1]
        self.assertIn("Interview rescheduled", m.subject)
        self.assertIn("https://meet.google.com/abc-defg-hij", m.alternatives[0][0])
        self.assertIn("Join the interview", m.alternatives[0][0])
        # a past date is refused
        r = self.interview(**{"iv-interview_date": (timezone.localdate() - datetime.timedelta(days=1)).isoformat()})
        self.assertContains(r, "Choose today or a later date")

    def test_full_flow_offer_accept_joining(self):
        self.interview()
        # preview: a PDF, nothing sent, nothing saved
        r = self.step("offer", self.offer_data(do="preview"))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(len(mail.outbox), 1)
        # send the offer
        self.step("offer", self.offer_data())
        rec = Recruitment.objects.get(application=self.app)
        self.assertEqual(rec.stage, Recruitment.OFFERED)
        self.assertRegex(rec.offer_ref, r"^RDG/HR/OL/\d{4}/0001$")
        self.assertTrue(rec.offer_pdf)
        m = mail.outbox[-1]
        self.assertEqual(m.attachments[0][0], "Offer-Letter-Rakesh-Mondal.pdf")
        self.assertTrue(m.attachments[0][1].startswith(b"%PDF"))
        link = "/offer/%s/" % rec.offer_token
        self.assertIn(link, m.body)
        self.assertIn("Rupees Thirteen Thousand Only", m.body)
        # HR can open the stored PDF; the applicant's page works without a login
        self.assertEqual(self.hr_c.get(reverse("erp:recruit_letter", args=[self.app.pk, "offer"])).status_code, 200)
        public = Client(enforce_csrf_checks=False)
        page = public.get(link)
        self.assertContains(page, "Hello Rakesh Mondal")
        self.assertContains(page, "₹13,000")
        self.assertEqual(public.get(link + "letter.pdf").status_code, 200)
        self.assertEqual(public.get("/offer/%s/" % ("x" * 40)).status_code, 404)
        # joining letter is not possible before the offer is accepted
        self.step("joining", self.joining_data())
        self.assertEqual(len(mail.outbox), 2)
        # the applicant accepts -> HR is told
        r = public.post(link, {"choice": "accept", "note": "I can join on time"})
        self.assertEqual(r.status_code, 302)
        rec.refresh_from_db()
        self.assertEqual(rec.stage, Recruitment.ACCEPTED)
        n = Notification.objects.filter(user=self.hr.user).latest("id")
        self.assertEqual(n.kind["label"], "Offer accepted")
        self.assertIn("I can join on time", n.message)
        self.assertContains(public.get(link), "you accepted this offer")
        self.assertNotContains(public.get(link), "Accept offer</button>")
        # joining letter
        self.step("joining", self.joining_data())
        rec.refresh_from_db()
        self.assertEqual(rec.stage, Recruitment.JOINING)
        self.assertRegex(rec.joining_ref, r"^RDG/HR/JL/\d{4}/0001$")
        m = mail.outbox[-1]
        self.assertIn("Joining letter: CCTV Monitoring Executive", m.subject)
        self.assertEqual(m.attachments[0][0], "Joining-Letter-Rakesh-Mondal.pdf")
        self.assertIn("10:00 AM", m.body)
        self.assertIn("4 photographs", m.body)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "done")
        page = self.hr_c.get(reverse("erp:job_application", args=[self.app.pk])).content.decode()
        self.assertIn("create the HR record", page)
        self.assertEqual(EmailLog.objects.filter(recruitment=rec).count(), 3)
        log = EmailLog.objects.filter(kind="joining").get()
        self.assertContains(self.hr_c.get(reverse("erp:email_view", args=[log.pk])), "Joining letter")
        raw = self.hr_c.get(reverse("erp:email_view", args=[log.pk]) + "?raw=1")
        self.assertIn("sandbox", raw["Content-Security-Policy"])

    # ---- the Super Admin changes an accepted offer; pop-up when one is accepted

    def accepted(self, joining=False):
        self.interview()
        self.step("offer", self.offer_data())
        rec = Recruitment.objects.get(application=self.app)
        Client().post("/offer/%s/" % rec.offer_token, {"choice": "accept"})
        if joining:
            self.step("joining", self.joining_data())
        rec.refresh_from_db()
        return rec

    def revise_data(self, **over):
        data = {k.replace("of-", "rv-"): v for k, v in self.offer_data().items() if k != "of-offer_valid_until"}
        data.update({"rv-note": ""}, **over)
        return data

    def test_super_admin_changes_an_accepted_offer(self):
        rec = self.accepted()
        boss, old_ref, old_pdf = self.boss_client(), rec.offer_ref, rec.offer_pdf.name
        page_url = reverse("erp:job_application", args=[self.app.pk])
        self.assertContains(boss.get(page_url), "Change the accepted offer")
        self.assertNotContains(self.hr_c.get(page_url), "Change the accepted offer")
        # HR cannot do it, even by sending the form
        later = self.day + datetime.timedelta(days=30)
        change = self.revise_data(**{"rv-monthly_salary": "15000", "rv-joining_date": later.isoformat(),
                                     "rv-work_location": "Barasat site", "rv-note": "Site opens later"})
        sent = len(mail.outbox)
        self.assertEqual(self.step("revise", change).status_code, 403)
        # preview: a PDF, nothing saved or sent
        r = self.step("revise", {**change, "do": "preview"}, boss)
        self.assertTrue(r.content.startswith(b"%PDF"))
        # nothing different: nothing happens
        self.step("revise", self.revise_data(), boss)
        rec.refresh_from_db()
        self.assertEqual((len(mail.outbox), rec.offer_ref, rec.monthly_salary), (sent, old_ref, 13000))
        # the change
        self.assertEqual(self.step("revise", change, boss).status_code, 302)
        rec.refresh_from_db()
        self.assertEqual((rec.stage, rec.monthly_salary, rec.joining_date, rec.work_location),
                         (Recruitment.ACCEPTED, 15000, later, "Barasat site"))
        self.assertNotEqual(rec.offer_ref, old_ref)
        rev = rec.revisions.get()
        self.assertEqual([c[0] for c in rev.changes], ["Monthly salary", "Date of joining", "Place of work"])
        self.assertEqual(rev.changes[0], ["Monthly salary", "₹13,000", "₹15,000"])
        self.assertEqual((rev.old_ref, rev.old_offer_pdf.name, rev.salary_changed), (old_ref, old_pdf, True))
        m = mail.outbox[-1]
        self.assertEqual(len(mail.outbox), sent + 1)
        self.assertIn("Revised offer letter", m.subject)
        self.assertEqual([a[0] for a in m.attachments], ["Revised-Offer-Letter-Rakesh-Mondal.pdf"])
        for text in ("₹15,000", "₹13,000", "Barasat site", "Site opens later"):
            self.assertIn(text, m.body)
            self.assertIn(text, m.alternatives[0][0])
        # HR is told and can open both letters; the employee's link shows the new terms, still accepted
        self.assertEqual(Notification.objects.filter(user=self.hr.user).latest("id").kind["label"], "Offer changed")
        old = reverse("erp:recruit_old_letter", args=[rev.pk, "offer"])
        self.assertContains(self.hr_c.get(page_url), old)
        self.assertEqual(self.hr_c.get(old).status_code, 200)
        self.assertEqual(self.hr_c.get(reverse("erp:recruit_old_letter", args=[rev.pk, "joining"])).status_code, 404)
        self.assertEqual(self.login(self.mgr).get(old).status_code, 403)
        public = Client().get("/offer/%s/" % rec.offer_token)
        self.assertContains(public, "you accepted this offer")
        self.assertContains(public, "₹15,000")
        self.assertEqual(boss.get(reverse("admin:erp_recruitment_change", args=[rec.pk])).status_code, 200)
        # a wrong value is shown on the form and changes nothing
        r = self.step("revise", self.revise_data(**{"rv-joining_date": "2062-01-01"}), boss)
        self.assertContains(r, "Check the year of this date")

    def test_changing_after_the_joining_letter_sends_both_letters(self):
        rec = self.accepted(joining=True)
        boss, old_joining = self.boss_client(), rec.joining_pdf.name
        # already joined: a joining date in the past is fine; a lower salary too
        past = timezone.localdate() - datetime.timedelta(days=20)
        self.step("revise", self.revise_data(**{
            "rv-monthly_salary": "12000", "rv-joining_date": past.isoformat(), "rv-reporting_time": "09:00",
            "rv-reporting_address": "Barasat site"}), boss)
        ref = rec.joining_ref
        rec.refresh_from_db()
        self.assertEqual((rec.stage, rec.monthly_salary, rec.joining_date, rec.reporting_address, rec.joining_ref),
                         (Recruitment.JOINING, 12000, past, "Barasat site", ref))
        self.assertEqual(len(mail.outbox[-1].attachments), 2)
        self.assertEqual(rec.revisions.get().old_joining_pdf.name, old_joining)
        self.assertNotEqual(rec.joining_pdf.name, old_joining)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "done")

    def test_failed_email_does_not_change_the_offer(self):
        rec = self.accepted()
        with override_settings(EMAIL_BACKEND="erp.tests_recruit.BrokenBackend"):
            self.step("revise", self.revise_data(**{"rv-monthly_salary": "15000"}), self.boss_client())
        rec.refresh_from_db()
        self.assertEqual((rec.monthly_salary, rec.revisions.count()), (13000, 0))
        self.assertEqual(EmailLog.objects.filter(recruitment=rec, status="failed").count(), 1)

    def test_offer_not_accepted_yet_uses_the_normal_way(self):
        self.interview()
        self.step("offer", self.offer_data())
        boss = self.boss_client()
        self.step("revise", self.revise_data(**{"rv-monthly_salary": "15000"}), boss)
        rec = Recruitment.objects.get(application=self.app)
        self.assertEqual((rec.monthly_salary, rec.revisions.count()), (13000, 0))

    def test_changed_salary_is_used_from_the_next_salary_sheet(self):
        from . import salary
        from .models import SalarySheet
        rec = self.accepted(joining=True)
        person = {"is_fme": False, "staff": None, "employee": None, "code": "RDG-TEST-1", "designation": "Helper",
                  "email": rec.application.email}
        month = timezone.localdate().replace(day=1)
        nxt = (month + datetime.timedelta(days=32)).replace(day=1)
        after = (nxt + datetime.timedelta(days=32)).replace(day=1)
        self.assertEqual(salary._default_salary(person, month), 13000)
        sheet = SalarySheet.objects.create(month=month)
        sheet.lines.create(code="RDG-TEST-1", name="Rakesh", monthly_salary=13500, paid_days=30)
        self.assertEqual(salary._default_salary(person, nxt), 13500)  # what HR paid last month
        self.step("revise", self.revise_data(**{
            "rv-monthly_salary": "16000", "rv-reporting_time": "10:00",
            "rv-reporting_address": "Unique Pearl, Noapara"}), self.boss_client())
        self.assertEqual(salary._default_salary(person, nxt), 16000)
        # a sheet made after the change is the latest word again
        sheet = SalarySheet.objects.create(month=nxt)
        sheet.lines.create(code="RDG-TEST-1", name="Rakesh", monthly_salary=16500, paid_days=30)
        self.assertEqual(salary._default_salary(person, after), 16500)

    def test_popup_when_an_offer_is_accepted(self):
        url, boss = reverse("erp:offer_popup"), self.boss_client()
        for c in (self.hr_c, boss):
            self.assertEqual(c.get(url).content.strip(), b"")
            self.assertContains(c.get(reverse("erp:dashboard")), "offer_popup.js")
        self.assertContains(boss.get(reverse("admin:index")), "offer_popup.js")
        self.assertNotContains(self.login(self.fme).get(reverse("erp:dashboard")), "offer_popup.js")
        self.assertEqual(self.login(self.fme).get(url).status_code, 403)
        self.accepted()
        for c in (self.hr_c, boss):
            self.assertContains(c.get(url), "Rakesh Mondal — CCTV Monitoring Executive")
        # HR closes it: gone for HR, still there for the Super Admin, whose own "open" goes to the application
        note = Notification.objects.get(user=self.hr.user, message__startswith="Offer accepted")
        theirs = Notification.objects.exclude(user=self.hr.user).filter(message__startswith="Offer accepted").first()
        self.assertEqual(self.hr_c.post(url, {"id": [note.pk, theirs.pk, "x"]}).status_code, 204)
        self.assertEqual(self.hr_c.get(url).content.strip(), b"")
        r = boss.get(url)
        self.assertContains(r, "Offer accepted")
        mine = r.context["notes"][0]
        r = boss.post(reverse("erp:notification_open", args=[mine.pk]))
        self.assertRedirects(r, reverse("erp:job_application", args=[self.app.pk]))
        self.assertEqual(boss.get(url).content.strip(), b"")

    def test_hr_marking_accepted_is_not_told_about_it(self):
        self.interview()
        self.step("offer", self.offer_data())
        self.step("accepted", {})
        self.assertFalse(Notification.objects.filter(user=self.hr.user, message__startswith="Offer accepted").exists())
        self.assertEqual(self.boss_client().get(reverse("erp:offer_popup")).status_code, 200)

    def test_decline_expiry_and_hr_marking(self):
        self.interview()
        self.step("offer", self.offer_data())
        rec = Recruitment.objects.get(application=self.app)
        Client().post("/offer/%s/" % rec.offer_token, {"choice": "decline"})
        rec.refresh_from_db()
        self.assertEqual(rec.stage, Recruitment.DECLINED)
        self.assertEqual(Notification.objects.filter(user=self.hr.user).latest("id").kind["label"], "Offer declined")
        # HR sends a changed offer; it expires; the applicant can no longer accept, HR still can mark it
        self.step("offer", self.offer_data(**{"of-monthly_salary": "14000"}))
        rec.refresh_from_db()
        self.assertEqual((rec.stage, rec.monthly_salary), (Recruitment.OFFERED, 14000))
        Recruitment.objects.filter(pk=rec.pk).update(offer_valid_until=timezone.localdate() - datetime.timedelta(days=1))
        page = Client().post("/offer/%s/" % rec.offer_token, {"choice": "accept"})
        self.assertContains(page, "expired")
        rec.refresh_from_db()
        self.assertEqual(rec.stage, Recruitment.OFFERED)
        self.step("accepted", {"note": "Called on phone"})
        rec.refresh_from_db()
        self.assertEqual(rec.stage, Recruitment.ACCEPTED)

    def test_not_selected(self):
        self.interview()
        self.step("reject", {})
        rec = Recruitment.objects.get(application=self.app)
        self.assertEqual(rec.stage, Recruitment.REJECTED)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "rejected")

    @override_settings(EMAIL_BACKEND="erp.tests_recruit.BrokenBackend")
    def test_failed_email_changes_nothing(self):
        r = self.interview()
        self.assertEqual(r.status_code, 302)
        rec = Recruitment.objects.get(application=self.app)
        self.assertEqual(rec.stage, Recruitment.APPLIED)
        log = EmailLog.objects.get()
        self.assertEqual(log.status, "failed")
        self.assertIn("no route", log.error)

    def test_letter_settings_and_signature_on_letters(self):
        from website.tests import png_bytes
        r = self.hr_c.post(reverse("erp:letter_settings"), {
            "company_name": "Red Eye Digi Guard Private Limited", "office_address": "Noapara", "interview_address": "Noapara",
            "contact_phone": "+91 84203 14404", "contact_email": "info@redeyedigiguard.com",
            "signatory_name": "A. Sarkar", "signatory_designation": "Director",
            "signature": upload("sig.png", png_bytes(), "image/png"),
            "interview_documents": "Aadhaar", "joining_documents": "PAN", "probation_months": "6",
            "offer_valid_days": "5", "reporting_time": "09:30"})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        cfg = LetterSettings.load()
        self.assertEqual((cfg.signatory_name, cfg.probation_months), ("A. Sarkar", 6))
        self.assertTrue(cfg.signature)
        self.assertEqual(self.hr_c.get(reverse("erp:signature_image")).status_code, 200)
        # new defaults reach the forms
        self.interview()
        page = self.hr_c.get(reverse("erp:job_application", args=[self.app.pk])).content.decode()
        self.assertIn('value="6"', page)  # probation from the settings
        # a letter with the signature builds
        rec = Recruitment.objects.get(application=self.app)
        R.apply_offer(rec, {"designation": "X", "monthly_salary": 9000, "probation_months": 6})
        self.assertTrue(R.offer_pdf(rec, "TEST").startswith(b"%PDF"))
        # a fake image is refused
        r = self.hr_c.post(reverse("erp:letter_settings"), {
            "company_name": "R", "office_address": "N", "interview_address": "N", "contact_phone": "1",
            "contact_email": "info@redeyedigiguard.com", "signatory_name": "A", "signatory_designation": "D",
            "signature": upload("sig.png", b"not an image", "image/png"), "interview_documents": "",
            "joining_documents": "", "probation_months": "3", "offer_valid_days": "7", "reporting_time": "10:00"})
        self.assertEqual(r.status_code, 200)

    def test_admin_parity(self):
        self.interview()
        boss = self.boss_client()
        for name in ("erp_recruitment", "erp_emaillog"):
            self.assertEqual(boss.get(reverse("admin:%s_changelist" % name)).status_code, 200, name)
        self.assertEqual(boss.get(reverse("admin:erp_lettersettings_changelist"), follow=True).status_code, 200)


class BrokenBackend:
    def __init__(self, *args, **kwargs):
        pass

    def send_messages(self, messages):
        raise OSError("no route to mail server")
