from django.urls import path

from . import views

urlpatterns = [
    path("progress", views.ProgressView.as_view()),
    path("progress/merge", views.ProgressMergeView.as_view()),
    path("progress/<int:surah>", views.SurahProgressView.as_view()),
]
