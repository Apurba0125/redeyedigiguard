"""Clear the cached home-page data whenever website content changes in the admin."""
from django.core.cache import cache
from django.db.models.signals import post_delete, post_save

from django.db.models.signals import m2m_changed

from .models import (
    BrandFilm, ContactPerson, Distributor, DistributorProgram, District, Employee, FireStation, JobOpening, Perk,
    PoliceStation, Sector,
    ServiceRule, SiteSettings,
)

CONTENT_MODELS = [SiteSettings, ContactPerson, Sector, BrandFilm, ServiceRule, JobOpening, Perk, Employee,
                  DistributorProgram, Distributor, District, PoliceStation, FireStation]


def clear_site_cache(**kwargs):
    from .views import SITE_CACHE_KEY

    cache.delete(SITE_CACHE_KEY)


for _model in CONTENT_MODELS:
    post_save.connect(clear_site_cache, sender=_model, dispatch_uid="site-cache-save-%s" % _model.__name__)
    post_delete.connect(clear_site_cache, sender=_model, dispatch_uid="site-cache-delete-%s" % _model.__name__)
# changing which districts a police station belongs to
m2m_changed.connect(clear_site_cache, sender=PoliceStation.districts.through, dispatch_uid="site-cache-ps-districts")
