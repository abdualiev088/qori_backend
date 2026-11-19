from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class LearnedAyah(models.Model):
    """One learned ayah. A surah is learned when its row count equals its ayah count; there is no flag."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="learned_ayahs")
    surah = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(114)])
    ayah = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    learned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "surah", "ayah"], name="unique_learned_ayah")]
        indexes = [models.Index(fields=["user", "surah"])]

    def __str__(self):
        return f"{self.surah}:{self.ayah}"


class SurahSync(models.Model):
    """When a user's learned set for one surah last changed, by the client's clock.

    Used for last-write-wins per surah: a PUT older than this is rejected.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="surah_syncs")
    surah = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(114)])
    updated_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "surah"], name="unique_surah_sync")]
