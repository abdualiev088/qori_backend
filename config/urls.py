from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def health(_request):
    return JsonResponse({"ok": True})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health", health),
    path("v1/", include("apps.accounts.urls")),
    path("v1/", include("apps.progress.urls")),
]
