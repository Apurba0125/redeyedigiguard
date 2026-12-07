import datetime
import io
import re
import shutil
import tempfile
import uuid

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from website.models import Employee
from website.views import build_site_data

from .models import FieldVisit, Role, StaffMember, normalize_mobile
from .services import create_staff

TMP = tempfile.mkdtemp(prefix="erp-tests-")
CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "erp-tests"}}


def jpeg(size=(2400, 1800), color=(30, 90, 160)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return SimpleUploadedFile("shop.jpg", buf.getvalue(), content_type="image/jpeg")


# ERP_DEFAULT_PASSWORD: the default first password of new and reset logins (emailed; must be changed)
@override_settings(PRIVATE_MEDIA_ROOT=TMP, CACHES=CACHE, ERP_DEFAULT_PASSWORD="First-Pass-2026", ERP_DAILY_VISIT_TARGET=6,
                   ERP_ATTENDANCE_GATE=False,  # the check-in gate is tested in tests_attendance.py
                   ERP_AUTO_ALERTS=False,  # the automatic alerts are tested in tests_alerts.py
                   LIVE_API_URL="", LIVE_ANY_TIME=False, LIVE_ENABLED=True,  # no streaming server in tests
                   LIVE_AUTH_SECRET="test-live-secret")
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.boss = U.objects.create_superuser("boss", "boss@example.com", "Boss-pass-2026!")
        self.role = {r.code: r for r in Role.objects.all()}
        self.hr = create_staff(full_name="Riya Sen", mobile="9830000001", role=self.role["HR"], created_by=self.boss)
        self.mgr = create_staff(full_name="Amit Das", mobile="9830000002", role=self.role["MGR"], created_by=self.boss)
        self.fme = create_staff(full_name="Priya Roy", mobile="9830000003", role=self.role["FME"], created_by=self.hr.user)
        self.fme2 = create_staff(full_name="Sayan Paul", mobile="9830000004", role=self.role["FME"])
        for m in (self.hr, self.mgr, self.fme, self.fme2):
            self._set_own_password(m)

    def _set_own_password(self, m, pw="Strong-pass-77"):
        m.user.set_password(pw)
        m.user.save()
        StaffMember.objects.filter(pk=m.pk).update(must_change_password=False)
        m.refresh_from_db()

    def login(self, member, pw="Strong-pass-77"):
        c = Client()
        r = c.post(reverse("erp:login"), {"mobile": member.mobile, "password": pw})
        self.assertEqual(r.status_code, 302, r.content[:400])
        return c

    def boss_client(self):
        c = Client()
        c.force_login(self.boss)
        return c

    def visit_post(self, c, **over):
        data = {"owner_name": "Mr. Sen", "property_type": "Retail Shop", "remarks": "Interested, call back Monday",
                "latitude": "22.572600", "longitude": "88.363900", "accuracy": "15",
                "address": "College Street, Kolkata", "token": str(uuid.uuid4()), "photo": jpeg()}
        data.update(over)
        if data.get("photo") is None:
            data.pop("photo")
        return c.post(reverse("erp:visit_new"), data)


class RoleAndCodeTests(Base):
    def test_seeded_roles(self):
        self.assertEqual(sorted(self.role), sorted(["HR", "MGR", "ACC", "TECH", "SYS", "OBS", "FIT", "FME"]))
        self.assertEqual(self.role["FME"].capabilities, ["submit_visit"])
        self.assertTrue(self.role["FME"].hr_can_assign)
        self.assertFalse(self.role["HR"].hr_can_assign)
        self.assertFalse(self.role["MGR"].hr_can_assign)

    def test_codes_carry_the_role_and_never_repeat(self):
        self.assertRegex(self.fme.code, r"^REDG-FME-PRIYA-\d{3}$")
        self.assertRegex(self.hr.code, r"^REDG-HR-RIYA-\d{3}$")
        numbers = [m.number for m in StaffMember.objects.all()]
        self.assertEqual(len(numbers), len(set(numbers)))
        # shared with HR employee codes: an employee created now gets the next number
        emp = Employee.objects.create(first_name="Rakesh", last_name="Kar", mobile="9830099999", email="r@example.com")
        self.assertGreater(emp.number, max(numbers))
        later = create_staff(full_name="Tina Ghosh", mobile="9830000009", role=self.role["FME"])
        self.assertGreater(later.number, emp.number)

    def test_mobile_rules(self):
        self.assertEqual(normalize_mobile("+91 98300-12345"), "9830012345")
        self.assertEqual(normalize_mobile("09830012345"), "9830012345")
        self.assertEqual(normalize_mobile("12345"), "")
        self.assertEqual(normalize_mobile("5830012345"), "")
        with self.assertRaises(ValidationError):
            create_staff(full_name="Dup", mobile="98300 00003", role=self.role["FME"])  # same as Priya
        with self.assertRaises(ValidationError):
            create_staff(full_name="Bad", mobile="12345", role=self.role["FME"])

    def test_role_validation(self):
        r = Role(name="Watcher", code="wat", capabilities=["view_all_visits"], hr_can_assign=True)
        with self.assertRaises(ValidationError):  # HR may not hand out management capabilities
            r.full_clean()
        r = Role(name="Watcher", code="W1", capabilities=[])
        with self.assertRaises(ValidationError):
            r.full_clean()
        r = Role(name="Watcher", code="wat", capabilities=["nope"])
        with self.assertRaises(ValidationError):
            r.full_clean()
        fme = self.role["FME"]
        fme.code = "FMX"
        with self.assertRaises(ValidationError):  # codes are frozen
            fme.full_clean()

    def test_fme_codes_reach_subscription_form(self):
        codes = build_site_data()["executives"]
        self.assertIn(self.fme.code, codes)
        self.assertNotIn(self.hr.code, codes)  # only roles that do field sales
        self.fme.user.is_active = False
        self.fme.user.save()
        cache.clear()
        self.assertNotIn(self.fme.code, build_site_data()["executives"])


class LoginTests(Base):
    def test_first_login_with_default_password_forces_a_new_password(self):
        new = create_staff(full_name="Nina Bose", mobile="9830000011", role=self.role["FME"])
        first = new.first_password
        self.assertEqual(first, "First-Pass-2026")
        c = Client()
        r = c.post(reverse("erp:login"), {"mobile": "98300 00011", "password": first})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        for url in (reverse("erp:dashboard"), reverse("erp:visit_new"), reverse("erp:my_visits")):
            self.assertRedirects(c.get(url), reverse("erp:password"), fetch_redirect_response=False)
        page = c.get(reverse("erp:password"))
        self.assertContains(page, "Set your own password")
        # cannot keep the default one, must match, must pass the validators
        self.assertContains(c.post(reverse("erp:password"), {"password1": first, "password2": first}),
                            "not the default first password")
        self.assertContains(c.post(reverse("erp:password"), {"password1": "Abc-12345-x", "password2": "Abc-12345-y"}),
                            "do not match")
        self.assertContains(c.post(reverse("erp:password"), {"password1": "12345678", "password2": "12345678"}),
                            "numeric")
        r = c.post(reverse("erp:password"), {"password1": "Nina-Field-2026", "password2": "Nina-Field-2026"})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        new.refresh_from_db()
        self.assertFalse(new.must_change_password)
        self.assertEqual(c.get(reverse("erp:dashboard")).status_code, 200)  # still logged in
        # the default password no longer works for them, the new one does
        self.assertEqual(Client().post(reverse("erp:login"), {"mobile": new.mobile, "password": first}).status_code, 200)
        self.login(new, "Nina-Field-2026")

    @override_settings(ERP_DEFAULT_PASSWORD="")
    def test_without_a_default_each_login_gets_a_one_time_password(self):
        a = create_staff(full_name="Neel Bose", mobile="9830000012", role=self.role["FME"])
        b = create_staff(full_name="Rina Bose", mobile="9830000013", role=self.role["FME"])
        self.assertRegex(a.first_password, r"^Rd-[A-Za-z0-9]{4}-[A-Za-z0-9]{4}-[A-Za-z0-9]{4}$")
        self.assertNotEqual(a.first_password, b.first_password)

    def test_wrong_password_and_lockout(self):
        c = Client()
        for _ in range(5):
            r = c.post(reverse("erp:login"), {"mobile": self.fme.mobile, "password": "wrong"})
            self.assertContains(r, "Mobile number or password is wrong")
        r = c.post(reverse("erp:login"), {"mobile": self.fme.mobile, "password": "Strong-pass-77"})
        self.assertContains(r, "Too many wrong attempts")
        cache.clear()
        self.login(self.fme)

    def test_unknown_number_and_deactivated_login(self):
        r = Client().post(reverse("erp:login"), {"mobile": "9999999999", "password": "x"})
        self.assertContains(r, "Mobile number or password is wrong")
        self.fme.user.is_active = False
        self.fme.user.save()
        r = Client().post(reverse("erp:login"), {"mobile": self.fme.mobile, "password": "Strong-pass-77"})
        self.assertContains(r, "Mobile number or password is wrong")

    def test_super_admin_can_log_in_with_username(self):
        c = Client()
        r = c.post(reverse("erp:login"), {"mobile": "boss", "password": "Boss-pass-2026!"})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        page = c.get(reverse("erp:dashboard"))
        self.assertContains(page, "Super Admin")
        self.assertContains(page, "Roles")

    def test_open_redirect_blocked_and_logout_needs_post(self):
        c = Client()
        r = c.post(reverse("erp:login") + "?next=https://evil.example.com/",
                   {"mobile": self.fme.mobile, "password": "Strong-pass-77", "next": "https://evil.example.com/"})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        self.assertEqual(c.get(reverse("erp:logout")).status_code, 405)
        c.post(reverse("erp:logout"))
        self.assertEqual(c.get(reverse("erp:dashboard")).status_code, 302)

    def test_field_staff_cannot_open_django_admin(self):
        c = self.login(self.fme)
        self.assertEqual(c.get("/admin/").status_code, 302)  # not admin staff: sent to the admin login
        self.assertFalse(self.fme.user.is_staff)

    def test_hr_opens_only_the_hr_section_of_the_admin_panel(self):
        self.hr.user.refresh_from_db()
        self.assertTrue(self.hr.user.is_staff)
        self.assertFalse(self.hr.user.is_superuser)
        c = self.login(self.hr)
        index = c.get("/admin/").content.decode()
        self.assertIn("HR Section", index)
        for hidden in ("Subscriptions", "Enquiries", "Site settings", "Staff logins", "Users"):
            self.assertNotIn(hidden, index, hidden)
        self.assertEqual(c.get(reverse("admin:website_employee_changelist")).status_code, 200)
        self.assertEqual(c.get(reverse("admin:website_employee_add")).status_code, 200)
        self.assertEqual(c.get(reverse("admin:website_subscription_changelist")).status_code, 403)
        self.assertEqual(c.get(reverse("admin:erp_staffmember_changelist")).status_code, 403)
        self.assertIn("HR Section", c.get(reverse("erp:dashboard")).content.decode())
        # admin-panel login with the mobile number works too
        c2 = Client()
        self.assertTrue(c2.login(username=self.hr.mobile, password="Strong-pass-77"))
        # losing the role capability or being deactivated removes admin access at once
        role = self.role["HR"]
        role.capabilities = [x for x in role.capabilities if x != "manage_hr_records"]
        role.save()
        self.hr.user.refresh_from_db()
        self.assertFalse(self.hr.user.is_staff)
        role.capabilities.append("manage_hr_records")
        role.save()
        self.hr.user.refresh_from_db()
        self.assertTrue(self.hr.user.is_staff)
        self.hr.user.is_active = False
        self.hr.user.save()
        self.hr.user.refresh_from_db()
        self.assertFalse(self.hr.user.is_staff)

    def test_new_hr_login_must_change_password_before_admin(self):
        new = create_staff(full_name="Hema Pal", mobile="9830000071", role=self.role["HR"])
        c = Client()
        c.post(reverse("erp:login"), {"mobile": new.mobile, "password": new.first_password})
        self.assertRedirects(c.get("/admin/"), reverse("erp:password"), fetch_redirect_response=False)


class PasswordEyeTests(TestCase):
    def test_every_login_page_has_the_show_password_button(self):
        for url in (reverse("erp:login"), reverse("client_login"), "/admin/login/"):
            page = self.client.get(url)
            self.assertContains(page, 'type="password"', msg_prefix=url)
            self.assertContains(page, "erp/password_eye.js", msg_prefix=url)


class VisitTests(Base):
    def test_fme_submits_visit_with_server_time(self):
        c = self.login(self.fme)
        before = timezone.now()
        r = self.visit_post(c, visited_at="2001-01-01T00:00", latitude="22.572600")
        self.assertEqual(r.status_code, 302, r.content[:500])
        v = FieldVisit.objects.get()
        self.assertEqual(v.executive, self.fme)
        self.assertGreaterEqual(v.visited_at, before)  # phone value ignored
        self.assertEqual(v.owner_name, "Mr. Sen")
        self.assertEqual(str(v.latitude), "22.572600")
        self.assertEqual(v.accuracy_m, 15)
        with v.photo.open("rb") as fh, Image.open(fh) as img:  # shrunk, JPEG
            self.assertEqual(img.format, "JPEG")
            self.assertLessEqual(max(img.size), 1600)
        page = c.get(r["Location"])
        self.assertContains(page, "Visit saved")
        self.assertContains(page, "1 / 6")

    def test_same_form_sent_twice_saves_once(self):
        c = self.login(self.fme)
        token = str(uuid.uuid4())
        self.visit_post(c, token=token)
        r = self.visit_post(c, token=token)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(FieldVisit.objects.count(), 1)

    def test_required_photo_location_and_fields(self):
        c = self.login(self.fme)
        self.assertContains(self.visit_post(c, photo=None), "Take a photo")
        self.assertContains(self.visit_post(c, latitude="", longitude=""), "Location not found yet")
        self.assertContains(self.visit_post(c, latitude="0", longitude="0"), "could not be read")
        self.assertContains(self.visit_post(c, latitude="95", longitude="88"), "less than or equal to 90")
        self.assertEqual(self.visit_post(c, owner_name="").status_code, 200)
        self.assertEqual(self.visit_post(c, property_type="Spaceship").status_code, 200)
        fake = SimpleUploadedFile("shop.jpg", b"not an image at all", content_type="image/jpeg")
        self.assertContains(self.visit_post(c, photo=fake), "not a readable photo")
        self.assertEqual(FieldVisit.objects.count(), 0)

    def test_six_visits_target_on_dashboard(self):
        c = self.login(self.fme)
        for _ in range(6):
            self.assertEqual(self.visit_post(c).status_code, 302)
        page = c.get(reverse("erp:dashboard"))
        self.assertContains(page, "6 / 6")
        self.assertContains(page, "Target reached")

    def test_who_sees_which_visits(self):
        c1 = self.login(self.fme)
        self.visit_post(c1, owner_name="Priya shop")
        c2 = self.login(self.fme2)
        self.visit_post(c2, owner_name="Sayan shop")
        v1 = FieldVisit.objects.get(owner_name="Priya shop")
        v2 = FieldVisit.objects.get(owner_name="Sayan shop")
        # FME: only own visits
        mine = c1.get(reverse("erp:my_visits"))
        self.assertContains(mine, "Priya shop")
        self.assertNotContains(mine, "Sayan shop")
        self.assertEqual(c1.get(reverse("erp:visits")).status_code, 403)
        self.assertEqual(c1.get(reverse("erp:visit_detail", args=[v2.pk])).status_code, 404)
        self.assertEqual(c1.get(reverse("erp:visit_photo", args=[v2.pk])).status_code, 404)
        self.assertEqual(c1.get(reverse("erp:visit_photo", args=[v1.pk])).status_code, 200)
        # Manager and Super Admin: everyone, top to bottom
        for c in (self.login(self.mgr), self.boss_client()):
            allv = c.get(reverse("erp:visits"))
            self.assertContains(allv, "Priya shop")
            self.assertContains(allv, "Sayan shop")
            self.assertEqual(c.get(reverse("erp:visit_photo", args=[v2.pk]))["Content-Type"], "image/jpeg")
            only = c.get(reverse("erp:visits") + "?exec=%d" % self.fme.pk)
            self.assertContains(only, "Priya shop")
            self.assertNotContains(only, "Sayan shop")
            csv = c.get(reverse("erp:visits") + "?export=csv")
            self.assertIn("Priya shop", csv.content.decode("utf-8-sig"))
        dash = self.login(self.mgr).get(reverse("erp:dashboard"))
        self.assertContains(dash, "Field Marketing today")
        self.assertContains(dash, self.fme.code)
        # HR does not see visits
        self.assertEqual(self.login(self.hr).get(reverse("erp:visits")).status_code, 403)
        # anonymous: login page, never the photo
        self.assertEqual(Client().get(reverse("erp:visit_photo", args=[v1.pk])).status_code, 302)

    def test_date_filter_and_lockout_ignores_number_format(self):
        c = self.login(self.fme)
        self.visit_post(c, owner_name="Today shop")
        mgr = self.login(self.mgr)
        today = timezone.localdate().isoformat()
        self.assertContains(mgr.get(reverse("erp:visits") + "?from=%s&to=%s" % (today, today)), "Today shop")
        old = (timezone.localdate() - datetime.timedelta(days=3)).isoformat()
        self.assertNotContains(mgr.get(reverse("erp:visits") + "?from=%s&to=%s" % (old, old)), "Today shop")
        bad = Client()
        for fmt in ("9830000004", "98300 00004", "+91 98300 00004", "098300-00004", "9830000004"):
            bad.post(reverse("erp:login"), {"mobile": fmt, "password": "wrong"})
        self.assertContains(bad.post(reverse("erp:login"), {"mobile": "9830000004", "password": "Strong-pass-77"}),
                            "Too many wrong attempts")

    def test_bad_filters_do_not_crash(self):
        c = self.login(self.mgr)
        self.assertEqual(c.get(reverse("erp:visits") + "?from=2026-99-99&to=x&exec=abc&page=999").status_code, 200)


class StaffManagementTests(Base):
    def test_hr_creates_fme_with_code_and_emailed_default_password(self):
        c = self.login(self.hr)
        r = c.post(reverse("erp:staff_new"), {"full_name": "Kunal Mitra", "mobile": "+91 98300 00021",
                                              "email": "kunal@example.com", "role": self.role["FME"].pk})
        self.assertEqual(r.status_code, 302, r.content[:500])
        m = StaffMember.objects.get(mobile="9830000021")
        self.assertRegex(m.code, r"^REDG-FME-KUNAL-\d{3}$")
        self.assertTrue(m.must_change_password)
        page = c.get(r["Location"]).content.decode()
        self.assertIn("First password: the default password", page)
        self.assertIn("emailed to kunal@example.com", page)
        self.assertNotIn("First-Pass-2026", page)  # never on screen
        self.assertTrue(m.user.check_password("First-Pass-2026"))
        msg = mail.outbox[-1]
        self.assertEqual(msg.to, ["kunal@example.com"])
        self.assertIn("User ID: 9830000021", msg.body)
        self.assertIn("Password: First-Pass-2026", msg.body)
        from .models import EmailLog
        self.assertNotIn("First-Pass-2026", EmailLog.objects.latest("pk").body_text)  # the log never keeps it
        self.assertFalse(m.user.is_staff)
        self.assertEqual(m.created_by, self.hr.user)

    def test_hr_cannot_create_or_touch_powerful_roles(self):
        c = self.login(self.hr)
        page = c.get(reverse("erp:staff_new"))
        self.assertNotContains(page, "Manager (MGR)")
        r = c.post(reverse("erp:staff_new"), {"full_name": "Evil Admin", "mobile": "9830000031",
                                              "role": self.role["MGR"].pk})
        self.assertEqual(r.status_code, 200)  # not an allowed choice
        self.assertFalse(StaffMember.objects.filter(mobile="9830000031").exists())
        self.assertEqual(c.get(reverse("erp:staff_detail", args=[self.mgr.pk])).status_code, 404)
        self.assertEqual(c.get(reverse("erp:staff_detail", args=[self.hr.pk])).status_code, 404)  # not even self
        self.assertEqual(c.post(reverse("erp:staff_action", args=[self.mgr.pk, "reset"])).status_code, 404)
        r = c.post(reverse("erp:staff_detail", args=[self.fme.pk]),
                   {"full_name": "Priya Roy", "mobile": self.fme.mobile, "role": self.role["MGR"].pk})
        self.assertEqual(r.status_code, 200)
        self.fme.refresh_from_db()
        self.assertEqual(self.fme.role.code, "FME")
        self.assertEqual(c.get(reverse("erp:roles")).status_code, 403)

    def test_reset_password_and_deactivate(self):
        c = self.login(self.hr)
        # only the Super Admin resets passwords (back to the default, emailed)
        self.assertEqual(c.post(reverse("erp:staff_action", args=[self.fme.pk, "reset"])).status_code, 403)
        self.fme.refresh_from_db()
        self.assertFalse(self.fme.must_change_password)
        r = self.boss_client().post(reverse("erp:staff_action", args=[self.fme.pk, "reset"]), follow=True)
        self.assertContains(r, "First password: the default password")
        self.fme.refresh_from_db()
        self.assertTrue(self.fme.must_change_password)
        self.assertTrue(self.fme.user.check_password("First-Pass-2026"))
        self.assertFalse(self.fme.user.check_password("Strong-pass-77"))
        c.post(reverse("erp:staff_action", args=[self.fme.pk, "deactivate"]))
        self.fme.user.refresh_from_db()
        self.assertFalse(self.fme.user.is_active)
        self.assertEqual(c.post(reverse("erp:staff_action", args=[self.fme.pk, "explode"])).status_code, 404)

    def test_other_roles_cannot_manage_staff(self):
        for m in (self.fme, self.mgr):
            c = self.login(m)
            self.assertEqual(c.get(reverse("erp:staff")).status_code, 403)
            self.assertEqual(c.get(reverse("erp:staff_new")).status_code, 403)

    def test_super_admin_creates_roles_and_any_login(self):
        c = self.boss_client()
        r = c.post(reverse("erp:role_new"), {"name": "Area Supervisor", "code": "asup", "description": "Checks visits",
                                             "capabilities": ["view_all_visits"], "is_active": "on", "order": "90"})
        self.assertEqual(r.status_code, 302, r.content[:600])
        role = Role.objects.get(code="ASUP")
        self.assertEqual(role.capabilities, ["view_all_visits"])
        r = c.post(reverse("erp:staff_new"), {"full_name": "Dev Sur", "mobile": "9830000041", "role": role.pk})
        self.assertEqual(r.status_code, 302)
        sup = StaffMember.objects.get(mobile="9830000041")
        self.assertRegex(sup.code, r"^REDG-ASUP-DEV-\d{3}$")
        self._set_own_password(sup)
        self.assertEqual(self.login(sup).get(reverse("erp:visits")).status_code, 200)
        # switching a role off removes its access at once
        role.is_active = False
        role.save()
        self.assertEqual(self.login(sup).get(reverse("erp:visits")).status_code, 403)

    def test_dashboards_differ_by_role(self):
        fme_page = self.login(self.fme).get(reverse("erp:dashboard")).content.decode()
        hr_page = self.login(self.hr).get(reverse("erp:dashboard")).content.decode()
        mgr_page = self.login(self.mgr).get(reverse("erp:dashboard")).content.decode()
        self.assertIn("Add a visit", fme_page)
        self.assertNotIn("Staff logins", fme_page)
        self.assertIn("Create a staff login", hr_page)
        self.assertNotIn("Add a visit", hr_page)
        self.assertNotIn("Field Marketing today", hr_page)
        self.assertIn("Field Marketing today", mgr_page)
        self.assertIn("Subscriptions this month", mgr_page)
        acc = create_staff(full_name="Mina Kar", mobile="9830000051", role=self.role["ACC"])
        self._set_own_password(acc)
        acc_page = self.login(acc).get(reverse("erp:dashboard")).content.decode()
        self.assertIn("Payments to check", acc_page)
        self.assertNotIn("Field Marketing today", acc_page)

    def test_super_admin_adds_staff_in_admin_panel(self):
        c = self.boss_client()
        add = reverse("admin:erp_staffmember_add")
        self.assertEqual(c.get(add).status_code, 200)
        r = c.post(add, {"full_name": "Arjun Basu", "mobile": "+91 98300 00061", "email": "arjun@example.com",
                         "role": self.role["OBS"].pk, "employee": ""})
        self.assertEqual(r.status_code, 302, r.content[-1500:])
        m = StaffMember.objects.get(mobile="9830000061")
        self.assertRegex(m.code, r"^REDG-OBS-ARJUN-\d{3}$")
        self.assertTrue(m.must_change_password)
        self.assertTrue(m.user.check_password("First-Pass-2026"))
        self.assertEqual(mail.outbox[-1].to, ["arjun@example.com"])
        self.assertFalse(m.user.is_staff or m.user.is_superuser)
        self.assertEqual(m.created_by, self.boss)
        # duplicate / bad numbers are refused
        self.assertEqual(c.post(add, {"full_name": "Dup", "mobile": "9830000061", "role": self.role["OBS"].pk}).status_code, 200)
        self.assertEqual(c.post(add, {"full_name": "Bad", "mobile": "123", "role": self.role["OBS"].pk}).status_code, 200)
        self.assertEqual(StaffMember.objects.filter(full_name__in=["Dup", "Bad"]).count(), 0)
        # edit keeps the login in step; actions work
        change = reverse("admin:erp_staffmember_change", args=[m.pk])
        r = c.post(change, {"full_name": "Arjun K Basu", "mobile": "9830000062", "email": "a@example.com",
                            "role": self.role["OBS"].pk, "employee": ""})
        self.assertEqual(r.status_code, 302, r.content[-1500:])
        m.refresh_from_db()
        self.assertEqual((m.mobile, m.user.username, m.user.email), ("9830000062", "staff-9830000062", "a@example.com"))
        self.assertTrue(m.code.startswith("REDG-OBS-ARJUN-"))  # code never changes
        self._set_own_password(m)
        changelist = reverse("admin:erp_staffmember_changelist")
        c.post(changelist, {"action": "reset_password", "_selected_action": [m.pk]})
        m.refresh_from_db()
        self.assertTrue(m.must_change_password)
        c.post(changelist, {"action": "deactivate", "_selected_action": [m.pk]})
        m.user.refresh_from_db()
        self.assertFalse(m.user.is_active)
        # HR (admin access for the HR Section only) cannot add staff logins in the admin panel
        self.assertEqual(self.login(self.hr).get(add).status_code, 403)

    def test_robots_and_noindex(self):
        self.assertIn("Disallow: /erp/", Client().get("/robots.txt").content.decode())
        self.assertIn("noindex", Client().get(reverse("erp:login"))["X-Robots-Tag"])


class CsrfTests(Base):
    """Stale security tokens (page left open while someone signs in elsewhere) fail politely."""

    def strict(self):
        return Client(enforce_csrf_checks=True)

    def test_stale_login_page_goes_back_to_login_with_a_note(self):
        c = self.strict()
        c.get(reverse("erp:login"))
        r = c.post(reverse("erp:login"), {"mobile": self.hr.mobile, "password": "Strong-pass-77",
                                          "csrfmiddlewaretoken": "x" * 64})
        self.assertRedirects(r, reverse("erp:login") + "?expired=1", fetch_redirect_response=False)
        self.assertContains(c.get(r["Location"]), "login page had expired")

    def test_stale_erp_form_shows_friendly_page(self):
        c = self.strict()
        c.force_login(self.hr.user)
        r = c.post(reverse("erp:logout"), {"csrfmiddlewaretoken": "x" * 64},
                   HTTP_REFERER="http://testserver/erp/staff/")
        self.assertContains(r, "Page expired", status_code=403)
        self.assertContains(r, 'href="http://testserver/erp/staff/"', status_code=403)
        # an outside referrer is never offered as the "go back" link
        r = c.post(reverse("erp:logout"), {"csrfmiddlewaretoken": "x" * 64}, HTTP_REFERER="https://evil.example/")
        self.assertNotContains(r, "evil.example", status_code=403)

    def test_website_api_gets_json(self):
        r = self.strict().post("/api/enquiry/", {})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(r.json()["ok"])
        self.assertIn("expired", r.json()["message"])

    def test_cookie_token_is_accepted_like_the_refresh_script_sends(self):
        c = self.strict()
        c.get(reverse("erp:login"))
        token = c.cookies["csrftoken"].value
        r = c.post(reverse("erp:login"), {"mobile": self.hr.mobile, "password": "Strong-pass-77",
                                          "csrfmiddlewaretoken": token})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)

    def test_pages_load_the_refresh_script(self):
        self.assertContains(Client().get(reverse("erp:login")), "erp/csrf.js")
        self.assertContains(self.login(self.hr).get(reverse("erp:dashboard")), "erp/csrf.js")
        self.assertContains(self.boss_client().get("/admin/"), "erp/csrf.js")
        self.assertContains(Client().get("/admin/login/"), "erp/csrf.js")

    def test_signing_in_as_someone_else_switches_the_login(self):
        c = self.login(self.hr)
        r = c.post(reverse("erp:login"), {"mobile": self.mgr.mobile, "password": "Strong-pass-77"})
        self.assertRedirects(r, reverse("erp:dashboard"), fetch_redirect_response=False)
        self.assertEqual(int(c.session["_auth_user_id"]), self.mgr.user.pk)
        # visiting the login page while signed in still goes to the dashboard
        self.assertRedirects(c.get(reverse("erp:login")), reverse("erp:dashboard"), fetch_redirect_response=False)
