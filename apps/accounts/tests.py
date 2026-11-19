import time
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.progress.models import LearnedAyah

from .models import SocialAccount, User
from .social import Identity, verify_id_token


class ApiTest(APITestCase):
    def setUp(self):
        cache.clear()  # Throttle counters live in the cache.

    def guest(self):
        res = self.client.post("/v1/auth/guest")
        self.assertEqual(res.status_code, 201)
        return res.data

    def bearer(self, access):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def anonymous(self):
        self.client.credentials()


class GuestTests(ApiTest):
    def test_guest_gets_tokens_and_can_use_me(self):
        guest = self.guest()
        self.assertTrue(guest["user"]["is_guest"])
        self.assertIsNone(guest["user"]["email"])
        self.bearer(guest["access"])
        self.assertEqual(self.client.get("/v1/me").data["id"], guest["user"]["id"])

    def test_me_requires_a_token(self):
        res = self.client.get("/v1/me")
        self.assertEqual(res.status_code, 401)
        self.assertIn("code", res.data["error"])


class EmailFlowTests(ApiTest):
    def test_check_reports_unknown_then_known_email(self):
        self.assertFalse(self.client.post("/v1/auth/email/check", {"email": "a@b.co"}).data["exists"])
        User.objects.create_user("A@b.co", "secret123")
        self.assertTrue(self.client.post("/v1/auth/email/check", {"email": " a@B.CO "}).data["exists"])

    def test_check_rejects_a_malformed_email(self):
        res = self.client.post("/v1/auth/email/check", {"email": "nope"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("email", res.data["error"]["fields"])

    def test_signup_then_signin(self):
        res = self.client.post("/v1/auth/email/signup", {"name": "Aziz", "email": "Aziz@Example.com", "password": "secret123"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["user"]["email"], "aziz@example.com")
        self.assertEqual(res.data["user"]["display_name"], "Aziz")
        self.assertFalse(res.data["user"]["is_guest"])

        res = self.client.post("/v1/auth/email/signin", {"email": "aziz@example.com", "password": "secret123"})
        self.assertEqual(res.status_code, 200)
        self.assertIn("access", res.data)

    def test_signup_enforces_the_apps_password_rules(self):
        res = self.client.post("/v1/auth/email/signup", {"name": "A", "email": "a@b.co", "password": "short1"})
        self.assertEqual(res.status_code, 400)
        res = self.client.post("/v1/auth/email/signup", {"name": "A", "email": "a@b.co", "password": "nonumbers"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("password", res.data["error"]["fields"])

    def test_signup_with_a_taken_email_is_409(self):
        User.objects.create_user("a@b.co", "secret123")
        res = self.client.post("/v1/auth/email/signup", {"name": "A", "email": "A@b.co", "password": "secret123"})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "email_taken")

    def test_wrong_password_is_401(self):
        User.objects.create_user("a@b.co", "secret123")
        res = self.client.post("/v1/auth/email/signin", {"email": "a@b.co", "password": "wrong1234"})
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.data["error"]["code"], "invalid_credentials")

    def test_signup_from_guest_keeps_the_same_user_and_data(self):
        guest = self.guest()
        self.bearer(guest["access"])
        self.client.put("/v1/progress/68", {"ayahs": [1, 2, 3]}, format="json")

        res = self.client.post("/v1/auth/email/signup", {"name": "A", "email": "a@b.co", "password": "secret123"})
        self.assertEqual(res.data["user"]["id"], guest["user"]["id"])
        self.bearer(res.data["access"])
        self.assertEqual(self.client.get("/v1/progress").data, {"68": [1, 2, 3]})

    def test_signin_from_guest_merges_progress_and_deletes_guest(self):
        account = User.objects.create_user("a@b.co", "secret123")
        LearnedAyah.objects.create(user=account, surah=68, ayah=5)

        guest = self.guest()
        self.bearer(guest["access"])
        self.client.put("/v1/progress/68", {"ayahs": [1, 5]}, format="json")
        self.client.put("/v1/progress/1", {"ayahs": [1]}, format="json")

        res = self.client.post("/v1/auth/email/signin", {"email": "a@b.co", "password": "secret123"})
        self.assertEqual(res.data["user"]["id"], str(account.id))
        self.assertFalse(User.objects.filter(pk=guest["user"]["id"]).exists())
        self.bearer(res.data["access"])
        self.assertEqual(self.client.get("/v1/progress").data, {"1": [1], "68": [1, 5]})

    def test_an_expired_guest_token_does_not_block_signin(self):
        User.objects.create_user("a@b.co", "secret123")
        self.bearer("not-a-real-token")
        res = self.client.post("/v1/auth/email/signin", {"email": "a@b.co", "password": "secret123"})
        self.assertEqual(res.status_code, 200)


class TokenTests(ApiTest):
    def test_refresh_rotates_and_the_old_token_stops_working(self):
        tokens = self.guest()
        res = self.client.post("/v1/auth/refresh", {"refresh": tokens["refresh"]})
        self.assertEqual(res.status_code, 200)
        self.assertNotEqual(res.data["refresh"], tokens["refresh"])
        res = self.client.post("/v1/auth/refresh", {"refresh": tokens["refresh"]})
        self.assertEqual(res.status_code, 401)

    def test_signout_revokes_the_refresh_token(self):
        tokens = self.guest()
        self.assertEqual(self.client.post("/v1/auth/signout", {"refresh": tokens["refresh"]}).status_code, 204)
        self.assertEqual(self.client.post("/v1/auth/refresh", {"refresh": tokens["refresh"]}).status_code, 401)


class PasswordResetTests(ApiTest):
    def test_reset_emails_a_link_that_sets_a_new_password(self):
        User.objects.create_user("a@b.co", "secret123")
        self.assertEqual(self.client.post("/v1/auth/password/reset", {"email": "a@b.co"}).status_code, 204)
        self.assertEqual(len(mail.outbox), 1)
        link = mail.outbox[0].body.split("reset-password?")[1].split()[0]
        params = dict(part.split("=", 1) for part in link.split("&"))

        res = self.client.post("/v1/auth/password/reset/confirm", {**params, "password": "newpass99"})
        self.assertEqual(res.status_code, 200)
        res = self.client.post("/v1/auth/email/signin", {"email": "a@b.co", "password": "newpass99"})
        self.assertEqual(res.status_code, 200)

    def test_reset_for_an_unknown_email_still_says_204_and_sends_nothing(self):
        self.assertEqual(self.client.post("/v1/auth/password/reset", {"email": "x@y.co"}).status_code, 204)
        self.assertEqual(len(mail.outbox), 0)

    def test_a_bad_token_is_rejected(self):
        res = self.client.post("/v1/auth/password/reset/confirm", {"uid": "zzz", "token": "x", "password": "newpass99"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("token", res.data["error"]["fields"])


class MeTests(ApiTest):
    def test_patch_name_and_time_zone(self):
        self.bearer(self.guest()["access"])
        res = self.client.patch("/v1/me", {"display_name": " Aziz ", "time_zone": "Asia/Tashkent"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.data["display_name"], res.data["time_zone"]), ("Aziz", "Asia/Tashkent"))

    def test_patch_rejects_an_unknown_time_zone_and_read_only_fields(self):
        self.bearer(self.guest()["access"])
        self.assertEqual(self.client.patch("/v1/me", {"time_zone": "Mars/Base"}, format="json").status_code, 400)
        res = self.client.patch("/v1/me", {"is_guest": False, "email": "x@y.co"}, format="json")
        self.assertTrue(res.data["is_guest"])
        self.assertIsNone(res.data["email"])

    def test_delete_removes_the_account_and_its_tokens(self):
        tokens = self.guest()
        self.bearer(tokens["access"])
        self.client.put("/v1/progress/68", {"ayahs": [1]}, format="json")
        self.assertEqual(self.client.delete("/v1/me").status_code, 204)
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(LearnedAyah.objects.count(), 0)
        self.assertEqual(self.client.get("/v1/me").status_code, 401)
        self.anonymous()
        self.assertEqual(self.client.post("/v1/auth/refresh", {"refresh": tokens["refresh"]}).status_code, 401)


def identity(sub="apple-sub-1", email="a@privaterelay.appleid.com", verified=True, provider="apple"):
    return Identity(provider=provider, subject=sub, email=email, email_verified=verified)


@mock.patch("apps.accounts.views.verify_id_token")
class SocialSignInTests(ApiTest):
    def social(self, **body):
        return self.client.post("/v1/auth/social", {"provider": "apple", "id_token": "tok", **body})

    def test_first_apple_signin_creates_an_account_with_the_given_name(self, verify):
        verify.return_value = identity()
        res = self.social(name="Aziz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["user"]["providers"], ["apple"])
        self.assertEqual(res.data["user"]["display_name"], "Aziz")
        self.assertFalse(res.data["user"]["has_password"])

    def test_signing_in_again_returns_the_same_user(self, verify):
        verify.return_value = identity()
        first = self.social().data["user"]["id"]
        verify.return_value = identity(email=None)  # Apple omits the email after the first time.
        self.assertEqual(self.social().data["user"]["id"], first)
        self.assertEqual(User.objects.count(), 1)

    def test_from_guest_upgrades_the_guest(self, verify):
        verify.return_value = identity()
        guest = self.guest()
        self.bearer(guest["access"])
        res = self.social()
        self.assertEqual(res.data["user"]["id"], guest["user"]["id"])
        self.assertFalse(res.data["user"]["is_guest"])

    def test_verified_google_email_links_to_the_existing_email_account(self, verify):
        account = User.objects.create_user("a@gmail.com", "secret123")
        verify.return_value = identity(provider="google", sub="g-1", email="A@gmail.com")
        res = self.client.post("/v1/auth/social", {"provider": "google", "id_token": "tok"})
        self.assertEqual(res.data["user"]["id"], str(account.id))
        self.assertEqual(res.data["user"]["providers"], ["google"])

    def test_unverified_email_does_not_link(self, verify):
        User.objects.create_user("a@gmail.com", "secret123")
        verify.return_value = identity(provider="google", sub="g-1", email="a@gmail.com", verified=False)
        res = self.client.post("/v1/auth/social", {"provider": "google", "id_token": "tok"})
        self.assertIsNone(res.data["user"]["email"])
        self.assertEqual(User.objects.count(), 2)

    def test_unknown_provider_is_400(self, verify):
        self.assertEqual(self.social(provider="facebook").status_code, 400)


class VerifyIdTokenTests(ApiTest):
    """Signs real tokens with a throwaway RSA key and checks verify_id_token against it."""

    def setUp(self):
        super().setUp()
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        signing_key = mock.Mock(key=self.key.public_key())
        client = mock.Mock(get_signing_key_from_jwt=mock.Mock(return_value=signing_key))
        patcher = mock.patch("apps.accounts.social._jwk_client", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def token(self, **claims):
        base = {"iss": "https://appleid.apple.com", "aud": "com.qori.app", "sub": "s1", "exp": int(time.time()) + 600}
        return jwt.encode({**base, **claims}, self.key, algorithm="RS256")

    @override_settings(APPLE_CLIENT_IDS=["com.qori.app"])
    def test_a_valid_token(self):
        result = verify_id_token("apple", self.token(email="a@b.co", email_verified="true"))
        self.assertEqual(result, Identity("apple", "s1", "a@b.co", True))

    @override_settings(APPLE_CLIENT_IDS=["com.qori.app"])
    def test_wrong_audience_issuer_or_expiry_fails(self):
        from rest_framework.exceptions import AuthenticationFailed

        for bad in [{"aud": "com.other"}, {"iss": "https://evil.example"}, {"exp": int(time.time()) - 10}]:
            with self.subTest(bad=bad), self.assertRaises(AuthenticationFailed):
                verify_id_token("apple", self.token(**bad))

    @override_settings(APPLE_CLIENT_IDS=[])
    def test_unconfigured_provider_fails(self):
        from rest_framework.exceptions import AuthenticationFailed

        with self.assertRaises(AuthenticationFailed):
            verify_id_token("apple", self.token())

    def test_social_account_is_unique_per_provider_subject(self):
        from django.db import IntegrityError

        user = User.objects.create_guest()
        SocialAccount.objects.create(user=user, provider="apple", subject="s1")
        with self.assertRaises(IntegrityError):
            SocialAccount.objects.create(user=user, provider="apple", subject="s1")
