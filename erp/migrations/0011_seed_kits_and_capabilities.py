"""Gives the system roles the vendor-proposal and salary capabilities, writes the default
Type A / Type B kit recipes (editable on the Stock page) and records the current stock as
"Opening stock" so every later change has a history."""
from django.db import migrations

ADD = {
    "TECH": ["approve_vendor_technical"],
    "SYS": ["approve_vendor_system"],
    "ACC": ["pay_vendors", "pay_salary"],
    "HR": ["manage_salary"],
}

# kit, item, unit, qty, per, cameras per group
KITS = [
    ("A", "IP Camera", "pcs", 1, "camera", 1),
    ("A", "NVR", "pcs", 1, "group", 8),
    ("A", "Hard disk", "pcs", 1, "group", 8),
    ("A", "Switch / SMPS", "pcs", 1, "group", 8),
    ("A", "Speaker", "pcs", 1, "site", 1),
    ("A", "Wire", "roll", 1, "group", 4),
    ("B", "Wi-Fi Camera", "pcs", 1, "camera", 1),
    ("B", "Memory card", "pcs", 1, "camera", 1),
    ("B", "Wire", "roll", 1, "site", 1),
]


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for code, caps in ADD.items():
        role = Role.objects.filter(code=code).first()
        if role is None:
            continue
        current = list(role.capabilities or [])
        role.capabilities = current + [c for c in caps if c not in current]
        role.save(update_fields=["capabilities"])

    StockItem = apps.get_model("erp", "StockItem")
    KitPart = apps.get_model("erp", "KitPart")
    for order, (kit, name, unit, qty, per, group) in enumerate(KITS):
        item, _ = StockItem.objects.get_or_create(name=name, defaults={"unit": unit})
        KitPart.objects.get_or_create(asset_type=kit, item=item,
                                      defaults={"qty": qty, "per": per, "group_size": group, "order": order})

    StockMovement = apps.get_model("erp", "StockMovement")
    for item in StockItem.objects.all():
        if item.quantity and not StockMovement.objects.filter(item=item).exists():
            StockMovement.objects.create(item=item, kind="opening", change=item.quantity, balance=item.quantity,
                                         note="Stock when the stock history started")


class Migration(migrations.Migration):
    dependencies = [("erp", "0010_vendor_proposals_stock_salary")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
