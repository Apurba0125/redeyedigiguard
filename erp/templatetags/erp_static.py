"""{% vstatic 'erp/erp.css' %} — the static URL with a short content hash (?v=…), so CloudFront and browsers
fetch a changed file at once instead of keeping the old one for days."""
from django import template

register = template.Library()


@register.simple_tag
def vstatic(path):
    from website.views import _versioned

    return _versioned(path)
