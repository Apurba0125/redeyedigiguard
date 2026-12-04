"""Loads the West Bengal post offices (website/seed/wb_post_offices.json: 8,785 offices of the 23 districts, from
India Post's "All India Pincode Directory" on data.gov.in, Department of Posts, open data). Only adds what is
missing — never changes or deletes a row (the Super Admin may have edited them in the admin panel)."""
import json
from pathlib import Path

from django.db import migrations

SEED = Path(__file__).resolve().parent.parent / "seed" / "wb_post_offices.json"


def seed(apps, schema_editor):
    District = apps.get_model("website", "District")
    PostOffice = apps.get_model("website", "PostOffice")
    if not SEED.is_file():
        return
    with open(SEED, encoding="utf-8") as fh:
        rows = json.load(fh)
    districts = {d.name: d for d in District.objects.all()}
    have = set(PostOffice.objects.values_list("name", "pin"))
    new = []
    for row in rows:
        name, pin = (row.get("name") or "").strip()[:100], str(row.get("pin") or "").strip()
        if not name or len(pin) != 6 or not pin.isdigit() or (name, pin) in have:
            continue
        have.add((name, pin))
        kind = row.get("type") if row.get("type") in ("HO", "SO", "BO") else ""
        new.append(PostOffice(name=name, pin=pin, kind=kind, district=districts.get(row.get("district"))))
    PostOffice.objects.bulk_create(new, batch_size=1000)


class Migration(migrations.Migration):
    dependencies = [
        ("website", "0019_alter_subscription_payment_proof_gatewaypayment"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
