"""Refund requests: the Manager approves refunds, Accounts pays them; the website's rule 8 (Terms and conditions)
gets the refund terms. Existing text is kept — the refund sentence is added once at the end."""
from django.db import migrations

ADD = {"MGR": ["approve_refunds"], "ACC": ["pay_refunds"]}
REFUND_TEXT = ("Refunds: if you leave the subscription after at least 5–6 months of service (counted from the day "
               "your cameras go live), you can raise a refund request with the “Request a refund” form at the "
               "bottom of this website. Up to 60% of the asset (equipment) payment can be refunded, depending on the "
               "terms and conditions that apply.")


def forwards(apps, schema_editor):
    Role = apps.get_model("erp", "Role")
    for code, caps in ADD.items():
        role = Role.objects.filter(code=code).first()
        if role is None:
            continue
        current = list(role.capabilities or [])
        role.capabilities = current + [c for c in caps if c not in current]
        role.save(update_fields=["capabilities"])
    ServiceRule = apps.get_model("website", "ServiceRule")
    for rule in ServiceRule.objects.filter(title__iexact="Terms and conditions"):
        if "refund" not in (rule.text or "").lower():
            rule.text = (rule.text or "").rstrip() + "\n\n" + REFUND_TEXT
            rule.save(update_fields=["text"])


class Migration(migrations.Migration):
    dependencies = [("erp", "0026_refund_requests"), ("website", "0013_installation_fee")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
