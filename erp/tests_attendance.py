"""Attendance: check-in / check-out with time and location, late / early, hours per day, the work gate."""
import datetime
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from . import attendance as AT
from .models import Attendance, AttendanceRule, Notification, WorkLocation
from .tests_shift import at
from .tests_workflow import WorkflowBase

DAY = datetime.date(2026, 11, 20)
OFFICE = (22.572600, 88.363900)
NEAR = (22.573000, 88.364100)    # about 50 m away
FAR = (22.582600, 88.363900)     # about 1.1 km away


def now(hh, mm, day=DAY):
    return mock.patch("django.utils.timezone.now", return_value=at(day, hh, mm))


class AttendanceRuleTests(WorkflowBase):
    def test_office_day_late_early_hours_and_location(self):
        self.assertEqual(AttendanceRule.objects.get(role__code="MGR").hours_text, "10:00 AM – 6:00 PM")
        self.assertEqual(AttendanceRule.objects.get(role__code="OBS").hours_text, "10:30 PM – 6:30 AM")
        office = WorkLocation.objects.create(name="Noapara office", latitude=OFFICE[0], longitude=OFFICE[1], radius_m=150)
        AttendanceRule.objects.get(role__code="MGR").locations.add(office)
        with self.assertRaisesMessage(AT.AttendanceError, "Check-in opens at 9:00 AM"):
            AT.check_in(self.mgr, *NEAR, now=at(DAY, 8, 30))
        with self.assertRaisesMessage(AT.AttendanceError, "from Noapara office (allowed: 150 m)"):
            AT.check_in(self.mgr, *FAR, now=at(DAY, 10, 5))
        with self.assertRaisesMessage(AT.AttendanceError, "not accurate enough"):
            AT.check_in(self.mgr, *NEAR, accuracy=900, now=at(DAY, 10, 5))
        rec = AT.check_in(self.mgr, *NEAR, accuracy=12, now=at(DAY, 10, 25))
        self.assertEqual((rec.work_date, rec.late_minutes, rec.in_location), (DAY, 25, office))
        self.assertLess(rec.in_distance_m, 150)
        self.assertTrue(Notification.objects.filter(user=self.hr.user, message__startswith="Late check-in: Amit Das").exists())
        with self.assertRaisesMessage(AT.AttendanceError, "already checked in"):
            AT.check_in(self.mgr, *NEAR, now=at(DAY, 10, 30))
        with self.assertRaisesMessage(AT.AttendanceError, "Check-out opens at 6:00 PM"):
            AT.check_out(self.mgr, *NEAR, now=at(DAY, 17, 59))
        rec = AT.check_out(self.mgr, *NEAR, now=at(DAY, 18, 30))  # hours = out - in
        self.assertEqual((rec.worked_minutes, rec.hours_text), (485, "8h 05m"))
        self.assertEqual(AT.status(rec)[0], "Late")
        self.assertFalse(Notification.objects.filter(message__startswith="Early check-out").exists())
        # a role with no places: anywhere, but the location is recorded
        r2 = AT.check_in(self.fme, *FAR, now=at(DAY, 10, 0))
        self.assertEqual((r2.in_location, r2.late_minutes, float(r2.in_lat)), (None, 0, FAR[0]))
        self.assertEqual(AT.month_summary(self.mgr, DAY.replace(day=1))["hours"], "8h 05m")

    def test_night_shift_belongs_to_the_evening(self):
        AT.check_in(self.obs1, *NEAR, now=at(DAY, 22, 20))
        nxt = DAY + datetime.timedelta(days=1)
        self.assertTrue(AT.on_duty(self.obs1, now=at(nxt, 3, 0)))
        with self.assertRaisesMessage(AT.AttendanceError, "Check-out opens at 6:30 AM"):
            AT.check_out(self.obs1, *NEAR, now=at(nxt, 6, 29))
        rec = AT.check_out(self.obs1, *NEAR, now=at(nxt, 6, 35))
        self.assertEqual((rec.work_date, rec.worked_minutes, rec.late_minutes), (DAY, 495, 0))
        with self.assertRaisesMessage(AT.AttendanceError, "Check-in opens at 9:30 PM"):
            AT.check_in(self.obs1, *NEAR, now=at(nxt, 15, 0))


    def test_check_out_button_waits_for_the_end_of_duty(self):
        url, out = reverse("erp:attendance"), {"do": "out", "lat": NEAR[0], "lng": NEAR[1], "accuracy": "10"}
        with now(10, 0):
            AT.check_in(self.mgr, *NEAR)
            mgr = self.login(self.mgr)
            for page in (url, reverse("erp:dashboard")):
                self.assertContains(mgr.get(page), 'disabled data-wait="28800"')  # 8 hours to go
                self.assertContains(mgr.get(page), "Check-out opens at 06:00 PM")
        with now(17, 59):  # an old page or a made-up request: the server refuses too
            self.assertContains(mgr.post(url, out, follow=True), "Check-out opens at 6:00 PM, when your duty ends")
            self.assertIsNone(Attendance.objects.get(member=self.mgr).check_out_at)
        with now(18, 0):
            page = mgr.get(url)
            self.assertNotContains(page, 'data-wait="')
            self.assertContains(page, "Check out</button>")
            self.assertContains(mgr.post(url, out, follow=True), "Worked 8h 00m today")

    def test_leaving_early_is_set_by_hr_and_shorter_hours_open_it_sooner(self):
        with now(10, 0):
            rec = AT.check_in(self.mgr, *NEAR)
            AT.check_in(self.fme, *NEAR)
        with now(14, 0):
            hr = self.login(self.hr)
            page = hr.get(reverse("erp:attendance_all") + "?date=%s" % DAY.isoformat()).content.decode()
            self.assertIn('name="time" value="14:00"', page)
            hr.post(reverse("erp:attendance_fix", args=[rec.pk]), {"date": DAY.isoformat(), "time": "14:00",
                                                                   "note": "Unwell"})
            rec.refresh_from_db()
            self.assertEqual((rec.out_source, rec.worked_minutes), (Attendance.OUT_HR, 240))
        AttendanceRule.objects.filter(role__code="FME").update(end_time=datetime.time(15, 0))  # a half day
        self.assertEqual(AT.check_out(self.fme, *NEAR, now=at(DAY, 15, 1)).worked_minutes, 301)


@override_settings(ERP_ATTENDANCE_GATE=True)
class AttendanceGateTests(WorkflowBase):
    def test_view_only_before_check_in_and_after_check_out(self):
        from .models import StockItem
        item = StockItem.objects.get(name="NVR")
        move = {"form": "move", "item": item.pk, "kind": "received", "quantity": "3", "reference": "B-9"}
        with now(10, 5):
            mgr = self.login(self.mgr)
            # can SEE the pages ...
            page = mgr.get(reverse("erp:stock"))
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, "View only.")
            self.assertEqual(mgr.get(reverse("erp:clients")).status_code, 200)
            dash = mgr.get(reverse("erp:dashboard")).content.decode()
            self.assertIn("Check in to start your duty", dash)
            self.assertTrue(Notification.objects.filter(user=self.mgr.user, message__startswith="Check in:").exists())
            # ... but cannot change anything
            r = mgr.post(reverse("erp:stock"), move, follow=True)
            self.assertContains(r, "Nothing was saved: check in first")
            item.refresh_from_db()
            self.assertEqual(item.quantity, 0)
            mgr.post(reverse("erp:attendance"), {"do": "in", "lat": NEAR[0], "lng": NEAR[1], "accuracy": "10"})
            self.assertNotContains(mgr.get(reverse("erp:stock")), "View only.")
            mgr.post(reverse("erp:stock"), move)
            item.refresh_from_db()
            self.assertEqual(item.quantity, 3)  # checked in: the work is saved
            self.assertFalse(Notification.objects.filter(user=self.mgr.user, message__startswith="Check in:",
                                                         is_read=False).exists())
        with now(18, 2):
            mgr.post(reverse("erp:attendance"), {"do": "out", "lat": NEAR[0], "lng": NEAR[1]})
            self.assertContains(mgr.get(reverse("erp:stock")), "View only.")
            mgr.post(reverse("erp:stock"), move)
            item.refresh_from_db()
            self.assertEqual(item.quantity, 3)  # checked out: view only again
        with now(20, 0):  # after the duty, someone who never checked in sees tomorrow's duty
            sys = self.login(self.sys)
            self.assertIn("Next duty: Sat 21 Nov, 10:00 AM", sys.get(reverse("erp:attendance")).content.decode())
            # no location -> refused
            fme = self.login(self.fme)
        with now(10, 0):
            r = fme.post(reverse("erp:attendance"), {"do": "in", "lat": "", "lng": ""}, follow=True)
            self.assertContains(r, "Your location is needed")
            # the Super Admin is never gated
            self.assertEqual(self.boss_client().get(reverse("erp:clients")).status_code, 200)

    def test_tables_and_settings(self):
        with now(10, 3):
            AT.check_in(self.mgr, *NEAR)
            boss = self.boss_client()
            page = boss.get(reverse("erp:attendance_all") + "?date=%s" % DAY.isoformat()).content.decode()
            self.assertIn("Amit Das", page)
            self.assertIn("10:03 AM", page)
            self.assertIn("Absent", page)  # others did not check in
            csv = boss.get(reverse("erp:attendance_all") + "?date=%s&export=csv" % DAY.isoformat()).content.decode("utf-8-sig")
            self.assertIn("Amit Das", csv)
            month = boss.get(reverse("erp:attendance_all") + "?month=2026-11").content.decode()
            self.assertIn("Month totals", month)
            # settings: Super Admin only
            rule = AttendanceRule.objects.get(role__code="FME")
            r = boss.post(reverse("erp:attendance_settings"), {"form": "rules", "r%d-start" % rule.pk: "09:30",
                                                               "r%d-end" % rule.pk: "17:30", "r%d-grace" % rule.pk: "10",
                                                               "r%d-active" % rule.pk: "on"})
            self.assertEqual(r.status_code, 302)
            rule.refresh_from_db()
            self.assertEqual(rule.hours_text, "9:30 AM – 5:30 PM")
            boss.post(reverse("erp:attendance_settings"), {"form": "loc", "name": "Office", "latitude": "22.5726",
                                                           "longitude": "88.3639", "radius_m": "200", "is_active": "on"})
            self.assertTrue(WorkLocation.objects.filter(name="Office").exists())
        hr = self.login(self.hr)
        with now(10, 4):
            hr.post(reverse("erp:attendance"), {"do": "in", "lat": NEAR[0], "lng": NEAR[1]})
            self.assertEqual(hr.get(reverse("erp:attendance_all")).status_code, 200)
            self.assertEqual(hr.get(reverse("erp:attendance_settings")).status_code, 403)
            fme = self.login(self.fme)
            fme.post(reverse("erp:attendance"), {"do": "in", "lat": NEAR[0], "lng": NEAR[1]})
            self.assertEqual(fme.get(reverse("erp:attendance_all")).status_code, 403)
        boss = self.boss_client()
        for name in ("erp_attendance", "erp_attendancerule", "erp_worklocation"):
            self.assertEqual(boss.get(reverse("admin:%s_changelist" % name)).status_code, 200, name)
        self.assertEqual(Attendance.objects.count(), 3)
