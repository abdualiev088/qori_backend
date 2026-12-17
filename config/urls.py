from django.conf import settings
from django.contrib import admin
from django.http import Http404, JsonResponse
from django.urls import include, path, re_path
from django.views.static import serve

from apps.accounts.reset_page import reset_password_page


def health(_request):
    return JsonResponse({"ok": True})


def media(request, path):
    """Local development only (SERVE_MEDIA). In production the CDN serves media."""
    if not settings.SERVE_MEDIA:
        raise Http404
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health", health),
    # The page the password reset email links to (outside /v1: it is HTML, not API).
    path("reset-password", reset_password_page),
    path("v1/", include("apps.accounts.urls")),
    path("v1/", include("apps.progress.urls")),
    path("v1/", include("apps.quran.urls")),
    re_path(r"^media/(?P<path>.*)$", media),
]
