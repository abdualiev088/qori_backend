from django.http import Http404
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .surahs import is_valid_surah


class IsAccount(BasePermission):
    """Quran progress belongs to a signed-in account. Guest accounts (from older app
    versions) and anonymous requests can't read or change it."""

    code = "account_required"
    message = "Sign in to save your Quran progress."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and not user.is_guest)


class ProgressView(APIView):
    """GET /v1/progress: {"68": [1, 2, 3], ...}, the same shape as the app's hifdth.learned.v1."""

    permission_classes = [IsAccount]

    def get(self, request):
        return Response(services.get_progress(request.user))


class SurahProgressSerializer(serializers.Serializer):
    ayahs = serializers.ListField(child=serializers.IntegerField(), allow_empty=True, max_length=300)
    updated_at = serializers.DateTimeField(required=False)


class SurahProgressView(APIView):
    """PUT /v1/progress/{surah}: replaces that surah's learned set (mirrors LearnedStore.commit).

    Last write wins by the client's `updated_at`. If the server already has a
    newer write, nothing changes and the response is 409 with the server's set.
    """

    permission_classes = [IsAccount]

    def put(self, request, surah: int):
        if not is_valid_surah(surah):
            raise Http404
        data = SurahProgressSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = services.replace_surah(
            request.user, surah, data.validated_data["ayahs"], data.validated_data.get("updated_at")
        )
        body = {"surah": surah, "ayahs": result.ayahs, "updated_at": result.updated_at}
        if not result.applied:
            body["error"] = {"code": "stale_write", "message": "The server has a newer version of this surah."}
            return Response(body, status=status.HTTP_409_CONFLICT)
        return Response(body)


class ProgressMergeView(APIView):
    """POST /v1/progress/merge: body is the device's hifdth.learned.v1 map. Adds it to the server's (union).

    Call it once on first sign-in. Returns the merged progress for the device to save.
    """

    permission_classes = [IsAccount]

    def post(self, request):
        if not isinstance(request.data, dict):
            raise ValidationError({"non_field_errors": ['Send an object like {"68": [1, 2, 3]}.']})
        progress: dict[int, list[int]] = {}
        for key, ayahs in request.data.items():
            try:
                surah = int(key)
            except (TypeError, ValueError):
                continue  # Dropped silently, like the app does.
            if isinstance(ayahs, list):
                progress[surah] = ayahs
        return Response(services.merge_progress(request.user, progress))
