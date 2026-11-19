"""Checks Apple and Google ID tokens sent by the app.

The app signs in with the native Apple/Google SDK and sends the resulting ID
token. We check its signature against the provider's published keys, its
issuer, its audience (our client IDs) and its expiry, and read the stable
user ID (`sub`) and email from it.
"""

from dataclasses import dataclass

import jwt
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed


@dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    email: str | None
    email_verified: bool


@dataclass(frozen=True)
class _Provider:
    issuers: tuple[str, ...]
    jwks_url: str
    audience_setting: str


_PROVIDERS = {
    "apple": _Provider(("https://appleid.apple.com",), "https://appleid.apple.com/auth/keys", "APPLE_CLIENT_IDS"),
    "google": _Provider(
        ("https://accounts.google.com", "accounts.google.com"),
        "https://www.googleapis.com/oauth2/v3/certs",
        "GOOGLE_CLIENT_IDS",
    ),
}

# PyJWKClient caches the provider's keys between requests.
_jwk_clients: dict[str, jwt.PyJWKClient] = {}


def _jwk_client(url: str) -> jwt.PyJWKClient:
    if url not in _jwk_clients:
        _jwk_clients[url] = jwt.PyJWKClient(url, cache_keys=True, lifespan=60 * 60)
    return _jwk_clients[url]


def verify_id_token(provider: str, id_token: str) -> Identity:
    config = _PROVIDERS[provider]
    audiences = getattr(settings, config.audience_setting)
    if not audiences:
        raise AuthenticationFailed(f"Sign in with {provider.title()} is not configured.", code="provider_not_configured")

    try:
        signing_key = _jwk_client(config.jwks_url).get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=audiences,
            issuer=config.issuers,
            options={"require": ["sub", "iss", "aud", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationFailed("The sign-in token is invalid or expired.", code="invalid_id_token") from exc

    # Apple sends email_verified as the string "true".
    verified = str(claims.get("email_verified", "false")).lower() == "true"
    return Identity(provider=provider, subject=claims["sub"], email=claims.get("email"), email_verified=verified)
