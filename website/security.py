"""
Request safety helpers used by the public forms and the logins.

client_ip(): the visitor's real address. On the server every request reaches Django from nginx on the same machine
(REMOTE_ADDR is always 127.0.0.1), so the address comes from X-Forwarded-For: CloudFront adds the visitor's address,
then nginx adds CloudFront's. With a local proxy in front, the visitor is the second-to-last entry (or the only one).
Without a local proxy (your own computer) REMOTE_ADDR is used as it is.

throttle(): a per-address limit for the public forms (spam, fake forms filling the disk, code / email floods).
"""
import ipaddress

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse


def _valid(ip):
    try:
        return str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        return ""


def client_ip(request):
    remote = request.META.get("REMOTE_ADDR") or ""
    try:
        local = ipaddress.ip_address(remote).is_loopback
    except ValueError:
        local = False
    fwd = [p.strip() for p in (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",") if p.strip()]
    if local and fwd:
        # the last entry is the hop just before nginx (CloudFront); the visitor is the one before it
        pick = fwd[-2] if len(fwd) >= 2 else fwd[-1]
        return _valid(pick) or remote or None
    return _valid(remote) or None


def throttle(request, bucket, limit, seconds=3600):
    """True if this address may go on (and counts the try); False once `limit` tries were made in `seconds`.
    FORM_LIMIT_TIMES (.env) multiplies every limit: for the bank's test website, where one office runs many tests."""
    limit *= settings.FORM_LIMIT_TIMES
    key = "rl:%s:%s" % (bucket, client_ip(request) or "?")
    n = cache.get(key, 0)
    if n >= limit:
        return False
    cache.set(key, n + 1, seconds)  # each try keeps the count for `seconds` more
    return True


def too_many(message="Too many tries from your connection. Please wait a while, or call us."):
    return JsonResponse({"ok": False, "errors": {}, "message": message}, status=429)


def csv_safe(value):
    """A cell for a CSV export that a spreadsheet will not run as a formula (=, +, -, @ at the start)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


class _SafeWriter:
    def __init__(self, writer):
        self._w = writer

    def writerow(self, row):
        return self._w.writerow([csv_safe(x) for x in row])

    def writerows(self, rows):
        for row in rows:
            self.writerow(row)


def csv_writer(f, *args, **kwargs):
    """csv.writer whose cells are all passed through csv_safe (names typed on the website cannot become formulas)."""
    import csv

    return _SafeWriter(csv.writer(f, *args, **kwargs))
