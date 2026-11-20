import json
import shutil
import tempfile
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import AudioFile, Ayah, Reciter, Surah



def tiny_mp3() -> bytes:
    """One silent MPEG-1 Layer III frame (128 kbps, 44.1 kHz), enough for mutagen to read."""
    header = bytes([0xFF, 0xFB, 0x90, 0x00])
    return (header + bytes(413)) * 4


class ContentTestCase(APITestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)

    def make_folder(self, surah: int, ayahs: dict[int, bytes]) -> Path:
        folder = Path(tempfile.mkdtemp(dir=self.media))
        entries = []
        for n, data in ayahs.items():
            name = f"{n:02d}. ayah.mp3"
            (folder / name).write_bytes(data)
            entries.append({"ayah": n, "file": name})
        (folder / "report.json").write_text(json.dumps({"surah": surah, "ayahs": entries}))
        return folder

    def import_folder(self, folder: Path, **opts):
        call_command("import_surah_audio", str(folder), reciter="alijon-qori", reciter_name="Alijon Qori",
                     stdout=open("/dev/null", "w"), **opts)


class SurahTests(ContentTestCase):
    def test_all_114_surahs_are_seeded(self):
        res = self.client.get("/v1/surahs")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 114)
        self.assertEqual(res.data[0], {
            "number": 1, "name": "Al-Fatihah", "name_ar": Surah.objects.get(number=1).name_ar,
            "ayah_count": 7, "has_basmala": False,
        })
        self.assertFalse(res.data[8]["has_basmala"])  # At-Tawbah
        self.assertTrue(res.data[67]["has_basmala"])
        self.assertEqual(sum(s["ayah_count"] for s in res.data), 6236)

    def test_lists_are_public_and_cacheable_with_an_etag(self):
        res = self.client.get("/v1/surahs")
        self.assertIn("public", res["Cache-Control"])
        self.assertIn("max-age=", res["Cache-Control"])
        again = self.client.get("/v1/surahs", HTTP_IF_NONE_MATCH=res["ETag"])
        self.assertEqual(again.status_code, 304)

    def test_a_bearer_token_is_ignored_not_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired-or-garbage")
        self.assertEqual(self.client.get("/v1/surahs").status_code, 200)

    def test_surah_detail_has_its_text(self):
        Ayah.objects.create(surah_id=112, number=1, text_ar="قُلْ هُوَ ٱللَّهُ أَحَدٌ", translation_en="Say, He is Allah, One")
        res = self.client.get("/v1/surahs/112")
        self.assertEqual(res.data["ayahs"], [
            {"number": 1, "text_ar": "قُلْ هُوَ ٱللَّهُ أَحَدٌ", "translation_en": "Say, He is Allah, One"},
        ])

    def test_unknown_surah_is_404(self):
        self.assertEqual(self.client.get("/v1/surahs/115").status_code, 404)
        self.assertEqual(self.client.get("/v1/surahs/0/audio").status_code, 404)


class AudioTests(ContentTestCase):
    def test_import_stores_checksummed_files_and_sets_the_basmala(self):
        folder = self.make_folder(1, {n: tiny_mp3() + bytes([n]) for n in range(1, 8)})
        self.import_folder(folder)

        reciter = Reciter.objects.get(slug="alijon-qori")
        self.assertEqual(reciter.files.count(), 7)
        self.assertEqual(reciter.basmala, AudioFile.objects.get(surah=1, ayah=1))
        f = AudioFile.objects.get(surah=1, ayah=2)
        self.assertRegex(f.file.name, rf"^audio/alijon-qori/001002\.{f.sha256[:12]}\.mp3$")
        self.assertGreater(f.duration_ms, 0)
        self.assertEqual(f.size, len(tiny_mp3()) + 1)

    def test_import_again_skips_unchanged_and_replaces_changed(self):
        folder = self.make_folder(112, {n: tiny_mp3() + bytes([n]) for n in range(1, 5)})
        self.import_folder(folder)
        old = AudioFile.objects.get(surah=112, ayah=2)
        old_name = old.file.name

        self.import_folder(folder)
        self.assertEqual(AudioFile.objects.get(surah=112, ayah=2).file.name, old_name)

        (folder / "02. ayah.mp3").write_bytes(tiny_mp3() + b"new")
        self.import_folder(folder)
        new = AudioFile.objects.get(surah=112, ayah=2)
        self.assertNotEqual(new.file.name, old_name)
        self.assertFalse(old.file.storage.exists(old_name))
        self.assertEqual(AudioFile.objects.filter(surah=112).count(), 4)

    def test_import_rejects_ayahs_the_surah_does_not_have(self):
        folder = self.make_folder(112, {5: tiny_mp3()})  # Al-Ikhlas has 4
        with self.assertRaises(CommandError):
            self.import_folder(folder)

    def test_recitations_list_only_complete_surahs(self):
        self.import_folder(self.make_folder(1, {n: tiny_mp3() + bytes([n]) for n in range(1, 8)}))
        self.import_folder(self.make_folder(112, {1: tiny_mp3() + b"x"}))  # 1 of 4
        res = self.client.get("/v1/recitations")
        self.assertEqual(res.data, [{"slug": "alijon-qori", "name": "Alijon Qori", "surahs": [1]}])

    def test_manifest_has_urls_checksums_and_the_shared_basmala(self):
        self.import_folder(self.make_folder(1, {n: tiny_mp3() + bytes([n]) for n in range(1, 8)}))
        self.import_folder(self.make_folder(112, {n: tiny_mp3() + bytes([10 + n]) for n in range(1, 5)}))

        fatiha = self.client.get("/v1/surahs/1/audio").data
        self.assertIsNone(fatiha["basmala"])  # Al-Fatihah's Basmala is its ayah 1
        self.assertEqual([a["ayah"] for a in fatiha["ayahs"]], list(range(1, 8)))
        first = fatiha["ayahs"][0]
        self.assertTrue(first["url"].startswith("http://testserver/media/audio/alijon-qori/001001."))
        self.assertEqual(set(first), {"ayah", "url", "size", "sha256", "duration_ms"})

        ikhlas = self.client.get("/v1/surahs/112/audio?reciter=alijon-qori").data
        self.assertEqual(ikhlas["basmala"]["sha256"], first["sha256"])  # the same file, reused
        self.assertEqual(ikhlas["reciter"], {"slug": "alijon-qori", "name": "Alijon Qori"})

    def test_no_basmala_for_at_tawbah(self):
        self.import_folder(self.make_folder(1, {n: tiny_mp3() + bytes([n]) for n in range(1, 8)}))
        self.assertIsNone(self.client.get("/v1/surahs/9/audio").data["basmala"])

    def test_unknown_reciter_is_404(self):
        self.assertEqual(self.client.get("/v1/surahs/1/audio?reciter=nobody").status_code, 404)

    def test_media_is_served_locally(self):
        self.import_folder(self.make_folder(112, {n: tiny_mp3() + bytes([n]) for n in range(1, 5)}))
        url = self.client.get("/v1/surahs/112/audio").data["ayahs"][0]["url"]
        with override_settings(SERVE_MEDIA=True):
            res = self.client.get(url.replace("http://testserver", ""))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(b"".join(res.streaming_content), AudioFile.objects.get(surah=112, ayah=1).file.read())
