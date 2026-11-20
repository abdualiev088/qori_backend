from django.contrib import admin

from .models import AudioFile, Ayah, Reciter, Surah


@admin.register(Surah)
class SurahAdmin(admin.ModelAdmin):
    list_display = ["number", "name", "name_ar", "ayah_count"]
    search_fields = ["name", "name_ar"]


@admin.register(Ayah)
class AyahAdmin(admin.ModelAdmin):
    list_display = ["surah", "number", "text_ar"]
    list_filter = ["surah"]
    search_fields = ["text_ar", "translation_en"]


@admin.register(Reciter)
class ReciterAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "basmala"]
    raw_id_fields = ["basmala"]


@admin.register(AudioFile)
class AudioFileAdmin(admin.ModelAdmin):
    list_display = ["reciter", "surah", "ayah", "duration_ms", "size", "file"]
    list_filter = ["reciter", "surah"]
    readonly_fields = ["sha256", "size", "duration_ms", "created_at"]
