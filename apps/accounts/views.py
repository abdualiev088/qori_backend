from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from . import serializers, services
from .authentication import OptionalJWTAuthentication
from .models import User, normalize_email
from .social import verify_id_token


def auth_response(user: User, status_code=status.HTTP_200_OK) -> Response:
    return Response({**services.issue_tokens(user), "user": serializers.UserSerializer(user).data}, status=status_code)


class AuthView(APIView):
    """Base for endpoints used before the user has an account."""

    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class EmailCheckView(AuthView):
    """POST /v1/auth/email/check: whether the email has an account (the email-first screen's first step)."""

    def post(self, request):
        data = serializers.EmailSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        exists = User.objects.filter(email=normalize_email(data.validated_data["email"]), is_active=True).exists()
        return Response({"exists": exists})


class SignUpView(AuthView):
    """POST /v1/auth/email/signup: name, email and password. A guest token in the request becomes this account."""

    def post(self, request):
        data = serializers.SignUpSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.sign_up(**data.validated_data, current_user=request.user)
        return auth_response(user, status.HTTP_201_CREATED)


class SignInView(AuthView):
    """POST /v1/auth/email/signin. A guest token in the request has its progress merged into the account."""

    def post(self, request):
        data = serializers.SignInSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return auth_response(services.sign_in(**data.validated_data, current_user=request.user))


class SocialSignInView(AuthView):
    """POST /v1/auth/social: an Apple or Google ID token from the native SDK."""

    def post(self, request):
        data = serializers.SocialSignInSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        identity = verify_id_token(data.validated_data["provider"], data.validated_data["id_token"])
        user = services.sign_in_with_identity(identity, name=data.validated_data["name"], current_user=request.user)
        return auth_response(user)


class RefreshView(AuthView):
    """POST /v1/auth/refresh: a new access token and a new refresh token; the old refresh token stops working."""

    def post(self, request):
        data = serializers.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            old = RefreshToken(data.validated_data["refresh"])
            user = User.objects.filter(pk=old["user_id"], is_active=True).first()
            if user is None:
                raise TokenError("User not found.")
            old.blacklist()
        except TokenError:
            return Response(
                {"error": {"code": "invalid_refresh_token", "message": "Please sign in again."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response(services.issue_tokens(user))


class SignOutView(AuthView):
    """POST /v1/auth/signout: ends this device's session by revoking its refresh token."""

    def post(self, request):
        data = serializers.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            RefreshToken(data.validated_data["refresh"]).blacklist()
        except TokenError:
            pass  # Already invalid: the device is signed out either way.
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetView(AuthView):
    """POST /v1/auth/password/reset: emails a reset link. Always 204, so it doesn't reveal which emails exist."""

    throttle_scope = "password_reset"

    def post(self, request):
        data = serializers.EmailSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = User.objects.filter(email=normalize_email(data.validated_data["email"]), is_active=True).first()
        if user and user.has_usable_password():
            uid, token = urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)
            if settings.PASSWORD_RESET_URL:
                link = settings.PASSWORD_RESET_URL.format(uid=uid, token=token)
            else:
                # The reset page on this same server (apps/accounts/reset_page.py).
                link = request.build_absolute_uri(f"/reset-password?uid={uid}&token={token}")
            send_mail(
                "Reset your Qori password · Сброс пароля Qori",
                f"Assalamu alaikum,\n\nOpen this link to choose a new password for Qori:\n{link}\n\n"
                "If you didn't ask for this, you can ignore this email.\n\n"
                "---\n\n"
                f"Ассаляму алейкум!\n\nОткройте ссылку, чтобы задать новый пароль для Qori:\n{link}\n\n"
                "Если вы не запрашивали сброс, просто не обращайте внимания на это письмо.",
                None,
                [user.email],
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetConfirmView(AuthView):
    """POST /v1/auth/password/reset/confirm: uid and token from the link, plus the new password."""

    def post(self, request):
        data = serializers.PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            pk = force_str(urlsafe_base64_decode(data.validated_data["uid"]))
            user = User.objects.get(pk=pk, is_active=True)
        except (ValueError, TypeError, OverflowError, DjangoValidationError, User.DoesNotExist):
            user = None
        if user is None or not default_token_generator.check_token(user, data.validated_data["token"]):
            raise ValidationError({"token": ["This reset link is invalid or has expired."]})

        user.set_password(data.validated_data["password"])
        user.save(update_fields=["password"])
        revoke_all_sessions(user)
        return auth_response(user)


class MeView(APIView):
    """GET, PATCH and DELETE /v1/me."""

    def get(self, request):
        return Response(serializers.UserSerializer(request.user).data)

    def patch(self, request):
        data = serializers.UserSerializer(request.user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)

    def delete(self, request):
        """Deletes the account and all its data. The App Store requires in-app account deletion."""
        revoke_all_sessions(request.user)
        request.user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def revoke_all_sessions(user: User) -> None:
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)
