from django.urls import path

from . import views

urlpatterns = [
    path("auth/guest", views.GuestView.as_view()),
    path("auth/email/check", views.EmailCheckView.as_view()),
    path("auth/email/signup", views.SignUpView.as_view()),
    path("auth/email/signin", views.SignInView.as_view()),
    path("auth/social", views.SocialSignInView.as_view()),
    path("auth/refresh", views.RefreshView.as_view()),
    path("auth/signout", views.SignOutView.as_view()),
    path("auth/password/reset", views.PasswordResetView.as_view()),
    path("auth/password/reset/confirm", views.PasswordResetConfirmView.as_view()),
    path("me", views.MeView.as_view()),
]
