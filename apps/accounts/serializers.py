import zoneinfo

from django.contrib.auth import password_validation
from rest_framework import serializers

from .models import SocialAccount, User


class UserSerializer(serializers.ModelSerializer):
    providers = serializers.SerializerMethodField()
    has_password = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "display_name", "time_zone", "is_guest", "providers", "has_password", "created_at"]
        read_only_fields = ["id", "email", "is_guest", "providers", "has_password", "created_at"]

    def get_providers(self, user) -> list[str]:
        return sorted(user.social_accounts.values_list("provider", flat=True))

    def get_has_password(self, user) -> bool:
        return user.has_usable_password()

    def validate_time_zone(self, value):
        if value not in zoneinfo.available_timezones():
            raise serializers.ValidationError("Unknown time zone. Use an IANA name such as Asia/Tashkent.")
        return value

    def validate_display_name(self, value):
        return value.strip()


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()


class SignUpSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, trim_whitespace=True)
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value


class SignInSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class SocialSignInSerializer(serializers.Serializer):
    provider = serializers.ChoiceField(choices=SocialAccount.Provider.choices)
    id_token = serializers.CharField()
    name = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")


class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value
