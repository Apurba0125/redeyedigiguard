"""HR opens the HR Section (employee records) of the admin panel."""
from django.db import migrations


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    role = Role.objects.filter(code="HR").first()
    if role and "manage_hr_records" not in (role.capabilities or []):
        role.capabilities = list(role.capabilities or []) + ["manage_hr_records"]
        role.save(update_fields=["capabilities"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0004_workflow_capabilities_and_stock")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
