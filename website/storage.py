"""Storage for private uploads (CVs, payment proofs)."""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateStorage(FileSystemStorage):
    """
    Saves files under PRIVATE_MEDIA_ROOT, which is never exposed publicly.
    File URLs point to /private-media/..., a view that only staff can open.
    The location is read from settings on every use so tests can override it.
    """

    def __init__(self):
        super().__init__()

    @property
    def base_location(self):
        return str(settings.PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    @property
    def base_url(self):
        url = settings.PRIVATE_MEDIA_URL
        return url if url.endswith("/") else url + "/"


private_storage = PrivateStorage()
