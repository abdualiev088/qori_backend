# Qori API v1

The contract between the Flutter app and this server. JSON over HTTPS. All paths start with `/v1`.

## Conventions

- **Auth:** `Authorization: Bearer <access>` on every call except the `auth/*` endpoints. An access token lasts 60 minutes. On a `401`, call `auth/refresh` and retry once.
- **Times** are ISO 8601 with a time zone, for example `2026-11-19T10:00:00Z`.
- **Errors** always have this shape. `fields` appears only on `400` validation errors, keyed by request field, so the app can show each message next to its field:

  ```json
  {"error": {"code": "invalid", "message": "Enter a valid email address.", "fields": {"email": ["Enter a valid email address."]}}}
  ```

## Auth

Sign-in endpoints return the same body:

```json
{
  "access": "<jwt>",
  "refresh": "<jwt>",
  "user": {
    "id": "6f1c…", "email": "aziz@example.com", "display_name": "Aziz",
    "time_zone": "UTC", "is_guest": false, "providers": ["apple"],
    "has_password": true, "created_at": "2026-11-19T10:00:00Z"
  }
}
```

**No guest accounts.** Quran progress belongs to a signed-in account; the app works signed out but can't change progress. Older app versions may still hold a guest session:
- **Sign up**, or a **first** Apple/Google sign-in, with a guest's bearer token turns that guest into the account (same `id`).
- **Sign in** to an existing account with a guest's token deletes the guest without merging its progress: the account's ayahs win.

An expired or invalid guest token is ignored and never blocks sign-in.

| Method and path | Body | Response |
| --- | --- | --- |
| `POST /auth/email/check` | `{email}` | `{exists: bool}`. Step 1 of the email-first screen. |
| `POST /auth/email/signup` | `{name, email, password}` | `201` + tokens. `409 email_taken`. The password needs 8+ characters and a number (same rules as the app). |
| `POST /auth/email/signin` | `{email, password}` | tokens. `401 invalid_credentials`. |
| `POST /auth/social` | `{provider: "apple"\|"google", id_token, name?}` | tokens. `401 invalid_id_token` / `provider_not_configured`. Send `name` from Apple's credential: Apple gives it to the app only on the first sign-in. |
| `POST /auth/refresh` | `{refresh}` | `{access, refresh}`. The old refresh token stops working, so save the new one. `401 invalid_refresh_token` means: sign in again. |
| `POST /auth/signout` | `{refresh}` | `204`. Revokes this device's refresh token. |
| `POST /auth/password/reset` | `{email}` | Always `204` (doesn't reveal whether the email exists). Emails a link to the server's `/reset-password` page (or to `PASSWORD_RESET_URL` when set), where a browser sets the new password. |
| `POST /auth/password/reset/confirm` | `{uid, token, password}` | tokens, and every other session is signed out. `400` with `fields.token` for a bad or expired link. |

Throttled per IP: auth endpoints at 20 per minute, password reset at 5 per hour (`429`).

### Mapping to `lib/data/auth_api.dart`

| `AuthApi` method | Endpoint |
| --- | --- |
| `accountExists(email)` | `POST /auth/email/check` |
| `signIn(email, password)` | `POST /auth/email/signin` |
| `createAccount(name, email, password)` | `POST /auth/email/signup` |
| `sendPasswordReset(email)` | `POST /auth/password/reset` |
| `signInWithApple()` | `sign_in_with_apple` package → `POST /auth/social` with `identityToken` |
| `signInWithGoogle()` | `google_sign_in` package → `POST /auth/social` with `idToken` |

## Me

| Method and path | Body | Response |
| --- | --- | --- |
| `GET /me` | none | user |
| `PATCH /me` | `{display_name?, time_zone?}` | user. `time_zone` must be an IANA name (`Asia/Tashkent`). Send it after sign-in: streaks and stats will be computed in it. |
| `DELETE /me` | none | `204`. Deletes the account and all its data, and revokes its tokens. The App Store requires in-app account deletion. |

## Progress (learned ayahs)

The same shape as the app's `SharedPreferences` key `hifdth.learned.v1`. Surahs run 1–114. Ayah numbers outside 1 to that surah's count are dropped silently, as in `LearnedStore`. A surah is learned when every ayah is in its list. There is no separate flag.

Every progress endpoint needs a signed-in account. A guest session gets `403 account_required` ("Sign in to save your Quran progress.").

| Method and path | Body | Response |
| --- | --- | --- |
| `GET /progress` | none | `{"1": [1,2,3,4,5,6,7], "68": [1,2,3]}` |
| `PUT /progress/{surah}` | `{ayahs: [1,2,3], updated_at?}` | `{surah, ayahs, updated_at}`. Replaces that surah's set, like `LearnedStore.commit`. `404` for a surah outside 1–114. |
| `POST /progress/merge` | `{"68": [1,2,3], …}` | the merged progress, as `GET /progress` returns it. Adds the given ayahs to the server's (union). Nothing is removed. |

**Last write wins per surah.** Send `updated_at` as the time the user made the change (not the time the request goes out). If the server already has a newer write for that surah, nothing changes and the response is `409`, with code `stale_write` and the server's current `ayahs`. Save those on the device.

## Suggested client sync

1. **First launch:** `POST /auth/guest`. Keep the tokens in secure storage.
2. **On every `LearnedStore.commit`:** save locally as today. Then queue `PUT /progress/{surah}` with `updated_at = now`, and send it when the device is online. On `409`, replace the local set with the response's `ayahs`.
3. **On app start or resume while online:** flush the queue, then `GET /progress` and save the result locally.
4. **Right after any sign-in or sign-up:** `POST /progress/merge` with the whole local `hifdth.learned.v1` map, and save the response locally. This covers a device that was used offline before its guest account existed.

## Quran content and audio

Public: no sign-in, and a bearer token is ignored. Responses carry `Cache-Control: public, max-age=3600` and an `ETag`, so a CDN can answer them and a re-check with `If-None-Match` gets `304`.

| Method and path | Response |
| --- | --- |
| `GET /surahs` | `[{number, name, name_ar, ayah_count, has_basmala}]`, all 114. `has_basmala` is false for 1 (its Basmala is ayah 1) and 9. |
| `GET /surahs/{n}` | the surah, plus `ayahs: [{number, text_ar, translation_en}]` |
| `GET /recitations` | `[{slug, name, surahs: [1, …]}]`: each reciter and the surahs whose audio is complete |
| `GET /surahs/{n}/audio?reciter={slug}` | `{surah, reciter: {slug, name}, basmala: file \| null, ayahs: [{ayah, …file}]}`. `reciter` is optional and defaults to the first one. |

A **file** is `{url, size, sha256, duration_ms}`. Each URL's content never changes, because the file name includes its checksum, so the app can keep a file forever and verify it with `sha256`. `basmala` is the reciter's one shared Basmala recording, played as ayah 0 before surahs that open with it. It's the same file for every surah, so the app downloads it once.

In production the URLs point at the CDN, not at this server: the API only hands out URLs, and it never streams the audio itself.

### Suggested client audio flow (as the app does it)

1. On launch: `GET /recitations` and save it, so it's known which surahs have audio, offline too.
2. On opening a surah: use its saved manifest straight away, and refresh it in the background with `GET /surahs/{n}/audio`.
3. On tapping an ayah: play the file from the device if it's there. Otherwise download it, check `sha256`, save it under its checksum, then play.
4. While it plays: download the ayah before and after it, so next and previous start at once.
