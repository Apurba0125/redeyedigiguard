"""Duty cover (observer leave / short time), the client portal with the observers' night messages, and the
Super Admin's login control (reset to a one-time password, block, deactivate; passwords are set only once)."""
import datetime
import re
from unittest import mock

from django.conf import settings

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from . import client_portal as CP, cover as CV, shift as SH, workflow
from .models import ClientAccount, ClientMessage, DutyCover, Notification
from .tests import jpeg
from .tests_shift import at
from .tests_workflow import WorkflowBase

NIGHT = datetime.date(2026, 11, 20)
NEXT = NIGHT + datetime.timedelta(days=1)


class DutyCoverTests(WorkflowBase):
    @mock.patch("django.utils.timezone.now", return_value=at(NIGHT, 12, 0))
    def test_leave_and_short_time_with_cover(self, _now):
        job = self.quick_job(4)
        workflow.onboard(job.pk, self.mgr.user)  # obs1 watches Client 4
        if True:
            obs = self.login(self.obs1)
            r = obs.post(reverse("erp:cover_list"), {"kind": "short", "night": NIGHT.isoformat(), "time_from": "01:30",
                                                     "time_to": "03:30", "cover_by": self.obs2.pk,
                                                     "reason": "Doctor's visit"}, follow=True)
            self.assertContains(r, "covered by Omar Two")
        c = DutyCover.objects.get()
        self.assertEqual((c.kind, c.observer, c.cover_by), (DutyCover.SHORT, self.obs1, self.obs2))
        self.assertEqual((c.start, c.end), (at(NEXT, 1, 30), at(NEXT, 3, 30)))
        self.assertTrue(Notification.objects.filter(user=self.obs2.user, message__startswith="You cover Ozzy One").exists())
        for m in (self.mgr, self.tech, self.sys):
            self.assertTrue(Notification.objects.filter(user=m.user, message__startswith="Duty cover: Ozzy One").exists(), m)
        # the cover watches obs1's cameras in that time and does the checks; obs1's hours show "covered"
        self.assertEqual(SH.watching(self.obs2, at(NEXT, 2, 0)), [{"client": "Client 4", "cameras": 4, "for": "Ozzy One"}])
        SH.submit(self.obs2, jpeg(), jpeg(), now=at(NEXT, 1, 40))
        rep = SH.report(NIGHT, now=at(NEXT, 7, 0))
        o1 = next(r for r in rep["rows"] if r["m"] == self.obs1)
        self.assertEqual((o1["count"]["covered"], o1["count"]["missed"]), (2, 6))  # 1:30-2:30 and 2:30-3:30
        o2 = next(r for r in rep["rows"] if r["m"] == self.obs2)
        self.assertEqual(o2["slots"][3]["covering"][0], c)
        # rules: no self-cover, no overlap, the cover is not off at the same time, a reason is needed
        data = {"date_from": NIGHT, "date_to": NIGHT}
        with self.assertRaisesMessage(CV.CoverError, "different observer"):
            CV.create(self.obs1, self.obs1, "leave", data, self.mgr.user, "x")
        with self.assertRaisesMessage(CV.CoverError, "already off duty"):
            CV.create(self.obs1, self.obs2, "leave", data, self.mgr.user, "x")
        with self.assertRaisesMessage(CV.CoverError, "is off duty during part of this time and cannot cover"):
            CV.create(self.obs2, self.obs1, "leave", data, self.mgr.user, "x")
        with self.assertRaisesMessage(CV.CoverError, "inside the night shift"):
            CV.create(self.obs2, self.obs1, "short", {"night": NEXT, "time_from": "07:00", "time_to": "08:00"},
                      self.mgr.user, "x")
        # leave for 3 nights recorded by the Manager
        leave = CV.create(self.obs2, self.obs1, "leave", {"date_from": NEXT + datetime.timedelta(days=1),
                                                         "date_to": NEXT + datetime.timedelta(days=3)}, self.mgr.user,
                          "Sister's wedding")
        self.assertIn("nights of", leave.when_text)
        self.assertEqual(leave.hours, 3 * 24 - 16)
        # who can open it
        for m in (self.mgr, self.tech, self.sys, self.obs1):
            self.assertEqual(self.login(m).get(reverse("erp:cover_list")).status_code, 200, m)
        for m in (self.hr, self.acc, self.fme):
            self.assertEqual(self.login(m).get(reverse("erp:cover_list")).status_code, 403, m)
        self.assertContains(self.boss_client().get(reverse("admin:erp_dutycover_changelist")), "Ozzy One")
        # cancel: both told
        self.login(self.mgr).post(reverse("erp:cover_cancel", args=[leave.pk]))
        leave.refresh_from_db()
        self.assertIsNotNone(leave.cancelled_at)


class ClientPortalTests(WorkflowBase):
    def test_client_logs_in_sees_plan_observer_and_messages(self):
        job = self.quick_job(4)
        workflow.onboard(job.pk, self.mgr.user)
        sub = job.subscription
        c = Client()
        r = c.post(reverse("client_login"), {"mobile": "+91 98765 00000", "password": "wrong"})
        self.assertContains(r, "Mobile number or password is wrong")
        # live (given to an observer): the login details were emailed to the client
        from django.core import mail
        msg = [m for m in mail.outbox if "client portal login" in m.subject][-1]
        self.assertEqual(msg.to, ["c@example.com"])
        self.assertIn("User ID: 9876500000", msg.body)
        self.assertIn("Password: First-Pass-2026", msg.body)
        self.assertIn(settings.SITE_URL + reverse("client_login"), msg.body)
        r = c.post(reverse("client_login"), {"mobile": "9876500000", "password": "First-Pass-2026"})
        self.assertRedirects(r, reverse("client_home"), fetch_redirect_response=False)
        self.assertRedirects(c.get(reverse("client_home")), reverse("client_password"))  # first: their own password
        self.assertContains(c.post(reverse("client_password"), {"password1": "First-Pass-2026",
                                                                "password2": "First-Pass-2026"}), "default")
        c.post(reverse("client_password"), {"password1": "Sunrise-Shop-91", "password2": "Sunrise-Shop-91"})
        acc = ClientAccount.objects.get(mobile="9876500000")
        # a second client going live on the same number does not reset their own password
        n = len(mail.outbox)
        job2 = self.quick_job(1)
        workflow.onboard(job2.pk, self.mgr.user)
        self.assertFalse([m for m in mail.outbox[n:] if "client portal login" in m.subject])
        acc.user.refresh_from_db()
        self.assertTrue(acc.user.check_password("Sunrise-Shop-91"))
        self.assertFalse(acc.must_change_password)
        self.assertEqual(acc.user.email, "c@example.com")
        # observer messages during the night: at least 3, one per client per hour
        with mock.patch("django.utils.timezone.now", return_value=at(NIGHT, 23, 0)):
            o = self.login(self.obs1)
            self.assertContains(o.get(reverse("erp:shift_my")), "Message your clients")
            r = o.post(reverse("erp:client_message"), {"job": [job.pk], "text": ""}, follow=True)
            self.assertContains(r, "Message sent to: Client 4")
            r = o.post(reverse("erp:client_message"), {"job": [job.pk]}, follow=True)
            self.assertContains(r, "one message per client per hour")
        CP.send(self.obs1, [job.pk], now=at(NEXT, 2, 0))
        with self.assertRaisesMessage(CP.PortalError, "during the night shift"):
            CP.send(self.obs1, [job.pk], now=at(NEXT, 12, 0))
        with self.assertRaisesMessage(CP.PortalError, "Choose at least one of your clients"):
            CP.send(self.obs2, [job.pk], now=at(NEXT, 3, 0))  # not their client
        self.assertEqual(ClientMessage.objects.filter(job=job).count(), 2)
        with mock.patch("django.utils.timezone.now", return_value=at(NEXT, 2, 30)):
            page = c.get(reverse("client_home")).content.decode()
        for text in ("All okay, we are watching.", sub.plan, "Ozzy One", "CCTV Observer", "Cameras",
                     "Live — your cameras are being watched"):
            self.assertIn(text, page, text)
        self.assertTrue(ClientMessage.objects.filter(job=job, seen_at__isnull=False).exists())
        rep = self.login(self.mgr).get(reverse("erp:shift_report") + "?date=%s" % NIGHT.isoformat()).content.decode()
        self.assertIn("Messages to clients that night", rep)
        self.assertIn("2 / 3", rep)  # fewer than 3 is flagged
        # the client cannot change the password again, nor open staff pages
        self.assertRedirects(c.get(reverse("client_password")), reverse("client_home"), fetch_redirect_response=False)
        r = c.get(reverse("erp:dashboard"), follow=True)   # sent to the staff login, with why
        self.assertEqual(r.redirect_chain[-1][0], "/erp/login/?other=1&next=%2Ferp%2F")
        self.assertContains(r, "Staff login")
        self.assertEqual(c.post(reverse("erp:visit_new")).status_code, 403)
        # another client's data never shows
        self.assertNotIn("Sen &amp; Sons", page)


class LoginControlTests(WorkflowBase):
    def test_super_admin_resets_blocks_and_deactivates(self):
        boss = self.boss_client()
        page = boss.get(reverse("erp:logins")).content.decode()
        self.assertIn("Priya Roy", page)
        self.assertNotIn("First-Pass-2026", page)  # no shared password anywhere
        # staff password: set once, no change page afterwards
        fme = self.login(self.fme)
        r = fme.get(reverse("erp:password"))
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        self.assertNotIn("Set your password", fme.get(reverse("erp:dashboard")).content.decode())
        # block: signed out at once, cannot log in, gets a clear message
        boss.post(reverse("erp:login_action", args=["staff", self.fme.pk, "block"]), {"reason": "Check pending"})
        self.assertTrue(fme.get(reverse("erp:dashboard"))["Location"].startswith("/erp/login/"))  # signed out at once
        r = Client().post(reverse("erp:login"), {"mobile": self.fme.mobile, "password": "Strong-pass-77"})
        self.assertContains(r, "blocked by the Super Admin")
        boss.post(reverse("erp:login_action", args=["staff", self.fme.pk, "unblock"]))
        self.login(self.fme)
        # reset -> back to the default password (emailed, never on screen), must change
        r = boss.post(reverse("erp:login_action", args=["staff", self.fme.pk, "reset"]), follow=True)
        self.assertContains(r, "First password: the default password")
        self.fme.refresh_from_db()
        self.assertTrue(self.fme.must_change_password and self.fme.user.check_password("First-Pass-2026"))
        # deactivate
        boss.post(reverse("erp:login_action", args=["staff", self.fme2.pk, "deactivate"]))
        self.fme2.user.refresh_from_db()
        self.assertFalse(self.fme2.user.is_active)
        # client logins too, made for every Accounts-approved Subscription form mobile
        job = self.submit_form(cams=1)
        boss.post(reverse("erp:client_logins_create"))
        self.assertFalse(ClientAccount.objects.filter(mobile="9876543210").exists())  # payment not checked yet
        workflow.approve_payment(job.pk, self.acc.user)
        boss.post(reverse("erp:client_logins_create"))
        acc = ClientAccount.objects.get(mobile="9876543210")
        r = boss.post(reverse("erp:client_login_edit", args=[acc.pk]), {"name": "Sen Jewellers", "mobile": "9876543210",
                                                                        "email": "owner@example.com"})
        self.assertEqual(r.status_code, 302)
        acc.refresh_from_db()
        self.assertEqual((acc.name, acc.user.email), ("Sen Jewellers", "owner@example.com"))
        from django.core import mail
        boss.post(reverse("erp:login_action", args=["client", acc.pk, "reset"]))
        self.assertEqual(mail.outbox[-1].to, ["owner@example.com"])  # the account's email, as the Super Admin set it
        boss.post(reverse("erp:login_action", args=["client", acc.pk, "block"]))
        r = Client().post(reverse("client_login"), {"mobile": "9876543210", "password": "First-Pass-2026"})
        self.assertContains(r, "This login is blocked")
        # only the Super Admin
        for m in (self.hr, self.mgr):
            c = self.login(m)
            self.assertEqual(c.get(reverse("erp:logins")).status_code, 403)
            self.assertEqual(c.post(reverse("erp:login_action", args=["staff", self.fme.pk, "reset"])).status_code, 403)
        self.assertContains(boss.get(reverse("admin:erp_clientaccount_changelist")), "Sen Jewellers")
        self.assertEqual(boss.get(reverse("admin:erp_clientmessage_changelist")).status_code, 200)
        self.assertTrue(timezone.now())
