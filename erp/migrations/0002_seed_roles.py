"""The 8 staff roles of the ERP plan (Super Admin = Django superuser, not a role)."""
from django.db import migrations

ROLES = [
    # name, code, capabilities, HR can assign, order, description
    ("HR", "HR", ["manage_staff"], False, 10, "Onboards employees and vendors; creates staff logins."),
    ("Manager", "MGR", ["view_all_visits", "view_company_dashboard"], False, 20,
     "Verifies documents, owns material; checks all field visits."),
    ("Accounts", "ACC", [], True, 30, "Approves payments; records vendor payments."),
    ("Technical Head", "TECH", [], True, 40, "Assigns fitters, uploads installation photos."),
    ("System Administrator", "SYS", [], True, 50, "Checks installations, renames cameras, onboards customers."),
    ("CCTV Observer", "OBS", [], True, 60, "Watches assigned cameras per shift; logs incidents."),
    ("CCTV Technician / CCTV Fitter", "FIT", [], True, 70, "Installs cameras at customer sites."),
    ("Field Marketing Executive", "FME", ["submit_visit"], True, 80,
     "Visits shops and properties (at least 6 a day) and brings in subscriptions."),
]


def seed(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for name, code, caps, hr, order, desc in ROLES:
        role, created = Role.objects.get_or_create(code=code, defaults={
            "name": name, "capabilities": caps, "hr_can_assign": hr, "order": order, "description": desc,
            "is_system": True})
        if not created and not role.is_system:
            role.is_system = True
            role.save(update_fields=["is_system"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
