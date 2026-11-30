"""Writes the settings file of the MediaMTX streaming server for the live stream (erp/live.py).

    python manage.py live_config --out ../mediamtx/redeye-mediamtx.yml            # this computer
    python manage.py live_config --site http://127.0.0.1:8000 --origin https://www.redeyedigiguard.com \\
        --public-host <server public IP> --out /etc/mediamtx/redeye.yml               # the server

MediaMTX then asks the site (/live/auth/) before anyone may send or watch the picture.
"""
import os

from django.conf import settings
from django.core.management.base import BaseCommand

TEMPLATE = """# RedEye Digi Guard — MediaMTX streaming server settings for the live stream.
# Written by: python manage.py live_config   (run it again after changing the site's secret key)
# Start the server with:  mediamtx {name}
logLevel: info

# Who may send / watch: the site decides (erp/live.py authorize()).
authMethod: http
authHTTPAddress: {site}/live/auth/?secret={secret}
authHTTPExclude:
  - action: api
  - action: metrics
  - action: pprof

# Control API: only this computer (the site asks whether the picture is arriving, and disconnects viewers).
api: true
apiAddress: 127.0.0.1:9997

# Only what the live stream needs.
rtsp: false
rtmp: false
srt: false
moq: false
playback: false
metrics: false
pprof: false

# Clients watch with HLS (works in every browser and phone; about 3-8 seconds behind).
hls: true
hlsAddress: {hls}
hlsAllowOrigins: [{origin}]
hlsAlwaysRemux: true
hlsVariant: fmp4
hlsSegmentCount: 7
hlsSegmentDuration: 1s
hlsMuxerCloseAfter: 60s

# The broadcasting browser sends the camera picture with WebRTC (WHIP).
webrtc: true
webrtcAddress: {webrtc}
webrtcAllowOrigins: [{origin}]
webrtcLocalUDPAddress: :8189
webrtcLocalTCPAddress: {tcp}
webrtcAdditionalHosts: [{hosts}]

pathDefaults:
  overridePublisher: true

paths:
  all_others:
"""


class Command(BaseCommand):
    help = "Write the MediaMTX settings file for the live stream."

    def add_arguments(self, parser):
        parser.add_argument("--out", help="File to write (default: print).")
        parser.add_argument("--site", default="http://127.0.0.1:8000",
                            help="Address where MediaMTX reaches this site (default http://127.0.0.1:8000).")
        parser.add_argument("--origin", default="*",
                            help="Web address allowed to play / send (default * ; on the server: https://www.…).")
        parser.add_argument("--public-host", default="",
                            help="The server's public IP / name, so browsers on the internet can send the picture.")
        parser.add_argument("--hls", default=":8888", help="HLS listen address (default :8888).")
        parser.add_argument("--webrtc", default=":8889", help="WebRTC listen address (default :8889).")

    def handle(self, *args, **o):
        out = o.get("out")
        o["origin"] = (o.get("origin") or "").strip() or "*"
        text = TEMPLATE.format(
            name=os.path.basename(out) if out else "redeye-mediamtx.yml",
            site=o["site"].rstrip("/"), secret=settings.LIVE_AUTH_SECRET,
            origin="'*'" if o["origin"] == "*" else "'%s'" % o["origin"].rstrip("/"),
            hosts=", ".join("'%s'" % h.strip() for h in o["public_host"].split(",") if h.strip()),
            tcp="':8189'" if o["public_host"] else "''",
            hls=o["hls"], webrtc=o["webrtc"])
        if not out:
            self.stdout.write(text)
            return
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        self.stdout.write(self.style.SUCCESS("Written: %s" % out))
