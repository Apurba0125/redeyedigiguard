"""CCTV Observer night shift (10:30 PM - 6:30 AM, a check every hour, server time) and the salary admin."""
import datetime
import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from . import shift as SH, workflow
from .models import ClientJob, Notification, SalarySheet, ShiftCheck
from .tests import jpeg
from .tests_workflow import WorkflowBase


def at(day, hh, mm):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hh, mm)))


def old_photo():
    """A JPEG whose camera date is days ago (as if picked from the gallery)."""
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[306] = "2026:01:01 10:00:00"
    Image.new("RGB", (40, 30), (9, 9, 9)).save(buf, "JPEG", exif=exif)
    return SimpleUploadedFile("old.jpg", buf.getvalue(), content_type="image/jpeg")


class ShiftTimeTests(WorkflowBase):
    NIGHT = datetime.date(2026, 11, 20)

    def test_hours_of_the_night(self):
        d, nxt = self.NIGHT, self.NIGHT + datetime.timedelta(days=1)
        self.assertIsNone(SH.current_slot(at(d, 22, 29)))
        self.assertEqual(SH.current_slot(at(d, 22, 30))[:2], (d, 0))
        self.assertEqual(SH.current_slot(at(d, 23, 59))[:2], (d, 1))
        self.assertEqual(SH.current_slot(at(nxt, 0, 31))[:2], (d, 2))  # after midnight: still the same night
        self.assertEqual(SH.current_slot(at(nxt, 6, 29))[:2], (d, 7))
        self.assertIsNone(SH.current_slot(at(nxt, 6, 30)))
        self.assertIsNone(SH.current_slot(at(nxt, 14, 0)))
        self.assertEqual(SH.shift_date_for(at(nxt, 14, 0)), nxt)  # daytime -> tonight
        self.assertEqual([SH.label(s) for s in SH.slot_starts(d)][::7], ["10:30 PM – 11:30 PM", "5:30 AM – 6:30 AM"])

    def test_on_time_late_once_per_hour_and_alerts(self):
        d = self.NIGHT
        with self.assertRaisesMessage(SH.ShiftError, "only during the night shift"):
            SH.submit(self.obs1, jpeg(), jpeg(), now=at(d, 21, 0))
        c = SH.submit(self.obs1, jpeg(), jpeg(), now=at(d, 22, 40))
        self.assertEqual((c.slot, c.on_time, c.remarks, c.minutes_after), (0, True, "All okay", 10))
        with self.assertRaisesMessage(SH.ShiftError, "already sent the check for 10:30 PM – 11:30 PM"):
            SH.submit(self.obs1, jpeg(), jpeg(), now=at(d, 23, 10))
        late = SH.submit(self.obs1, jpeg(), jpeg(), now=at(d, 23, 50))  # 20 min into 11:30 hour
        self.assertEqual((late.slot, late.on_time), (1, False))
        # not okay needs a remark, and alerts the Manager at once
        with self.assertRaisesMessage(SH.ShiftError, "Write what is wrong"):
            SH.submit(self.obs1, jpeg(), jpeg(), all_okay=False, now=at(d + datetime.timedelta(days=1), 0, 35))
        SH.submit(self.obs1, jpeg(), jpeg(), all_okay=False, remarks="Cam 3 offline",
                  now=at(d + datetime.timedelta(days=1), 0, 35))
        self.assertTrue(Notification.objects.filter(user=self.mgr.user, message__startswith="Shift alert: Ozzy One")
                        .exists())
        self.assertFalse(Notification.objects.filter(user=self.hr.user, message__startswith="Shift alert").exists())
        # an old photo from the gallery is refused
        with self.assertRaisesMessage(SH.ShiftError, "not now"):
            SH.submit(self.obs2, old_photo(), jpeg(), now=at(d, 22, 45))
        self.assertFalse(ShiftCheck.objects.filter(observer=self.obs2).exists())
        # the night report: on time / late / missed
        rep = SH.report(d, now=at(d + datetime.timedelta(days=1), 7, 0))
        mine = next(r for r in rep["rows"] if r["m"] == self.obs1)
        self.assertEqual((mine["count"]["on_time"], mine["count"]["late"], mine["count"]["missed"]), (2, 1, 5))
        other = next(r for r in rep["rows"] if r["m"] == self.obs2)
        self.assertEqual(other["count"]["missed"], 8)

    def test_pages_and_who_can_see_them(self):
        night = self.NIGHT
        a = self.quick_job(4)
        workflow.onboard(a.pk, self.mgr.user)
        obs = self.login(self.obs1)
        with mock.patch("django.utils.timezone.now", return_value=at(night, 23, 35)):
            page = obs.get(reverse("erp:shift_my")).content.decode()
            self.assertIn("Check due now: 11:30 PM – 12:30 AM", page)
            self.assertIn('capture="user"', page)
            self.assertIn("Client 4", page)  # the cameras they watch
            r = obs.post(reverse("erp:shift_my"), {"selfie": jpeg(), "screen": jpeg(color=(1, 120, 1)), "status": "ok",
                                                  "remarks": "All okay"}, follow=True)
            self.assertContains(r, "Check for 11:30 PM – 12:30 AM saved at 11:35 PM")
            self.assertContains(r, "Done for 11:30 PM – 12:30 AM")
        check = ShiftCheck.objects.get()
        self.assertEqual(check.cameras, [{"client": "Client 4", "cameras": 4}])
        with mock.patch("django.utils.timezone.now", return_value=at(night, 15, 0)):
            self.assertIn("No check due now", obs.get(reverse("erp:shift_my")).content.decode())
        # Manager and Super Admin see the report and photos; others do not
        for c in (self.login(self.mgr), self.boss_client()):
            rep = c.get(reverse("erp:shift_report") + "?date=%s" % night.isoformat()).content.decode()
            self.assertIn("Ozzy One", rep)
            self.assertIn("On time · 11:35:00 PM", rep)
            self.assertEqual(c.get(reverse("erp:shift_photo", args=[check.pk, "selfie"]))["Content-Type"], "image/jpeg")
            csv = c.get(reverse("erp:shift_report") + "?date=%s&export=csv" % night.isoformat()).content.decode("utf-8-sig")
            self.assertIn("Client 4 (4)", csv)
        for m in (self.hr, self.acc, self.tech, self.obs2):
            c = self.login(m)
            self.assertEqual(c.get(reverse("erp:shift_report")).status_code, 403, m)
        self.assertEqual(self.login(self.obs2).get(reverse("erp:shift_photo", args=[check.pk, "screen"])).status_code, 404)
        self.assertEqual(self.login(self.mgr).get(reverse("erp:shift_my")).status_code, 403)  # observers only
        # admin panel
        boss = self.boss_client()
        self.assertContains(boss.get(reverse("admin:erp_shiftcheck_changelist")), "Ozzy One")
        self.assertContains(boss.get(reverse("admin:erp_shiftcheck_change", args=[check.pk])), "min after the hour")


class SalaryAdminTests(WorkflowBase):
    def test_prepare_edit_approve_and_pay_in_the_admin(self):
        job = self.submit_form(cams=1)
        workflow.approve_payment(job.pk, self.acc.user)  # Priya closed 1 client this month (paid and live)
        ClientJob.objects.filter(pk=job.pk).update(status=ClientJob.LIVE, live_since=timezone.localdate())
        boss = self.boss_client()
        today = timezone.localdate()
        r = boss.post(reverse("admin:erp_salarysheet_add"), {"month": today.isoformat(), "incentive_rate": "500",
                                                              "note": ""})
        self.assertEqual(r.status_code, 302, r.content.decode()[-1500:])
        sheet = SalarySheet.objects.get()
        self.assertEqual(sheet.month, today.replace(day=1))
        page = boss.get(reverse("admin:erp_salarysheet_change", args=[sheet.pk])).content.decode()
        self.assertIn("Employees on this sheet", page)
        self.assertIn("Sen &amp; Sons Jewellers", page)  # the client counted for the incentive
        # the same month cannot be prepared twice
        r = boss.post(reverse("admin:erp_salarysheet_add"), {"month": today.isoformat(), "incentive_rate": "500"})
        self.assertContains(r, "already exists")
        # salary per employee, month by month
        lines = boss.get(reverse("admin:erp_salaryline_changelist") + "?q=" + self.fme.code).content.decode()
        self.assertIn(self.fme.code, lines)
        sheet.lines.update(monthly_salary=12000)
        boss.post(reverse("admin:erp_salarysheet_changelist"), {"action": "approve_sheets",
                                                                 "_selected_action": [sheet.pk]})
        sheet.refresh_from_db()
        self.assertEqual(sheet.status, SalarySheet.APPROVED)
        # record the payment in the admin
        url = reverse("admin:erp_salarysheet_change", args=[sheet.pk])
        r = boss.post(url, {"paid_on": today.isoformat(), "paid_mode": "Bank Transfer", "paid_reference": "",
                            "paid_note": "", "lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0"})
        self.assertContains(r, "Enter the bank batch")
        r = boss.post(url, {"paid_on": today.isoformat(), "paid_mode": "Bank Transfer", "paid_reference": "BATCH-9",
                            "paid_note": "", "lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0"})
        self.assertEqual(r.status_code, 302, r.content.decode()[-2000:])
        sheet.refresh_from_db()
        self.assertEqual((sheet.status, sheet.paid_reference), (SalarySheet.PAID, "BATCH-9"))
        csv = boss.post(reverse("admin:erp_salarysheet_changelist"),
                        {"action": "export_csv", "_selected_action": [sheet.pk]}).content.decode("utf-8-sig")
        self.assertIn(self.fme.code, csv)
        for m in (self.hr, self.acc):
            self.assertIn(self.login(m).get(reverse("admin:erp_salaryline_changelist")).status_code, (302, 403))
