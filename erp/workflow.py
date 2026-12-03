"""
Client workflow: Subscription form -> Accounts -> Manager -> System Admin + Technical Head ->
stock or vendor -> installation -> Technical Head photos -> Manager onboards -> CCTV Observer.

Every step checks the job's current status (so a double click or two people at once cannot run a
step twice), writes a timeline event and sends bell notifications to the next people.
"""
import logging

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from website.catalog import add_months
from website.models import Counter

from .models import (
    HIRING_ALERT_AT, OBSERVER_CAMERA_LIMIT, ClientJob, InstallationPhoto, JobEvent, Notification,
    ObserverAssignment, Role, StaffMember, StockItem,
)

log = logging.getLogger(__name__)


class WorkflowError(ValueError):
    """Shown to the user as a message; nothing was changed."""


# ---------------------------------------------------------------------------
# who gets told
# ---------------------------------------------------------------------------

def users_with(capability):
    """Active users whose (active) role has this capability."""
    roles = [r.pk for r in Role.objects.filter(is_active=True) if capability in (r.capabilities or [])]
    return list(get_user_model().objects.filter(is_active=True, staff__role_id__in=roles))


def notify(users, message, link=""):
    seen, rows = set(), []
    for u in users:
        if u is None or u.pk in seen:
            continue
        seen.add(u.pk)
        rows.append(Notification(user=u, message=message[:300], link=link[:200]))
    Notification.objects.bulk_create(rows)
    return len(rows)


def _link(job):
    return reverse("erp:client_detail", args=[job.pk])


def _event(job, actor, text):
    JobEvent.objects.create(job=job, actor=actor if actor and actor.is_authenticated else None, text=text[:300])


def _locked(job_pk, expected):
    """The job row, locked for this transaction, if it is still in one of the expected statuses."""
    job = ClientJob.objects.select_for_update().select_related("subscription").get(pk=job_pk)
    if job.status not in expected:
        raise WorkflowError("This step was already done (the client is now: %s). Refresh the page."
                            % job.get_status_display())
    return job


def _summary(sub):
    return "%s, %s — %d camera(s), %s" % (sub.name, sub.phone, sub.camera_count, sub.pin_code)


# ---------------------------------------------------------------------------
# 1. Subscription form arrives -> Accounts
# ---------------------------------------------------------------------------

def start_job(subscription, actor=None, silent=False):
    """Creates the client job for a subscription (once) and tells Accounts."""
    job, created = ClientJob.objects.get_or_create(subscription=subscription)
    if not created:
        return job
    exe = StaffMember.objects.filter(code=subscription.executive_code).first()
    if exe:
        job.executive = exe
        job.save(update_fields=["executive"])
    total = (subscription.amount or 0) + (subscription.asset_amount or 0)
    _event(job, actor, "Subscription form received (%s)." % (exe.code if exe else subscription.executive_code))
    if not silent:
        notify(users_with("approve_payments"),
               "New client: %s · ₹%s to check · by %s" % (_summary(subscription), f"{total:,}",
                                                          exe.full_name if exe else subscription.executive_code),
               _link(job))
    return job


# ---------------------------------------------------------------------------
# 2. Accounts checks the payment -> Manager (and the executive)
# ---------------------------------------------------------------------------

@transaction.atomic
def approve_payment(job_pk, user, note=""):
    job = _locked(job_pk, {ClientJob.NEW})
    job.status = ClientJob.APPROVED
    job.payment_checked_by, job.payment_checked_at, job.payment_note = user, timezone.now(), note[:300]
    job.save()
    sub = job.subscription
    _event(job, user, "Payment approved by Accounts." + (" Note: " + note if note else ""))
    notify(users_with("manage_clients"), "Payment granted for %s — please start the job." % _summary(sub), _link(job))
    if job.executive_id:
        notify([job.executive.user], "Payment approved for your client %s." % sub.name, _link(job))
    return job


@transaction.atomic
def reject_payment(job_pk, user, note):
    if not (note or "").strip():
        raise WorkflowError("Write why the payment is rejected.")
    job = _locked(job_pk, {ClientJob.NEW})
    job.status = ClientJob.REJECTED
    job.payment_checked_by, job.payment_checked_at, job.payment_note = user, timezone.now(), note.strip()[:300]
    job.save()
    _event(job, user, "Payment rejected by Accounts: " + note.strip())
    targets = [job.executive.user] if job.executive_id else users_with("manage_clients")
    notify(targets, "Payment rejected for %s: %s" % (job.subscription.name, note.strip()), _link(job))
    return job


@transaction.atomic
def reopen_payment(job_pk, user):
    job = _locked(job_pk, {ClientJob.REJECTED})
    job.status = ClientJob.NEW
    job.save(update_fields=["status", "updated_at"])
    _event(job, user, "Payment check opened again.")
    notify(users_with("approve_payments"), "Payment to check again: %s" % _summary(job.subscription), _link(job))
    return job


# ---------------------------------------------------------------------------
# 3. Manager forwards -> System Admin + Technical Head
# ---------------------------------------------------------------------------

@transaction.atomic
def forward(job_pk, user):
    job = _locked(job_pk, {ClientJob.APPROVED})
    job.status, job.forwarded_at = ClientJob.FORWARDED, timezone.now()
    job.save()
    sub = job.subscription
    _event(job, user, "Sent to System Admin and Technical Head.")
    notify(users_with("view_clients") + users_with("upload_installation"),
           "New client: %s, %s, %s. %s." % (_summary(sub), sub.address_line1, sub.landmark, sub.asset_type),
           _link(job))
    return job


# ---------------------------------------------------------------------------
# 4. Manager: stock (then a CCTV Fitter) or a vendor
# ---------------------------------------------------------------------------

def asset_key(sub):
    from .stock import asset_key as key_of
    return key_of(sub)


def required_materials(job):
    """What the Subscription form needs: its kit counts, or (older forms) the kit recipe and camera count."""
    from .stock import needs_of

    return needs_of(job.subscription)


@transaction.atomic
def use_stock(job_pk, user, quantities, fitter):
    """quantities: {item name: qty}. Takes them off the stock and gives the job to an in-house CCTV Fitter."""
    job = _locked(job_pk, {ClientJob.FORWARDED})
    if fitter is None or not fitter.user.is_active or not fitter.role.has("install_jobs"):
        raise WorkflowError("Choose an active CCTV Fitter.")
    wanted = {k: int(v) for k, v in quantities.items() if int(v) > 0}
    if not wanted:
        raise WorkflowError("Enter the quantities to take from stock.")
    rows = {s.name: s for s in StockItem.objects.select_for_update().filter(name__in=wanted)}
    short = [f"{n} (need {q}, have {rows[n].quantity if n in rows else 0})" for n, q in wanted.items()
             if n not in rows or rows[n].quantity < q]
    if short:
        raise WorkflowError("Not enough stock: " + "; ".join(short) + ". Request it from a vendor instead.")
    from .models import StockMovement
    for name, qty in wanted.items():
        rows[name].quantity -= qty
        rows[name].save(update_fields=["quantity", "updated_at"])
        StockMovement.objects.create(item=rows[name], kind=StockMovement.USED, change=-qty,
                                     balance=rows[name].quantity, job=job, by=user if user.is_authenticated else None,
                                     note="For %s (%d camera(s))" % (job.subscription.name, job.subscription.camera_count))
    job.status, job.material_source, job.fitter, job.vendor = ClientJob.INSTALLATION, "stock", fitter, None
    job.materials = [{"item": n, "qty": q} for n, q in wanted.items()]
    job.save()
    sub = job.subscription
    _event(job, user, "Material taken from stock (%s); installation given to %s." % (
        ", ".join(f"{q} × {n}" for n, q in wanted.items()), fitter.full_name))
    notify([fitter.user], "Installation job: %s — %s, %s. Call %s." % (sub.name, sub.address_line1, sub.landmark,
                                                                       sub.phone), _link(job))
    notify(users_with("upload_installation"), "Installation started for %s — fitter %s." % (sub.name, fitter.full_name),
           _link(job))
    low = [s for s in rows.values() if s.low]
    if low:
        notify(users_with("manage_stock"), "Low stock: " + ", ".join(f"{s.name} ({s.quantity} left)" for s in low),
               reverse("erp:stock"))
    return job


@transaction.atomic
def request_vendor(job_pk, user, vendor, note="", materials=None):
    """Gives the material and installation to a vendor. In the portal this runs when the Manager sends the
    work order of an approved vendor proposal (erp/purchase.py)."""
    job = _locked(job_pk, {ClientJob.FORWARDED})
    if vendor is None or not vendor.is_active or not (vendor.supplies_material or vendor.does_installation):
        raise WorkflowError("Choose an active vendor from the vendor list.")
    job.status, job.material_source, job.vendor, job.fitter = ClientJob.INSTALLATION, "vendor", vendor, None
    job.vendor_note = note[:300]
    job.materials = materials if materials is not None else [
        {"item": m["item"], "qty": m["qty"]} for m in required_materials(job)]
    job.save()
    sub = job.subscription
    _event(job, user, "Material and installation requested from vendor %s (%s)." % (vendor.name, vendor.mobile)
           + (" Note: " + note if note else ""))
    notify(users_with("upload_installation"),
           "Installation by vendor %s (%s) for %s — %s." % (vendor.name, vendor.mobile, sub.name, sub.address_line1),
           _link(job))
    return job


# ---------------------------------------------------------------------------
# 5. Technical Head uploads the photos -> Manager
# ---------------------------------------------------------------------------

@transaction.atomic
def upload_photos(job_pk, user, photos, note=""):
    """photos: list of processed ContentFile objects (services.process_photo)."""
    if not photos:
        raise WorkflowError("Add at least one installation photo.")
    job = _locked(job_pk, {ClientJob.INSTALLATION})
    saved = []
    try:
        for content in photos:
            p = InstallationPhoto(job=job, uploaded_by=user)
            p.photo.save("installation.jpg", content, save=False)
            p.save()
            saved.append(p)
    except Exception:
        for p in saved:
            p.photo.delete(save=False)
        raise
    job.status, job.photos_by, job.photos_at = ClientJob.PHOTOS, user, timezone.now()
    job.installation_note = note[:300]
    job.save()
    _event(job, user, "%d installation photo(s) uploaded by the Technical Head." % len(saved)
           + (" Note: " + note if note else ""))
    notify(users_with("manage_clients"),
           "Please check the details and onboard the client: %s (%d photo(s))." % (job.subscription.name, len(saved)),
           _link(job))
    return job


@transaction.atomic
def send_back(job_pk, user, reason):
    if not (reason or "").strip():
        raise WorkflowError("Write what must be fixed.")
    job = _locked(job_pk, {ClientJob.PHOTOS})
    job.status = ClientJob.INSTALLATION
    job.save(update_fields=["status", "updated_at"])
    _event(job, user, "Sent back to the Technical Head: " + reason.strip())
    targets = users_with("upload_installation") + ([job.fitter.user] if job.fitter_id else [])
    notify(targets, "Redo for %s: %s" % (job.subscription.name, reason.strip()), _link(job))
    return job


# ---------------------------------------------------------------------------
# 6. Manager onboards -> CCTV Observers (20 cameras each) -> HR hiring alert
# ---------------------------------------------------------------------------

def observers():
    roles = [r.pk for r in Role.objects.filter(is_active=True) if "observe_cameras" in (r.capabilities or [])]
    return list(StaffMember.objects.filter(role_id__in=roles, user__is_active=True).select_related("user")
                .order_by("number"))


def observer_loads(members):
    rows = (ObserverAssignment.objects.filter(observer__in=members, job__status=ClientJob.LIVE)
            .values("observer_id").annotate(n=Sum("cameras")))
    loads = {r["observer_id"]: r["n"] or 0 for r in rows}
    return {m.pk: loads.get(m.pk, 0) for m in members}


def _plan(cameras, members, loads):
    """[(observer, cameras)] or None if there is not enough free space."""
    free = [(m, OBSERVER_CAMERA_LIMIT - loads[m.pk]) for m in members if loads[m.pk] < OBSERVER_CAMERA_LIMIT]
    if cameras <= OBSERVER_CAMERA_LIMIT:
        for m, space in free:  # keep a client's cameras together with one observer
            if space >= cameras:
                return [(m, cameras)]
        return None
    if sum(space for _, space in free) < cameras:  # bigger than one observer: split in queue order
        return None
    plan, left = [], cameras
    for m, space in free:
        if left == 0:
            break
        take = min(space, left)
        plan.append((m, take))
        left -= take
    return plan


def _assign(job, actor):
    """Gives the job's cameras to observers. Returns True if live, False if waiting. Caller holds the lock."""
    members = observers()
    loads = observer_loads(members)
    last_before = loads[members[-1].pk] if members else None
    plan = _plan(job.cameras, members, loads)
    sub = job.subscription
    if plan is None:
        if job.status != ClientJob.WAITING:
            job.status = ClientJob.WAITING
            job.save(update_fields=["status", "updated_at"])
            _event(job, actor, "No CCTV Observer has %d free camera place(s); waiting." % job.cameras)
            text = ("Urgent: %s (%d cameras) is waiting for a CCTV Observer — hire or free up an observer."
                    % (sub.name, job.cameras))
            managers = users_with("manage_clients")
            notify(managers, text, _link(job))
            # HR cannot open client pages, so HR's copy points to Staff (where observers are hired)
            notify([u for u in users_with("manage_staff") if u not in managers], text, reverse("erp:staff"))
        return False
    ObserverAssignment.objects.filter(job=job).delete()
    for m, n in plan:
        ObserverAssignment.objects.create(job=job, observer=m, cameras=n)
        loads[m.pk] += n
        notify([m.user], "New customer added today: %s — %d camera(s). Address: %s, %s."
               % (sub.name, n, sub.address_line1, sub.landmark), _link(job))
    job.status = ClientJob.LIVE
    fields = ["status", "updated_at"]
    if job.paid_until is None:  # first time live: the first paid period starts today
        job.live_since = timezone.localdate()
        job.paid_until = add_months(job.live_since, job.plan_months)
        fields += ["live_since", "paid_until"]
    job.save(update_fields=fields)
    _event(job, actor, "Live. Cameras given to: " + ", ".join(f"{m.full_name} ({n})" for m, n in plan) + "."
           + (" Next payment due %s." % job.paid_until.strftime("%d %b %Y") if "paid_until" in fields else ""))
    if job.executive_id:
        notify([job.executive.user], "Your client %s is now live." % sub.name, _link(job))
    if "paid_until" in fields:  # first time live: the client's portal login is emailed to them
        from .client_portal import welcome
        welcome(job, actor)
    last = members[-1]
    if loads[last.pk] >= HIRING_ALERT_AT and last_before < HIRING_ALERT_AT:
        notify(users_with("manage_staff"),
               "Hire a CCTV Observer — the last observer (%s) now has %d of %d cameras."
               % (last.full_name, loads[last.pk], OBSERVER_CAMERA_LIMIT), reverse("erp:staff"))
    return True


def _assignment_lock():
    """One assignment at a time across all server processes (no observer ever goes above 20)."""
    Counter.objects.get_or_create(name="erp_observer_assignment")
    Counter.objects.select_for_update().get(name="erp_observer_assignment")


@transaction.atomic
def onboard(job_pk, user):
    _assignment_lock()
    job = _locked(job_pk, {ClientJob.PHOTOS})
    job.onboarded_by, job.onboarded_at = user, timezone.now()
    job.save(update_fields=["onboarded_by", "onboarded_at", "updated_at"])
    _event(job, user, "Details checked and client onboarded by the Manager.")
    _assign(job, user)
    return job


@transaction.atomic
def set_renewal(job_pk, user, due=None, extend=False, note=""):
    """Accounts / Manager: the client's next payment date — a date typed in, or (extend) one more plan period
    after the current due date, when the client has paid the renewal."""
    job = ClientJob.objects.select_for_update().select_related("subscription").get(pk=job_pk)
    if extend:
        if job.paid_until is None:
            raise WorkflowError("The first paid period starts when the cameras go live.")
        due = add_months(job.paid_until, job.plan_months)
        text = "Renewal paid — next payment due %s (%s)." % (due.strftime("%d %b %Y"), job.subscription.plan)
    else:
        if due is None:
            raise WorkflowError("Choose the next payment date.")
        if job.live_since and due <= job.live_since:
            raise WorkflowError("The next payment date must be after the live date (%s)."
                                % job.live_since.strftime("%d %b %Y"))
        text = "Next payment date changed to %s%s." % (
            due.strftime("%d %b %Y"),
            " (was %s)" % job.paid_until.strftime("%d %b %Y") if job.paid_until else "")
    note = " ".join((note or "").split())[:150]
    job.paid_until = due
    job.save(update_fields=["paid_until", "updated_at"])
    _event(job, user, text + (" Note: " + note if note else ""))
    return job


@transaction.atomic
def assign_waiting(user=None):
    """Tries every waiting client again (after a new observer joins). Returns how many went live."""
    _assignment_lock()
    done = 0
    for pk in ClientJob.objects.filter(status=ClientJob.WAITING).order_by("created_at").values_list("pk", flat=True):
        job = ClientJob.objects.select_for_update().select_related("subscription").get(pk=pk)
        if job.status == ClientJob.WAITING and _assign(job, user):
            done += 1
    return done


def hiring_needed():
    """For dashboards: (needed?, last observer, their load)."""
    members = observers()
    if not members:
        return True, None, 0
    loads = observer_loads(members)
    last = members[-1]
    waiting = ClientJob.objects.filter(status=ClientJob.WAITING).exists()
    return (loads[last.pk] >= HIRING_ALERT_AT or waiting), last, loads[last.pk]
