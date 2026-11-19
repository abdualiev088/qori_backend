from django.contrib import admin

from .models import LearnedAyah, SurahSync


@admin.register(LearnedAyah)
class LearnedAyahAdmin(admin.ModelAdmin):
    list_display = ["user", "surah", "ayah", "learned_at"]
    list_filter = ["surah"]
    search_fields = ["user__email", "user__id"]
    raw_id_fields = ["user"]


@admin.register(SurahSync)
class SurahSyncAdmin(admin.ModelAdmin):
    list_display = ["user", "surah", "updated_at"]
    raw_id_fields = ["user"]
