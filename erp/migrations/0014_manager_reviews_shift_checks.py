"""The Manager role can see the CCTV Observers' hourly night-shift checks."""
from django.db import migrations


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    role = Role.objects.filter(code="MGR").first()
    if role is not None and "review_shift_checks" not in (role.capabilities or []):
        role.capabilities = list(role.capabilities or []) + ["review_shift_checks"]
        role.save(update_fields=["capabilities"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0013_shift_checks")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
