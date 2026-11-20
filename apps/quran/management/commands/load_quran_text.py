"""Loads ayah text from a JSON file shaped like the app's assets/quran/quran.json:
114 lists (one per surah), each a list of [arabic, english] per ayah.

    python manage.py load_quran_text "../Qori app/assets/quran/quran.json"

Safe to run again: it updates text in place.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.quran.models import Ayah, Surah


class Command(BaseCommand):
    help = "Load Arabic text and English translation for all ayahs."

    def add_arguments(self, parser):
        parser.add_argument("path")

    @transaction.atomic
    def handle(self, path, **_):
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, ValueError) as exc:
            raise CommandError(f"Can't read {path}: {exc}") from None
        surahs = {s.number: s for s in Surah.objects.all()}
        if not isinstance(data, list) or len(data) != 114:
            raise CommandError("Expected a list of 114 surahs.")

        rows = []
        for number, ayahs in enumerate(data, start=1):
            surah = surahs[number]
            if len(ayahs) != surah.ayah_count:
                raise CommandError(f"Surah {number} has {len(ayahs)} ayahs in the file, expected {surah.ayah_count}.")
            rows += [
                Ayah(surah=surah, number=i, text_ar=ar, translation_en=en)
                for i, (ar, en) in enumerate(ayahs, start=1)
            ]
        Ayah.objects.bulk_create(
            rows,
            update_conflicts=True,
            unique_fields=["surah", "number"],
            update_fields=["text_ar", "translation_en"],
        )
        self.stdout.write(self.style.SUCCESS(f"Loaded {len(rows)} ayahs."))
