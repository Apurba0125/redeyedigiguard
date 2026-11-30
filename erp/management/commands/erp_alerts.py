"""Sends the automatic ERP alerts (night-shift checks, client messages, check-in / check-out).
Run it every 5-10 minutes from the server's timer (cron / systemd), e.g.:
    */10 * * * *  cd /srv/redeye/app && venv/bin/python manage.py erp_alerts
It is safe to run as often as you like: each alert is sent only once."""
from django.core.management.base import BaseCommand

from erp.alerts import run


class Command(BaseCommand):
    help = "Send the automatic ERP alerts (each alert once)."

    def handle(self, *args, **options):
        n = run()
        self.stdout.write("%d alert(s) sent." % n)
