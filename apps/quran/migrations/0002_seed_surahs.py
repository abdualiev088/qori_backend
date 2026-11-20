"""Creates the 114 surahs: names from the app, ayah counts from apps.progress.surahs."""

from django.db import migrations

# Imported at migration time; these modules only ever hold the fixed Quran data.
from apps.progress.surahs import AYAH_COUNTS
from apps.quran.surah_names import NAMES, NAMES_AR


def seed(apps, schema_editor):
    Surah = apps.get_model("quran", "Surah")
    Surah.objects.bulk_create(
        [
            Surah(number=n, name=NAMES[n - 1], name_ar=NAMES_AR[n - 1], ayah_count=AYAH_COUNTS[n - 1])
            for n in range(1, 115)
        ],
        ignore_conflicts=True,
    )


def unseed(apps, schema_editor):
    apps.get_model("quran", "Surah").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("quran", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
