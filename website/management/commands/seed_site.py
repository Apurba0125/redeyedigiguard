"""
Load the current website content (sectors, film, rules, jobs, perks, contacts,
site settings) into the database.

    python manage.py seed_site

Safe to run more than once: each section is only filled when it is empty.
"""
import json
from datetime import date
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction

from website.models import (
    BrandFilm, ContactPerson, DistributorProgram, District, JobOpening, Perk, PoliceStation, Sector, ServiceRule,
    SiteSettings,
)

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"


class Command(BaseCommand):
    help = "Fill an empty database with the website's current content."

    @transaction.atomic
    def handle(self, *args, **options):
        data = json.loads((SEED_DIR / "seed.json").read_text(encoding="utf-8"))
        done = []

        if not SiteSettings.objects.exists():
            settings = SiteSettings(**data["settings"])
            settings.save()
            done.append("site settings")

        if not Sector.objects.exists():
            for i, row in enumerate(data["sectors"]):
                sector = Sector(title=row["title"], description=row["description"], icon=row["icon"], order=(i + 1) * 10)
                with open(SEED_DIR / "sectors" / row["image"], "rb") as fh:
                    sector.image.save(row["image"], File(fh), save=False)
                sector.save()
            done.append("%d sectors" % len(data["sectors"]))

        if not BrandFilm.objects.exists():
            for i, row in enumerate(data["films"]):
                film = BrandFilm(tag=row["tag"], title=row["title"], text=row["text"], order=(i + 1) * 10)
                with open(SEED_DIR / "film" / row["video"], "rb") as fh:
                    film.video.save(row["video"], File(fh), save=False)
                with open(SEED_DIR / "film" / row["poster"], "rb") as fh:
                    film.poster.save(row["poster"], File(fh), save=False)
                film.save()
            done.append("%d brand film(s)" % len(data["films"]))

        if not ServiceRule.objects.exists():
            for i, row in enumerate(data["rules"]):
                ServiceRule.objects.create(order=(i + 1) * 10, **row)
            done.append("%d service rules" % len(data["rules"]))

        if not JobOpening.objects.exists():
            for i, row in enumerate(data["jobs"]):
                row = dict(row, posted_on=date.fromisoformat(row["posted_on"]))
                JobOpening.objects.create(order=(i + 1) * 10, **row)
            done.append("%d job openings" % len(data["jobs"]))

        if not Perk.objects.exists():
            for i, row in enumerate(data["perks"]):
                Perk.objects.create(order=(i + 1) * 10, **row)
            done.append("%d 'why join us' points" % len(data["perks"]))

        if not ContactPerson.objects.exists():
            for i, row in enumerate(data["contacts"]):
                ContactPerson.objects.create(order=(i + 1) * 10, **row)
            done.append("%d contact persons" % len(data["contacts"]))

        if not District.objects.exists():
            ps_data = json.loads((SEED_DIR / "wb_police_stations.json").read_text(encoding="utf-8"))
            by_name = {}
            for i, name in enumerate(ps_data["districts"]):
                by_name[name] = District.objects.create(name=name, order=(i + 1) * 10)
            count = 0
            for unit in ps_data["units"]:
                targets = [by_name[d] for d in unit["districts"]]
                for station_name in unit["stations"]:
                    station, _ = PoliceStation.objects.get_or_create(name=station_name, unit=unit["unit"])
                    station.districts.add(*targets)
                    count += 1
            done.append("%d West Bengal districts + %d police stations" % (len(by_name), count))

        if not DistributorProgram.objects.exists():
            program = DistributorProgram()
            for field, filename in [("brochure_english", "redeye-distributor-programme-english.pdf"),
                                    ("brochure_bengali", "redeye-distributor-programme-bengali.pdf")]:
                with open(SEED_DIR / "distributor" / filename, "rb") as fh:
                    getattr(program, field).save(filename, File(fh), save=False)
            program.save()
            done.append("distributor programme + 2 brochures")

        if done:
            self.stdout.write(self.style.SUCCESS("Loaded: " + ", ".join(done)))
        else:
            self.stdout.write("Nothing to do — the content already exists.")
