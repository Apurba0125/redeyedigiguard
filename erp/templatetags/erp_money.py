from django import template

from ..recruitment import inr as _inr

register = template.Library()


@register.filter
def inr(value):
    """1300000 -> '13,00,000' (Indian digit grouping)."""
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        return value
    return ("-" if n < 0 else "") + _inr(abs(n))
