import html as html_lib
import io
import json
import re
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from . import catalog
from .filepreview import preview_url
from .models import (
    BrandFilm, ContactPerson, Employee, Enquiry, JobApplication, JobOpening, Perk, Sector,
    ServiceRule, SiteSettings, Subscription,
)
from .views import build_site_data

TMP_ROOT = Path(tempfile.mkdtemp(prefix="redeye-tests-"))
MEDIA = TMP_ROOT / "media"
PRIVATE = TMP_ROOT / "private"


def tearDownModule():
    shutil.rmtree(TMP_ROOT, ignore_errors=True)


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), "red").save(buf, "PNG")
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"
DOCX = b"PK\x03\x04" + b"\x00" * 200


def fme_post():
    """Only Field Marketing Executives' codes are offered in the Subscription form."""
    return JobOpening.objects.get_or_create(title="Field Marketing Executive",
                                            defaults={"department": "Sales"})[0]


def upload(name, content, ctype="application/octet-stream"):
    return SimpleUploadedFile(name, content, content_type=ctype)


NO_CACHE = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
TEST_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "redeye-tests"}}


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=PRIVATE, CACHES=NO_CACHE)
class Base(TestCase):
    pass


@override_settings(CACHES=TEST_CACHE, SITE_CACHE_SECONDS=600)
class PageCacheTests(Base):
    """The home page is cached, but admin changes must show up immediately."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.sector = Sector.objects.create(title="Banks", description="x", icon="bank", image="sectors/x.webp")

    def titles(self):
        html = self.client.get("/").content.decode()
        data = json.loads(re.search(r'<script id="site-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        return [s["title"] for s in data["sectors"]], data

    def test_page_is_cached_between_visits(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.titles()
        with CaptureQueriesContext(connection) as q:
            self.titles()
        self.assertEqual(len(q.captured_queries), 0)  # second visit needs no database work

    def test_admin_changes_clear_the_cache(self):
        self.assertEqual(self.titles()[0], ["Banks"])
        self.sector.title = "Banks & ATMs"
        self.sector.save()
        self.assertEqual(self.titles()[0], ["Banks & ATMs"])
        Employee.objects.create(first_name="Sayan", last_name="Pal", mobile="9876543210", email="s@x.com",
                                post=fme_post())
        self.assertEqual(self.titles()[1]["executives"], ["REDG-EMP-SAYAN-101"])
        s = SiteSettings.load()
        s.gst_percent = 12
        s.save()
        self.assertEqual(self.titles()[1]["gst"], 12)
        from erp.models import KitPart
        part = KitPart.objects.get(asset_type="A", item__name="PoE Switch")
        part.unit_price = 1234
        part.save()  # a kit price changed on the ERP Stock page reaches the form at once
        self.assertIn(1234, [r["rate"] for r in self.titles()[1]["kit"]])
        self.sector.delete()
        self.assertEqual(self.titles()[0], [])


# ---------------------------------------------------------------------------
# Employee codes
# ---------------------------------------------------------------------------


class EmployeeCodeTests(Base):
    def make(self, first, last="Das"):
        return Employee.objects.create(first_name=first, last_name=last, mobile="9876543210", email="a@b.com",
                                       post=fme_post())

    def test_codes_follow_pattern_and_count_from_101(self):
        a = self.make("Abhirup")
        b = self.make("Sayan")
        self.assertEqual(a.code, "REDG-EMP-ABHIRUP-101")
        self.assertEqual(b.code, "REDG-EMP-SAYAN-102")

    def test_numbers_are_never_reused_after_delete(self):
        self.make("Abhirup")
        b = self.make("Sayan")
        b.delete()
        c = self.make("Rahul")
        self.assertEqual(c.code, "REDG-EMP-RAHUL-103")

    def test_code_stays_the_same_when_name_is_edited(self):
        a = self.make("Abhirup")
        a.first_name = "Abhi"
        a.save()
        a.refresh_from_db()
        self.assertEqual(a.code, "REDG-EMP-ABHIRUP-101")

    def test_first_name_is_cleaned(self):
        self.assertEqual(self.make(" o'Neil ").code, "REDG-EMP-ONEIL-101")

    def test_only_active_codes_reach_the_website_and_no_contact_details(self):
        self.make("Abhirup")
        gone = self.make("Sayan")
        gone.is_active = False
        gone.save()
        data = build_site_data()
        self.assertEqual(data["executives"], ["REDG-EMP-ABHIRUP-101"])
        html = self.client.get("/").content.decode()
        self.assertIn("REDG-EMP-ABHIRUP-101", html)
        self.assertNotIn("REDG-EMP-SAYAN-102", html)
        self.assertNotIn("9876543210", html)


# ---------------------------------------------------------------------------
# Seed + website page
# ---------------------------------------------------------------------------


class SeedAndPageTests(Base):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=io.StringIO())

    def test_seed_loads_current_content(self):
        self.assertEqual(Sector.objects.count(), 16)
        self.assertEqual(BrandFilm.objects.count(), 1)
        self.assertEqual(ServiceRule.objects.count(), 8)
        self.assertEqual(JobOpening.objects.count(), 5)
        self.assertEqual(Perk.objects.count(), 5)
        self.assertEqual(ContactPerson.objects.count(), 3)
        self.assertEqual(SiteSettings.load().monthly_rate, 4500)
        self.assertTrue((MEDIA / Sector.objects.first().image.name).is_file())

    def test_seed_twice_does_not_duplicate(self):
        out = io.StringIO()
        call_command("seed_site", stdout=out)
        self.assertIn("Nothing to do", out.getvalue())
        self.assertEqual(Sector.objects.count(), 16)

    def test_home_page_renders_with_site_data(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        m = re.search(r'<script id="site-data" type="application/json">(.*?)</script>', html, re.S)
        data = json.loads(m.group(1))
        self.assertEqual(len(data["sectors"]), 16)
        self.assertEqual(data["rate"], 4500)
        self.assertTrue(data["films"][0]["file"].startswith("/media/films/"))
        self.assertEqual(data["jobs"][0]["title"], "Field Marketing Executive")
        self.assertIn("csrftoken", resp.cookies)
        self.assertIn("/static/website/js/app.js?v=", html)
        self.assertIn('"priceRange": "From ₹4,500 per camera per month"', html)

    def test_hidden_items_are_not_shown(self):
        Sector.objects.filter(title="Banks").update(is_active=False)
        self.assertNotIn("Banks", [s["title"] for s in build_site_data()["sectors"]])

    def test_rate_change_reaches_page(self):
        s = SiteSettings.load()
        s.monthly_rate = 5000
        s.save()
        self.assertEqual(build_site_data()["rate"], 5000)

    def test_streaming_film_reaches_page(self):
        film = BrandFilm.objects.first()
        film.stream_url = "/video/brand-film-v7/master.m3u8"
        film.preview_url = "/video/brand-film-v7/preview.mp4"
        film.length = "2:48"
        film.full_clean()
        film.save()
        data = build_site_data()["films"][0]
        self.assertEqual(data["stream"], "/video/brand-film-v7/master.m3u8")
        self.assertEqual(data["preview"], "/video/brand-film-v7/preview.mp4")
        self.assertFalse(data["popup"])  # the film that opens on the home page is ticked in the admin
        film.home_popup = True
        film.save()
        self.assertTrue(build_site_data()["films"][0]["popup"])
        self.assertEqual(data["length"], "2:48")
        # a streaming link alone is enough; bad links and times are refused
        only_stream = BrandFilm(title="Long film", text="x", stream_url="https://cdn.example.com/f/master.m3u8")
        only_stream.full_clean()
        for field, bad in [("stream_url", "/video/film.mp4"), ("preview_url", "javascript:alert(1).mp4"),
                           ("length", "2 min")]:
            values = {"stream_url": "/video/a/master.m3u8", field: bad}
            f = BrandFilm(title="Bad", text="x", **values)
            with self.assertRaises(ValidationError, msg=field):
                f.full_clean()
        with self.assertRaises(ValidationError):
            BrandFilm(title="Empty", text="x").full_clean()

    def test_public_media_supports_video_range_requests(self):
        film = BrandFilm.objects.first()
        url = film.video.url
        full = self.client.get(url)
        self.assertEqual(full.status_code, 200)
        self.assertEqual(full["Content-Type"], "video/mp4")
        part = self.client.get(url, HTTP_RANGE="bytes=0-99")
        self.assertEqual(part.status_code, 206)
        self.assertEqual(part["Content-Length"], "100")
        self.assertTrue(part["Content-Range"].startswith("bytes 0-99/"))
        self.assertEqual(len(b"".join(part.streaming_content)), 100)
        bad = self.client.get(url, HTTP_RANGE="bytes=999999999-")
        self.assertEqual(bad.status_code, 416)

    def test_sector_images_are_served_as_webp(self):
        resp = self.client.get(Sector.objects.first().image.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/webp")

    def test_script_and_media_types_are_correct_on_every_os(self):
        import mimetypes

        self.assertEqual(mimetypes.guess_type("app.js")[0], "text/javascript")
        self.assertEqual(mimetypes.guess_type("site.css")[0], "text/css")
        self.assertEqual(mimetypes.guess_type("a.webp")[0], "image/webp")
        self.assertEqual(mimetypes.guess_type("a.mp4")[0], "video/mp4")

    def test_media_path_traversal_is_blocked(self):
        self.assertEqual(self.client.get("/media/..%2F..%2Fmanage.py").status_code, 404)


# ---------------------------------------------------------------------------
# Enquiry form
# ---------------------------------------------------------------------------


class EnquiryApiTests(Base):
    url = "/api/enquiry/"

    def test_valid_enquiry_is_saved(self):
        resp = self.client.post(self.url, {"name": "Rina Sen", "phone": "98765 43210", "email": "",
                                           "location": "Salt Lake", "source": "Facebook", "plan": "", "agree": "1"})
        self.assertEqual(resp.status_code, 200, resp.content)
        e = Enquiry.objects.get()
        self.assertEqual((e.name, e.source, e.status), ("Rina Sen", "Facebook", "new"))

    def test_invalid_enquiry_returns_field_errors(self):
        resp = self.client.post(self.url, {"name": "R", "phone": "123", "email": "bad", "location": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(set(resp.json()["errors"]), {"name", "phone", "email", "location", "agree"})
        self.assertFalse(Enquiry.objects.exists())

    def test_csrf_is_enforced(self):
        c = Client(enforce_csrf_checks=True)
        data = {"name": "Rina", "phone": "9876543210", "location": "Kolkata", "agree": "1"}
        self.assertEqual(c.post(self.url, data).status_code, 403)
        c.get("/")
        token = c.cookies["csrftoken"].value
        self.assertEqual(c.post(self.url, data, HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)


# ---------------------------------------------------------------------------
# Subscription form
# ---------------------------------------------------------------------------


class SubscriptionApiTests(Base):
    url = "/api/subscription/"

    def setUp(self):
        self.emp = Employee.objects.create(first_name="Abhirup", last_name="Das", mobile="9876543210", email="a@b.com",
                                       post=fme_post())
        today = timezone.localdate()
        self.data = {
            "name": "Amit Roy", "phone": "9876543210", "email": "amit@example.com", "emergency": "9123456780",
            "addr1": "12 Lake Road", "addr2": "", "landmark": "Near park", "district": "North 24 Parganas",
            "pincode": "700157", "postOffice": "Noapara", "police": "Baguiati", "fire": "Salt Lake",
            "property": "Retail Shop", "asset": "A", "planKey": "quarterly", "cams": "2", "payType": "UPI",
            "payDate": today.isoformat(), "txn": "TXN12345", "utr": "abc123def456",
            "assetPayType": "Cheque", "assetPayDate": today.isoformat(), "chequeNo": "123456",
            "chequeBank": "State Bank of India",
            "referral": "fme", "exec": self.emp.code, "delDate": (today + timedelta(days=15)).isoformat(),
            "delTime": catalog.DELIVERY_SLOTS[0],
        }

    def post(self, **changes):
        data = dict(self.data, **changes)
        if "file" not in data:
            data["file"] = upload("proof.png", png_bytes(), "image/png")
        if "assetFile" not in data:
            data["assetFile"] = upload("asset-receipt.pdf", PDF, "application/pdf")
        return self.client.post(self.url, {k: v for k, v in data.items() if v is not None})

    def test_asset_cost_payment_is_saved_separately(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        # suggested kit for 2 cameras: 2 cameras, 1 PoE switch (per 4 cameras), 1 speaker, 2 wire
        # + Rs 800 installation fee (Site settings), all before GST
        self.assertEqual(sub.installation_fee, 800)
        self.assertEqual(sub.asset_before_gst, 2 * 6400 + 1050 + 1500 + 2 * 250 + 800)  # 16,650
        self.assertEqual(sub.asset_amount, 16650 + 2997)  # + 18% GST
        self.assertEqual(sub.total_amount, 30267 + 19647)
        self.assertEqual(sub.asset_payment_type, "Cheque")
        self.assertEqual(sub.asset_payment_date, timezone.localdate())
        self.assertEqual((sub.asset_cheque_number, sub.asset_cheque_bank), ("123456", "State Bank of India"))
        self.assertEqual((sub.asset_transaction_number, sub.asset_utr_number), ("", ""))
        self.assertEqual(sub.referral, "fme")
        self.assertTrue(sub.asset_payment_proof.url.startswith("/private-media/asset-payment-proofs/"))
        self.assertTrue((PRIVATE / sub.asset_payment_proof.name).is_file())
        self.assertEqual(resp.json()["assetAmount"], 19647)

    def test_type_b_is_no_longer_sold(self):
        self.assertIn("asset", self.post(asset="B").json()["errors"])
        self.assertFalse(Subscription.objects.exists())

    def test_kit_counts_typed_in_the_form_set_the_asset_cost(self):
        import json
        kit = {"IP Camera": 9, "PoE Switch": 2, "External Speaker": 0, "Wire": 5}
        resp = self.post(kit=json.dumps(kit))
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        got = {r["item"]: (r["qty"], r["rate"]) for r in sub.kit}
        # the cameras always follow the camera count (2), whatever is sent
        self.assertEqual(got, {"IP Camera": (2, 6400), "PoE Switch": (2, 1050), "External Speaker": (0, 1500),
                               "Wire": (5, 250)})
        self.assertEqual(sub.asset_before_gst, 12800 + 2100 + 1250 + 800)
        self.assertEqual(sub.asset_amount, 16950 + 3051)
        self.assertEqual(sub.gst_percent, 18)
        self.assertEqual(sub.kit_text, "2 × IP Camera, 2 × PoE Switch, 5 × Wire")
        self.assertEqual(sub.asset_type, "Type A (IP Camera, PoE Switch, Wire)")

    def test_bad_kit_count_is_refused(self):
        import json
        resp = self.post(kit=json.dumps({"Wire": "lots"}))
        self.assertIn("kit", resp.json()["errors"])
        self.assertIn("kit", self.post(kit=json.dumps({"Wire": 9999})).json()["errors"])
        self.assertFalse(Subscription.objects.exists())

    def test_gst_comes_from_site_settings(self):
        s = SiteSettings.load()
        s.gst_percent, s.installation_fee = 0, 0
        s.save()
        self.post()
        sub = Subscription.objects.get()
        self.assertEqual((sub.amount, sub.asset_amount, sub.gst_lines, sub.installation_fee), (25650, 15850, [], 0))

    def test_asset_payment_is_required(self):
        resp = self.post(assetPayType="", assetPayDate="", chequeNo="", chequeBank="", assetFile=None)
        self.assertEqual(set(resp.json()["errors"]), {"assetPayType", "assetPayDate", "assetFile"})
        self.assertFalse(Subscription.objects.exists())

    def test_asset_cheque_needs_number_and_bank(self):
        errors = self.post(chequeNo="12ab", chequeBank="").json()["errors"]
        self.assertIn("chequeNo", errors)
        self.assertIn("chequeBank", errors)
        self.assertIn("assetPayType", self.post(assetPayType="Bank Transfer").json()["errors"])  # cheque or cash only

    def test_asset_cash_payment_needs_no_cheque(self):
        resp = self.post(assetPayType="Cash", chequeNo="", chequeBank="")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(Subscription.objects.get().asset_cheque_number, "")

    def test_asset_payment_date_not_in_future(self):
        future = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertIn("assetPayDate", self.post(assetPayDate=future).json()["errors"])

    def test_fake_asset_proof_rejected(self):
        resp = self.post(assetFile=upload("asset.jpg", b"not an image", "image/jpeg"))
        self.assertIn("assetFile", resp.json()["errors"])

    def test_kit_and_gst_reach_the_website(self):
        data = build_site_data()
        self.assertEqual((data["gst"], data["installFee"]), (18, 800))
        self.assertEqual([(r["item"], r["rate"], r["fixed"]) for r in data["kit"]],
                         [("IP Camera", 6400, True), ("PoE Switch", 1050, False), ("External Speaker", 1500, False),
                          ("Wire", 250, False)])
        self.assertNotIn("assetPrices", data)

    def test_valid_subscription_is_saved_with_private_proof(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        self.assertEqual(sub.amount_before_gst, 25650)  # 4500 × 3 months × 2 cameras − 5%
        self.assertEqual(sub.amount, 25650 + 4617)  # + 18% GST
        self.assertEqual(sub.executive, self.emp)
        self.assertEqual(sub.executive_code, "REDG-EMP-ABHIRUP-101")
        self.assertEqual((sub.district, sub.post_office, sub.fire_station), ("North 24 Parganas", "Noapara", "Salt Lake"))
        self.assertEqual(sub.utr_number, "ABC123DEF456")
        self.assertTrue(sub.payment_proof.url.startswith("/private-media/payment-proofs/"))
        self.assertTrue((PRIVATE / sub.payment_proof.name).is_file())
        self.assertFalse((MEDIA / sub.payment_proof.name).exists())

    def test_amount_uses_admin_rate(self):
        s = SiteSettings.load()
        s.monthly_rate = 5000
        s.save()
        self.post(planKey="yearly", cams="1")
        self.assertEqual(Subscription.objects.get().amount_before_gst, 55000)  # pay for 11 months
        self.assertEqual(Subscription.objects.get().amount, 64900)

    def test_no_executive_option_is_accepted(self):
        self.assertEqual(self.post(referral="online", exec="").status_code, 200)
        sub = Subscription.objects.get()
        self.assertIsNone(sub.executive)
        self.assertEqual((sub.referral, sub.executive_code), ("online", catalog.NO_EXECUTIVE))

    def test_referral_is_required(self):
        self.assertIn("referral", self.post(referral="").json()["errors"])

    def test_distributor_referral(self):
        from .models import Distributor
        d = Distributor.objects.create(name="Rana Pal", mobile="9830012345", email="r@example.com",
                                       district="Kolkata", territory="Baguiati", area="VIP Road")
        self.assertIn("exec", self.post(referral="distributor", exec=self.emp.code).json()["errors"])
        resp = self.post(referral="distributor", exec=d.code)
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        self.assertEqual((sub.distributor, sub.referral, sub.executive), (d, "distributor", None))
        d.is_active = False
        d.save()
        self.assertIn("exec", self.post(referral="distributor", exec=d.code).json()["errors"])

    def test_fme_code_must_be_a_field_marketing_code_not_a_distributor(self):
        self.assertIn("exec", self.post(referral="fme", exec="REDG-DST-RANA-101").json()["errors"])

    def test_unknown_or_inactive_executive_is_rejected(self):
        self.assertIn("exec", self.post(exec="REDG-EMP-FAKE-999").json()["errors"])
        self.emp.is_active = False
        self.emp.save()
        self.assertIn("exec", self.post().json()["errors"])
        self.assertFalse(Subscription.objects.exists())

    def test_delivery_must_be_15_days_after_payment(self):
        early = (timezone.localdate() + timedelta(days=14)).isoformat()
        self.assertIn("delDate", self.post(delDate=early).json()["errors"])

    def test_future_payment_date_rejected(self):
        future = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertIn("payDate", self.post(payDate=future).json()["errors"])

    def test_online_payment_needs_utr(self):
        self.assertIn("utr", self.post(utr="short").json()["errors"])
        self.assertEqual(self.post(payType="Cash", utr="", txn="").status_code, 200)

    def test_fake_image_is_rejected(self):
        resp = self.post(file=upload("proof.png", b"this is not an image", "image/png"))
        self.assertIn("file", resp.json()["errors"])

    def test_wrong_file_type_rejected(self):
        resp = self.post(file=upload("proof.exe", b"MZ....", "application/octet-stream"))
        self.assertIn("file", resp.json()["errors"])

    def test_pdf_proof_accepted(self):
        self.assertEqual(self.post(file=upload("receipt.pdf", PDF, "application/pdf")).status_code, 200)

    def test_same_emergency_number_rejected(self):
        self.assertIn("emergency", self.post(emergency="+91 98765 43210").json()["errors"])


class UpiSubscriptionTests(Base):
    """With a UPI ID set, the subscription is paid with the dynamic QR (amount from the server, 2-minute wait)."""

    def setUp(self):
        site = SiteSettings.load()
        site.upi_id, site.upi_payee_name = "redeye@okicici", "RedEye Digi Guard"
        site.save()
        self.emp = Employee.objects.create(first_name="Abhirup", last_name="Das", mobile="9876543210",
                                           email="a@b.com", post=fme_post())
        today = timezone.localdate()
        self.data = {
            "name": "Amit Roy", "phone": "9876543210", "email": "amit@example.com", "emergency": "9123456780",
            "addr1": "12 Lake Road", "landmark": "Near park", "pincode": "700157", "postOffice": "Noapara",
            "police": "Baguiati", "fire": "Salt Lake", "property": "Retail Shop", "asset": "A",
            "planKey": "quarterly", "cams": "2", "assetPayType": "Cash", "assetPayDate": today.isoformat(),
            "referral": "fme", "exec": self.emp.code, "delDate": (today + timedelta(days=15)).isoformat(),
            "delTime": catalog.DELIVERY_SLOTS[0],
        }

    def qr(self, **extra):
        return self.client.post("/api/upi-qr/", dict({"kind": "new", "planKey": "quarterly", "cams": "2"}, **extra))

    def post(self, **changes):
        data = dict(self.data, file=upload("proof.png", png_bytes(), "image/png"),
                    assetFile=upload("r.pdf", PDF, "application/pdf"), **changes)
        return self.client.post("/api/subscription/", data)

    def age_qr(self, ref, seconds=200):
        session = self.client.session
        store = session["upi_qr"]
        store[ref]["at"] -= seconds
        session["upi_qr"] = store
        session.save()

    def test_qr_has_the_server_amount_and_a_upi_link(self):
        res = self.qr().json()
        self.assertTrue(res["ok"])
        self.assertEqual(res["amount"], 25650 + 4617)
        self.assertTrue(res["uri"].startswith("upi://pay?pa=redeye@okicici&pn=RedEye%20Digi%20Guard&am=30267.00"))
        self.assertIn("tn=" + res["ref"], res["uri"])  # a personal UPI ID: the reference in the note
        self.assertNotIn("tr=", res["uri"])  # "tr" makes banks hold payments to a personal UPI ID
        site = SiteSettings.load()
        site.upi_mcc = "7393"
        site.save()
        self.assertNotIn("mc=", self.qr().json()["uri"])  # the MCC only goes with a merchant UPI ID
        site.upi_merchant = True
        site.save()
        uri = self.qr().json()["uri"]
        self.assertIn("&tr=", uri)  # a merchant UPI ID gets the transaction reference
        self.assertIn("&mc=7393&am=", uri)
        self.assertTrue(res["svg"].startswith("<svg") and "<script" not in res["svg"])
        self.assertEqual(res["wait"], 120)
        self.assertIn("planKey", self.qr(planKey="nope").json()["errors"])

    def test_paid_only_after_the_wait_and_only_once(self):
        ref = self.qr().json()["ref"]
        too_soon = self.post(upiRef=ref, paidUpi="1").json()["errors"]
        self.assertIn("paidUpi", too_soon)
        self.assertIn("paidUpi", self.post(upiRef=ref).json()["errors"])  # not ticked
        self.age_qr(ref)
        resp = self.post(upiRef=ref, paidUpi="1", utr="412345678901")
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        self.assertEqual((sub.payment_type, sub.payment_date, sub.upi_reference, sub.utr_number),
                         ("UPI", timezone.localdate(), ref, "412345678901"))
        self.assertEqual(sub.amount, 30267)
        # the same QR cannot be used for a second form
        self.assertIn("paidUpi", self.post(upiRef=ref, paidUpi="1").json()["errors"])

    def test_changed_amount_or_unknown_reference_is_refused(self):
        ref = self.qr().json()["ref"]
        self.age_qr(ref)
        self.assertIn("paidUpi", self.post(upiRef=ref, paidUpi="1", cams="3").json()["errors"])
        self.assertIn("paidUpi", self.post(upiRef="RDGS261203ABCDEF", paidUpi="1").json()["errors"])
        other = Client()  # another browser cannot use this browser's QR
        resp = other.post("/api/subscription/", dict(self.data, upiRef=ref, paidUpi="1",
                                                      file=upload("p.png", png_bytes(), "image/png"),
                                                      assetFile=upload("r.pdf", PDF, "application/pdf")))
        self.assertIn("paidUpi", resp.json()["errors"])
        self.assertFalse(Subscription.objects.exists())

    def test_utr_is_optional_but_checked(self):
        ref = self.qr().json()["ref"]
        self.age_qr(ref)
        self.assertIn("utr", self.post(upiRef=ref, paidUpi="1", utr="12").json()["errors"])

    def test_no_qr_without_a_upi_id(self):
        site = SiteSettings.load()
        site.upi_id = ""
        site.save()
        resp = self.qr()
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not set up", resp.json()["message"])


@override_settings(CACHES=TEST_CACHE)
class ThrottleTests(Base):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_public_forms_are_rate_limited(self):
        codes = [self.client.post("/api/upi-qr/", {"kind": "new"}).status_code for _ in range(61)]
        self.assertEqual(codes[-1], 429)
        self.assertNotIn(429, codes[:60])

    def test_admin_login_locks_after_repeated_wrong_passwords(self):
        from erp.services import LOGIN_FAIL_LIMIT
        for _ in range(LOGIN_FAIL_LIMIT):
            self.client.post("/admin/login/", {"username": "boss", "password": "wrong"})
        self.assertEqual(self.client.post("/admin/login/", {"username": "boss", "password": "wrong"}).status_code,
                         429)


class SecurityHeaderTests(Base):
    def test_pages_have_a_content_security_policy(self):
        resp = self.client.get("/")
        csp = resp["Content-Security-Policy"]
        for part in ("object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'"):
            self.assertIn(part, csp)
        self.assertIn("vendor/react.production.min.js", resp.content.decode())
        self.assertNotIn("cdnjs.cloudflare.com/ajax/libs/react", resp.content.decode())

    def test_csv_cells_cannot_become_formulas(self):
        from .security import csv_safe
        self.assertEqual(csv_safe("=HYPERLINK(\"http://x\")"), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(csv_safe("+91 98300"), "'+91 98300")
        self.assertEqual(csv_safe("Amit"), "Amit")
        self.assertEqual(csv_safe(-5), -5)

    def test_client_ip_behind_nginx_uses_the_visitor_address(self):
        from django.test import RequestFactory

        from .security import client_ip
        rf = RequestFactory()
        r = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="6.6.6.6, 49.37.1.2, 130.176.0.9")
        self.assertEqual(client_ip(r), "49.37.1.2")  # a forged first entry is ignored
        self.assertEqual(client_ip(rf.get("/", REMOTE_ADDR="49.37.1.2", HTTP_X_FORWARDED_FOR="1.1.1.1")),
                         "49.37.1.2")  # no local proxy: the header is not trusted


# ---------------------------------------------------------------------------
# Job application form
# ---------------------------------------------------------------------------


class ApplyApiTests(Base):
    url = "/api/apply/"

    def setUp(self):
        self.job = JobOpening.objects.create(title="Telecalling Executive", department="Customer Relations")
        self.data = {
            "position": "Telecalling Executive", "name": "Priya Das", "phone": "9876543210",
            "email": "priya@example.com", "exp": "Fresher", "address": "5 Station Road, Barasat",
            "district": "North 24 Parganas", "pincode": "700124",
            "postOffice": "Barasat", "police": "Barasat", "refName": "", "refPhone": "", "clean": "1",
        }

    def post(self, **changes):
        data = dict(self.data, **changes)
        if "cv" not in data:
            data["cv"] = upload("Priya CV.pdf", PDF, "application/pdf")
        return self.client.post(self.url, data)

    def test_valid_application_is_saved_privately(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 200, resp.content)
        app = JobApplication.objects.get()
        self.assertEqual(app.job, self.job)
        self.assertEqual(app.cv_original_name, "Priya CV.pdf")
        self.assertTrue(app.no_criminal_record)
        self.assertEqual((app.district, app.pin_code), ("North 24 Parganas", "700124"))
        self.assertIn("pincode", self.post(pincode="12").json()["errors"])
        self.assertTrue(app.cv.url.startswith("/private-media/cvs/"))
        self.assertTrue((PRIVATE / app.cv.name).is_file())

    def test_experienced_needs_years(self):
        self.assertIn("expYears", self.post(exp="Experienced").json()["errors"])
        self.assertIn("expYears", self.post(exp="Experienced", expYears="abc").json()["errors"])
        self.assertIn("expYears", self.post(exp="Experienced", expYears="0").json()["errors"])
        self.assertIn("expYears", self.post(exp="Experienced", expYears="75").json()["errors"])
        self.assertEqual(self.post(exp="Experienced", expYears="2.5").status_code, 200)
        self.assertEqual(str(JobApplication.objects.get().experience_years), "2.5")

    def test_fresher_has_no_years(self):
        self.assertEqual(self.post(exp="Fresher", expYears="9").status_code, 200)
        self.assertIsNone(JobApplication.objects.get().experience_years)

    def test_word_cv_accepted(self):
        resp = self.post(cv=upload("cv.docx", DOCX))
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_missing_or_bad_cv_rejected(self):
        data = dict(self.data)
        resp = self.client.post(self.url, data)
        self.assertIn("cv", resp.json()["errors"])
        self.assertIn("cv", self.post(cv=upload("cv.txt", b"hello")).json()["errors"])
        self.assertIn("cv", self.post(cv=upload("cv.pdf", b"not a pdf")).json()["errors"])

    def test_email_is_required(self):
        self.assertIn("email", self.post(email="").json()["errors"])

    def test_declaration_is_required(self):
        self.assertIn("clean", self.post(clean="").json()["errors"])

    def test_inactive_job_rejected(self):
        self.job.is_active = False
        self.job.save()
        self.assertIn("role", self.post().json()["errors"])

    def test_reference_is_optional_but_checked(self):
        self.assertEqual(self.post(refName="Sayan", refPhone="9000000000").status_code, 200)
        self.assertIn("refPhone", self.post(refPhone="12").json()["errors"])

    def test_upload_over_5mb_rejected(self):
        big = upload("cv.pdf", PDF + b"0" * (5 * 1024 * 1024))
        self.assertIn("cv", self.post(cv=big).json()["errors"])


# ---------------------------------------------------------------------------
# Private files + admin
# ---------------------------------------------------------------------------


class AdminAndPrivateFileTests(Base):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("boss", "boss@example.com", "Str0ng-pass-123")
        JobOpening.objects.create(title="HR Executive", department="HR")
        Client().post("/api/apply/", {
            "position": "HR Executive", "name": "Mitra", "phone": "9876543210", "email": "m@example.com",
            "exp": "Experienced", "expYears": "3", "address": "Kolkata", "postOffice": "PO", "police": "PS", "clean": "1",
            "cv": upload("cv.pdf", PDF, "application/pdf"),
        })
        self.app = JobApplication.objects.get()

    def test_contractual_job_type(self):
        jtype = "Full-Time / Contractual / Case-to-case contract"
        self.client.force_login(self.admin)
        page = self.client.get("/admin/website/jobopening/add/").content.decode()
        self.assertIn(f'value="{jtype}"', page)
        job = JobOpening(title="CCTV Technician / CCTV Fitter", department="Technical Department", job_type=jtype)
        job.full_clean()
        job.save()
        self.assertIn(jtype, self.client.get("/").content.decode())

    def test_private_file_needs_staff_login(self):
        resp = self.client.get(self.app.cv.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/login/", resp["Location"])

    def test_staff_can_open_private_file(self):
        self.client.force_login(self.admin)
        resp = self.client.get(self.app.cv.url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp["Content-Disposition"].startswith("inline"))
        self.assertEqual(resp["X-Frame-Options"], "SAMEORIGIN")  # can be shown in the preview page
        self.assertEqual(b"".join(resp.streaming_content), PDF)
        dl = self.client.get(self.app.cv.url + "?download=1")
        self.assertIn("attachment", dl["Content-Disposition"])
        self.assertIn('filename="cv.pdf"', dl["Content-Disposition"])  # original name, not the random one

    def test_private_path_traversal_blocked(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/private-media/..%2F..%2Fmanage.py").status_code, 404)

    def test_all_admin_pages_open(self):
        self.client.force_login(self.admin)
        for model in ["sector", "brandfilm", "servicerule", "jobopening", "perk", "contactperson",
                      "employee", "enquiry", "subscription", "jobapplication"]:
            for name in ["changelist", "add"]:
                if name == "add" and model in {"enquiry", "subscription", "jobapplication"}:
                    continue
                url = reverse("admin:website_%s_%s" % (model, name))
                self.assertEqual(self.client.get(url).status_code, 200, url)
        detail = reverse("admin:website_jobapplication_change", args=[self.app.pk])
        page = self.client.get(detail).content.decode()
        self.assertIn(preview_url(self.app.cv), page)
        self.assertNotIn("download=1", page)
        settings_page = self.client.get(reverse("admin:website_sitesettings_changelist"))
        self.assertEqual(settings_page.status_code, 302)
        settings_form = self.client.get(settings_page["Location"]).content.decode()
        self.assertIn("GST (%)", settings_form)
        self.assertNotIn("Type B asset price", settings_form)

    def test_subscription_admin_shows_asset_payment(self):
        self.client.force_login(self.admin)
        emp = Employee.objects.create(first_name="Abhirup", last_name="Das", mobile="9876543210", email="a@b.com",
                                       post=fme_post())
        today = timezone.localdate()
        resp = Client().post("/api/subscription/", {
            "name": "Amit Roy", "phone": "9876543210", "email": "amit@example.com", "emergency": "9123456780",
            "addr1": "12 Lake Road", "landmark": "Park", "pincode": "700157", "postOffice": "PO",
            "police": "PS", "fire": "FS", "property": "Office", "asset": "A", "planKey": "monthly", "cams": "1",
            "payType": "Cash", "payDate": today.isoformat(), "assetPayType": "Cash",
            "assetPayDate": today.isoformat(), "referral": "fme", "exec": emp.code,
            "delDate": (today + timedelta(days=15)).isoformat(), "delTime": catalog.DELIVERY_SLOTS[1],
            "file": upload("p.png", png_bytes(), "image/png"), "assetFile": upload("a.pdf", PDF, "application/pdf"),
        })
        self.assertEqual(resp.status_code, 200, resp.content)
        sub = Subscription.objects.get()
        page = self.client.get(reverse("admin:website_subscription_change", args=[sub.pk])).content.decode()
        self.assertIn("Asset cost payment", page)
        self.assertIn("1 × IP Camera @ ₹6400 = ₹6400", page)
        self.assertIn("Installation fee ₹800", page)
        self.assertIn("Subscription: ₹4500 + GST 18% ₹810 = ₹5310", page)
        self.assertIn(preview_url(sub.asset_payment_proof), page)
        self.assertIn(preview_url(sub.payment_proof), page)
        self.assertNotIn("download=1", page)
        listing = self.client.get(reverse("admin:website_subscription_changelist")).content.decode()
        self.assertIn("Total", listing)
        proof = self.client.get(sub.asset_payment_proof.url)
        self.assertEqual(proof.status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(sub.asset_payment_proof.url).status_code, 302)

    def test_admin_add_employee_generates_code(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("admin:website_employee_add"), hr_form_data(first_name="Sayan"))
        self.assertEqual(resp.status_code, 302, resp.content.decode()[:3000])
        self.assertEqual(Employee.objects.get().code, "REDG-EMP-SAYAN-101")

    def test_admin_rejects_bad_employee_mobile(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("admin:website_employee_add"), {
            "first_name": "Sayan", "last_name": "Pal", "mobile": "12", "email": "sayan@example.com",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Employee.objects.exists())

    def test_csv_export(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("admin:website_jobapplication_changelist"),
                                {"action": "export_as_csv", "_selected_action": [self.app.pk]})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Mitra", resp.content.decode("utf-8-sig"))


# ---------------------------------------------------------------------------
# File preview page (every admin file link opens this in a new tab)
# ---------------------------------------------------------------------------


def make_docx(paragraphs):
    import zipfile

    body = "".join('<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % p for p in paragraphs)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>%s</w:body></w:document>' % body)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


class FilePreviewTests(Base):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("boss", "boss@example.com", "Str0ng-pass-123")
        JobOpening.objects.create(title="HR Executive", department="HR")

    def apply(self, cv):
        resp = Client().post("/api/apply/", {
            "position": "HR Executive", "name": "Mitra Sen", "phone": "9876543210", "email": "m@example.com",
            "exp": "Experienced", "expYears": "3", "address": "Kolkata", "postOffice": "PO", "police": "PS", "clean": "1", "cv": cv,
        })
        self.assertEqual(resp.status_code, 200, resp.content)
        return JobApplication.objects.latest("id")

    def test_preview_needs_staff_login(self):
        app = self.apply(upload("Mitra CV.pdf", PDF, "application/pdf"))
        resp = self.client.get(preview_url(app.cv))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/login/", resp["Location"])

    def test_pdf_preview_shows_viewer_and_download_button(self):
        app = self.apply(upload("Mitra CV.pdf", PDF, "application/pdf"))
        self.client.force_login(self.admin)
        page = self.client.get(preview_url(app.cv)).content.decode()
        self.assertIn('<iframe src="%s"' % app.cv.url, page)
        self.assertIn('href="%s?download=1"' % app.cv.url, page)
        self.assertIn("Mitra CV.pdf", page)
        self.assertIn("Job application: Mitra Sen (HR Executive)", page)
        self.assertIn(reverse("admin:website_jobapplication_change", args=[app.pk]), page)

    def test_word_cv_text_is_previewed_and_direct_link_downloads(self):
        app = self.apply(upload("Mitra CV.docx", make_docx(["Mitra Sen", "Experience: 5 years in HR"])))
        self.client.force_login(self.admin)
        page = self.client.get(preview_url(app.cv)).content.decode()
        self.assertIn("Experience: 5 years in HR", page)
        self.assertIn("Download", page)
        direct = self.client.get(app.cv.url)
        self.assertIn("attachment", direct["Content-Disposition"])
        self.assertIn("Mitra CV.docx", direct["Content-Disposition"])
        self.assertEqual(direct["Content-Security-Policy"], "sandbox")

    def test_image_and_video_previews(self):
        self.client.force_login(self.admin)
        sector = Sector(title="Banks", description="x", icon="bank")
        sector.image.save("bank.png", SimpleUploadedFile("bank.png", png_bytes()), save=True)
        film = BrandFilm(title="Film", text="x")
        film.video.save("film.mp4", SimpleUploadedFile("film.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64), save=True)
        img_page = self.client.get(preview_url(sector.image)).content.decode()
        self.assertIn('<img src="%s"' % sector.image.url, img_page)
        self.assertIn("Sector: Banks", img_page)
        vid_page = self.client.get(preview_url(film.video)).content.decode()
        self.assertIn('<video src="%s"' % film.video.url, vid_page)
        dl = self.client.get(film.video.url + "?download=1")
        self.assertIn("attachment", dl["Content-Disposition"])

    def test_edit_form_current_file_link_opens_preview_in_new_tab(self):
        self.client.force_login(self.admin)
        sector = Sector(title="Banks", description="x", icon="bank")
        sector.image.save("bank.png", SimpleUploadedFile("bank.png", png_bytes()), save=True)
        page = self.client.get(reverse("admin:website_sector_change", args=[sector.pk])).content.decode()
        self.assertIn('href="%s" target="_blank"' % preview_url(sector.image).replace("&", "&amp;"), page)
        self.assertNotIn('<a href="%s">' % sector.image.url, page)

    def test_preview_rejects_paths_outside_media(self):
        self.client.force_login(self.admin)
        for bad in ["", "/etc/passwd", "/private-media/../../manage.py", "/media/../manage.py",
                    "/media/%2e%2e/manage.py", "https://evil.example/x.pdf"]:
            resp = self.client.get(reverse("file-preview"), {"f": bad})
            self.assertEqual(resp.status_code, 404, bad)


# ---------------------------------------------------------------------------
# Distributor programme
# ---------------------------------------------------------------------------


class DistributorTests(Base):
    url = "/api/distributor/"

    def setUp(self):
        from .models import DistributorProgram, District, PoliceStation

        self.program = DistributorProgram.load()
        self.n24 = District.objects.create(name="North 24 Parganas")
        self.kol = District.objects.create(name="Kolkata")
        self.ps = PoliceStation.objects.create(name="Barasat PS", unit="Barasat Police District")
        self.ps.districts.add(self.n24)
        self.kps = PoliceStation.objects.create(name="Alipore PS", unit="Kolkata Police")
        self.kps.districts.add(self.kol)
        self.data = {
            "name": "Rakesh Mondal", "age": "29", "mobile": "9876500011", "whatsapp": "9876500011",
            "email": "rakesh@example.com", "address": "12 Station Road, Barasat, Kolkata 700124",
            "district": "North 24 Parganas", "psId": str(self.ps.pk), "psOther": "", "pincode": "700124",
            "area": "Barasat, Madhyamgram", "education": "Graduate",
            "occupation": "Shop owner", "hasExperience": "yes", "experience": "2 years selling mobile phones",
            "intro": "",
            "consentInterview": "1", "consentTarget": "1",
        }

    def post(self, **changes):
        data = dict(self.data, **changes)
        if "photo" not in data:
            data["photo"] = upload("me.png", png_bytes(), "image/png")
        if "cv" not in data:
            data["cv"] = upload("Rakesh CV.pdf", PDF, "application/pdf")
        return self.client.post(self.url, {k: v for k, v in data.items() if v is not None})

    def test_valid_application_saved_with_private_files(self):
        from .models import DistributorApplication

        resp = self.post()
        self.assertEqual(resp.status_code, 200, resp.content)
        app = DistributorApplication.objects.get()
        self.assertEqual((app.name, app.age, app.territory, app.education, app.status),
                         ("Rakesh Mondal", 29, "Barasat PS", "Graduate", "new"))
        self.assertTrue(app.consent_interview and app.consent_target)
        self.assertEqual(app.cv_original_name, "Rakesh CV.pdf")
        self.assertTrue(app.photo.url.startswith("/private-media/distributor-photos/"))
        self.assertTrue(app.cv.url.startswith("/private-media/distributor-cvs/"))
        self.assertTrue((PRIVATE / app.photo.name).is_file())
        self.assertFalse((MEDIA / app.photo.name).exists())

    def test_intro_can_replace_cv(self):
        from .models import DistributorApplication

        resp = self.post(cv=None, intro="I run a mobile shop in Barasat and know many local shop owners.")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(DistributorApplication.objects.get().cv)

    def test_cv_or_intro_required(self):
        self.assertIn("intro", self.post(cv=None, intro="too short").json()["errors"])

    def test_photo_required_and_must_be_real_image(self):
        self.assertIn("photo", self.post(photo=None).json()["errors"])
        self.assertIn("photo", self.post(photo=upload("me.jpg", b"not an image", "image/jpeg")).json()["errors"])
        self.assertIn("photo", self.post(photo=upload("me.pdf", PDF, "application/pdf")).json()["errors"])

    def test_age_must_be_18_or_more(self):
        self.assertIn("age", self.post(age="17").json()["errors"])
        self.assertIn("age", self.post(age="").json()["errors"])
        self.assertEqual(self.post(age="18").status_code, 200)

    def test_both_consents_required(self):
        errors = self.post(consentInterview="", consentTarget="").json()["errors"]
        self.assertIn("consentInterview", errors)
        self.assertIn("consentTarget", errors)

    def test_other_fields_checked(self):
        expected = {"name", "whatsapp", "email", "address", "district", "pincode", "area", "education", "occupation"}
        errors = self.post(name="", whatsapp="12", email="bad", address="", district="", pincode="", area="",
                           education="PhD from Mars", occupation="").json()["errors"]
        self.assertEqual(set(errors) & expected, expected)

    def test_minimum_qualification_is_higher_secondary(self):
        from . import catalog

        self.assertNotIn("Class 10 (Madhyamik)", catalog.EDUCATION_LEVELS)
        self.assertEqual(catalog.EDUCATION_LEVELS[0], "Higher Secondary (Class 12)")
        self.assertIn("education", self.post(education="Class 10 (Madhyamik)").json()["errors"])
        self.assertIn("education", self.post(education="Below Class 10").json()["errors"])
        self.assertEqual(self.post(education="Higher Secondary (Class 12)").status_code, 200)
        self.assertEqual(build_site_data()["distributor"]["minEducation"], "Higher Secondary (Class 12)")

    def test_experience_yes_needs_description(self):
        self.assertIn("hasExperience", self.post(hasExperience="").json()["errors"])
        self.assertIn("experience", self.post(hasExperience="yes", experience="").json()["errors"])

    def test_experience_no_saves_without_description(self):
        from .models import DistributorApplication

        resp = self.post(hasExperience="no", experience="this text is ignored")
        self.assertEqual(resp.status_code, 200, resp.content)
        app = DistributorApplication.objects.get()
        self.assertFalse(app.has_experience)
        self.assertEqual(app.experience, "")

    def test_experience_yes_is_saved(self):
        from .models import DistributorApplication

        self.post()
        app = DistributorApplication.objects.get()
        self.assertTrue(app.has_experience)
        self.assertEqual(app.experience, "2 years selling mobile phones")

    def test_district_police_station_and_pin_saved(self):
        from .models import DistributorApplication

        self.post()
        app = DistributorApplication.objects.get()
        self.assertEqual((app.district, app.territory, app.police_station_listed, app.pin_code),
                         ("North 24 Parganas", "Barasat PS", True, "700124"))

    def test_police_station_must_belong_to_district(self):
        self.assertIn("territory", self.post(psId=str(self.kps.pk)).json()["errors"])
        self.assertIn("territory", self.post(psId="").json()["errors"])
        self.assertIn("territory", self.post(psId="999999").json()["errors"])
        self.assertIn("district", self.post(district="Delhi").json()["errors"])

    def test_inactive_police_station_rejected(self):
        self.ps.is_active = False
        self.ps.save()
        self.assertIn("territory", self.post().json()["errors"])

    def test_unlisted_police_station_can_be_typed(self):
        from .models import DistributorApplication

        self.assertIn("psOther", self.post(psId="other", psOther="").json()["errors"])
        resp = self.post(psId="other", psOther="Duttapukur PS")
        self.assertEqual(resp.status_code, 200, resp.content)
        app = DistributorApplication.objects.get()
        self.assertEqual((app.territory, app.police_station_listed), ("Duttapukur PS", False))

    def test_pin_code_must_be_west_bengal(self):
        for bad in ["110001", "70012", "7001245", "abcdef", "800001"]:
            self.assertIn("pincode", self.post(pincode=bad).json()["errors"], bad)
        for good in ["700001", "713101", "734001", "743122"]:
            self.assertEqual(self.post(pincode=good).status_code, 200, good)

    def test_site_data_lists_districts_and_stations(self):
        d = {x["name"]: x for x in build_site_data()["distributor"]["districts"]}
        self.assertEqual(d["North 24 Parganas"]["units"],
                         [{"unit": "Barasat Police District", "stations": [[self.ps.pk, "Barasat PS"]]}])
        self.assertEqual(d["Kolkata"]["units"][0]["stations"][0][1], "Alipore PS")

    def test_closed_enrollment_rejects(self):
        from .models import DistributorApplication

        self.program.enrollment_open = False
        self.program.save()
        resp = self.post()
        self.assertEqual(resp.status_code, 400)
        self.assertIn("closed", resp.json()["message"])
        self.assertFalse(DistributorApplication.objects.exists())
        self.assertFalse(build_site_data()["distributor"]["open"])

    def test_site_data_has_programme_settings(self):
        d = build_site_data()["distributor"]
        self.assertEqual((d["newCommission"], d["renewalCommission"], d["target"], d["maxPerTerritory"]),
                         (500, 200, 20, 2))
        self.assertEqual((d["trainingStart"], d["launchDate"]), ("15 December 2026", "1 January 2027"))
        self.assertIn("Graduate", d["education"])
        self.assertEqual(build_site_data()["api"]["distributor"], "/api/distributor/")

    def test_admin_table_detail_and_previews(self):
        from .models import DistributorApplication

        self.post()
        app = DistributorApplication.objects.get()
        admin_user = get_user_model().objects.create_superuser("boss", "boss@example.com", "Str0ng-pass-123")
        self.client.force_login(admin_user)
        listing = self.client.get(reverse("admin:website_distributorapplication_changelist")).content.decode()
        self.assertIn("Rakesh Mondal", listing)
        self.assertIn(preview_url(app.photo), listing.replace("&amp;", "&"))
        page = self.client.get(reverse("admin:website_distributorapplication_change", args=[app.pk])).content.decode()
        for text in ["Preferred territory", "Barasat PS", "North 24 Parganas", "700124", "Graduate", "Consents",
                     "Rakesh CV.pdf"]:
            self.assertIn(text, page)
        self.assertNotIn("download=1", page)
        photo_page = self.client.get(preview_url(app.photo)).content.decode()
        self.assertIn("Distributor photo", photo_page)
        self.assertIn('<img src="%s"' % app.photo.url, photo_page)
        cv_dl = self.client.get(app.cv.url + "?download=1")
        self.assertIn('filename="Rakesh CV.pdf"', cv_dl["Content-Disposition"])
        for name in ["district", "policestation"]:
            for view in ["changelist", "add"]:
                url = reverse("admin:website_%s_%s" % (name, view))
                self.assertEqual(self.client.get(url).status_code, 200, url)
        ps_page = self.client.get(reverse("admin:website_policestation_change", args=[self.ps.pk]))
        self.assertEqual(ps_page.status_code, 200)
        settings_redirect = self.client.get(reverse("admin:website_distributorprogram_changelist"))
        self.assertEqual(settings_redirect.status_code, 302)
        form = self.client.get(settings_redirect["Location"]).content.decode()
        for text in ["Applications open", "Commission per new subscription", "Brochure PDF (English)"]:
            self.assertIn(text, form)
        resp = self.client.post(reverse("admin:website_distributorapplication_changelist"),
                                {"action": "mark_interview", "_selected_action": [app.pk]})
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, "interview")


class DistributorSeedTests(Base):
    def test_seed_adds_programme_with_both_brochures(self):
        from .models import DistributorProgram

        call_command("seed_site", stdout=io.StringIO())
        p = DistributorProgram.objects.get()
        self.assertTrue(p.brochure_english.name.startswith("distributor/"))
        self.assertTrue((MEDIA / p.brochure_bengali.name).is_file())
        self.assertTrue((MEDIA / p.brochure_bengali.name).read_bytes().startswith(b"%PDF"))
        d = build_site_data()["distributor"]["brochures"]
        self.assertTrue(d["en"].endswith(".pdf") and d["bn"].endswith(".pdf"))
        resp = self.client.get(d["bn"])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")

    def test_distributors_are_met_not_interviewed(self):
        """A distributor is a partner: the site says meeting and "not moving forward". Job applicants keep their own words."""
        from .models import DISTRIBUTOR_STATUS_CHOICES
        labels = " ".join(label for _, label in DISTRIBUTOR_STATUS_CHOICES).lower()
        self.assertNotIn("interview", labels)
        self.assertNotIn("not selected", labels)
        js = (Path(__file__).parent / "static" / "website" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Personal meeting", js)
        self.assertNotIn("personal interview", js.lower())

    def test_seed_loads_all_west_bengal_districts_and_police_stations(self):
        from .models import District, PoliceStation

        call_command("seed_site", stdout=io.StringIO())
        self.assertEqual(District.objects.count(), 23)
        self.assertEqual(PoliceStation.objects.count(), 540)
        self.assertFalse(PoliceStation.objects.filter(name__icontains="cyber").exists())
        self.assertFalse(PoliceStation.objects.filter(name__icontains="women").exists())
        for district in District.objects.all():
            self.assertTrue(district.police_stations.exists(), district.name)
        siliguri = PoliceStation.objects.filter(unit="Siliguri Police Commissionerate").first()
        self.assertEqual(sorted(siliguri.districts.values_list("name", flat=True)), ["Darjeeling", "Jalpaiguri"])
        self.assertTrue(PoliceStation.objects.filter(name="Alipore PS", unit="Kolkata Police").exists())
        call_command("seed_site", stdout=io.StringIO())  # running again must not duplicate
        self.assertEqual(PoliceStation.objects.count(), 540)


@override_settings(CACHES=TEST_CACHE, SITE_CACHE_SECONDS=600)
class DistributorCacheTests(Base):
    def test_programme_changes_show_immediately(self):
        from django.core.cache import cache

        from .models import DistributorProgram

        cache.clear()
        self.client.get("/")
        p = DistributorProgram.load()
        p.new_commission = 750
        p.save()
        html = self.client.get("/").content.decode()
        self.assertIn('"newCommission": 750', html)

    def test_police_station_changes_show_immediately(self):
        from django.core.cache import cache

        from .models import District, PoliceStation

        cache.clear()
        d = District.objects.create(name="Nadia")
        self.client.get("/")
        ps = PoliceStation.objects.create(name="Kotwali PS", unit="Krishnanagar Police District")
        ps.districts.add(d)
        self.assertIn("Kotwali PS", self.client.get("/").content.decode())


# ---------------------------------------------------------------------------
# HR Section (employee records)
# ---------------------------------------------------------------------------

VALID_AADHAAR = "234567890124"  # passes the Verhoeff checksum


def hr_form_data(**changes):
    """A complete, valid HR Section admin form submission (creates district/PS/job if needed)."""
    from .models import District, PoliceStation

    district, _ = District.objects.get_or_create(name="North 24 Parganas")
    ps, created = PoliceStation.objects.get_or_create(name="Barasat PS", unit="Barasat Police District")
    ps.districts.add(district)
    job, _ = JobOpening.objects.get_or_create(title="Telecalling Executive", defaults={"department": "Customer Relations"})
    data = {
        "is_active": "on", "first_name": "Rakesh", "last_name": "Mondal", "blood_group": "B+",
        "qualification": "Graduate", "mobile": "9876500011", "whatsapp": "9876500011", "email": "rakesh@example.com",
        "address_line": "12 Station Road", "village_town": "Barasat", "post_office": "Barasat",
        "district": str(district.pk), "police_station": str(ps.pk), "pin_code": "700124", "post": str(job.pk),
        "pan_number": "abcde1234f", "voter_number": "WBX1234567", "aadhaar_number": "2345 6789 0124",
        "passport_number": "", "police_verification_status": "not_required", "has_experience": "no",
        "experience_field": "", "experience_years": "", "other_skills": "",
        "photo": upload("me.png", png_bytes(), "image/png"),
        "education_document": upload("hs.pdf", PDF, "application/pdf"),
        "pan_document": upload("pan.pdf", PDF, "application/pdf"),
        "voter_document": upload("voter.png", png_bytes(), "image/png"),
        "aadhaar_document": upload("aadhaar.pdf", PDF, "application/pdf"),
    }
    data.update(changes)
    return {k: v for k, v in data.items() if v is not None}


class HRSectionTests(Base):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("boss", "boss@example.com", "Str0ng-pass-123")
        self.staff = User.objects.create_user("clerk", "clerk@example.com", "Str0ng-pass-123", is_staff=True)
        from django.contrib.auth.models import Permission

        self.staff.user_permissions.set(Permission.objects.filter(content_type__app_label="website"))
        self.client.force_login(self.admin)
        self.add_url = reverse("admin:website_employee_add")

    def add(self, **changes):
        return self.client.post(self.add_url, hr_form_data(**changes))

    def errors(self, resp):
        self.assertEqual(resp.status_code, 200)
        return resp.context["adminform"].form.errors

    def test_full_record_saved_with_code_and_private_documents(self):
        resp = self.add()
        self.assertEqual(resp.status_code, 302, resp.content.decode()[:3000])
        emp = Employee.objects.get()
        self.assertEqual(emp.code, "REDG-EMP-RAKESH-101")
        self.assertEqual((emp.pan_number, emp.aadhaar_number, emp.voter_number), ("ABCDE1234F", VALID_AADHAAR, "WBX1234567"))
        self.assertEqual((emp.district.name, emp.police_station.name, emp.pin_code), ("North 24 Parganas", "Barasat PS", "700124"))
        for f in ["photo", "education_document", "pan_document", "voter_document", "aadhaar_document"]:
            name = getattr(emp, f).name
            self.assertTrue(name.startswith("hr/"), name)
            self.assertTrue((PRIVATE / name).is_file())
        # not a Field Marketing post: the code is not offered in the Subscription form
        self.assertNotIn("REDG-EMP-RAKESH-101", build_site_data()["executives"])

    def test_required_fields(self):
        data = hr_form_data()
        for name in ["pan_number", "aadhaar_document", "photo", "blood_group", "post", "district", "has_experience"]:
            data.pop(name)
        errors = self.errors(self.client.post(self.add_url, data))
        for name in ["pan_number", "aadhaar_document", "photo", "blood_group", "post", "district", "has_experience"]:
            self.assertIn(name, errors)
        self.assertFalse(Employee.objects.exists())

    def test_identity_numbers_are_checked(self):
        errors = self.errors(self.add(pan_number="ABC123", aadhaar_number="234567890121", voter_number="X1",
                                      passport_number="12345", pin_code="110001"))
        for name in ["pan_number", "aadhaar_number", "voter_number", "passport_number", "pin_code"]:
            self.assertIn(name, errors)

    def test_passport_is_optional_but_checked(self):
        self.assertEqual(self.add(passport_number="A1234567",
                                  passport_document=upload("pp.pdf", PDF, "application/pdf")).status_code, 302)
        self.assertEqual(Employee.objects.get().passport_number, "A1234567")
        errors = self.errors(self.add(first_name="Sayan", passport_number="",
                                      passport_document=upload("pp.pdf", PDF, "application/pdf")))
        self.assertIn("passport_number", errors)

    def test_upload_types(self):
        errors = self.errors(self.add(photo=upload("me.pdf", PDF, "application/pdf"),
                                      education_document=upload("hs.png", png_bytes(), "image/png"),
                                      pan_document=upload("pan.pdf", b"not a pdf", "application/pdf")))
        for name in ["photo", "education_document", "pan_document"]:
            self.assertIn(name, errors)

    def test_police_verification_rules_for_cctv_monitoring(self):
        cctv = JobOpening.objects.create(title="CCTV Monitoring Executive", department="Monitoring Operations")
        errors = self.errors(self.add(post=str(cctv.pk), police_verification_status="not_required"))
        self.assertIn("police_verification_status", errors)
        errors = self.errors(self.add(post=str(cctv.pk), police_verification_status="submitted"))
        self.assertIn("police_verification_document", errors)
        resp = self.add(post=str(cctv.pk), police_verification_status="pending")
        self.assertEqual(resp.status_code, 302, resp.content.decode()[:2000])
        emp = Employee.objects.get()
        self.assertEqual(emp.police_verification_due, timezone.localdate() + timedelta(days=30))
        resp = self.add(first_name="Sayan", post=str(cctv.pk), police_verification_status="submitted",
                        police_verification_document=upload("pv.pdf", PDF, "application/pdf"))
        self.assertEqual(resp.status_code, 302)
        self.assertIsNone(Employee.objects.get(first_name="Sayan").police_verification_due)

    def test_other_posts_may_skip_police_verification(self):
        self.assertEqual(self.add(police_verification_status="not_required").status_code, 302)

    def test_experience_yes_needs_field_and_years(self):
        errors = self.errors(self.add(has_experience="yes", experience_field="", experience_years=""))
        self.assertIn("experience_field", errors)
        self.assertIn("experience_years", errors)
        self.assertEqual(self.add(has_experience="yes", experience_field="Security guard",
                                  experience_years="2.5").status_code, 302)
        emp = Employee.objects.get()
        self.assertEqual((emp.experience_field, float(emp.experience_years)), ("Security guard", 2.5))
        emp.has_experience = "no"
        emp.save()
        emp.refresh_from_db()
        self.assertEqual((emp.experience_field, emp.experience_years), ("", None))

    def test_police_station_must_match_district(self):
        from .models import District, PoliceStation

        kol = District.objects.create(name="Kolkata")
        kps = PoliceStation.objects.create(name="Alipore PS", unit="Kolkata Police")
        kps.districts.add(kol)
        errors = self.errors(self.add(police_station=str(kps.pk)))
        self.assertIn("police_station", errors)

    def test_list_page_and_overdue_label(self):
        cctv = JobOpening.objects.create(title="CCTV Monitoring Executive", department="Monitoring Operations")
        self.add(post=str(cctv.pk), police_verification_status="pending")
        Employee.objects.update(police_verification_due=timezone.localdate() - timedelta(days=1))
        page = self.client.get(reverse("admin:website_employee_changelist")).content.decode()
        self.assertIn("OVERDUE since", page)
        self.assertIn("HR Section", page)
        overdue = self.client.get(reverse("admin:website_employee_changelist") + "?pv=overdue").content.decode()
        self.assertIn("REDG-EMP-RAKESH-101", overdue)
        detail = self.client.get(reverse("admin:website_employee_change", args=[Employee.objects.get().pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertIn("website/admin/hr.js", detail.content.decode())

    def test_only_superusers_can_use_hr_section_and_documents(self):
        self.add()
        emp = Employee.objects.get()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("admin:website_employee_changelist")).status_code, 403)
        self.assertEqual(self.client.get(self.add_url).status_code, 403)
        self.assertNotIn("HR Section", self.client.get(reverse("admin:index")).content.decode())
        self.assertEqual(self.client.get(emp.aadhaar_document.url).status_code, 403)
        self.assertEqual(self.client.get(preview_url(emp.aadhaar_document)).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(emp.aadhaar_document.url).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(emp.aadhaar_document.url).status_code, 200)
        page = self.client.get(preview_url(emp.aadhaar_document)).content.decode()
        self.assertIn("REDG-EMP-RAKESH-101-aadhaar.pdf", page)

    def test_staff_can_still_open_non_hr_files(self):
        JobOpening.objects.create(title="HR Executive", department="HR")
        Client().post("/api/apply/", {
            "position": "HR Executive", "name": "Mitra", "phone": "9876543210", "email": "m@example.com",
            "exp": "Fresher", "address": "Kolkata", "postOffice": "PO", "police": "PS", "clean": "1",
            "cv": upload("cv.pdf", PDF, "application/pdf"),
        })
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(JobApplication.objects.get().cv.url).status_code, 200)


# ---------------------------------------------------------------------------
# Job sharing (WhatsApp / social media previews)
# ---------------------------------------------------------------------------


class JobShareTests(Base):
    JTYPE = "Full-Time / Contractual / Case-to-case contract"

    def setUp(self):
        self.job = JobOpening.objects.create(
            title="CCTV Technician / CCTV Fitter", department="Technical Department", job_type=self.JTYPE,
            summary="CCTV Installation, Maintenance & Technical Support",
        )

    def meta(self, html, prop):
        m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % re.escape(prop), html)
        return m and m.group(1)

    def json_ld(self, html):
        raw = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
        return {item["@type"]: item for item in json.loads(raw)["@graph"]}

    def test_site_data_has_share_links(self):
        job = next(j for j in build_site_data()["jobs"] if j["title"] == self.job.title)
        self.assertEqual(job["slug"], "cctv-technician-cctv-fitter")
        self.assertEqual(job["share"], "https://www.redeyedigiguard.com/careers/cctv-technician-cctv-fitter/")
        self.assertEqual(build_site_data()["careersShare"], "https://www.redeyedigiguard.com/careers/")

    def test_salary_timing_and_details(self):
        job = JobOpening.objects.create(
            title="CCTV Observer", department="Surveillance Operations", job_type="Full-Time",
            monthly_salary=13000, duty_timing="10:30 PM – 6:30 AM", shift="Night Shift",
            responsibilities="■ Monitor CCTV camera footage in real time.\n\n- Identify and report suspicious activities.\n",
            requirements="Responsible and disciplined.\nAbility to work night shifts.",
        )
        job.full_clean()
        self.assertEqual(job.responsibility_list, ["Monitor CCTV camera footage in real time.",
                                                   "Identify and report suspicious activities."])
        data = next(j for j in build_site_data()["jobs"] if j["title"] == "CCTV Observer")
        self.assertEqual((data["salary"], data["timing"], data["shift"]), (13000, "10:30 PM – 6:30 AM", "Night Shift"))
        self.assertEqual(data["needs"], ["Responsible and disciplined.", "Ability to work night shifts."])
        html = self.client.get("/careers/cctv-observer/").content.decode()
        self.assertIn("₹13,000 per month", self.meta(html, "og:description"))
        self.assertIn("Night Shift", self.meta(html, "og:description"))
        posting = self.json_ld(html)["JobPosting"]
        self.assertEqual(posting["baseSalary"]["currency"], "INR")
        self.assertEqual(posting["baseSalary"]["value"], {"@type": "QuantitativeValue", "value": 13000, "unitText": "MONTH"})
        self.assertEqual(posting["workHours"], "10:30 PM – 6:30 AM (Night Shift)")
        self.assertIn("Monitor CCTV camera footage in real time.", posting["responsibilities"])
        self.assertIn("<li>Ability to work night shifts.</li>", posting["description"])
        # admin shows the new inputs
        admin = get_user_model().objects.create_superuser("boss2", "b2@example.com", "Str0ng-pass-123")
        self.client.force_login(admin)
        form = self.client.get(reverse("admin:website_jobopening_change", args=[job.pk])).content.decode()
        for name in ["monthly_salary", "duty_timing", "shift", "responsibilities", "requirements"]:
            self.assertIn('name="%s"' % name, form)

    def test_job_without_salary_hides_it(self):
        html = self.client.get("/careers/cctv-technician-cctv-fitter/").content.decode()
        posting = self.json_ld(html)["JobPosting"]
        self.assertNotIn("baseSalary", posting)
        self.assertNotIn("workHours", posting)

    def test_distributor_share_link_has_preview(self):
        url = build_site_data()["distributorShare"]
        self.assertEqual(url, "https://www.redeyedigiguard.com/distributor/")
        html = self.client.get("/distributor/").content.decode()
        self.assertEqual(self.meta(html, "og:url"), url)
        self.assertIn("Distributor", self.meta(html, "og:title"))
        self.assertTrue(self.meta(html, "og:image").startswith(
            "https://www.redeyedigiguard.com/static/website/share/distributor-card.jpg"))
        with Image.open(finders.find("website/share/distributor-card.jpg")) as img:
            self.assertEqual(img.size, (1200, 630))

    def test_job_page_preview_and_job_posting(self):
        resp = self.client.get("/careers/cctv-technician-cctv-fitter/")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        # the full website (React app) is served at the job's own address
        self.assertIn('<div id="root"></div>', html)
        self.assertIn("CCTV Technician / CCTV Fitter", self.meta(html, "og:title"))
        self.assertIn("Kolkata", re.search(r"<title>(.*?)</title>", html).group(1))
        self.assertIn(self.JTYPE, self.meta(html, "og:description"))
        self.assertIn("Technical Department", self.meta(html, "og:description"))
        image = self.meta(html, "og:image")
        self.assertTrue(image.startswith("https://www.redeyedigiguard.com/static/website/share/careers-card.jpg"))
        self.assertEqual(self.meta(html, "og:url"), "https://www.redeyedigiguard.com/careers/cctv-technician-cctv-fitter/")
        self.assertIn('<link rel="canonical" href="https://www.redeyedigiguard.com/careers/cctv-technician-cctv-fitter/">', html)
        self.assertEqual(self.meta(html, "twitter:card"), "summary_large_image")
        self.assertIsNone(self.meta(html, "robots"))
        # Google for Jobs
        posting = self.json_ld(html)["JobPosting"]
        self.assertEqual(posting["title"], "CCTV Technician / CCTV Fitter")
        self.assertEqual(posting["employmentType"], ["FULL_TIME", "CONTRACTOR"])
        self.assertEqual(posting["datePosted"], self.job.posted_on.isoformat())
        self.assertEqual(posting["hiringOrganization"]["name"], "Red Eye Digi Guard Private Limited")
        self.assertEqual(posting["jobLocation"]["address"]["postalCode"], "700157")
        self.assertIn("CCTV Installation, Maintenance &amp; Technical Support", posting["description"])
        crumbs = self.json_ld(html)["BreadcrumbList"]["itemListElement"]
        self.assertEqual([c["name"] for c in crumbs], ["Home", "Careers", "CCTV Technician / CCTV Fitter"])
        # the preview image is a proper 1200x630 picture
        with Image.open(finders.find("website/share/careers-card.jpg")) as img:
            self.assertEqual(img.size, (1200, 630))

    def test_closed_or_unknown_job_shows_careers_as_404(self):
        self.job.is_active = False
        self.job.save()
        for url in ["/careers/cctv-technician-cctv-fitter/", "/careers/no-such-job/"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 404, url)  # search engines drop it...
            html = resp.content.decode()
            self.assertIn('<div id="root"></div>', html)  # ...but visitors still get the Careers page
            self.assertIn("Careers at", self.meta(html, "og:title"))
            self.assertEqual(self.meta(html, "robots"), "noindex")
            self.assertNotIn("JobPosting", html)
        resp = self.client.get("/careers/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Careers at", self.meta(resp.content.decode(), "og:title"))

    def test_home_page_has_logo_preview(self):
        html = self.client.get("/").content.decode()
        self.assertTrue(self.meta(html, "og:image").startswith("https://www.redeyedigiguard.com/static/website/share/site-card.jpg"))
        self.assertEqual(self.meta(html, "twitter:card"), "summary_large_image")


# ---------------------------------------------------------------------------
# Search engines: titles, structured data, robots.txt, sitemap, favicon
# ---------------------------------------------------------------------------


class SeoTests(Base):
    def meta(self, html, prop):
        m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % re.escape(prop), html)
        return m and m.group(1)

    def graph(self, html):
        raw = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
        return {item["@type"]: item for item in json.loads(raw)["@graph"]}

    def test_home_title_description_and_organization(self):
        html = self.client.get("/").content.decode()
        self.assertIn("<title>Overnight CCTV Monitoring in Kolkata | RedEye Digi Guard</title>", html)
        self.assertIn("Kolkata", self.meta(html, "description"))
        self.assertLessEqual(len(self.meta(html, "description")), 160)
        self.assertIn('<link rel="canonical" href="https://www.redeyedigiguard.com/">', html)
        graph = self.graph(html)
        org = graph["LocalBusiness"]
        self.assertEqual(org["logo"]["url"], "https://www.redeyedigiguard.com/static/website/icons/icon-512.png")
        self.assertEqual(org["address"]["postalCode"], "700157")
        self.assertEqual(graph["WebSite"]["name"], "RedEye Digi Guard")
        # no more big inline images in the page
        self.assertNotIn("data:image", html)
        self.assertLess(len(html.encode()), 40_000)

    def test_google_search_console_file(self):
        resp = self.client.get("/google22182f43515e6d79.html")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content.decode(), "google-site-verification: google22182f43515e6d79.html")
        self.assertEqual(self.client.get("/google0000000000000000.html").status_code, 404)
        self.assertIn('<meta name="google-site-verification" content="TD1bZDNeHe635q_ky14ZmMuIIUNvwEsc4RlrUgcWXSc">',
                      self.client.get("/").content.decode())

    def test_favicon_for_google(self):
        html = self.client.get("/").content.decode()
        self.assertIn('<link rel="icon" href="/favicon.ico" sizes="48x48">', html)
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/x-icon")
        with Image.open(io.BytesIO(resp.content)) as ico:
            self.assertIn((48, 48), ico.info["sizes"])
        for name, size in [("favicon-96.png", 96), ("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)]:
            with Image.open(finders.find("website/icons/" + name)) as img:
                self.assertEqual(img.size, (size, size), name)

    def test_careers_and_distributor_pages(self):
        JobOpening.objects.create(title="Telecalling Executive", department="Customer Relations")
        for url, words in [("/careers/", "Careers"), ("/distributor/", "Distributor")]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            html = resp.content.decode()
            self.assertIn(words, re.search(r"<title>(.*?)</title>", html).group(1))
            self.assertIn('<link rel="canonical" href="https://www.redeyedigiguard.com%s">' % url, html)
            self.assertIn('<div id="root"></div>', html)
        careers = self.client.get("/careers/").content.decode()
        self.assertIn('href="https://www.redeyedigiguard.com/careers/telecalling-executive/"', careers)  # noscript list
        dist = self.client.get("/distributor/").content.decode()
        self.assertIn("₹500", self.meta(dist, "description"))
        self.assertIn("distributor-card.jpg", self.meta(dist, "og:image"))
        self.assertEqual(self.client.get("/distributor/extra/").status_code, 404)

    def test_section_pages_have_their_own_address_title_and_description(self):
        """/services/, /sectors/, /plans/, /subscribe/, /contact/: separate pages Google can list (sitelinks)."""
        s = SiteSettings.load()
        seen = set()
        for url, words, crumb in [("/services/", "Monitoring Services", "Our Services"),
                                  ("/sectors/", "Shops, Banks", "Sectors We Protect"),
                                  ("/plans/", "Plans & Prices", "Plans & Pricing"),
                                  ("/subscribe/", "Subscribe Online", "Subscribe Online"),
                                  ("/contact/", "Contact Us", "Contact Us")]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            html = resp.content.decode()
            title = re.search(r"<title>(.*?)</title>", html).group(1)
            self.assertIn(html_lib.escape(words), title, url)
            desc = self.meta(html, "description")
            self.assertLessEqual(len(desc), 160, url)
            self.assertNotIn((title, desc), seen)  # every page its own title and description
            seen.add((title, desc))
            self.assertIn('<link rel="canonical" href="https://www.redeyedigiguard.com%s">' % url, html)
            crumbs = self.graph(html)["BreadcrumbList"]["itemListElement"]
            self.assertEqual([c["name"] for c in crumbs], ["Home", crumb], url)
            self.assertIn('<a href="https://www.redeyedigiguard.com/plans/">Plans &amp; Pricing</a>', html)  # noscript
        self.assertIn("₹{:,}".format(s.monthly_rate), self.meta(self.client.get("/plans/").content.decode(),
                                                                  "description"))
        self.assertIn("11 PM to 6 AM", self.meta(self.client.get("/services/").content.decode(), "description"))
        self.assertEqual(self.client.get("/plans/extra/").status_code, 404)

    def test_robots_txt(self):
        resp = self.client.get("/robots.txt")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("Disallow: /admin/", body)
        self.assertIn("Disallow: /api/", body)
        self.assertIn("Sitemap: https://www.redeyedigiguard.com/sitemap.xml", body)

    def test_sitemap_lists_pages_and_open_jobs(self):
        JobOpening.objects.create(title="Telecalling Executive", department="Customer Relations")
        JobOpening.objects.create(title="Old Job", department="X", is_active=False)
        resp = self.client.get("/sitemap.xml")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp["Content-Type"].startswith("application/xml"))
        locs = re.findall(r"<loc>(.*?)</loc>", resp.content.decode())
        self.assertEqual(locs, [
            "https://www.redeyedigiguard.com/",
            "https://www.redeyedigiguard.com/services/",
            "https://www.redeyedigiguard.com/sectors/",
            "https://www.redeyedigiguard.com/plans/",
            "https://www.redeyedigiguard.com/subscribe/",
            "https://www.redeyedigiguard.com/contact/",
            "https://www.redeyedigiguard.com/careers/",
            "https://www.redeyedigiguard.com/distributor/",
            "https://www.redeyedigiguard.com/privacy-policy/",
            "https://www.redeyedigiguard.com/terms-and-conditions/",
            "https://www.redeyedigiguard.com/refund-policy/",
            "https://www.redeyedigiguard.com/delivery-policy/",
            "https://www.redeyedigiguard.com/careers/telecalling-executive/",
        ])

    def test_privacy_policy_page(self):
        s = SiteSettings.load()
        s.legal_name, s.email = "RedEye <Digi> Guard Pvt. Ltd.", "info@redeyedigiguard.com"
        s.save()
        resp = self.client.get("/privacy-policy/")
        self.assertEqual(resp.status_code, 200)
        page = resp.content.decode()
        for text in ("Privacy Policy", "We never sell, rent, trade or give away your personal data",
                     "When data leaves RedEye Digi Guard", "Digital Personal Data Protection Act, 2023",
                     "it is not recorded", "info@redeyedigiguard.com", "<ul>", "<b>Accounts</b>"):
            self.assertIn(text, page)
        self.assertIn("RedEye &lt;Digi&gt; Guard", page)  # settings are escaped
        self.assertNotIn("<Digi>", page)
        self.assertNotIn("{legal}", page)
        # the same policy as a PDF ("Download PDF"), with a version stamp so CloudFront serves a changed file at once
        self.assertIn("/static/website/docs/RedEye-Digi-Guard-Privacy-Policy.pdf?v=", page)
        pdf = finders.find("website/docs/RedEye-Digi-Guard-Privacy-Policy.pdf")
        self.assertTrue(pdf and open(pdf, "rb").read(5) == b"%PDF-")
        # linked from the website footer (Service Hours) and the portal login pages
        app = open(finders.find("website/js/app.js"), encoding="utf-8").read()
        self.assertIn('href: "/privacy-policy/"', app)
        self.assertContains(self.client.get("/erp/login/"), 'href="/privacy-policy/"')
        self.assertContains(self.client.get("/client/login/"), 'href="/privacy-policy/"')

    def test_policy_pages_for_the_payment_gateway(self):
        s = SiteSettings.load()
        s.legal_name, s.email = "RedEye <Digi> Guard Pvt. Ltd.", "info@redeyedigiguard.com"
        s.save()
        pages = {"/terms-and-conditions/": ["Terms &amp; Conditions", "11:00 PM to 6:00 AM", "HDFC Bank",
                                            "₹4,500 per camera per month", "courts at Kolkata"],
                 "/refund-policy/": ["Refund &amp; Cancellation Policy", "at least 5 months", "up to 60%",
                                     "within 7 working days", "Request a refund"],
                 "/delivery-policy/": ["Delivery &amp; Installation Policy", "We do not ship by courier",
                                       "15 days after your payment", "West Bengal"]}
        for url, texts in pages.items():
            page = self.client.get(url).content.decode()
            for text in texts + ["info@redeyedigiguard.com", "RedEye &lt;Digi&gt; Guard", 'href="/privacy-policy/"']:
                self.assertIn(text, page, url)
            self.assertNotIn("<Digi>", page)
            self.assertNotIn("{", page.split("<body>")[1].split("<style>")[0], url)  # every value filled in
            self.assertIn('<link rel="canonical" href="https://www.redeyedigiguard.com%s">' % url, page)
        # linked from the footer, the privacy page, and the online payment box
        app = open(finders.find("website/js/app.js"), encoding="utf-8").read()
        for url in pages:
            self.assertIn('"%s"' % url, app)
            self.assertContains(self.client.get("/privacy-policy/"), 'href="%s"' % url)
        self.assertIn("By paying you agree to our", app)
        self.assertIn("Online payment through HDFC Bank opens very soon", app)  # Pay now shown before the keys

    @override_settings(ALLOWED_HOSTS=["www.redeyedigiguard.com", "origin.redeyedigiguard.com"])
    def test_only_the_real_address_is_indexed(self):
        www = self.client.get("/", HTTP_HOST="www.redeyedigiguard.com")
        self.assertFalse(www.has_header("X-Robots-Tag"))
        origin = self.client.get("/", HTTP_HOST="origin.redeyedigiguard.com")
        self.assertEqual(origin["X-Robots-Tag"], "noindex, nofollow")
        admin = self.client.get("/admin/login/", HTTP_HOST="www.redeyedigiguard.com")
        self.assertEqual(admin["X-Robots-Tag"], "noindex, nofollow")

    def test_custom_title_is_kept(self):
        s = SiteSettings.load()
        s.page_title = "My own title"
        s.save()
        self.assertIn("<title>My own title</title>", self.client.get("/").content.decode())


class GstinTests(TestCase):
    def test_valid_gstin_and_its_pan(self):
        from .validators import clean_gstin
        self.assertEqual(clean_gstin(" 19abcde1234f1zx "), "19ABCDE1234F1ZX")
        self.assertEqual(clean_gstin("19ABCDE1234F1ZX", pan="ABCDE1234F"), "19ABCDE1234F1ZX")
        with self.assertRaisesMessage(ValueError, "must contain the vendor's PAN"):
            clean_gstin("19ABCDE1234F1ZX", pan="PQRSX6789K")
        with self.assertRaisesMessage(ValueError, "not valid"):
            clean_gstin("19ABCDE1234F1ZY")  # wrong check character
        with self.assertRaisesMessage(ValueError, "15-character"):
            clean_gstin("19ABCDE1234F1")


# ---------------------------------------------------------------------------
# West Bengal places: District → police / fire stations, PIN code → post offices
# ---------------------------------------------------------------------------

class PlacesTests(Base):
    def setUp(self):
        from .models import District, FireStation, PoliceStation, PostOffice
        cache.clear()
        self.n24 = District.objects.get_or_create(name="North 24 Parganas")[0]
        kol = District.objects.get_or_create(name="Kolkata")[0]
        ps = PoliceStation.objects.create(name="Baguiati", unit="Bidhannagar Police Commissionerate")
        ps.districts.add(self.n24)
        FireStation.objects.create(name="Salt Lake", district=self.n24)
        FireStation.objects.create(name="Free School Street", district=kol)
        FireStation.objects.create(name="Old Closed Station", district=self.n24, is_active=False)
        PostOffice.objects.all().delete()  # only this test's offices (the seed migration loads the real list)
        PostOffice.objects.create(name="Noapara", pin="700157", kind="BO", district=self.n24)
        PostOffice.objects.create(name="Kaikhali", pin="700157", kind="SO", district=self.n24)
        PostOffice.objects.create(name="Hidden", pin="700157", district=self.n24, is_active=False)

    def test_site_data_lists_police_and_fire_stations_by_district(self):
        cache.clear()
        places = {d["name"]: d for d in build_site_data()["places"]}
        self.assertIn("Baguiati", places["North 24 Parganas"]["police"])
        self.assertEqual(places["North 24 Parganas"]["fire"], ["Salt Lake"])  # inactive ones hidden
        self.assertEqual(places["Kolkata"]["fire"], ["Free School Street"])
        self.assertEqual(build_site_data()["api"]["postOffices"], "/api/post-offices/")

    def test_post_offices_of_a_pin(self):
        r = self.client.get("/api/post-offices/?pin=700157")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ok": True, "pin": "700157", "offices": ["Kaikhali", "Noapara"],
                                    "district": "North 24 Parganas"})
        self.assertIn("max-age", r["Cache-Control"])
        self.assertEqual(self.client.get("/api/post-offices/?pin=999999").json()["offices"], [])
        self.assertEqual(self.client.get("/api/post-offices/?pin=12ab").status_code, 400)
        self.assertEqual(self.client.post("/api/post-offices/?pin=700157").status_code, 405)

    def test_admin_lists_and_edits_places(self):
        from django.contrib.auth import get_user_model
        from .models import PostOffice
        boss = get_user_model().objects.create_superuser("boss-places", "b@example.com", "Strong-pass-77")
        self.client.force_login(boss)
        self.assertContains(self.client.get("/admin/website/postoffice/?q=700157"), "Kaikhali")
        self.assertContains(self.client.get("/admin/website/firestation/"), "Free School Street")
        self.client.get("/api/post-offices/?pin=700157")  # cached now
        po = PostOffice.objects.get(name="Kaikhali")
        r = self.client.post("/admin/website/postoffice/%d/change/" % po.pk, {
            "name": "Kaikhali Bazar", "pin": "700157", "kind": "SO", "district": self.n24.pk, "is_active": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("Kaikhali Bazar", self.client.get("/api/post-offices/?pin=700157").json()["offices"])
