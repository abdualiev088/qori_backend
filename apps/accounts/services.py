"""Sign-up and sign-in flows.

Every flow takes the caller's current guest account, if the request carried
one. Data is never lost on the way from guest to account:

- Signing up, or the first Apple/Google sign-in, turns the guest itself into
  the real account. Same user ID, so all its data simply stays.
- Signing in to an account that already exists moves the guest's progress
  into that account (union) and deletes the guest.
"""

from django.contrib.auth import authenticate
from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import APIException, AuthenticationFailed
from rest_framework_simplejwt.tokens import RefreshToken


from .models import SocialAccount, User, normalize_email
from .social import Identity


class EmailTaken(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "An account with this email already exists."
    default_code = "email_taken"


def issue_tokens(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _guest_or_none(user) -> User | None:
    return user if getattr(user, "is_authenticated", False) and user.is_guest else None


def _adopt_guest(account: User, guest: User | None) -> None:
    """Signing in to an existing account from a leftover guest session (older app
    versions) drops the guest. Its progress is not merged: the account's ayahs win."""
    if guest is None or guest.pk == account.pk:
        return
    guest.delete()


@transaction.atomic
def sign_up(*, name: str, email: str, password: str, current_user=None) -> User:
    email = normalize_email(email)
    if User.objects.filter(email=email).exists():
        raise EmailTaken()

    guest = _guest_or_none(current_user)
    user = guest or User(is_guest=False)
    user.email = email
    user.display_name = name.strip()
    user.is_guest = False
    user.set_password(password)
    user.save()
    return user


@transaction.atomic
def sign_in(*, email: str, password: str, current_user=None) -> User:
    user = authenticate(email=normalize_email(email), password=password)
    if user is None:
        raise AuthenticationFailed("Wrong email or password.", code="invalid_credentials")
    _adopt_guest(user, _guest_or_none(current_user))
    return user


@transaction.atomic
def sign_in_with_identity(identity: Identity, *, name: str = "", current_user=None) -> User:
    guest = _guest_or_none(current_user)
    linked = SocialAccount.objects.select_related("user").filter(
        provider=identity.provider, subject=identity.subject
    ).first()

    if linked:
        user = linked.user
        _adopt_guest(user, guest)
    else:
        verified_email = normalize_email(identity.email) if identity.email and identity.email_verified else None
        # A verified provider email that matches an existing account links to it.
        user = User.objects.filter(email=verified_email).first() if verified_email else None
        if user:
            _adopt_guest(user, guest)
        else:
            user = guest or User()
            user.is_guest = False
            user.email = verified_email
            if not user.password:  # A new User has "", which Django counts as usable.
                user.set_unusable_password()
            user.save()
        SocialAccount.objects.create(
            user=user, provider=identity.provider, subject=identity.subject, email=identity.email or ""
        )

    # Apple sends the user's name only to the app, and only on the very first sign-in.
    if name.strip() and not user.display_name:
        user.display_name = name.strip()
        user.save(update_fields=["display_name"])
    return user
