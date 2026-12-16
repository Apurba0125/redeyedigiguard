"""Builds the West Bengal map files used by the ERP map (erp/geo.py). Run only to refresh the map itself.

    python docs/build_wb_map.py <geoBoundaries-IND-ADM2_simplified.geojson> <osm.json> <GeoNames IN.txt>

Sources (credited under the map):
  * district boundaries — geoBoundaries gbOpen IND ADM2 (ODbL 1.0);
  * towns and villages — OpenStreetMap (ODbL 1.0), from https://overpass-api.de with this query:
      [out:json][timeout:240];area["ISO3166-2"="IN-WB"]->.a;
      nwr(area.a)["place"~"^(city|town|village|suburb|hamlet|neighbourhood|quarter|locality)$"]["name"];out center qt;
  * more towns and villages — GeoNames gazetteer, https://download.geonames.org/export/dump/IN.zip (CC BY 4.0).
GeoNames' separate list of PIN code positions is not used: it puts many towns 20 km or more from where they are. A PIN
code is placed at the middle of those of its post offices (website/seed/wb_post_offices.json) whose town is known.

Writes erp/static/erp/wb_map.json (district shapes), erp/data/wb_places.json (district -> town or village ->
x, y, 1 for a city or town) and erp/data/wb_pins.json (PIN code -> x, y, district).
"""
import collections
import json
import math
import os
import re
import statistics
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = {"Maldah": "Malda", "South Twenty Four Parganas": "South 24 Parganas", "Darjiling": "Darjeeling",
         "Haora": "Howrah", "North Twenty Four Parganas": "North 24 Parganas", "Puruliya": "Purulia",
         "Koch Bihar": "Cooch Behar", "Hugli": "Hooghly", "Barddhaman": "Purba Bardhaman",
         "Purba Barddhaman": "Purba Bardhaman", "Paschim Barddhaman": "Paschim Bardhaman"}
BOX = (85.6, 21.3, 90.1, 27.4)  # West Bengal lies inside this (lon / lat); same-named districts elsewhere do not
W = 620.0


def outer_rings(geom):
    return [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]


def area(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / 2


def centroid(ring):
    a = area(ring) or 1e-9
    cx = sum((x1 + x2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / (6 * a)
    cy = sum((y1 + y2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / (6 * a)
    return cx, cy


def inside(x, y, rings):
    hit = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                hit = not hit
    return hit


def key(name):
    """'English Bazar' and 'Englishbazar' are the same place (erp/geo.py looks names up the same way)."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def near(x, y, rings, d):
    """Inside the district, or at most d map units from its border (the border line is simplified)."""
    if inside(x, y, rings):
        return True
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            dx, dy = x2 - x1, y2 - y1
            t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / ((dx * dx + dy * dy) or 1)))
            if math.hypot(x - x1 - t * dx, y - y1 - t * dy) <= d:
                return True
    return False


def towns(osm, gazetteer):
    """[(names, lon, lat, 1 for a city or town, how far over a district border it may be)] — OpenStreetMap first."""
    out = []
    for e in json.load(open(osm, encoding="utf-8"))["elements"]:
        t, c = e["tags"], e.get("center") or e
        names = {t[k] for k in ("name", "name:en", "alt_name", "alt_name:en", "old_name", "old_name:en", "int_name") if k in t}
        out.append(({n for v in names for n in v.split(";")}, c["lon"], c["lat"], int(t["place"] in ("city", "town")),
                    5 if t["place"] in ("city", "town", "suburb") else 1.5))
    for line in open(gazetteer, encoding="utf-8"):
        r = line.rstrip("\n").split("\t")
        if r[6] == "P" and r[10] == "28" and r[7] != "PPLQ" and (r[2], r[7]) != ("Kalimpong", "PPL"):  # that one is 17 km off
            big = r[7].startswith("PPLA") or int(r[14] or 0) >= 20000
            out.append(({r[1], r[2], *r[3].split(",")}, float(r[5]), float(r[4]), int(big),
                        5 if big else 1.5))
    return out


def main(boundaries, osm, gazetteer):
    seed = json.load(open(os.path.join(PROJECT, "website", "seed", "wb_post_offices.json"), encoding="utf-8"))
    dist = collections.defaultdict(collections.Counter)  # PIN code -> the districts of its post offices
    for r in seed:
        if r["district"]:
            dist[r["pin"]][r["district"]] += 1
    ours = sorted({d for names in dist.values() for d in names})
    shapes = {}
    for f in json.load(open(boundaries, encoding="utf-8"))["features"]:
        name = NAMES.get(f["properties"]["shapeName"], f["properties"]["shapeName"])
        if name not in ours:
            continue
        polys = outer_rings(f["geometry"])
        lon, lat = polys[0][0][0][:2]
        if BOX[0] < lon < BOX[2] and BOX[1] < lat < BOX[3]:
            shapes[name] = polys
    missing = [d for d in ours if d not in shapes]
    assert not missing, "no boundary for %s" % missing
    pts = [p for polys in shapes.values() for poly in polys for p in poly[0]]
    lon0, lon1 = min(p[0] for p in pts), max(p[0] for p in pts)
    lat0, lat1 = min(p[1] for p in pts), max(p[1] for p in pts)
    k = math.cos(math.radians((lat0 + lat1) / 2))
    s = W / ((lon1 - lon0) * k)

    def xy(p):
        return round((p[0] - lon0) * k * s, 1), round((lat1 - p[1]) * s, 1)
    out, flat = [], {}
    for name in ours:
        path, rings = "", []
        for poly in shapes[name]:
            for ring in poly:
                r = [xy(p) for p in ring]
                r = [p for i, p in enumerate(r) if i == 0 or p != r[i - 1]]
                if r and r[0] == r[-1]:
                    r.pop()
                if len(r) < 3 or (abs(area(r)) < 1.2 and len(shapes[name]) > 1):  # specks (tiny river islands)
                    continue
                rings.append(r)
                path += "M" + "L".join("%g %g" % p for p in r) + "Z"
        big = max(rings, key=lambda r: abs(area(r)))
        cx, cy = centroid(big)
        if not inside(cx, cy, rings):
            cx, cy = min(big, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        xs, ys = [p[0] for r in rings for p in r], [p[1] for r in rings for p in r]
        flat[name] = rings
        out.append({"name": name, "d": path, "c": [round(cx, 1), round(cy, 1)],
                    "box": [round(v, 1) for v in (min(xs), min(ys), max(xs), max(ys))]})
    # towns and villages: district -> name -> every position with that name
    found = {n: collections.defaultdict(list) for n in ours}
    for names, lon, lat, big, over in towns(osm, gazetteer):
        x, y = xy((lon, lat))
        keys = {key(n) for n in names if key(n) and n.isascii()}
        for d in ours:
            if near(x, y, flat[d], over):
                for k_ in keys:
                    found[d][k_].append((x, y, big))
    places = {}
    for d, names in found.items():
        places[d] = {}
        for k_, pos in sorted(names.items()):
            best = [p for p in pos if p[2]] or pos
            x, y = statistics.median(p[0] for p in best), statistics.median(p[1] for p in best)
            # two villages with one name, far apart: nobody can say which one is meant
            if all(math.hypot(p[0] - x, p[1] - y) < 8 for p in best):
                places[d][k_] = [round(x, 1), round(y, 1), best[0][2]]
    # PIN codes
    offices = collections.defaultdict(set)
    for r in seed:
        if r["district"]:
            offices[r["pin"]].add((r["district"], key(re.sub(r"\b[SBH]\.?O\b\.?", "", r["name"]))))
    ok, none, pin_out = 0, 0, {}
    for pin, names in sorted(dist.items()):
        name = names.most_common(1)[0][0]
        pos = [places[d][n] for d, n in offices[pin] if n in places[d]]
        sure = any(n in places[d] and (places[d][n][2] or d in ("Kolkata", "Howrah")) for d, n in offices[pin])
        if pos:  # the office with the others closest around it, then the middle of those near it
            c = min(pos, key=lambda p: sum(min(30, math.hypot(p[0] - o[0], p[1] - o[1])) for o in pos))
            pos = [p for p in pos if math.hypot(p[0] - c[0], p[1] - c[1]) < 20]
        if len(pos) > 1 or (pos and sure):  # one small village alone may be another village with the same name
            pin_out[pin] = [round(statistics.median(p[i] for p in pos), 1) for i in (0, 1)] + [name]
            ok += 1
        else:
            pin_out[pin] = [None, None, name]  # not known: drawn near the middle of the district
            none += 1
    H = round((lat1 - lat0) * s, 1)
    with open(os.path.join(PROJECT, "erp", "static", "erp", "wb_map.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"w": W, "h": H, "districts": out}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(PROJECT, "erp", "data", "wb_pins.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(pin_out, f, separators=(",", ":"))
    with open(os.path.join(PROJECT, "erp", "data", "wb_places.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(places, f, separators=(",", ":"))
    print(len(out), "districts", W, "x", H, "| places", sum(map(len, places.values())),
          "| PINs placed", ok, "| unknown", none)


if __name__ == "__main__":
    main(*sys.argv[1:4])
