from django.core.exceptions import ValidationError


class ContainsDigitValidator:
    """The app's "A number" password rule."""

    def validate(self, password, user=None):
        if not any(ch.isdigit() for ch in password):
            raise ValidationError("Password must contain a number.", code="password_no_digit")

    def get_help_text(self):
        return "Your password must contain a number."
