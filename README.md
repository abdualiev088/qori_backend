# Qori backend

The server for Qori, the Hifdth app (Flutter, in `../Qori app`). Django + Django REST Framework, Postgres in production and SQLite locally.

**Milestone 1 (this):** accounts (guest, email and password, Apple, Google) and learned-ayah sync.
**Next:** schedule and session log, `/today` stats (goal, streak, sessions behind), surah content and audio. See the app's `docs/BACKEND.md`.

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
- `/admin` shows users, linked Apple/Google accounts and learned ayahs. `/health` returns `{"ok": true}`.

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

## Before going live

- **Apple:** turn on Sign in with Apple for the bundle ID. Put the bundle ID in `APPLE_CLIENT_IDS`.
- **Google:** create the iOS, Android and web OAuth clients. Put all their IDs in `GOOGLE_CLIENT_IDS`.
- **Email:** an SMTP provider, plus a page or deep link for `PASSWORD_RESET_URL`.
- **HSTS:** decide on `SECURE_HSTS_INCLUDE_SUBDOMAINS` / `SECURE_HSTS_PRELOAD` for your domain.
- **Apple account deletion:** `DELETE /v1/me` deletes the data. Apple also asks apps to revoke the Sign in with Apple token, which needs an Apple client secret (`.p8` key). That's not done yet.
