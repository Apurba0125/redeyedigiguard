"""{% wb_map %} — the West Bengal map on the Super Admin's and the Manager's dashboard and on the admin panel's home page.
It shows nothing to anyone else."""
from django import template

from erp import geo

register = template.Library()


@register.inclusion_tag("erp/_wb_map.html", takes_context=True)
def wb_map(context):
    user = context["request"].user
    if not geo.sees_map(user):
        return {}
    d = geo.data(user)
    return {"wb_data": d, "wb_table": geo.table(d), "wb_credit": geo.CREDIT, "wb_total": sum(d["totals"].values()),
            "wb_kinds": [{"key": k, "label": label, "n": d["totals"][k], "missing": d["missing"][k]}
                         for k, label, _ in geo.KINDS],
            "wb_missing": sum(len(v) for v in d["missing"].values())}
