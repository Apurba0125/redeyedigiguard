"""
* Field Marketing codes appear in the website's Subscription form: clear the page cache when they change.
* A new Subscription form starts a client job and tells Accounts.
* A new / re-activated CCTV Observer picks up clients that were waiting for a free observer.
* A new job application from the Careers page tells HR.
* A new distributor application tells HR, the Manager and the Super Admin.
"""
import logging

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models.signals import post_delete, post_save

from website.models import DistributorApplication, JobApplication, Subscription

from .models import KitPart, Role, StaffMember, StockItem

log = logging.getLogger(__name__)


def clear_site_cache(**kwargs):
    from website.signals import clear_site_cache as clear
    clear()


# StaffMember / Role: executive codes; KitPart / StockItem: the Type A kit and prices in the Subscription form
for _model in (StaffMember, Role, KitPart, StockItem):
    post_save.connect(clear_site_cache, sender=_model, dispatch_uid="erp-cache-save-%s" % _model.__name__)
    post_delete.connect(clear_site_cache, sender=_model, dispatch_uid="erp-cache-del-%s" % _model.__name__)
post_save.connect(clear_site_cache, sender=get_user_model(), dispatch_uid="erp-cache-save-user")


def subscription_saved(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    try:  # never let the ERP break the customer's form
        with transaction.atomic():
            from .workflow import start_job
            start_job(instance)
    except Exception:  # pragma: no cover - logged for the admin
        log.exception("Could not start the ERP client job for subscription %s", instance.pk)


post_save.connect(subscription_saved, sender=Subscription, dispatch_uid="erp-start-client-job")


def application_saved(sender, instance, created, raw=False, **kwargs):
    """Careers form -> bell notification for HR (never breaks the applicant's form)."""
    if not created or raw:
        return
    try:
        from django.urls import reverse

        from .workflow import notify, users_with

        exp = instance.experience
        if instance.experience_years:
            exp = "%s, %s yrs" % (exp, ("%g" % instance.experience_years))
        notify(users_with("manage_hr_records"),
               "New job application: %s — %s (%s) · %s" % (instance.name, instance.position, exp, instance.phone),
               reverse("erp:job_application", args=[instance.pk]))
    except Exception:  # pragma: no cover
        log.exception("Could not notify HR about job application %s", instance.pk)


post_save.connect(application_saved, sender=JobApplication, dispatch_uid="erp-hr-new-application")


def distributor_application_saved(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    try:
        from .distributors import application_received
        application_received(instance)
    except Exception:  # pragma: no cover
        log.exception("Could not notify about distributor application %s", instance.pk)


post_save.connect(distributor_application_saved, sender=DistributorApplication,
                  dispatch_uid="erp-new-distributor-application")


def _retry_waiting():
    try:
        from .workflow import assign_waiting
        assign_waiting()
    except Exception:  # pragma: no cover
        log.exception("Could not assign waiting clients to observers")


def observer_changed(sender, instance, **kwargs):
    """Runs after the save is committed, for observers only."""
    member = getattr(instance, "staff", None) if sender is get_user_model() else instance
    try:
        if member is not None and member.user.is_active and member.role.has("observe_cameras"):
            transaction.on_commit(_retry_waiting)
    except Exception:  # pragma: no cover
        log.exception("Observer check failed")


post_save.connect(observer_changed, sender=StaffMember, dispatch_uid="erp-observer-staff")
post_save.connect(observer_changed, sender=get_user_model(), dispatch_uid="erp-observer-user")


# ---- HR Section of the admin panel: given / taken away with the role ----

def member_saved(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from .services import sync_admin_access
    sync_admin_access(instance)


def role_saved(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from .services import sync_admin_access
    for m in instance.members.select_related("user", "role"):
        sync_admin_access(m)


def user_active_changed(sender, instance, update_fields=None, raw=False, **kwargs):
    """Deactivating / activating a login also removes / gives back the admin-panel access."""
    if raw or (update_fields and "is_active" not in update_fields):
        return
    member = getattr(instance, "staff", None)
    if member is not None and not instance.is_superuser:
        needs = bool(instance.is_active and member.role.has("manage_hr_records"))
        if instance.is_staff != needs:
            from .services import sync_admin_access
            sync_admin_access(member)


post_save.connect(member_saved, sender=StaffMember, dispatch_uid="erp-hr-admin-member")
post_save.connect(role_saved, sender=Role, dispatch_uid="erp-hr-admin-role")
post_save.connect(user_active_changed, sender=get_user_model(), dispatch_uid="erp-hr-admin-user")


def role_created_rule(sender, instance, created, raw=False, **kwargs):
    """A new role gets the office working hours (10:00 AM - 6:00 PM); the Super Admin can change them."""
    if created and not raw:
        from .models import AttendanceRule
        AttendanceRule.objects.get_or_create(role=instance)


post_save.connect(role_created_rule, sender=Role, dispatch_uid="erp-role-attendance-rule")
