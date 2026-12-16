"""Sends the automatic ERP alerts (night-shift checks, client messages, check-in / check-out) and asks HDFC about
online payments whose client never came back from the payment page (website/gateway.py).
Run it every 5-10 minutes from the server's timer (cron / systemd), e.g.:
    */10 * * * *  cd /srv/redeye/app && venv/bin/python manage.py erp_alerts
It is safe to run as often as you like: each alert is sent only once."""
from django.core.management.base import BaseCommand

from erp.alerts import run
from website.gateway import settle_open


class Command(BaseCommand):
    help = "Send the automatic ERP alerts (each alert once)."

    def handle(self, *args, **options):
        settle_open()  # first: a bank problem is kept on the payment and never stops the alerts
        n = run()
        self.stdout.write("%d alert(s) sent." % n)
