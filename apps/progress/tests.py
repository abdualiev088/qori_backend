from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import User

from .models import LearnedAyah, SurahSync
from .services import absorb_progress


class ProgressTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(email="a@b.co", password="secret123")
        self.client.force_authenticate(self.user)

    def put(self, surah, ayahs, updated_at=None):
        body = {"ayahs": ayahs}
        if updated_at:
            body["updated_at"] = updated_at.isoformat()
        return self.client.put(f"/v1/progress/{surah}", body, format="json")

    def test_starts_empty(self):
        self.assertEqual(self.client.get("/v1/progress").data, {})

    def test_put_replaces_a_surah_and_get_matches_the_apps_shape(self):
        self.put(68, [3, 1, 2])
        self.put(1, [7])
        self.assertEqual(self.client.get("/v1/progress").data, {"1": [7], "68": [1, 2, 3]})
        self.put(68, [2])
        self.assertEqual(self.client.get("/v1/progress").data, {"1": [7], "68": [2]})

    def test_empty_list_clears_the_surah(self):
        self.put(68, [1])
        self.put(68, [])
        self.assertEqual(self.client.get("/v1/progress").data, {})

    def test_out_of_range_ayahs_are_dropped_silently(self):
        res = self.put(1, [0, 1, 7, 8, -3])  # Al-Fatiha has 7 ayahs.
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["ayahs"], [1, 7])

    def test_out_of_range_surah_is_404(self):
        self.assertEqual(self.put(115, [1]).status_code, 404)
        self.assertEqual(self.put(0, [1]).status_code, 404)

    def test_kept_ayahs_keep_their_learned_at(self):
        self.put(68, [1])
        first = LearnedAyah.objects.get(surah=68, ayah=1).learned_at
        self.put(68, [1, 2])
        self.assertEqual(LearnedAyah.objects.get(surah=68, ayah=1).learned_at, first)

    def test_older_write_loses_with_409_and_the_servers_set(self):
        now = timezone.now()
        self.put(68, [1, 2], updated_at=now)
        res = self.put(68, [9], updated_at=now - timedelta(minutes=5))
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "stale_write")
        self.assertEqual(res.data["ayahs"], [1, 2])
        self.assertEqual(self.put(68, [9], updated_at=now + timedelta(minutes=1)).data["ayahs"], [9])

    def test_merge_is_a_union_and_ignores_junk(self):
        self.put(68, [1, 2])
        res = self.client.post("/v1/progress/merge", {"68": [2, 3], "1": [1], "abc": [1], "200": [1], "2": "x"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, {"1": [1], "68": [1, 2, 3]})

    def test_merge_does_not_move_the_last_write_clock(self):
        then = timezone.now() - timedelta(hours=1)
        self.put(68, [1], updated_at=then)
        self.client.post("/v1/progress/merge", {"68": [2]}, format="json")
        self.assertEqual(SurahSync.objects.get(user=self.user, surah=68).updated_at, then)

    def test_users_cannot_see_each_others_progress(self):
        self.put(68, [1])
        self.client.force_authenticate(User.objects.create_user(email="c@d.co", password="secret123"))
        self.assertEqual(self.client.get("/v1/progress").data, {})

    def test_requires_auth(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/v1/progress").status_code, 401)

    def test_guest_accounts_cannot_read_or_change_progress(self):
        self.client.force_authenticate(User.objects.create_guest())
        self.assertEqual(self.client.get("/v1/progress").status_code, 403)
        res = self.client.put("/v1/progress/68", {"ayahs": [1]}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "account_required")
        self.assertEqual(self.client.post("/v1/progress/merge", {"68": [1]}, format="json").status_code, 403)


class AbsorbTests(APITestCase):
    def test_union_keeps_the_earliest_learned_at_and_latest_sync(self):
        a, b = User.objects.create_guest(), User.objects.create_guest()
        early, late = timezone.now() - timedelta(days=2), timezone.now()
        LearnedAyah.objects.create(user=a, surah=68, ayah=1, learned_at=late)
        LearnedAyah.objects.create(user=b, surah=68, ayah=1, learned_at=early)
        LearnedAyah.objects.create(user=b, surah=68, ayah=2, learned_at=late)
        SurahSync.objects.create(user=a, surah=68, updated_at=early)
        SurahSync.objects.create(user=b, surah=68, updated_at=late)

        absorb_progress(a, b)

        rows = {r.ayah: r.learned_at for r in LearnedAyah.objects.filter(user=a)}
        self.assertEqual(rows, {1: early, 2: late})
        self.assertEqual(SurahSync.objects.get(user=a, surah=68).updated_at, late)
