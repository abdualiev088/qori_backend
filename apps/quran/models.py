from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Surah(models.Model):
    """One of the 114 surahs. Static: created by a migration, mirrors the app's lib/data/surahs.dart."""

    number = models.PositiveSmallIntegerField(primary_key=True, validators=[MinValueValidator(1), MaxValueValidator(114)])
    name = models.CharField(max_length=40)
    name_ar = models.CharField(max_length=40, blank=True)
    ayah_count = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["number"]

    @property
    def has_basmala(self) -> bool:
        """Surahs 2–114 open with the Basmala, except At-Tawbah (9). In Al-Fatihah it is ayah 1 itself."""
        return self.number not in (1, 9)

    def __str__(self):
        return f"{self.number}. {self.name}"


class Ayah(models.Model):
    """An ayah's text: Arabic (Uthmani) and an English translation."""

    surah = models.ForeignKey(Surah, on_delete=models.CASCADE, related_name="ayahs")
    number = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    text_ar = models.TextField()
    translation_en = models.TextField(blank=True)

    class Meta:
        ordering = ["surah", "number"]
        constraints = [models.UniqueConstraint(fields=["surah", "number"], name="unique_ayah")]

    def __str__(self):
        return f"{self.surah_id}:{self.number}"


def audio_path(instance: "AudioFile", filename: str) -> str:
    # The checksum is in the name, so a file at a URL never changes and can be cached forever.
    return f"audio/{instance.reciter.slug}/{instance.surah_id:03d}{instance.ayah:03d}.{instance.sha256[:12]}.mp3"


class Reciter(models.Model):
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    # The one Basmala recording played before surahs 2–114 (except 9). Usually Al-Fatihah's ayah 1.
    basmala = models.ForeignKey(
        "AudioFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self):
        return self.name


class AudioFile(models.Model):
    """One reciter's recording of one ayah."""

    reciter = models.ForeignKey(Reciter, on_delete=models.CASCADE, related_name="files")
    surah = models.ForeignKey(Surah, on_delete=models.CASCADE, related_name="audio_files")
    ayah = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    file = models.FileField(upload_to=audio_path, max_length=200)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    duration_ms = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reciter", "surah", "ayah"]
        constraints = [models.UniqueConstraint(fields=["reciter", "surah", "ayah"], name="unique_audio_file")]

    def __str__(self):
        return f"{self.reciter.slug} {self.surah_id}:{self.ayah}"
