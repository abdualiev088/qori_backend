from django.conf import settings
from django.contrib import admin
from django.http import Http404, JsonResponse
from django.urls import include, path, re_path
from django.views.static import serve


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
    path("v1/", include("apps.accounts.urls")),
    path("v1/", include("apps.progress.urls")),
    path("v1/", include("apps.quran.urls")),
    re_path(r"^media/(?P<path>.*)$", media),
]
