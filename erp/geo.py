"""
West Bengal map on the Super Admin's and the Manager's dashboard and in the admin panel ({% wb_map %}): where the employees, distributors, clients and vendors
are from — district by district, then village / town by village / town.

Where each person's place comes from:
  * employee    — the HR record's district, village / town and PIN code;
  * distributor — the district, police station, area and PIN code of the distributor;
  * client      — the Subscription form's PIN code, post office (the village / town) and district;
  * vendor      — "Where the firm is from" on the vendor's page; before that is filled in, the PIN code or the district
                  written in the address, or the only district, the only town's address or the only PIN code the vendor serves.

The name of the village / town gives the dot's place on the map (erp/data/wb_places.json), then the police station or
area. With only a PIN code (erp/data/wb_pins.json) or only a district the dot is marked as approximate. Records without any usable address are listed, not guessed.
The map files are made by docs/build_wb_map.py.
"""
import functools
import json
import math
import os
import re

from django.urls import reverse

KINDS = [("employee", "Employees", "Employee"), ("distributor", "Distributors", "Distributor"),
         ("client", "Clients", "Client"), ("vendor", "Vendors", "Vendor")]
CREDIT = "Districts: geoBoundaries (ODbL). Towns and villages: © OpenStreetMap contributors (ODbL) and GeoNames (CC BY 4.0)."
# other spellings people type or old forms used -> the name on the map
ALIASES = {
    "burdwan": "Purba Bardhaman", "bardhaman": "Purba Bardhaman", "east burdwan": "Purba Bardhaman",
    "east bardhaman": "Purba Bardhaman", "west burdwan": "Paschim Bardhaman", "west bardhaman": "Paschim Bardhaman",
    "coochbehar": "Cooch Behar", "koch bihar": "Cooch Behar", "darjiling": "Darjeeling", "hugli": "Hooghly",
    "haora": "Howrah", "calcutta": "Kolkata", "maldah": "Malda", "puruliya": "Purulia",
    "north 24 pgs": "North 24 Parganas", "north twenty four parganas": "North 24 Parganas",
    "24 parganas north": "North 24 Parganas", "south 24 pgs": "South 24 Parganas",
    "south twenty four parganas": "South 24 Parganas", "24 parganas south": "South 24 Parganas",
    "north dinajpur": "Uttar Dinajpur", "south dinajpur": "Dakshin Dinajpur", "east midnapore": "Purba Medinipur",
    "purba midnapore": "Purba Medinipur", "west midnapore": "Paschim Medinipur",
    "paschim midnapore": "Paschim Medinipur",
}
PIN_RE = re.compile(r"(?<!\d)(7[0-4]\d)\s?(\d{3})(?!\d)")


@functools.lru_cache(maxsize=1)
def _places():
    with open(os.path.join(os.path.dirname(__file__), "data", "wb_places.json"), encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def _map():
    with open(os.path.join(os.path.dirname(__file__), "static", "erp", "wb_map.json"), encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def _pins():
    with open(os.path.join(os.path.dirname(__file__), "data", "wb_pins.json"), encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def _centres():
    return {d["name"]: d["c"] for d in _map()["districts"]}


def districts():
    return [d["name"] for d in _map()["districts"]]


@functools.lru_cache(maxsize=1)
def _names():
    names = {d.lower(): d for d in districts()}
    names.update(ALIASES)
    return names


def _clean(text):
    return " ".join((text or "").split())


def district_name(text):
    """The map's name of a typed district ('Coochbehar district' -> 'Cooch Behar'), or ''."""
    key = re.sub(r"\b(district|dist)\b\.?", " ", (text or "").lower())
    return _names().get(" ".join(re.sub(r"[^a-z0-9]+", " ", key).split()), "")


def district_in(text):
    """A district written inside an address, or '' (nothing, or more than one)."""
    t = " %s " % " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())
    found = {name for key, name in _names().items() if " %s " % key in t}
    return found.pop() if len(found) == 1 else ""


def find_pin(text):
    """The first West Bengal PIN code written in an address ('Kolkata – 700 157' -> '700157'), or ''."""
    for m in PIN_RE.finditer(text or ""):
        if m.group(1) + m.group(2) in _pins():
            return m.group(1) + m.group(2)
    return ""


def _town(district, text):
    """[x, y, 1 for a city or town] of a typed village / town in that district, or None."""
    text = re.sub(r"\b(village|vill|post office|police station|p\.?\s?[os]|city)\b\.?", " ", _clean(text).lower())
    names = _places().get(district, {})
    for part in [text] + text.split(","):  # "Rathbari, English Bazar"
        hit = names.get(re.sub(r"[^a-z0-9]", "", part))
        if hit:
            return hit
    return None


def locate(district="", pin="", place="", area=""):
    """(district, x, y, exact). exact: the town itself was found, not only the area of its PIN code. x and y are None
    when only the district is known; district is '' when nothing is known."""
    x, y, pin_district = _pins().get(re.sub(r"\D", "", pin or ""), (None, None, ""))
    name = district_name(district)
    if not name and not _clean(district):
        name = pin_district
    if not name:
        return "", None, None, False
    if pin_district and name != pin_district:
        x = y = None  # the PIN code belongs to another district: believe the district that was chosen
    for text in (place, area):
        hit = _town(name, text)
        # a small village with a common name, far (25 km) from the PIN code's area, is another village
        if hit and (hit[2] or x is None or math.hypot(hit[0] - x, hit[1] - y) < 38):
            return name, hit[0], hit[1], True
    return name, x, y, False


def sees_map(user):
    """The Super Admin and the Manager (the role with the company dashboard)."""
    from . import access

    return access.is_super_admin(user) or access.can(user, "view_company_dashboard")


def _row(kind, name, sub, place, area, district, pin, href=""):
    return {"kind": kind, "name": _clean(name), "sub": sub, "place": _clean(place), "area": _clean(area),
            "district": _clean(district), "pin": (pin or "").strip(), "href": href}


def _rows(user):
    """Every active employee and distributor, every client whose payment was not rejected, every active vendor.
    Only what the map needs: no phone numbers, no addresses. The links follow the viewer's own permissions."""
    from website.models import Distributor, Employee

    from . import access
    from .models import ClientJob, StaffMember, Vendor

    caps = access.capabilities(user)
    out = []
    for e in Employee.objects.filter(is_active=True).select_related("district", "police_station", "post"):
        out.append(_row("employee", "%s %s" % (e.first_name, e.last_name), " · ".join(x for x in (e.code, e.post and e.post.title) if x),
                        e.village_town or e.post_office, e.police_station.name if e.police_station else "",
                        e.district.name if e.district else "", e.pin_code,
                        reverse("erp:hr_detail", args=[e.pk]) if "manage_hr_records" in caps else ""))
    # a login without an HR record is an employee too, but nobody wrote down where they are from
    for m in StaffMember.objects.filter(employee__isnull=True, user__is_active=True).select_related("role"):
        out.append(_row("employee", m.full_name, "%s · %s — no HR record" % (m.code, m.role.name), "", "", "", ""))
    for d in Distributor.objects.filter(is_active=True):
        out.append(_row("distributor", d.name, d.code, d.area or d.territory, d.territory, d.district, d.pin_code,
                        reverse("erp:distributor_detail", args=[d.pk]) if "manage_distributors" in caps else ""))
    for j in (ClientJob.objects.exclude(status=ClientJob.REJECTED).select_related("subscription")
              .order_by("subscription__name")):
        s = j.subscription
        out.append(_row("client", s.name, "%d camera%s · %s" % (
            s.camera_count, "" if s.camera_count == 1 else "s", "Live" if j.status == ClientJob.LIVE else "Not live yet"),
            s.post_office, s.police_station, s.district, s.pin_code, reverse("erp:client_detail", args=[j.pk])))
    for v in Vendor.objects.filter(is_active=True).select_related("home_district").prefetch_related("districts"):
        district = v.home_district.name if v.home_district else ""
        pin = v.home_pin
        if not district and not pin:
            pin = find_pin(v.address)
            district = "" if pin else district_in(v.address)
            if not pin and not district:
                serves = list(v.districts.all())
                district = serves[0].name if len(serves) == 1 else ""
            if not pin and not district:  # an address typed into the areas served
                pins = {p for p in re.findall(r"\d{6}", v.pin_codes or "") if p in _pins()}
                pin = pins.pop() if len(pins) == 1 else find_pin(v.towns)
                district = "" if pin else district_in(v.towns)
        out.append(_row("vendor", v.name, v.kinds, v.home_town, "", district, pin,
                        reverse("erp:vendor_edit", args=[v.pk]) if "manage_vendors" in caps else ""))
    return out


def _spread(district, n):
    """A place whose position is not known: small steps around the middle of its district, so dots do not overlap."""
    cx, cy = _centres()[district]
    r, a = 5.5 * math.sqrt(n), n * 2.4
    return round(cx + r * math.cos(a), 1), round(cy + r * math.sin(a), 1)


def data(user):
    """Everything the page shows, as JSON: {kinds, totals, places, missing, serves}."""
    places, missing, spots = {}, {k: [] for k, _, _ in KINDS}, {}
    totals = {k: 0 for k, _, _ in KINDS}
    for r in _rows(user):
        totals[r["kind"]] += 1
        district, x, y, exact = locate(r["district"], r["pin"], r["place"], r["area"])
        item = {"k": r["kind"], "n": r["name"], "s": r["sub"], "h": r["href"]}
        if not district:
            why = "Outside West Bengal — %s" % r["district"] if r["district"] else "No district or PIN code"
            missing[r["kind"]].append({**item, "why": why})
            continue
        name = r["place"] or r["area"] or "Place not given"
        p = places.setdefault((district, name.lower()), {"d": district, "n": name, "a": set(), "pin": set(), "xy": None, "exact": False,
                                                         "items": []})
        if r["area"] and r["area"].lower() != name.lower():
            p["a"].add(r["area"])
        if r["pin"]:
            p["pin"].add(r["pin"])
        if x is not None and (p["xy"] is None or (exact and not p["exact"])):
            p["xy"], p["exact"] = (x, y), exact
        p["items"].append(item)
    out = []
    for (district, _), p in sorted(places.items()):
        if p["xy"] is None:
            spots[district] = spots.get(district, 0) + 1
        x, y = p["xy"] or _spread(district, spots[district] - 1)
        out.append({"d": district, "n": p["n"], "a": ", ".join(sorted(p["a"])[:3]), "pin": ", ".join(sorted(p["pin"])[:3]),
                    "x": x, "y": y, "exact": p["exact"], "items": sorted(p["items"], key=lambda i: i["n"].lower())})
    return {"kinds": [{"key": k, "label": many, "one": one} for k, many, one in KINDS], "totals": totals,
            "places": out, "missing": missing, "serves": _serves()}


def _serves():
    """district -> the active vendors who serve it (their zone, wherever the firm itself is from)."""
    from .models import Vendor

    out = {}
    for v in Vendor.objects.filter(is_active=True).prefetch_related("districts"):
        for d in v.districts.all():
            name = district_name(d.name)
            if name:
                out.setdefault(name, []).append(v.name)
    return out


def table(d):
    """The same numbers as a table: one row per district, biggest first."""
    n = {name: {k: 0 for k, _, _ in KINDS} for name in districts()}
    for p in d["places"]:
        for i in p["items"]:
            n[p["d"]][i["k"]] += 1
    rows = [{"name": name, "counts": [c[k] for k, _, _ in KINDS], "total": sum(c.values())} for name, c in n.items()]
    return sorted(rows, key=lambda r: (-r["total"], r["name"]))
