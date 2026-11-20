"""Quran content: surahs, ayah text and recitation audio.

Everything here is the same for every user, so it needs no sign-in and is
sent with Cache-Control: public. A CDN in front of the API can answer these
requests without reaching Django, and ConditionalGetMiddleware adds an ETag
so a phone re-checking a list gets a 304 instead of the body.

Audio bytes never come from here: manifests hold the file URLs, which point
at the CDN (or, locally, at /media/).
"""

from django.conf import settings
from django.db.models import Count, F
from django.http import Http404
from django.utils.cache import patch_cache_control
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AudioFile, Reciter, Surah


class ContentView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if response.status_code == 200:
            patch_cache_control(response, public=True, max_age=settings.CONTENT_CACHE_SECONDS)
        return response


def _surah_json(s: Surah) -> dict:
    return {
        "number": s.number,
        "name": s.name,
        "name_ar": s.name_ar,
        "ayah_count": s.ayah_count,
        "has_basmala": s.has_basmala,
    }


def _file_json(request, f: AudioFile) -> dict:
    return {
        "url": request.build_absolute_uri(f.file.url),
        "size": f.size,
        "sha256": f.sha256,
        "duration_ms": f.duration_ms,
    }


def _surah_or_404(number: int) -> Surah:
    try:
        return Surah.objects.get(number=number)
    except Surah.DoesNotExist:
        raise Http404 from None


class SurahListView(ContentView):
    """GET /v1/surahs"""

    def get(self, request):
        return Response([_surah_json(s) for s in Surah.objects.all()])


class SurahDetailView(ContentView):
    """GET /v1/surahs/{n}: the surah and its ayahs' text."""

    def get(self, request, number: int):
        surah = _surah_or_404(number)
        ayahs = [
            {"number": a.number, "text_ar": a.text_ar, "translation_en": a.translation_en}
            for a in surah.ayahs.all()
        ]
        return Response({**_surah_json(surah), "ayahs": ayahs})


class RecitationListView(ContentView):
    """GET /v1/recitations: each reciter and the surahs with complete audio."""

    def get(self, request):
        complete = (
            AudioFile.objects.values("reciter_id", "surah_id")
            .annotate(n=Count("id"))
            .filter(n=F("surah__ayah_count"))
        )
        by_reciter: dict[int, list[int]] = {}
        for row in complete:
            by_reciter.setdefault(row["reciter_id"], []).append(row["surah_id"])
        return Response([
            {"slug": r.slug, "name": r.name, "surahs": sorted(by_reciter.get(r.id, []))}
            for r in Reciter.objects.order_by("id")
        ])


class SurahAudioView(ContentView):
    """GET /v1/surahs/{n}/audio?reciter={slug}: the files for one surah.

    `basmala` is the reciter's shared Basmala for surahs that open with it
    (null for 1 and 9). The app stores files by sha256, so the Basmala is
    downloaded once and reused for every surah.
    """

    def get(self, request, number: int):
        surah = _surah_or_404(number)
        slug = request.query_params.get("reciter")
        reciters = Reciter.objects.select_related("basmala")
        reciter = (reciters.filter(slug=slug) if slug else reciters.order_by("id")).first()
        if reciter is None:
            raise Http404
        files = AudioFile.objects.filter(reciter=reciter, surah=surah).select_related("reciter").order_by("ayah")
        basmala = reciter.basmala if surah.has_basmala and reciter.basmala else None
        return Response({
            "surah": surah.number,
            "reciter": {"slug": reciter.slug, "name": reciter.name},
            "basmala": _file_json(request, basmala) if basmala else None,
            "ayahs": [{"ayah": f.ayah, **_file_json(request, f)} for f in files],
        })
