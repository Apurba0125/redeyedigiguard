"""Stock (Manager): how many Type A / Type B client sets the store can build, stock in / out with a
history, the kit recipes and the stock items."""
import csv

from django import forms
from django.db.models import Q
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from website import catalog
from website.models import SiteSettings

from . import access, stock as S
from .models import KIT_TYPES, KitPart, StockItem, StockMovement, Vendor
from .views import _ctx
from website.security import csv_writer

MANUAL_KINDS = [(k, l) for k, l in StockMovement.KINDS if k not in (StockMovement.OPENING, StockMovement.USED)]


class SupplierChoiceField(forms.ModelChoiceField):
    """Each vendor with what it supplies, e.g. "Kolkata CCTV Supply — CCTV material, Loudspeaker kit"."""

    def label_from_instance(self, obj):
        return "%s — %s" % (obj.name, obj.kinds)


class MovementForm(forms.Form):
    item = forms.ModelChoiceField(queryset=StockItem.objects.all(), label="Item", empty_label="Choose the item…")
    kind = forms.ChoiceField(choices=MANUAL_KINDS, label="What happened", widget=forms.RadioSelect,
                             initial=StockMovement.RECEIVED)
    quantity = forms.IntegerField(label="Quantity", min_value=0, max_value=100000,
                                  help_text="For a physical count, enter the total you counted.")
    vendor = SupplierChoiceField(queryset=Vendor.objects.filter(Q(supplies_material=True) | Q(supplies_speaker_kit=True),
                                                                is_active=True),
                                 required=False, label="Bought from (vendor)", empty_label="— not from a listed vendor —")
    reference = forms.CharField(label="Bill / challan no.", max_length=60, required=False)
    note = forms.CharField(label="Note", max_length=300, required=False,
                           widget=forms.TextInput(attrs={"placeholder": "e.g. 2 cameras broken in transit"}))

    def clean(self):
        d = super().clean()
        if d.get("kind") == StockMovement.RECEIVED and not (d.get("reference") or "").strip():
            self.add_error("reference", "Enter the bill / challan number of the purchase.")
        if d.get("kind") in (StockMovement.DAMAGED, StockMovement.COUNT) and not (d.get("note") or "").strip():
            self.add_error("note", "Write what happened (needed for damaged / count corrections).")
        if d.get("kind") != StockMovement.COUNT and d.get("quantity") == 0:
            self.add_error("quantity", "Enter a quantity above 0.")
        return d


class ItemForm(forms.ModelForm):
    opening = forms.IntegerField(label="Opening stock", min_value=0, required=False, initial=0,
                                 help_text="Only for a new item: how many are in the store now.")

    class Meta:
        model = StockItem
        fields = ["name", "unit", "min_level"]
        labels = {"min_level": "Warn when stock is at or below"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["opening"]


def _cams(request, key):
    raw = request.GET.get("cams_" + key.lower(), "")
    if raw.isdigit() and 1 <= int(raw) <= 200:
        return int(raw)
    return S.typical_cameras(key)


@never_cache
@access.require("manage_stock")
@require_http_methods(["GET", "POST"])
def stock(request):
    which = request.POST.get("form", "")
    move_form = MovementForm(request.POST if which == "move" else None,
                             initial={"item": request.GET.get("item") or None,
                                      "kind": request.GET.get("kind") or StockMovement.RECEIVED})
    item = None
    if request.GET.get("edit", "").isdigit():
        item = StockItem.objects.filter(pk=int(request.GET["edit"])).first()
    item_form = ItemForm(request.POST if which == "item" else None, instance=item)
    if request.method == "POST":
        if which == "move" and move_form.is_valid():
            d = move_form.cleaned_data
            try:
                mv = S.move(d["item"].pk, d["kind"], d["quantity"], request.user, vendor=d.get("vendor"),
                            reference=d.get("reference", ""), note=d.get("note", ""))
                messages.success(request, "%s: %+d %s → %d in stock." % (mv.item.name, mv.change, mv.item.unit,
                                                                       mv.balance))
                if mv.item.low:
                    messages.warning(request, "%s is low (%d %s left)." % (mv.item.name, mv.balance, mv.item.unit))
                return redirect(reverse("erp:stock") + "#history")
            except S.StockError as e:
                move_form.add_error("quantity", str(e))
        elif which == "item" and item_form.is_valid():
            with transaction.atomic():
                obj = item_form.save()
                opening = item_form.cleaned_data.get("opening") or 0
                if item is None and opening:
                    S.move(obj.pk, StockMovement.OPENING, opening, request.user, note="Opening stock of a new item")
            messages.success(request, "Item saved: %s." % obj.name)
            return redirect("erp:stock")
        elif which == "kit":
            error = _save_kit(request)
            if error:
                messages.error(request, error)
            else:
                messages.success(request, "Kit recipe saved. The set counts below use it.")
            return redirect(reverse("erp:stock") + "#kits")
        if which in ("move", "item"):
            messages.error(request, "Please correct the highlighted fields.")

    caps = [S.buildable(key, _cams(request, key)) for key in catalog.FORM_ASSET_TYPES]  # Type B is not sold now
    items = list(StockItem.objects.prefetch_related("kit_parts").order_by("name"))
    for i in items:
        i.kits = "+".join(k for k in S.kits_of(i).split("+") if k in catalog.FORM_ASSET_TYPES)
    history = StockMovement.objects.select_related("item", "job__subscription", "vendor", "by")[:15]
    return render(request, "erp/stock.html", _ctx(
        request, caps=caps, items=items, move_form=move_form, item_form=item_form, item=item, history=history,
        demand=S.demand(),
        kit_rows=[(key, label, S.parts(key)) for key, label in KIT_TYPES if key in catalog.FORM_ASSET_TYPES],
        gst=SiteSettings.load().gst_percent,
        per_choices=KitPart.PER_CHOICES, all_items=StockItem.objects.order_by("name"),
        low=[i for i in items if i.low]))


def _save_kit(request):
    post = request.POST
    try:
        with transaction.atomic():
            for p in KitPart.objects.all():
                key = "p%d-" % p.pk
                if post.get(key + "remove") == "1":
                    p.delete()
                    continue
                if key + "qty" not in post:
                    continue
                qty, group = post.get(key + "qty", "").strip(), post.get(key + "group", "").strip() or "1"
                per = post.get(key + "per", p.per)
                price = post.get(key + "price", str(p.unit_price)).strip() or "0"
                if not qty.isdigit() or int(qty) < 1 or not group.isdigit() or int(group) < 1:
                    return "Quantities and group sizes must be whole numbers of 1 or more (%s)." % p.item.name
                if per not in dict(KitPart.PER_CHOICES):
                    return "Choose per camera, per site or per group for %s." % p.item.name
                if not price.isdigit() or int(price) > 10000000:
                    return "The price of %s must be a whole number of rupees." % p.item.name
                p.qty, p.per, p.group_size, p.unit_price = int(qty), per, int(group), int(price)
                p.save()
            add_item, add_type = post.get("add-item", ""), post.get("add-type", "")
            if add_item.isdigit() and add_type in dict(KIT_TYPES):
                qty, group = post.get("add-qty", "1").strip() or "1", post.get("add-group", "8").strip() or "8"
                per = post.get("add-per", KitPart.PER_SITE)
                price = post.get("add-price", "0").strip() or "0"
                if not qty.isdigit() or not group.isdigit() or int(qty) < 1 or int(group) < 1 \
                        or per not in dict(KitPart.PER_CHOICES) or not price.isdigit():
                    return "Check the new kit line's quantity, rule, group size and price."
                item = get_object_or_404(StockItem, pk=int(add_item))
                KitPart.objects.create(asset_type=add_type, item=item, qty=int(qty), per=per, group_size=int(group),
                                       unit_price=int(price),
                                       order=KitPart.objects.filter(asset_type=add_type).count())
    except IntegrityError:
        return "That item is already in this kit."
    return ""


@never_cache
@access.require("manage_stock")
def stock_history(request):
    qs = StockMovement.objects.select_related("item", "job__subscription", "vendor", "by")
    item, kind = request.GET.get("item", ""), request.GET.get("kind", "")
    if item.isdigit():
        qs = qs.filter(item_id=int(item))
    if kind in dict(StockMovement.KINDS):
        qs = qs.filter(kind=kind)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="stock-history-%s.csv"' % timezone.localdate()
        resp.write("﻿")
        w = csv_writer(resp)
        w.writerow(["Date & time", "Item", "What happened", "Change", "Stock after", "Client", "Vendor",
                    "Bill / challan", "Note", "By"])
        for m in qs.iterator():
            w.writerow([timezone.localtime(m.at).strftime("%d-%m-%Y %H:%M"), m.item.name, m.get_kind_display(),
                        m.change, m.balance, m.job.subscription.name if m.job_id else "",
                        m.vendor.name if m.vendor_id else "", m.reference, m.note,
                        (m.by.get_full_name() or m.by.get_username()) if m.by_id else ""])
        return resp
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "erp/stock_history.html", _ctx(
        request, page=page, item=item, kind=kind, items=StockItem.objects.order_by("name"),
        kinds=StockMovement.KINDS, query=query.urlencode(), nav_on="erp:stock"))
