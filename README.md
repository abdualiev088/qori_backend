# Qori backend

The server for Qori, the Hifdth app (Flutter, in `../Qori app`). Django + Django REST Framework, Postgres in production and SQLite locally.

**Milestone 1 (this):** accounts (guest, email and password, Apple, Google) and learned-ayah sync.
**Milestone 2:** Quran content (114 surahs, ayah text) and recitation audio, downloaded by the app per ayah and kept on the device.
**Next:** schedule and session log, `/today` stats (goal, streak, sessions behind). See the app's `docs/BACKEND.md`.

The API contract is in [docs/api.md](docs/api.md).

## Run it locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env            # DJANGO_DEBUG=1 is enough to start
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser   # for /admin
.venv/bin/python manage.py runserver 0.0.0.0:8000
```

- The iOS Simulator reaches it at `http://localhost:8000`, and the Android emulator at `http://10.0.2.2:8000`.
- Password reset emails print to the terminal.
- `/admin` shows users, linked Apple/Google accounts, learned ayahs, surahs, ayahs, reciters and audio files. `/health` returns `{"ok": true}`.

### Quran text and audio

`migrate` creates the 114 surahs. Then load the text, and import audio one surah at a time:

```bash
.venv/bin/python manage.py load_quran_text "../Qori app/assets/quran/quran.json"
.venv/bin/python manage.py import_surah_audio "/path/to/01. Al-Fatihah" --reciter alijon-qori --reciter-name "Alijon Qori"
```

- A surah folder holds one MP3 per ayah and a `report.json` that maps each ayah to its file: `{"surah": 1, "ayahs": [{"ayah": 1, "file": "01. ….mp3"}]}`.
- Importing again skips files that haven't changed and replaces the ones that have.
- Importing Al-Fatihah also makes its ayah 1 the reciter's shared Basmala, which plays before surahs 2–114 except 9.
- A surah shows up in `/v1/recitations` once all its ayahs are imported.
- Locally, files go to `media/` and Django serves them. `media/` isn't in git.

## Tests

```bash
.venv/bin/python manage.py test
```

## Layout

```
config/            settings (all from env vars), URLs, the uniform error format
apps/accounts/     User (UUID id, optional email, guest flag), SocialAccount (Apple/Google sub)
  services.py      sign-up / sign-in flows and guest carry-over
  social.py        Apple and Google ID token verification (JWKS)
apps/progress/     LearnedAyah (one row per ayah), SurahSync (last-write clock per surah)
  services.py      replace (last write wins), merge (union), absorb (guest → account)
  surahs.py        ayah counts, mirrors lib/data/surahs.dart
apps/quran/        Surah, Ayah (text), Reciter (with its shared Basmala), AudioFile (one per ayah)
  views.py         public, cacheable content endpoints
  management/      load_quran_text, import_surah_audio
```

## How it works

- **Tokens:** JWTs from `djangorestframework-simplejwt`. An access token lasts 60 minutes. A refresh token lasts 90 days and rotates on every use. The old one is blacklisted, so a stolen refresh token stops working once the real app refreshes.
- **Guests:** the app calls `POST /v1/auth/guest` on first launch. Signing up from a guest keeps the same user ID. Signing in to an existing account merges the guest's progress into it.
- **Apple/Google:** the app uses the native SDKs and sends the ID token. The server checks the signature against the provider's keys, plus the issuer, the audience (`APPLE_CLIENT_IDS` / `GOOGLE_CLIENT_IDS`) and the expiry. A verified provider email that matches an existing account links to it.
- **Progress rules from the app:** surahs 1–114, out-of-range ayahs dropped silently, no "learned" flag.

## Deploying

Any host that runs a Python web app with Postgres works (Railway, Render, Fly.io, a VPS). Set the variables in `.env.example`, with `DJANGO_DEBUG` off, a real `DJANGO_SECRET_KEY`, `DATABASE_URL`, and SMTP for email. Then:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn config.wsgi --bind 0.0.0.0:$PORT
```

### Free: Render + Neon

- **Render** runs the app (`render.yaml`, `build.sh`). Every push to `main` builds, migrates and deploys it. The free plan sleeps after 15 minutes without requests, so the first request after that takes about a minute. To avoid that, the Cloudflare Worker `qori-keep-awake` (account appsforteammates, source in `keep-awake/worker.js`) pings `/health` every 10 minutes from a Cron Trigger; one always-on service fits in the free 750 hours a month. Opening https://qori-keep-awake.appsforteammates.workers.dev runs one ping by hand. The GitHub Actions workflow `.github/workflows/keep-awake.yml` does the same as a backup, but GitHub skips most scheduled runs (3 a day instead of 144) and turns them off after 60 days without commits.
- **Neon** is the free Postgres. Paste its connection string into `DATABASE_URL` on Render.
- **Cloudflare R2** holds the audio, via the `AWS_*` variables.
- Import audio from your Mac against the live database and bucket: run `import_surah_audio` with `DATABASE_URL` and the `AWS_*` variables set.

### Audio at scale

Audio is most of the traffic, so it never goes through Django in production:

- Set `AWS_STORAGE_BUCKET_NAME` (plus `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`) and imports go to that bucket instead of `media/`. Cloudflare R2 works the same way with `AWS_S3_ENDPOINT_URL`, and it charges nothing for downloads.
- Put a CDN in front of the bucket and set `AWS_S3_CUSTOM_DOMAIN` to it. Manifests then hand out CDN URLs, and files are uploaded with `Cache-Control: public, max-age=31536000, immutable`. Their names include their checksum, so that's safe.
- The content endpoints are public and cacheable, so the same CDN can cache `/v1/surahs*` and `/v1/recitations` in front of the API.
- Each phone downloads a file once and keeps it, so a user's audio traffic stops once they've listened to a surah.

What the API servers handle is then mostly sign-in and progress sync: small JSON requests.

## Before going live

- **Apple:** turn on Sign in with Apple for the bundle ID. Put the bundle ID in `APPLE_CLIENT_IDS`.
- **Google:** create the iOS, Android and web OAuth clients. Put all their IDs in `GOOGLE_CLIENT_IDS`.
- **Email:** Brevo's HTTP API (`EMAIL_BACKEND=apps.accounts.email.BrevoEmailBackend`, `BREVO_API_KEY`, a verified sender in `DEFAULT_FROM_EMAIL`); Render's free plan blocks SMTP. Reset links open the server's own `/reset-password` page.
- **HSTS:** decide on `SECURE_HSTS_INCLUDE_SUBDOMAINS` / `SECURE_HSTS_PRELOAD` for your domain.
- **Audio rights:** confirm the licence for the recitation and for the translation text (Sahih International, via the app's `quran.json`).
- **Audio size:** the Al-Fatihah files are 320 kbps stereo (about 300 KB per ayah). 64–96 kbps mono sounds the same for recitation and is 3–5× smaller, which cuts download time and CDN cost by the same factor.
- **Apple account deletion:** `DELETE /v1/me` deletes the data. Apple also asks apps to revoke the Sign in with Apple token, which needs an Apple client secret (`.p8` key). That's not done yet.
