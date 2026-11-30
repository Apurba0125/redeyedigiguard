"""The Manager and the System Admin can start and stop the live stream (the Super Admin can always)."""
from django.db import migrations


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for role in Role.objects.filter(code__in=["MGR", "SYS"]):
        if "run_live" not in (role.capabilities or []):
            role.capabilities = list(role.capabilities or []) + ["run_live"]
            role.save(update_fields=["capabilities"])


def backwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for role in Role.objects.all():
        if "run_live" in (role.capabilities or []):
            role.capabilities = [c for c in role.capabilities if c != "run_live"]
            role.save(update_fields=["capabilities"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0021_live_stream")]
    operations = [migrations.RunPython(forwards, backwards)]
