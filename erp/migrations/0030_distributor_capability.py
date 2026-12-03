"""HR and the Manager handle distributor applications and the distributor list."""
from django.db import migrations

ADD = {"HR": ["manage_distributors"], "MGR": ["manage_distributors"]}


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for code, caps in ADD.items():
        role = Role.objects.filter(code=code).first()
        if role is None:
            continue
        current = list(role.capabilities or [])
        role.capabilities = current + [c for c in caps if c not in current]
        role.save(update_fields=["capabilities"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0029_commission_distributor")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
