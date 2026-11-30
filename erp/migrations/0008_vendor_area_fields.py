"""Vendor 'Areas served': one comma box -> police stations, towns, localities and PIN codes."""
import re

from django.db import migrations, models


def split_areas(apps, schema_editor):
    Vendor = apps.get_model("erp", "Vendor")
    for v in Vendor.objects.exclude(areas=""):
        parts = [" ".join(p.split()) for p in re.split(r"[,;\n]+", v.areas or "") if p.strip()]
        pins = [p for p in parts if re.fullmatch(r"\d{6}", p)]
        towns = [p for p in parts if p not in pins]
        v.pin_codes = ", ".join(pins)[:300]
        v.towns = ", ".join(towns)[:400]
        v.save(update_fields=["pin_codes", "towns"])


def join_areas(apps, schema_editor):
    Vendor = apps.get_model("erp", "Vendor")
    for v in Vendor.objects.all():
        parts = [p for p in (v.towns, v.localities, v.pin_codes) if p]
        if parts:
            v.areas = ", ".join(parts)[:500]
            v.save(update_fields=["areas"])


class Migration(migrations.Migration):

    dependencies = [
        ("website", "0011_brandfilm_streaming"),
        ("erp", "0007_vendor_areas"),
    ]

    operations = [
        migrations.AddField(
            model_name="vendor",
            name="police_stations",
            field=models.ManyToManyField(blank=True, related_name="erp_vendors", to="website.policestation",
                                         verbose_name="Police stations served"),
        ),
        migrations.AddField(
            model_name="vendor",
            name="towns",
            field=models.CharField(blank=True, help_text="e.g. Barasat, Madhyamgram, Habra", max_length=400,
                                   verbose_name="Towns served"),
        ),
        migrations.AddField(
            model_name="vendor",
            name="localities",
            field=models.CharField(blank=True, help_text="Paras, wards, markets — e.g. Champadali, Nabapally, College Street",
                                   max_length=500, verbose_name="Localities served"),
        ),
        migrations.AddField(
            model_name="vendor",
            name="pin_codes",
            field=models.CharField(blank=True, help_text="6-digit West Bengal PIN codes — e.g. 700124, 700129",
                                   max_length=300, verbose_name="PIN codes served"),
        ),
        migrations.RunPython(split_areas, join_areas),
        migrations.RemoveField(model_name="vendor", name="areas"),
    ]
