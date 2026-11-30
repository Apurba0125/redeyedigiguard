"""Live stream: started / stopped by the Manager, the System Admin or the Super Admin; clients watch with one click
during the night; MediaMTX asks the site who may send / watch; it stops by itself at the end of the night."""
import datetime
import json
import os
import tempfile
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse

from . import live as LV, logins, workflow
from .models import ClientAccount, LiveSession, LiveView, Notification
from .tests_shift import at
from .tests_workflow import WorkflowBase

NIGHT = datetime.date(2026, 11, 20)
NEXT = NIGHT + datetime.timedelta(days=1)
FETCH = {"HTTP_X_REQUESTED_WITH": "fetch"}


def now(day, hh, mm):
    return mock.patch("django.utils.timezone.now", return_value=at(day, hh, mm))


class LiveBase(WorkflowBase):
    def setUp(self):
        super().setUp()
        cache.clear()

    def client_portal(self):
        job = self.quick_job(4)
        workflow.onboard(job.pk, self.mgr.user)  # LIVE
        c = Client()
        c.post(reverse("client_login"), {"mobile": "9876500000", "password": "First-Pass-2026"})
        c.post(reverse("client_password"), {"password1": "Sunrise-Shop-91", "password2": "Sunrise-Shop-91"})
        return c, job

    def media(self, action, path, secret, secret_param="test-live-secret"):
        body = json.dumps({"action": action, "path": path, "password": secret, "protocol": "hls", "user": "viewer"})
        return Client().post(reverse("live_media_auth") + "?secret=" + secret_param, body,
                             content_type="application/json").status_code

    def notes(self, member_or_user):
        user = getattr(member_or_user, "user", member_or_user)
        return list(Notification.objects.filter(user=user).values_list("message", flat=True))


class LiveStartStopTests(LiveBase):
    def test_manager_system_admin_super_admin_start_and_stop(self):
        with now(NIGHT, 21, 0):
            mgr = self.login(self.mgr)
            page = mgr.get(reverse("erp:live"))
            self.assertContains(page, "Start live")
            self.assertContains(page, "Live stream")  # sidebar item
            r = mgr.post(reverse("erp:live_start"), {"quality": "sd"}, **FETCH)
            d = r.json()
            self.assertTrue(d["ok"])
            sess = LiveSession.objects.get()
            self.assertEqual((d["session"], d["key"], d["publish"]), (sess.pk, sess.publish_key,
                                                                       "http://127.0.0.1:8889/%s/whip" % sess.path))
            self.assertEqual(sess.ends_at, at(NEXT, 6, 30))  # stops by itself at the end of the night
            self.assertEqual(sess.started_by, self.mgr.user)
            self.assertTrue(any(n.startswith("Live stream: started by Amit Das at 9:00 PM. Clients can watch from "
                                             "10:30 PM.") for n in self.notes(self.sys)))
            self.assertTrue(any(n.startswith("Live stream: started by Amit Das") for n in self.notes(self.boss)))
            self.assertFalse([n for n in self.notes(self.mgr) if n.startswith("Live stream")])  # not their own start
            # the sidebar shows LIVE; a second start is refused
            self.assertContains(mgr.get(reverse("erp:dashboard")), "live-pill")
            sys = self.login(self.sys)
            r = sys.post(reverse("erp:live_start"), **FETCH)
            self.assertEqual(r.status_code, 400)
            self.assertIn("already live — started by Amit Das", r.json()["error"])
            st = sys.get(reverse("erp:live_status")).json()
            self.assertEqual((st["live"], st["started_by"], st["window_open"], st["opens"]), (True, "Amit Das", False,
                                                                                               "10:30 PM"))
            # the System Admin stops it (any of them can)
            r = sys.post(reverse("erp:live_stop"), follow=True)
            self.assertContains(r, "The live stream is stopped")
            sess.refresh_from_db()
            self.assertEqual((sess.is_live, sess.ended_by, sess.end_reason), (False, self.sys.user, LiveSession.BY_STAFF))
            self.assertTrue(any(n.startswith("Live stream: stopped by Suman Ray") for n in self.notes(self.mgr)))
            self.assertContains(sys.post(reverse("erp:live_stop"), follow=True), "already off")
            # nobody else may open, start or stop it
            for m in (self.hr, self.acc, self.tech, self.fme, self.obs1, self.fit):
                c = self.login(m)
                self.assertEqual(c.get(reverse("erp:live")).status_code, 403, m)
                self.assertEqual(c.post(reverse("erp:live_start")).status_code, 403, m)
                self.assertEqual(c.post(reverse("erp:live_stop")).status_code, 403, m)
                self.assertNotContains(c.get(reverse("erp:dashboard")), 'href="/erp/live/"')
            # the Super Admin: start, see it in the admin panel, stop it there
            boss = self.boss_client()
            self.assertTrue(boss.post(reverse("erp:live_start"), {"quality": "hd"}, **FETCH).json()["ok"])
            s2 = LV.current()
            self.assertEqual(s2.quality, "hd")
            ch = boss.get(reverse("admin:erp_livesession_changelist"))
            self.assertContains(ch, "On air")
            self.assertContains(ch, "Live stream page")
            self.assertEqual(boss.get(reverse("admin:erp_livesession_change", args=[s2.pk])).status_code, 200)
            boss.post(reverse("admin:erp_livesession_changelist"), {"action": "stop_now", "_selected_action": [s2.pk]})
            s2.refresh_from_db()
            self.assertFalse(s2.is_live)
            self.assertEqual(boss.get(reverse("admin:erp_liveview_changelist")).status_code, 200)
            self.assertContains(self.login(self.mgr).get(reverse("erp:live")), "Earlier streams")

    @override_settings(LIVE_ENABLED=False)
    def test_switched_off(self):
        r = self.login(self.mgr).post(reverse("erp:live_start"), **FETCH)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(LiveSession.objects.exists())


class LiveWatchTests(LiveBase):
    def test_client_watches_with_one_click_during_the_night_only(self):
        c, job = self.client_portal()
        with now(NIGHT, 21, 0):
            st = c.get(reverse("client_live_status")).json()
            self.assertEqual(st["state"], "closed")
            self.assertIn("opens tonight at 10:30 PM", st["text"])
            sess = LV.start(self.mgr.user)
            self.assertEqual(c.post(reverse("client_live_join")).status_code, 400)  # not yet: before 10:30 PM
            self.assertNotContains(c.get(reverse("client_home")), 'id="lc-watch" type="button">')
        with now(NIGHT, 22, 40):
            home = c.get(reverse("client_home")).content.decode()
            self.assertIn("Live from our control room", home)
            self.assertIn('id="lc-watch" type="button">', home)  # the button is shown (not hidden)
            self.assertEqual(c.get(reverse("client_live_status")).json()["state"], "live")
            d = c.post(reverse("client_live_join")).json()
            self.assertTrue(d["ok"])
            self.assertEqual(d["url"], "http://127.0.0.1:8888/%s/index.m3u8" % sess.path)
            self.assertEqual(d["until"], "6:30 AM")
            token = d["token"]
            view = LiveView.objects.get()
            self.assertEqual((view.account.mobile, view.joins), ("9876500000", 1))
            # MediaMTX asks: the pass may watch this stream; the key may send it; nothing else
            self.assertEqual(self.media("read", sess.path, token), 200)
            self.assertEqual(self.media("read", sess.path, "made-up"), 401)
            self.assertEqual(self.media("read", "rdg-other", token), 401)
            self.assertEqual(self.media("publish", sess.path, token), 401)
            self.assertEqual(self.media("publish", sess.path, sess.publish_key), 200)
            self.assertEqual(self.media("read", sess.path, token, secret_param="wrong"), 403)
            self.assertEqual(self.media("playback", sess.path, token), 401)
            # the staff page lists the client
            self.assertContains(self.login(self.mgr).get(reverse("erp:live")), "Client 4 (9876500000)")
        with now(NIGHT, 22, 40) as t:
            t.return_value = at(NIGHT, 22, 40) + datetime.timedelta(seconds=30)
            self.assertEqual(c.post(reverse("client_live_ping"), {"token": token}).json(), {"ok": True, "live": True})
            view.refresh_from_db()
            self.assertEqual(view.watched_seconds, 30)
            self.assertEqual(LV.staff_status()["watching_now"], 1)
        # a pass that stops reporting in stops working (a copied link is useless)
        cache.clear()
        with now(NIGHT, 22, 50):
            self.assertEqual(self.media("read", sess.path, token), 401)
            d = c.post(reverse("client_live_join"), {"token": token}).json()  # the player reconnects: new pass
            self.assertNotEqual(d["token"], token)
            self.assertEqual(self.media("read", sess.path, d["token"]), 200)
            self.assertEqual((LiveView.objects.count(), LiveView.objects.get().joins), (1, 2))
            # the same client on a second device: its own pass, and the first one keeps working
            phone = c.post(reverse("client_live_join")).json()
            self.assertEqual(LiveView.objects.count(), 2)
            self.assertEqual(self.media("read", sess.path, phone["token"]), 200)
            self.assertTrue(c.post(reverse("client_live_ping"), {"token": d["token"]}).json()["live"])
            self.assertEqual(LV.staff_status()["watching_now"], 1)  # one client, two devices
            self.assertEqual(len(LV.viewers(sess)), 1)
            self.assertEqual(LV.viewers(sess)[0]["devices"], 2)
            # a blocked client stops at once
            acc = ClientAccount.objects.get(mobile="9876500000")
            logins.block(acc, "test")
            self.assertEqual(self.media("read", sess.path, d["token"]), 401)
            logins.unblock(acc)
        # 6:30 AM: it stops by itself; everyone who runs it is told
        c2 = Client()
        c2.post(reverse("client_login"), {"mobile": "9876500000", "password": "Sunrise-Shop-91"})
        with now(NEXT, 6, 31):
            self.assertEqual(LV.auto_stop(), 1)
            sess.refresh_from_db()
            self.assertEqual((sess.is_live, sess.end_reason), (False, LiveSession.BY_AUTO))
            for m in (self.mgr, self.sys, self.boss):
                self.assertTrue(any(n.startswith("Live stream: stopped automatically at 6:31 AM") and "1 client watched"
                                    in n for n in self.notes(m)), m)
            last = LiveView.objects.order_by("-pk").first().token
            r = c2.post(reverse("client_live_ping"), {"token": last}).json()
            self.assertEqual((r["live"], r["error"]), (False, "The live stream has ended."))
            self.assertEqual(self.media("read", sess.path, last), 401)
            self.assertEqual(self.media("publish", sess.path, sess.publish_key), 401)
            self.assertEqual(c2.get(reverse("client_live_status")).json()["state"], "closed")

    def test_no_live_subscription_and_staff_check(self):
        self.submit_form(cams=2)  # payment still being checked: no live view yet
        c = Client()
        c.post(reverse("client_login"), {"mobile": "9876543210", "password": "First-Pass-2026"})
        c.post(reverse("client_password"), {"password1": "Sunrise-Shop-91", "password2": "Sunrise-Shop-91"})
        with now(NIGHT, 23, 0):
            sess = LV.start(self.sys.user)
            st = c.get(reverse("client_live_status")).json()
            self.assertEqual(st["state"], "not_yet")
            self.assertEqual(c.post(reverse("client_live_join")).status_code, 400)
            # staff may check the picture any time while it is on; clients' pages are not for staff
            mgr = self.login(self.mgr)
            d = mgr.post(reverse("erp:live_watch")).json()
            self.assertEqual(self.media("read", sess.path, d["token"]), 200)
            self.assertTrue(mgr.post(reverse("erp:live_watch_ping"), {"token": d["token"]}).json()["live"])
            self.assertEqual(mgr.get(reverse("client_live_status")).status_code, 302)
            self.assertEqual(self.login(self.hr).post(reverse("erp:live_watch")).status_code, 403)

    @override_settings(LIVE_ANY_TIME=True)
    def test_any_time_switch_for_testing(self):
        c, _job = self.client_portal()
        with now(NIGHT, 12, 0):
            LV.start(self.mgr.user)
            self.assertEqual(c.get(reverse("client_live_status")).json()["state"], "live")


@override_settings(ERP_ATTENDANCE_GATE=True)
class LiveGateTests(LiveBase):
    def test_start_needs_check_in_but_stop_and_check_always_work(self):
        with now(NIGHT, 11, 0):
            mgr = self.login(self.mgr)
            page = mgr.get(reverse("erp:live"))
            self.assertContains(page, "starting it needs a check-in")
            mgr.post(reverse("erp:live_start"), **FETCH)
            self.assertFalse(LiveSession.objects.exists())  # view only: nothing started
            LV.start(self.boss)
            self.assertEqual(mgr.post(reverse("erp:live_watch")).json()["ok"], True)
            r = mgr.post(reverse("erp:live_stop"), follow=True)
            self.assertContains(r, "The live stream is stopped")
            self.assertFalse(LV.current())


class LiveConfigTests(LiveBase):
    def test_writes_mediamtx_settings(self):
        out = os.path.join(tempfile.mkdtemp(), "redeye.yml")
        call_command("live_config", out=out, origin="https://www.redeyedigiguard.com", public_host="203.0.113.7")
        text = open(out, encoding="utf-8").read()
        self.assertIn("authHTTPAddress: http://127.0.0.1:8000/live/auth/?secret=test-live-secret", text)
        self.assertIn("hlsAllowOrigins: ['https://www.redeyedigiguard.com']", text)
        self.assertIn("webrtcAdditionalHosts: ['203.0.113.7']", text)
        self.assertIn("apiAddress: 127.0.0.1:9997", text)
