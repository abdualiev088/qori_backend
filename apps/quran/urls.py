from django.urls import path

from . import views

urlpatterns = [
    path("surahs", views.SurahListView.as_view()),
    path("surahs/<int:number>", views.SurahDetailView.as_view()),
    path("surahs/<int:number>/audio", views.SurahAudioView.as_view()),
    path("recitations", views.RecitationListView.as_view()),
]
