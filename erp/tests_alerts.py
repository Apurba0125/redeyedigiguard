"""Automatic alerts (night-shift checks, client messages, check-in / check-out), forgotten check-outs
(closed at the end of duty, set by HR), and the client portal's 'forgot password' email link."""
import datetime
import re
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from . import alerts as AL, attendance as AT, client_portal as CP, cover as CV, workflow
from .models import AlertLog, Attendance, ClientAccount, Notification
from .tests_shift import at
from .tests_workflow import WorkflowBase

NIGHT = datetime.date(2026, 11, 20)
NEXT = NIGHT + datetime.timedelta(days=1)


def notes(member, prefix):
    return list(Notification.objects.filter(user=member.user, message__startswith=prefix).values_list("message", flat=True))


class NightAlertTests(WorkflowBase):
    def test_check_due_missed_and_covered_hours(self):
        with mock.patch("django.utils.timezone.now", return_value=at(NIGHT, 12, 0)):
            CV.create(self.obs2, self.obs1, "short", {"night": NIGHT, "time_from": "22:30", "time_to": "23:30"},
                      self.mgr.user, "Late bus")  # obs2's first hour is covered by obs1
        AL.run(at(NIGHT, 22, 41))
        self.assertEqual(len(notes(self.obs1, "Hourly check due: 10:30 PM – 11:30 PM")), 1)
        self.assertEqual(notes(self.obs2, "Hourly check due"), [])  # covered: not their hour
        AL.run(at(NIGHT, 22, 50))
        self.assertEqual(len(notes(self.obs1, "Hourly check due")), 1)  # sent once
        AL.run(at(NIGHT, 23, 32))
        missed = notes(self.mgr, "Shift alert")
        self.assertEqual(missed, ["Shift alert: Ozzy One missed the hourly check for 10:30 PM – 11:30 PM."])
        self.assertEqual(len(notes(self.obs1, "Shift alert")), 1)
        self.assertFalse(any("Omar Two" in m for m in missed))

    def test_client_messages_reminder_and_summary(self):
        job = self.quick_job(4)
        workflow.onboard(job.pk, self.mgr.user)
        CP.send(self.obs1, [job.pk], now=at(NIGHT, 23, 0))
        AL.run(at(NEXT, 4, 35))
        self.assertEqual(notes(self.obs1, "Client messages"),
                         ["Client messages: before 6:30 AM send “All okay, we are watching” to: Client 4 (1/3)."])
        AL.run(at(NEXT, 6, 31))
        self.assertTrue(notes(self.mgr, "Client messages: 1 client(s) got fewer than 3"))


class AttendanceAlertTests(WorkflowBase):
    def test_not_checked_in_check_out_reminder_and_auto_close(self):
        AL.run(at(NIGHT, 10, 16))
        self.assertTrue(notes(self.mgr, "Not checked in: your duty started at 10:00 AM"))
        hr = notes(self.hr, "Not checked in: ")
        self.assertTrue(any("Amit Das" in m for m in hr))
        rec = AT.check_in(self.acc, 22.6, 88.4, now=at(NIGHT, 10, 0))
        AL.run(at(NIGHT, 18, 31))
        self.assertTrue(notes(self.acc, "Check out: your duty ended at 6:00 PM"))
        AL.run(at(NEXT, 6, 1))  # 12 hours after the duty: closed at the end of duty
        rec.refresh_from_db()
        self.assertEqual((rec.out_source, rec.worked_minutes), (Attendance.OUT_AUTO, 480))
        self.assertTrue(notes(self.hr, "Missing check-out: Mina Kar"))
        # HR corrects the time
        hrc = self.login(self.hr)
        r = hrc.post(reverse("erp:attendance_fix", args=[rec.pk]), {"date": NIGHT.isoformat(), "time": "19:15",
                                                                     "note": "Forgot to check out"}, follow=True)
        self.assertContains(r, "check-out set to")
        rec.refresh_from_db()
        self.assertEqual((rec.out_source, rec.worked_minutes, rec.note), (Attendance.OUT_HR, 555, "Forgot to check out"))
        r = hrc.post(reverse("erp:attendance_fix", args=[rec.pk]), {"date": NIGHT.isoformat(), "time": "09:00"},
                     follow=True)
        self.assertContains(r, "must be after the check-in")
        self.assertEqual(self.login(self.fme).post(reverse("erp:attendance_fix", args=[rec.pk]), {}).status_code, 403)
        self.assertEqual(AlertLog.objects.filter(key__startswith="noin:").count() >= 1, True)

    @override_settings(ERP_AUTO_ALERTS=True)
    def test_runs_from_web_traffic_at_most_every_5_minutes(self):
        cache.clear()
        with mock.patch("erp.alerts.run", return_value=0) as run:
            c = self.login(self.mgr)
            c.get(reverse("erp:dashboard"))
            c.get(reverse("erp:notifications"))
            self.assertEqual(run.call_count, 1)


class ClientResetTests(WorkflowBase):
    def test_forgot_password_email_link(self):
        job = self.submit_form(cams=1)  # Sen & Sons, 9876543210, sen@example.com
        c = Client()
        r = c.post(reverse("client_forgot"), {"mobile": "98765 43210"})
        self.assertContains(r, "could not send a link")  # payment not checked yet: no link
        self.assertFalse(mail.outbox)
        workflow.approve_payment(job.pk, self.acc.user)
        cache.clear()
        r = c.post(reverse("client_forgot"), {"mobile": "98765 43210"})
        self.assertContains(r, "se•")  # masked email
        msg = mail.outbox[-1]
        self.assertEqual(msg.to, ["sen@example.com"])
        link = re.search(r"https?://[^/\s]+(/client/reset/[^\s]+/)", msg.body).group(1)
        self.assertContains(c.get(link), "Choose a new password")
        r = c.post(link, {"password1": "Morning-Tea-55", "password2": "Morning-Tea-55"})
        self.assertRedirects(r, reverse("client_home"), fetch_redirect_response=False)
        acc = ClientAccount.objects.get(mobile="9876543210")
        self.assertTrue(acc.user.check_password("Morning-Tea-55"))
        self.assertFalse(acc.must_change_password)
        self.assertContains(Client().get(link), "This link has expired")  # works once
        r = Client().post(reverse("client_forgot"), {"mobile": "9000000000"})
        self.assertContains(r, "could not send a link")
