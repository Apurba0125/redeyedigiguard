"""
Django settings for the RedEye Digi Guard website.

Configuration comes from environment variables (or a local `.env` file next to
manage.py). See `.env.example` for every option.
"""
import hashlib
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    """Minimal .env loader (KEY=value per line); real environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-change-me"
    else:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY (see .env.example).")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

try:
    import whitenoise  # noqa: F401

    HAS_WHITENOISE = True
except ImportError:  # pragma: no cover - optional dependency
    HAS_WHITENOISE = False

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "website",
    "erp",
]

# ---- ERP staff portal (/erp/) ----
AUTHENTICATION_BACKENDS = [
    "erp.auth.MobileNumberBackend",            # staff: mobile number + password
    "django.contrib.auth.backends.ModelBackend",  # Super Admin / admin: username + password
]
LOGIN_URL = "/erp/login/"
# ERP_DEFAULT_PASSWORD: the first password of every new or reset login (staff and client portal). It is emailed
# with the user ID (mobile number); nobody can keep it — they must choose their own at the first login. Kept only in
# the server's .env, never in the code. Empty: each login gets a random one-time first password instead.
ERP_DEFAULT_PASSWORD = os.environ.get("ERP_DEFAULT_PASSWORD", "")
ERP_DAILY_VISIT_TARGET = int(os.environ.get("ERP_DAILY_VISIT_TARGET", "6"))
# staff must check in (attendance) before they can use their work pages; "0" switches the gate off
ERP_ATTENDANCE_GATE = os.environ.get("ERP_ATTENDANCE_GATE", "1") == "1"
# automatic alerts (missed checks, check-in / check-out); also run them with: python manage.py erp_alerts
ERP_AUTO_ALERTS = os.environ.get("ERP_AUTO_ALERTS", "1") == "1"
# clients can reset a forgotten portal password with a link sent to their email
CLIENT_EMAIL_RESET = os.environ.get("CLIENT_EMAIL_RESET", "1") == "1"

# HDFC Bank SmartGateway (website/gateway.py): the subscription amount and renewals are paid online; the asset cost
# stays cash / cheque. HDFC_SG_MODE: "uat" (HDFC's test system), "live", "off", or "simulator" (a built-in test
# checkout — works only with DJANGO_DEBUG=1, i.e. on a developer's computer). Empty: the simulator when DEBUG is on,
# otherwise off (the UPI QR is used). The keys come from HDFC and stay only in the server's .env.
HDFC_SG_MODE = os.environ.get("HDFC_SG_MODE", "").strip().lower()
HDFC_SG_MERCHANT_ID = os.environ.get("HDFC_SG_MERCHANT_ID", "")
HDFC_SG_API_KEY = os.environ.get("HDFC_SG_API_KEY", "")
HDFC_SG_CLIENT_ID = os.environ.get("HDFC_SG_CLIENT_ID", "")  # payment_page_client_id; empty: HDFC's usual one
HDFC_SG_BASE_URL = os.environ.get("HDFC_SG_BASE_URL", "").rstrip("/")  # empty: HDFC's address for the mode
# the dashboard's response key: with it, the signature of every answer brought back by the browser must be right
HDFC_SG_RESPONSE_KEY = os.environ.get("HDFC_SG_RESPONSE_KEY", "")
HDFC_SG_WEBHOOK_USER = os.environ.get("HDFC_SG_WEBHOOK_USER", "")
HDFC_SG_WEBHOOK_PASSWORD = os.environ.get("HDFC_SG_WEBHOOK_PASSWORD", "")
if "test" in sys.argv[1:2]:  # the automatic tests never call HDFC, even with a key in .env
    HDFC_SG_MODE, HDFC_SG_MERCHANT_ID, HDFC_SG_API_KEY, HDFC_SG_RESPONSE_KEY = "", "", "", ""

# Live stream (erp/live.py): the free MediaMTX streaming server runs next to the site.
# The broadcasting browser sends the picture to LIVE_WEBRTC_URL; clients' browsers watch it from LIVE_HLS_URL;
# the site asks LIVE_API_URL (server side only) whether the picture is arriving. MediaMTX asks the site who may
# publish / watch at /live/auth/?secret=LIVE_AUTH_SECRET (write its config with: python manage.py live_config).
LIVE_ENABLED = os.environ.get("LIVE_ENABLED", "1") == "1"
LIVE_WEBRTC_URL = os.environ.get("LIVE_WEBRTC_URL", "http://127.0.0.1:8889").rstrip("/")
LIVE_HLS_URL = os.environ.get("LIVE_HLS_URL", "http://127.0.0.1:8888").rstrip("/")
LIVE_API_URL = os.environ.get("LIVE_API_URL", "http://127.0.0.1:9997").rstrip("/")
LIVE_AUTH_SECRET = os.environ.get("LIVE_AUTH_SECRET", "") or hashlib.sha256(
    ("redeye-live:" + (SECRET_KEY or "local")).encode()).hexdigest()[:40]
# testing only: "1" lets clients watch whenever the stream is on (normally only during the night)
LIVE_ANY_TIME = os.environ.get("LIVE_ANY_TIME", "0") == "1"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    *(["whitenoise.middleware.WhiteNoiseMiddleware"] if HAS_WHITENOISE else []),
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "website.middleware.RobotsTagMiddleware",
    "website.middleware.SecurityHeadersMiddleware",
    "erp.middleware.ForcePasswordChangeMiddleware",
    "erp.middleware.AlertsTickMiddleware",
]

# The address search engines should list; any other host name (origin.…, the IP address)
# is served with "X-Robots-Tag: noindex" (website/middleware.py).
CANONICAL_HOST = os.environ.get("DJANGO_CANONICAL_HOST", "www.redeyedigiguard.com").lower()

ROOT_URLCONF = "redeye.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Project-wide overrides (admin/base_site.html adds the CSRF token refresh to the admin).
        "DIRS": [BASE_DIR / "redeye" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "redeye.wsgi.application"

# Database: MySQL in production (DJANGO_DB_ENGINE=mysql in the server's .env),
# SQLite on your own computer (the default — nothing to install).
DB_ENGINE = os.environ.get("DJANGO_DB_ENGINE", "sqlite").strip().lower()
if DB_ENGINE == "mysql":
    _missing = [k for k in ("DJANGO_DB_NAME", "DJANGO_DB_USER", "DJANGO_DB_PASSWORD") if not os.environ.get(k)]
    if _missing:
        raise ImproperlyConfigured("MySQL is selected but these settings are missing: " + ", ".join(_missing))
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.environ["DJANGO_DB_NAME"],
            "USER": os.environ["DJANGO_DB_USER"],
            "PASSWORD": os.environ["DJANGO_DB_PASSWORD"],
            "HOST": os.environ.get("DJANGO_DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DJANGO_DB_PORT", "3306"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {
                # utf8mb4 = full Unicode (₹, Bengali names, emoji)
                "charset": "utf8mb4",
                "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
                # Django's recommended level for MySQL (no stale reads inside the row locks of the workflows)
                "isolation_level": "read committed",
            },
            "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci"},
        }
    }
    if DEBUG:
        # the server (MySQL) never runs with DEBUG on: it would show settings and code to anyone on an error page
        raise ImproperlyConfigured("DJANGO_DEBUG must be off on the server (DJANGO_DB_ENGINE=mysql).")
elif DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DJANGO_DB_PATH", str(BASE_DIR / "db.sqlite3")),
            # wait instead of failing when two requests write at the same moment
            "OPTIONS": {"timeout": 20},
        }
    }
else:
    raise ImproperlyConfigured("DJANGO_DB_ENGINE must be 'sqlite' or 'mysql'.")

# Cache shared by all app processes (file based, no extra service). The home-page data is
# cached for SITE_CACHE_SECONDS and cleared immediately when content is saved in the admin.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.environ.get("DJANGO_CACHE_DIR", str(BASE_DIR / "cache")),
        "TIMEOUT": 300,
    }
}
SITE_CACHE_SECONDS = int(os.environ.get("DJANGO_SITE_CACHE_SECONDS", "60"))

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# ---- Static files (CSS/JS of the site and the admin) ----
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedStaticFilesStorage"
            if HAS_WHITENOISE and not DEBUG
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

# ---- Public media: files uploaded in the admin and shown on the website ----
# (sector photos, brand film video/poster, job-description PDFs)
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("DJANGO_MEDIA_ROOT", BASE_DIR / "media"))
# Serve /media/ through Django (with video byte-range support). Turn off when a
# web server such as nginx serves the media folder directly.
SERVE_MEDIA = env_bool("DJANGO_SERVE_MEDIA", True)

# ---- Private media: CVs and payment proofs uploaded by visitors ----
# Never served publicly; only logged-in staff can open them through the admin.
PRIVATE_MEDIA_ROOT = Path(os.environ.get("DJANGO_PRIVATE_MEDIA_ROOT", BASE_DIR / "private_media"))
PRIVATE_MEDIA_URL = "/private-media/"

# Visitor uploads (CV, payment proof) are limited to 5 MB in the views.
UPLOAD_MAX_BYTES = 5 * 1024 * 1024
# Admin uploads such as the brand-film video can be large; Django streams them to disk.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---- Security (production) ----
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Logins last one working day (staff, clients and the admin); closing the browser does not log out.
SESSION_COOKIE_AGE = int(os.environ.get("DJANGO_SESSION_SECONDS", str(12 * 60 * 60)))
SESSION_COOKIE_HTTPONLY = True
# The hourly limits of the public forms, times this number (website/security.py). Leave it at 1 on the live site.
FORM_LIMIT_TIMES = max(1, int(os.environ.get("FORM_LIMIT_TIMES", "1")))
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
# A friendly "page expired" screen instead of Django's bare CSRF error page.
CSRF_FAILURE_VIEW = "erp.views.csrf_failure"
# Behind CloudFront the server is reached as origin.redeyedigiguard.com; a CloudFront function
# passes the visitor's real domain (www.redeyedigiguard.com) in X-Forwarded-Host.
# Only hosts in ALLOWED_HOSTS are accepted either way.
USE_X_FORWARDED_HOST = env_bool("DJANGO_USE_X_FORWARDED_HOST", False)
if not DEBUG:
    SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", False)
    SECURE_REDIRECT_EXEMPT = [r"^live/auth/$"]  # the streaming server asks on this computer, over plain HTTP
    if env_bool("DJANGO_BEHIND_HTTPS_PROXY", False):
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # browsers keep to HTTPS for a year (only www / the domain itself, not other sub-domains)
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", str(365 * 24 * 60 * 60)))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_SUBDOMAINS", False)

# ---- Email (interview invitations, offer and joining letters) ----
# Sent from info@redeyedigiguard.com through its mail server. Put these in the server's .env:
#   EMAIL_HOST=mail.example.com  EMAIL_PORT=465  EMAIL_USE_SSL=1  (or EMAIL_PORT=587 EMAIL_USE_TLS=1)
#   EMAIL_HOST_USER=info@redeyedigiguard.com  EMAIL_HOST_PASSWORD=...
# Without EMAIL_HOST nothing is sent: each email is saved under private_media/sent-emails/ and the ERP
# shows "Email is not set up" so HR knows.
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "RedEye Digi Guard <info@redeyedigiguard.com>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", "info@redeyedigiguard.com")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_CONFIGURED = bool(EMAIL_HOST)
if EMAIL_CONFIGURED:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "465"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "info@redeyedigiguard.com")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", EMAIL_PORT == 465)
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", EMAIL_PORT == 587) and not EMAIL_USE_SSL
    EMAIL_TIMEOUT = 20
else:
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = str(PRIVATE_MEDIA_ROOT / "sent-emails")
# Public site address used in links inside emails (the applicant's "Accept offer" link).
SITE_URL = os.environ.get("SITE_URL", "https://www.redeyedigiguard.com").rstrip("/")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
