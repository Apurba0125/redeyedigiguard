"""Gives the 8 system roles their client-workflow capabilities and creates the stock items
used by the Subscription form's asset types (Type A / Type B)."""
from django.db import migrations

ADD = {
    "HR": ["manage_vendors"],
    "MGR": ["manage_clients", "manage_stock", "view_clients"],
    "ACC": ["approve_payments"],
    "TECH": ["view_clients", "upload_installation"],
    "SYS": ["view_clients"],
    "OBS": ["observe_cameras"],
    "FIT": ["install_jobs"],
}
STOCK = ["IP Camera", "NVR", "Speaker", "Switch / SMPS", "Wire", "Hard disk", "Wi-Fi Camera", "Memory card"]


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
    for name in STOCK:
        StockItem.objects.get_or_create(name=name, defaults={"unit": "roll" if name == "Wire" else "pcs"})


class Migration(migrations.Migration):
    dependencies = [("erp", "0003_client_workflow")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
