import mimetypes

from django.apps import AppConfig


class WebsiteConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "website"
    verbose_name = "Website"

    def ready(self):
        from . import signals  # noqa: F401  (clears the page cache when content changes)

        # Windows can map these to wrong types in its registry (e.g. .js as
        # text/plain), which browsers then refuse because of the nosniff header.
        for mime, ext in [
            ("text/javascript", ".js"),
            ("text/css", ".css"),
            ("image/webp", ".webp"),
            ("image/jpeg", ".jpg"),
            ("image/jpeg", ".jpeg"),
            ("image/png", ".png"),
            ("video/mp4", ".mp4"),
            ("video/webm", ".webm"),
            ("application/pdf", ".pdf"),
            ("application/msword", ".doc"),
            ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
        ]:
            mimetypes.add_type(mime, ext)
