"""Loads the West Bengal fire stations (West Bengal Fire & Emergency Services station list, wbfes.gov.in) from
website/seed/wb_fire_stations.json. Only adds what is missing — never changes or deletes a row (the Super Admin
may have edited them in the admin panel)."""
import json
from pathlib import Path

from django.db import migrations

SEED = Path(__file__).resolve().parent.parent / "seed" / "wb_fire_stations.json"


def seed(apps, schema_editor):
    District = apps.get_model("website", "District")
    FireStation = apps.get_model("website", "FireStation")
    if not SEED.is_file():
        return
    with open(SEED, encoding="utf-8") as fh:
        rows = json.load(fh)
    districts = {d.name: d for d in District.objects.all()}
    have = set(FireStation.objects.values_list("name", "district__name"))
    new = []
    for row in rows:
        name, d = (row.get("name") or "").strip()[:100], districts.get(row.get("district"))
        if not name or d is None or (name, d.name) in have:
            continue
        have.add((name, d.name))
        new.append(FireStation(name=name, district=d))
    FireStation.objects.bulk_create(new)


class Migration(migrations.Migration):
    dependencies = [
        ("website", "0016_post_offices_fire_stations"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
