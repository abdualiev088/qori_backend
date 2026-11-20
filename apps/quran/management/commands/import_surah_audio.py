"""Imports one surah's per-ayah MP3s from a folder with a report.json:

    {"surah": 1, "ayahs": [{"ayah": 1, "file": "01. Bismillaahir Rahmaanir.mp3"}, ...]}

    python manage.py import_surah_audio "/path/to/01. Al-Fatihah" --reciter alijon-qori --reciter-name "Alijon Qori"

Each file goes to the default storage (media/ locally, the S3/R2 bucket in
production) under a name that includes its checksum. Running it again skips
unchanged files and replaces changed ones. Importing Al-Fatihah also sets the
reciter's shared Basmala to its ayah 1, unless --no-basmala.
"""

import hashlib
import json
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from mutagen.mp3 import MP3

from apps.quran.models import AudioFile, Reciter, Surah


class Command(BaseCommand):
    help = "Import a surah's per-ayah MP3 files described by report.json."

    def add_arguments(self, parser):
        parser.add_argument("folder")
        parser.add_argument("--reciter", required=True, help="Reciter slug, e.g. alijon-qori")
        parser.add_argument("--reciter-name", help="Display name; required the first time a reciter is used")
        parser.add_argument("--no-basmala", action="store_true", help="Don't use Al-Fatihah 1 as the shared Basmala")

    def handle(self, folder, reciter, reciter_name, no_basmala, **_):
        folder = Path(folder)
        try:
            report = json.loads((folder / "report.json").read_text())
            surah = Surah.objects.get(number=report["surah"])
        except FileNotFoundError:
            raise CommandError(f"No report.json in {folder}") from None
        except (KeyError, ValueError, Surah.DoesNotExist) as exc:
            raise CommandError(f"report.json doesn't name a valid surah: {exc}") from None

        entries = {int(e["ayah"]): folder / e["file"] for e in report.get("ayahs", [])}
        expected = set(range(1, surah.ayah_count + 1))
        if bad := sorted(set(entries) - expected):
            raise CommandError(f"Surah {surah.number} has no ayah(s) {bad}")
        if missing := [str(p.name) for p in entries.values() if not p.is_file()]:
            raise CommandError(f"Missing files: {', '.join(missing)}")

        reciter_obj, created = Reciter.objects.get_or_create(slug=reciter, defaults={"name": reciter_name or reciter})
        if not created and reciter_name and reciter_obj.name != reciter_name:
            reciter_obj.name = reciter_name
            reciter_obj.save(update_fields=["name"])

        added = skipped = 0
        with transaction.atomic():
            for ayah, path in sorted(entries.items()):
                if self._import_file(reciter_obj, surah, ayah, path):
                    added += 1
                else:
                    skipped += 1

            if surah.number == 1 and 1 in entries and not no_basmala:
                reciter_obj.basmala = AudioFile.objects.get(reciter=reciter_obj, surah=surah, ayah=1)
                reciter_obj.save(update_fields=["basmala"])
                self.stdout.write("Shared Basmala set to Al-Fatihah 1.")

        if missing_ayahs := sorted(expected - set(entries)):
            self.stdout.write(self.style.WARNING(f"Not in report.json (surah stays incomplete): {missing_ayahs}"))
        self.stdout.write(self.style.SUCCESS(
            f"{surah}: {added} imported, {skipped} unchanged, for {reciter_obj.name}."
        ))

    def _import_file(self, reciter: Reciter, surah: Surah, ayah: int, path: Path) -> bool:
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        existing = AudioFile.objects.filter(reciter=reciter, surah=surah, ayah=ayah).first()
        if existing and existing.sha256 == sha:
            return False

        try:
            duration_ms = round(MP3(path).info.length * 1000)
        except Exception as exc:
            raise CommandError(f"{path.name} isn't a readable MP3: {exc}") from None

        audio = existing or AudioFile(reciter=reciter, surah=surah, ayah=ayah)
        old_name = existing.file.name if existing else None
        audio.sha256, audio.size, audio.duration_ms = sha, len(data), duration_ms
        with path.open("rb") as fh:
            audio.file.save(path.name, File(fh), save=False)
        audio.save()
        # The old file's URL may still be cached on phones and the CDN; it is
        # removed from storage, and its replacement has a new name.
        if old_name and old_name != audio.file.name:
            audio.file.storage.delete(old_name)
        return True
