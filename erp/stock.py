"""
Stock by kit: the Subscription form sells a Type A (wired IP) or Type B (Wi-Fi) system. Each type has
a recipe (KitPart rows: N per camera, per site, or per group of cameras). From the recipe and what is
in the store this works out how many complete client sets can be built, what limits it, and what to buy.

Every stock change goes through move(), which locks the row and writes a StockMovement.
"""
import re
from statistics import mean

from django.db import transaction

from website import catalog

from .models import ClientJob, KitPart, StockItem, StockMovement

DEFAULT_SET_CAMERAS = 4


class StockError(ValueError):
    """Shown to the user; nothing was changed."""


def asset_key(sub):
    """'Type A (IP Camera, …)' -> 'A' (None if the form's asset type is not recognised)."""
    text = (getattr(sub, "asset_type", sub) or "").strip()
    for key, (label, _kind, _items) in catalog.ASSET_TYPES.items():
        if text.startswith(label):
            return key
    return None


def kit_label(key):
    label, kind, _ = catalog.ASSET_TYPES[key]
    return "%s — %s" % (label, kind)


def parts(key):
    return list(KitPart.objects.filter(asset_type=key).select_related("item"))


def requirement(key, cameras):
    """What one client needs: [{item, unit, qty, in_stock, enough}] from the kit recipe."""
    rows = []
    kit = parts(key)
    if kit:
        for p in kit:
            qty = p.need(cameras)
            if qty:
                rows.append({"item": p.item.name, "unit": p.item.unit, "qty": qty, "in_stock": p.item.quantity,
                             "enough": p.item.quantity >= qty, "rule": p.rule, "per_qty": p.qty})
        return rows
    # no recipe yet: cameras x camera count, one of everything else (the original rule)
    stock = {s.name: s for s in StockItem.objects.filter(name__in=catalog.ASSET_TYPES[key][2])}
    for name in catalog.ASSET_TYPES[key][2]:
        qty = cameras if "camera" in name.lower() else 1
        item = stock.get(name)
        have = item.quantity if item else 0
        rows.append({"item": name, "unit": item.unit if item else "pcs", "qty": qty, "in_stock": have,
                     "enough": have >= qty, "rule": "", "per_qty": 1})
    return rows


def needs_of(sub):
    """What one client needs: the counts chosen in the Subscription form's kit, or (older forms) the kit
    recipe for its type and camera count. [] if neither is known."""
    if sub.kit:
        want = [(r["item"], r.get("unit") or "pcs", int(r.get("qty") or 0)) for r in sub.kit]
        stock = {s.name: s for s in StockItem.objects.filter(name__in=[w[0] for w in want])}
        rows = []
        for name, unit, qty in want:
            if qty <= 0:
                continue
            have = stock[name].quantity if name in stock else 0
            rows.append({"item": name, "unit": stock[name].unit if name in stock else unit, "qty": qty,
                         "in_stock": have, "enough": have >= qty, "rule": "", "per_qty": qty})
        return rows
    key = asset_key(sub)
    return requirement(key, sub.camera_count) if key else []


def buildable(key, cameras):
    """How many complete sets for a client with `cameras` cameras the store can build right now."""
    kit = parts(key)
    lines, sets = [], None
    for p in kit:
        need = p.need(cameras)
        if not need:
            continue
        can = p.item.quantity // need
        sets = can if sets is None else min(sets, can)
        lines.append({"part": p, "item": p.item, "need": need, "have": p.item.quantity, "sets": can})
    sets = sets or 0
    top = max([ln["sets"] for ln in lines] or [0])
    for ln in lines:
        ln["pct"] = round(ln["sets"] * 100 / top) if top else 0
        ln["limits"] = bool(lines) and ln["sets"] == sets
        ln["buy_next"] = max(0, ln["need"] * (sets + 1) - ln["have"])  # to build one set more
        ln["spare"] = ln["have"] - ln["need"] * sets
    return {"key": key, "label": kit_label(key), "cameras": cameras, "sets": sets, "lines": lines,
            "cameras_total": sets * cameras, "limit": [ln["item"].name for ln in lines if ln["limits"]],
            "buy_next": [ln for ln in lines if ln["buy_next"]], "empty": not lines}


def typical_cameras(key):
    """The usual camera count of this type in the Subscription forms (last 100), else 4."""
    from website.models import Subscription

    label = catalog.ASSET_TYPES[key][0]
    counts = list(Subscription.objects.filter(asset_type__startswith=label).order_by("-created_at")
                  .values_list("camera_count", flat=True)[:100])
    counts = [c for c in counts if c]
    return max(1, round(mean(counts))) if counts else DEFAULT_SET_CAMERAS


def demand():
    """Material the clients waiting for material need (status 'Manager to arrange material'), per item."""
    need, clients = {}, []
    for job in ClientJob.objects.filter(status=ClientJob.FORWARDED).select_related("subscription"):
        rows = needs_of(job.subscription)
        if not rows:
            continue
        clients.append(job)
        for r in rows:
            need[r["item"]] = need.get(r["item"], 0) + r["qty"]
    stock = {s.name: s for s in StockItem.objects.filter(name__in=need)}
    rows = [{"item": n, "need": q, "have": stock[n].quantity if n in stock else 0,
             "unit": stock[n].unit if n in stock else "pcs",
             "short": max(0, q - (stock[n].quantity if n in stock else 0))} for n, q in sorted(need.items())]
    return {"clients": clients, "rows": rows, "short": [r for r in rows if r["short"]]}


def kits_of(item):
    """'A', 'B', 'A+B' or '' — which kits use this stock item."""
    keys = sorted({p.asset_type for p in item.kit_parts.all()})
    return "+".join(keys)


# ---------------------------------------------------------------------------
# Changing the stock
# ---------------------------------------------------------------------------

IN_KINDS = {StockMovement.RECEIVED, StockMovement.RETURNED, StockMovement.OPENING}
OUT_KINDS = {StockMovement.USED, StockMovement.DAMAGED}


@transaction.atomic
def move(item_pk, kind, qty, user=None, job=None, vendor=None, reference="", note=""):
    """Receive / issue / count one item. qty is the amount in or out, or the counted total for COUNT."""
    if kind not in dict(StockMovement.KINDS):
        raise StockError("Choose what happened to the stock.")
    try:
        qty = int(qty)
    except (TypeError, ValueError):
        raise StockError("Enter the quantity as a whole number.")
    if qty < 0 or (qty == 0 and kind != StockMovement.COUNT):
        raise StockError("Enter a quantity above 0.")
    item = StockItem.objects.select_for_update().get(pk=item_pk)
    if kind == StockMovement.COUNT:
        change = qty - item.quantity
        if change == 0:
            raise StockError("The count is the same as the stock (%d %s); nothing to correct." % (qty, item.unit))
    elif kind in OUT_KINDS:
        if qty > item.quantity:
            raise StockError("Only %d %s of %s in stock." % (item.quantity, item.unit, item.name))
        change = -qty
    else:
        change = qty
    item.quantity += change
    item.save(update_fields=["quantity", "updated_at"])
    return StockMovement.objects.create(
        item=item, kind=kind, change=change, balance=item.quantity, job=job, vendor=vendor,
        reference=re.sub(r"\s+", " ", reference or "").strip()[:60], note=(note or "").strip()[:300],
        by=user if user is not None and getattr(user, "is_authenticated", False) else None)
