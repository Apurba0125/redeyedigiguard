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
from .models import ClientAccount, LiveFeed, LiveRoom, LiveSession, LiveView, Notification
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
            self.assertEqual(d["session"], sess.pk)
            feed = sess.feeds.get()  # the first room ("Control room") is opened
            self.assertEqual(feed.name, "Control room")
            room = LiveRoom.objects.get()
            d = mgr.post(reverse("erp:live_send"), {"room": room.pk}, **FETCH).json()
            feed.refresh_from_db()
            self.assertEqual((d["feed"], d["key"], d["publish"]), (feed.pk, feed.publish_key,
                                                                    "http://127.0.0.1:8889/%s/whip" % feed.path))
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
            # nobody else may open, start or stop it (unless assigned to a room: see LiveRoomTests)
            for m in (self.hr, self.acc, self.tech, self.fme, self.obs1, self.fit):
                c = self.login(m)
                self.assertEqual(c.get(reverse("erp:live")).status_code, 403, m)
                self.assertEqual(c.post(reverse("erp:live_start")).status_code, 403, m)
                self.assertEqual(c.post(reverse("erp:live_stop")).status_code, 403, m)
                self.assertEqual(c.post(reverse("erp:live_send"), {"room": 1}).status_code, 403, m)
                self.assertEqual(c.get(reverse("erp:live_rooms")).status_code, 403, m)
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
            feed = sess.feeds.get()
            path = feed.path
            self.assertEqual(d["url"], "http://127.0.0.1:8888/%s/index.m3u8" % path)
            self.assertEqual([(r["name"], r["url"]) for r in d["rooms"]], [("Control room", d["url"])])
            self.assertEqual(d["until"], "6:30 AM")
            token = d["token"]
            view = LiveView.objects.get()
            self.assertEqual((view.account.mobile, view.joins), ("9876500000", 1))
            # MediaMTX asks: the pass may watch this room; the room's key may send it; nothing else
            self.assertEqual(self.media("read", path, token), 200)
            self.assertEqual(self.media("read", path, "made-up"), 401)
            self.assertEqual(self.media("read", "rdg-other", token), 401)
            self.assertEqual(self.media("read", sess.path, token), 401)   # the stream itself carries no picture
            self.assertEqual(self.media("publish", path, token), 401)
            self.assertEqual(self.media("publish", path, feed.publish_key), 200)
            self.assertEqual(self.media("read", path, token, secret_param="wrong"), 403)
            self.assertEqual(self.media("playback", path, token), 401)
            # the staff page lists the client
            self.assertContains(self.login(self.mgr).get(reverse("erp:live")), "Client 4 (9876500000)")
        with now(NIGHT, 22, 40) as t:
            t.return_value = at(NIGHT, 22, 40) + datetime.timedelta(seconds=30)
            r = c.post(reverse("client_live_ping"), {"token": token, "room": feed.pk}).json()
            self.assertEqual((r["ok"], r["live"], [x["name"] for x in r["rooms"]]), (True, True, ["Control room"]))
            view.refresh_from_db()
            self.assertEqual((view.watched_seconds, view.feed), (30, feed))
            self.assertEqual(LV.staff_status()["watching_now"], 1)
        # a pass that stops reporting in stops working (a copied link is useless)
        cache.clear()
        with now(NIGHT, 22, 50):
            self.assertEqual(self.media("read", path, token), 401)
            d = c.post(reverse("client_live_join"), {"token": token}).json()  # the player reconnects: new pass
            self.assertNotEqual(d["token"], token)
            self.assertEqual(self.media("read", path, d["token"]), 200)
            self.assertEqual((LiveView.objects.count(), LiveView.objects.get().joins), (1, 2))
            # the same client on a second device: its own pass, and the first one keeps working
            phone = c.post(reverse("client_live_join")).json()
            self.assertEqual(LiveView.objects.count(), 2)
            self.assertEqual(self.media("read", path, phone["token"]), 200)
            self.assertTrue(c.post(reverse("client_live_ping"), {"token": d["token"]}).json()["live"])
            self.assertEqual(LV.staff_status()["watching_now"], 1)  # one client, two devices
            self.assertEqual(len(LV.viewers(sess)), 1)
            self.assertEqual(LV.viewers(sess)[0]["devices"], 2)
            # a blocked client stops at once
            acc = ClientAccount.objects.get(mobile="9876500000")
            logins.block(acc, "test")
            self.assertEqual(self.media("read", path, d["token"]), 401)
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
            self.assertEqual(self.media("read", path, last), 401)
            self.assertEqual(self.media("publish", path, feed.publish_key), 401)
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
            self.assertEqual(self.media("read", sess.feeds.get().path, d["token"]), 200)
            self.assertTrue(mgr.post(reverse("erp:live_watch_ping"), {"token": d["token"]}).json()["live"])
            self.assertEqual(mgr.get(reverse("client_live_status")).status_code, 302)
            self.assertEqual(self.login(self.hr).post(reverse("erp:live_watch")).status_code, 403)
            # this browser is signed in to the client portal: the staff portal explains it and offers the staff login
            r = c.get(reverse("erp:live"), follow=True)
            self.assertEqual(r.redirect_chain[-1][0], "/erp/login/?other=1&next=%2Ferp%2Flive%2F")
            self.assertContains(r, "This browser is signed in to the <b>client portal</b>")
            self.assertEqual(c.post(reverse("erp:live_stop")).status_code, 403)
            r = self.login(self.hr).get(reverse("erp:live"))
            self.assertContains(r, "You cannot open this page", status_code=403)  # a friendly page, not a bare 403

    @override_settings(LIVE_ANY_TIME=True)
    def test_any_time_switch_for_testing(self):
        c, _job = self.client_portal()
        with now(NIGHT, 12, 0):
            LV.start(self.mgr.user)
            self.assertEqual(c.get(reverse("client_live_status")).json()["state"], "live")


class LiveRoomTests(LiveBase):
    """Several rooms send at the same time, each from its own device and its own staff; clients switch rooms."""

    def rooms(self):
        mgr = self.login(self.mgr)
        r = mgr.post(reverse("erp:live_rooms"), {"name": "Room 2", "order": 2, "active": "on",
                                                 "senders": [self.obs1.user.pk]}, follow=True)
        self.assertContains(r, "Room “Room 2” saved")
        a = LiveRoom.objects.get(name="Control room")
        mgr.post(reverse("erp:live_room_edit", args=[a.pk]), {"name": "Room 1", "order": 1, "active": "on",
                                                               "senders": [self.tech.user.pk]})
        a.refresh_from_db()
        self.assertEqual((a.name, list(a.senders.all())), ("Room 1", [self.tech.user]))
        return a, LiveRoom.objects.get(name="Room 2")

    def test_rooms_send_together_and_clients_switch(self):
        a, b = self.rooms()
        c, _job = self.client_portal()
        with now(NIGHT, 22, 40):
            obs, tech, hr = self.login(self.obs1), self.login(self.tech), self.login(self.hr)
            # assigned staff see the page (and the sidebar item), but cannot start, stop or manage rooms
            page = obs.get(reverse("erp:live"))
            self.assertContains(page, "Send from this device")
            self.assertContains(page, '<option value="%d">Room 2</option>' % b.pk)
            self.assertNotContains(page, '<option value="%d">' % a.pk)
            self.assertNotContains(page, 'id="live-start"')
            self.assertContains(obs.get(reverse("erp:dashboard")), 'href="/erp/live/"')
            self.assertEqual(obs.post(reverse("erp:live_start")).status_code, 403)
            self.assertEqual(obs.post(reverse("erp:live_stop")).status_code, 403)
            self.assertEqual(obs.get(reverse("erp:live_rooms")).status_code, 403)
            self.assertEqual(obs.post(reverse("erp:live_watch")).status_code, 403)
            self.assertEqual(hr.get(reverse("erp:live")).status_code, 403)
            # before the start: nothing to send
            r = obs.post(reverse("erp:live_send"), {"room": b.pk}, **FETCH)
            self.assertEqual(r.status_code, 400)
            self.assertIn("The live stream is off", r.json()["error"])
            sess = LV.start(self.mgr.user)
            self.assertTrue(any("press “Send from this device” for Room 2" in n for n in self.notes(self.obs1)))
            self.assertTrue(any("for Room 1" in n for n in self.notes(self.tech)))
            # each sends only their own room; both at the same time, each with its own key
            self.assertEqual(obs.post(reverse("erp:live_send"), {"room": a.pk}, **FETCH).status_code, 400)
            d2 = obs.post(reverse("erp:live_send"), {"room": b.pk}, **FETCH).json()
            d1 = tech.post(reverse("erp:live_send"), {"room": a.pk}, **FETCH).json()
            f1, f2 = LiveFeed.objects.get(pk=d1["feed"]), LiveFeed.objects.get(pk=d2["feed"])
            self.assertEqual((f1.room, f2.room, f1.sender, f2.sender), (a, b, self.tech.user, self.obs1.user))
            self.assertNotEqual(f1.path, f2.path)
            self.assertEqual(self.media("publish", f1.path, d1["key"]), 200)
            self.assertEqual(self.media("publish", f2.path, d2["key"]), 200)
            self.assertEqual(self.media("publish", f1.path, d2["key"]), 401)  # a key works for its own room only
            st = obs.get(reverse("erp:live_status")).json()
            self.assertEqual([(x["name"], x["sending"], x["sender"], x["mine"]) for x in st["rooms"]],
                             [("Room 1", True, self.tech.full_name, False), ("Room 2", True, self.obs1.full_name, True)])
            # the client: one pass for every room, switching between them
            d = c.post(reverse("client_live_join")).json()
            self.assertEqual([(x["name"], x["on"]) for x in d["rooms"]], [("Room 1", True), ("Room 2", True)])
            self.assertIn("Watch our 2 rooms live", c.get(reverse("client_live_status")).json()["text"])
            self.assertEqual(self.media("read", f1.path, d["token"]), 200)
            self.assertEqual(self.media("read", f2.path, d["token"]), 200)
            c.post(reverse("client_live_ping"), {"token": d["token"], "room": f2.pk})
            st = self.login(self.mgr).get(reverse("erp:live_status")).json()
            self.assertEqual([x["watching"] for x in st["rooms"]], [0, 1])
            self.assertContains(self.login(self.mgr).get(reverse("erp:live")), "Room 2")
            # another device of the same room takes over: the first device's key stops working
            d2b = obs.post(reverse("erp:live_send"), {"room": b.pk}, **FETCH).json()
            self.assertNotEqual(d2b["key"], d2["key"])
            cache.clear()
            self.assertEqual(self.media("publish", f2.path, d2["key"]), 401)
            self.assertEqual(self.media("publish", f2.path, d2b["key"]), 200)
            # the Manager stops one room: clients no longer see it, the other room carries on
            mgr = self.login(self.mgr)
            r = mgr.post(reverse("erp:live_room_stop"), {"feed": f2.pk}, **FETCH).json()
            self.assertTrue(r["ok"])
            self.assertEqual(self.media("read", f2.path, d["token"]), 401)
            self.assertEqual(self.media("publish", f2.path, d2b["key"]), 401)
            self.assertEqual(self.media("read", f1.path, d["token"]), 200)
            self.assertEqual([x["name"] for x in c.post(reverse("client_live_join"), {"token": d["token"]}).json()["rooms"]],
                             ["Room 1"])
            self.assertTrue(any(n.startswith("Live stream: Room 2 was stopped by Amit Das") for n in self.notes(self.obs1)))
            r = obs.post(reverse("erp:live_send"), {"room": b.pk}, **FETCH)
            self.assertIn("Ask the Manager to turn it back on", r.json()["error"])
            self.assertEqual(obs.post(reverse("erp:live_room_stop"), {"feed": f1.pk}, **FETCH).status_code, 403)
            # ... and turns it back on
            self.assertTrue(mgr.post(reverse("erp:live_room_on"), {"feed": f2.pk}, **FETCH).json()["ok"])
            self.assertTrue(obs.post(reverse("erp:live_send"), {"room": b.pk}, **FETCH).json()["ok"])
            # stop sending from the device (the room stays on for later)
            r = tech.post(reverse("erp:live_send_stop"), {"feed": f1.pk}, **FETCH).json()
            self.assertTrue(r["ok"])
            f1.refresh_from_db()
            self.assertIsNone(f1.sending_since)
            self.assertEqual(obs.post(reverse("erp:live_send_stop"), {"feed": f1.pk}, **FETCH).status_code, 400)
            # a room switched off disappears from the stream at once
            b.active = False
            b.save()
            LV.forget_passes()
            self.assertEqual([x["name"] for x in LV.watch_rooms(sess)], ["Room 1"])
            self.assertEqual(self.media("publish", f2.path, LiveFeed.objects.get(pk=f2.pk).publish_key), 401)
            self.assertEqual(obs.get(reverse("erp:live")).status_code, 403)  # no room left for them
            # a room added while the stream is on joins it
            LiveRoom.objects.create(name="Room 3", order=3)
            self.assertEqual([x["name"] for x in LV.watch_rooms(sess)], ["Room 1", "Room 3"])
            # the Super Admin sees rooms in the admin panel; stopping the stream ends every room
            boss = self.boss_client()
            self.assertContains(boss.get(reverse("admin:erp_liveroom_changelist")), "Room 3")
            self.assertContains(boss.get(reverse("admin:erp_livesession_change", args=[sess.pk])), "Room 1")
            LV.stop(sess, self.mgr.user)
            self.assertEqual(self.media("read", f1.path, d["token"]), 401)

    def test_picture_lost_alert_names_the_room(self):
        a, b = self.rooms()
        with now(NIGHT, 23, 0):
            sess = LV.start(self.mgr.user)
            f2 = LV.send(self.obs1.user, b)
            f1 = LV.send(self.tech.user, a)
        ready = {"reachable": True, "ready": {f1.path: True}}
        with override_settings(LIVE_API_URL="http://127.0.0.1:9"), \
                mock.patch("erp.live.media_states", return_value=ready), now(NIGHT, 23, 4):
            self.assertEqual(LV.auto_stop(), 1)
            self.assertTrue(any(n.startswith("Live stream: no picture from Room 2 since 11:00 PM")
                                for n in self.notes(self.obs1)))
            self.assertTrue(any("no picture from Room 2" in n for n in self.notes(self.mgr)))
            self.assertFalse(any("no picture from" in n for n in self.notes(self.tech)))
            self.assertEqual(LV.auto_stop(), 0)  # told once
            f1.refresh_from_db()
            self.assertIsNotNone(f1.picture_at)
            self.assertTrue(sess.feeds.filter(pk=f2.pk).exists())


@override_settings(ERP_ATTENDANCE_GATE=True)
class LiveGateTests(LiveBase):
    def test_start_needs_check_in_but_stop_and_check_always_work(self):
        with now(NIGHT, 11, 0):
            mgr = self.login(self.mgr)
            page = mgr.get(reverse("erp:live"))
            self.assertContains(page, "starting it or sending a picture needs a check-in")
            mgr.post(reverse("erp:live_start"), **FETCH)
            self.assertFalse(LiveSession.objects.exists())  # view only: nothing started
            LV.start(self.boss)
            self.assertEqual(mgr.post(reverse("erp:live_watch")).json()["ok"], True)
            r = mgr.post(reverse("erp:live_stop"), follow=True)
            self.assertContains(r, "The live stream is stopped")
            self.assertFalse(LV.current())

    def test_room_staff_send_needs_check_in_but_stop_sending_always_works(self):
        room = LiveRoom.objects.get()
        room.senders.add(self.obs1.user)
        with now(NIGHT, 11, 0):
            LV.start(self.boss)
            obs = self.login(self.obs1)
            self.assertContains(obs.get(reverse("erp:live")), "sending your room's picture needs a check-in")
            obs.post(reverse("erp:live_send"), {"room": room.pk}, **FETCH)
            self.assertIsNone(LV.current().feeds.get().sending_since)  # view only: nothing sent
            feed = LV.send(self.obs1.user, room)
            r = obs.post(reverse("erp:live_send_stop"), {"feed": feed.pk}, **FETCH)
            self.assertTrue(r.json()["ok"])
            feed.refresh_from_db()
            self.assertIsNone(feed.sending_since)
            r = self.login(self.mgr).post(reverse("erp:live_room_stop"), {"feed": feed.pk}, **FETCH)
            self.assertTrue(r.json()["ok"])


class LiveConfigTests(LiveBase):
    def test_writes_mediamtx_settings(self):
        out = os.path.join(tempfile.mkdtemp(), "redeye.yml")
        call_command("live_config", out=out, origin="https://www.redeyedigiguard.com", public_host="203.0.113.7")
        text = open(out, encoding="utf-8").read()
        self.assertIn("authHTTPAddress: http://127.0.0.1:8000/live/auth/?secret=test-live-secret", text)
        self.assertIn("hlsAllowOrigins: ['https://www.redeyedigiguard.com']", text)
        self.assertIn("webrtcAdditionalHosts: ['203.0.113.7']", text)
        self.assertIn("apiAddress: 127.0.0.1:9997", text)
