"""
* The Type A kit sold in the Subscription form: IP Camera ₹6,400, PoE Switch ₹1,050, External Speaker ₹1,500 and
  Wire ₹250 per unit (before GST). Items no longer in the kit leave the Type A recipe; their stock items, stock
  and history are kept. Done only while no Type A price has been set yet.
* Clients already live get a next payment date: live date (onboarding) + their plan's months.
* Field Marketing incentive: ₹250 per client. Draft salary sheets still at ₹500 are recounted at ₹250;
  approved and paid sheets keep what was approved.
"""
from django.db import migrations
from django.utils import timezone

from website import catalog


def kit_prices(apps, schema_editor):
    StockItem = apps.get_model("erp", "StockItem")
    KitPart = apps.get_model("erp", "KitPart")
    if KitPart.objects.filter(asset_type="A", unit_price__gt=0).exists():
        return  # prices already set by the Manager
    keep = []
    for order, (name, unit, price, per, qty, group) in enumerate(catalog.DEFAULT_KIT_A):
        item, _ = StockItem.objects.get_or_create(name=name, defaults={"unit": "pcs" if unit == "unit" else unit})
        part = KitPart.objects.filter(asset_type="A", item=item).first() or KitPart(asset_type="A", item=item)
        part.unit_price, part.per, part.qty, part.group_size, part.order = price, per, qty, group, order
        part.save()
        keep.append(part.pk)
    KitPart.objects.filter(asset_type="A").exclude(pk__in=keep).delete()  # recipe lines only, never stock


def renewals(apps, schema_editor):
    ClientJob = apps.get_model("erp", "ClientJob")
    for job in ClientJob.objects.filter(status="live", paid_until__isnull=True).select_related("subscription"):
        when = job.onboarded_at or job.updated_at
        start = timezone.localtime(when).date() if when else timezone.localdate()
        job.live_since = job.live_since or start
        job.paid_until = catalog.add_months(job.live_since, catalog.plan_months(job.subscription.plan))
        job.save(update_fields=["live_since", "paid_until"])


def incentive(apps, schema_editor):
    SalarySheet = apps.get_model("erp", "SalarySheet")
    for sheet in SalarySheet.objects.filter(status="draft", incentive_rate=500):
        sheet.incentive_rate = 250
        sheet.save(update_fields=["incentive_rate"])
        for ln in sheet.lines.all():
            ln.incentive = (ln.clients_closed or 0) * 250 if ln.is_fme else 0
            ln.net_pay = max(0, ln.earned + ln.incentive + (ln.other_allowance or 0) - (ln.deduction or 0))
            ln.save(update_fields=["incentive", "net_pay"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0024_renewal_vendor_tax_kit_price"), ("website", "0012_gst_and_kit")]
    operations = [
        migrations.RunPython(kit_prices, migrations.RunPython.noop),
        migrations.RunPython(renewals, migrations.RunPython.noop),
        migrations.RunPython(incentive, migrations.RunPython.noop),
    ]
