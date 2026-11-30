"""Working hours per role: CCTV Observer 10:30 PM - 6:30 AM, every other role 10:00 AM - 6:00 PM.
No work locations yet: the Super Admin adds them (until then the location is recorded, not checked)."""
import datetime

from django.db import migrations


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    Rule = apps.get_model("erp", "AttendanceRule")
    for role in Role.objects.all():
        night = role.code == "OBS"
        Rule.objects.get_or_create(role=role, defaults={
            "start_time": datetime.time(22, 30) if night else datetime.time(10, 0),
            "end_time": datetime.time(6, 30) if night else datetime.time(18, 0),
            "grace_minutes": 15, "is_active": True})


class Migration(migrations.Migration):
    dependencies = [("erp", "0018_attendance")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
