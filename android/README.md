# MedVault for Android

Native Android client (Kotlin + Jetpack Compose) for a self-hosted
[MedVault](../server) server, the vault for local copies of
imaging files and reports from imaging centers.

## Moving from ScanVault

The app used to be called ScanVault (`com.scanvault.android`). MedVault has a new package id,
`com.medvault.android`, so Android installs it as a separate app instead of updating the old one.
Install MedVault and sign in to your server again. Then, once ScanVault shows no pending uploads,
uninstall it. Nothing else is lost: your records live on the server, and the phone only keeps
an encrypted cache.

## Screenshots

The real app in the default dark theme (Teal night), showing a fictional sample vault: no real
patient data. They are rendered by the screenshot tests described under [Building](#building).

<table>
<tr>
<td width="33%"><img src="docs/screenshots/patients.png" alt="Patients list"></td>
<td width="33%"><img src="docs/screenshots/patient.png" alt="A patient's studies"></td>
<td width="33%"><img src="docs/screenshots/study.png" alt="A CT study with report and DICOM thumbnails"></td>
</tr>
<tr>
<td><sub><b>Patients.</b> Everyone in the vault, with search.</sub></td>
<td><sub><b>Patient.</b> Studies, newest first.</sub></td>
<td><sub><b>Study.</b> Reports and images, plus camera and file upload.</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/viewer.png" alt="DICOM viewer showing a chest CT at level -600, window 1500"></td>
<td><img src="docs/screenshots/settings.png" alt="Settings with theme and dark color presets"></td>
<td><img src="docs/screenshots/sign-in.png" alt="Sign-in screen"></td>
</tr>
<tr>
<td><sub><b>DICOM viewer.</b> Server-side window/level in HU, CT presets.</sub></td>
<td><sub><b>Settings.</b> Same theme and dark colors as the web app.</sub></td>
<td><sub><b>Sign in.</b> Password or single sign-on.</sub></td>
</tr>
</table>

## What it does

- Sign in to your MedVault server (`https://…`; `http://` only on your own LAN, if you allow it) with a password
  or with any single sign-on provider the server offers ("Continue with Google", Authentik, etc.).
  SSO runs in a Custom Tab with PKCE; the server brokers it, so the app needs no IdP registration.
- Unlock the vault with its passphrase or recovery key when the server has restarted.
- Browse and add patients; browse and add studies for each patient.
- Upload to a study from the **camera** (report pages, CD covers) or the **file picker**
  (images, PDFs, DICOM, anything else). Each file is tagged `image`, `report`, `dicom` or `other`.
- Import DICOM files or a zipped imaging-CD export into a patient; the server groups them into studies.
- View images full-screen with pinch-zoom; open PDFs and other files in another app.
- Compare two studies of a patient side by side (stacked when the phone is upright): pick from
  suggested matches (same kind of scan and body part, closest in time), then zoom, pan,
  window/level and slices stay linked. Unlink to line up anatomy; relinking keeps the offset.
- Delete patients, studies and files (long-press a file).
- See **recent activity** from the server's activity log (who signed in, uploaded, edited, deleted,
  viewed or downloaded what, and when): the clock icon on the Patients screen shows everything,
  and **Activity** in a patient's or study's menu narrows it to that patient or study. Requests
  carry a `MedVault-Android/<version>` User-Agent so the log shows they came from the app.
- **Explain or translate with AI** (when the server has it turned on): a plain-language,
  non-medical explanation or a translation of a study's report and chosen images. The server
  prepares the exact payload, with names, IDs and dates removed by default, and the app shows it
  (text, images and where it will go) before anything is sent; nothing goes out until you tick
  "Send this" and tap Send. The AI provider's API key is set up in the web app and never reaches
  the phone. Answers carry a "not medical advice" notice; Copy marks the clipboard as sensitive.
- **Lab results (LabsVault)**: each patient has the tabs **Scans**, **Labs** and **Vitals**. The Labs tab
  shows every lab test with its latest value, flag and a sparkline. Upload a Labcorp, Quest or Sonora Quest report PDF (or a photo of
  one); the server reads it and the app shows a review screen where you correct values, ranges and
  flags, untick rows and pick the right test before saving. Each test opens a trend chart with
  the reference range shaded and out-of-range results marked ▲/▼. Needs a server with LabsVault.
- **Vitals**: blood pressure (with arm and position), pulse, SpO2 and temperature readings, typed
  in from a home cuff, a pulse oximeter or a thermometer (one reading holds whatever was measured
  at that sitting). The tab shows the latest of each with its label against adult ranges (2025
  AHA/ACC blood pressure categories, SpO2 95% and up, fever from 38.0 °C / 100.4 °F, pulse
  60-100) and the 30-day blood pressure average, then one chart per measure over 7 days to all
  time (normal range shaded, 130/80 and fever lines dashed, out-of-range points red with ▲/▼; tap
  a point for its values), then every reading (tap to edit or delete). Temperatures show in °F or
  °C, picked on the phone. **Export vitals (CSV)** in the menu hands the file to another app.
  Latest readings from the last two weeks that are out of range show on the tab and under
  **Needs attention** at the top of the patient list. Needs a server with Vitals.

- **Vitals from Health Connect**: in a patient's menu, **Health Connect (vitals)** syncs blood
  pressure, SpO2, body temperature and resting heart rate from Health Connect to that patient's
  Vitals on the server. That covers Samsung Health (Galaxy Watch, Galaxy Ring), Fitbit and Pixel
  Watch, Garmin Connect, Oura, Ultrahuman, RingConn, Withings, OMRON connect and any other app
  that shares with Health Connect. Read only; nothing is stored on the phone. A phone syncs to one
  patient; it syncs when the app opens, and every few hours in the background where Health Connect
  allows background reads. Needs a server with wearable import (the Vitals **Import** button).

Encryption and the Google Drive / Box / SFTP backups all happen on the server. The phone never
stores the vault passphrase or recovery key.

## Privacy on the device

- **App lock**: the app locks when it goes to the background (after 1 minute by default; choose
  immediately, 1, 5 or 15 minutes in Settings) and opens again with your fingerprint, face or phone
  PIN. While locked, no screen or dialog is shown at all. Opening the camera, a file picker or a
  report in another app allows that one trip up to 10 minutes. The app warns when the phone has
  no screen lock, and then cannot lock itself. Screenshots, screen recording and the
  recent-apps preview are blocked.
- **Settings and sign-in** (server address, username, session token, appearance): every value is
  AES-256-GCM encrypted with a Keystore key before it reaches SharedPreferences, and each value is
  bound to its name so values cannot be swapped.
- **Files** (reports opened in other apps, camera photos waiting to upload): stored in a chunked
  AES-256-GCM format with a random data key per file. Data keys are generated in software and
  wrapped by a Keystore key (StrongBox when the phone has one); on Android 9+ the Keystore keys can
  only be used while the phone is unlocked. Every 64 KB chunk is authenticated and the header is
  bound to every chunk, so tampering, reordering and truncation are detected.
- **Opening a report in another app** never writes a decrypted copy: the other app gets a file
  descriptor whose reads are decrypted on the fly. Shared copies are deleted after an hour, on
  sign-out, and on the next launch.
- **Camera photos**: the system camera app can only write a plain file, so the photo is plain on
  the phone while the camera is open. The app encrypts it the moment the camera returns, deletes the
  plain copy and uploads from the encrypted one. If the upload fails the photo stays, encrypted, in a
  "waiting to upload" list on the study so you can retry or discard it.
- Thumbnails and rendered DICOM frames are kept in memory only. App data is excluded from cloud
  backup and device transfer. The vault passphrase and recovery key are never stored on the phone.

## Network security

- Servers must use **https**. A plain `http://` address works only if you allow http for that
  one server, and only when it is reached directly (no proxy) at a private address (192.168.x,
  10.x, 172.16–31.x, 100.64/10 VPN ranges, or LAN host names resolving to them). The vault passphrase and
  recovery key are never sent over http, even then.
- Only the phone's system certificate authorities are trusted. For a server with a self-signed or
  private-CA certificate, the app shows the certificate's SHA-256 fingerprint the first time and
  remembers it, for that host and port only, once you approve it (Settings → Forget approved certificates resets this).
- Redirects are not followed, and server replies are size-limited.

## Server API

The app expects these endpoints (all JSON, `Authorization: Bearer <token>`, errors as `{"error": "…"}` or `{"detail": "…"}`):

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/api/auth/login` | `{username, password, device?}` → `{token, expires_at, unlocked, device}`; the device token is stored encrypted and sent back so a stranger's wrong guesses can't lock this phone out |
| POST | `/api/auth/logout` | revokes the token |
| GET | `/api/auth/sso/{id}/start` | opened in a Custom Tab with `app_redirect=medvault://sso`, `app_state`, `code_challenge` |
| POST | `/api/auth/sso/exchange` | `{ticket, code_verifier}` → same as login |
| GET | `/api/status` | `{setup_complete, unlocked, authenticated, username, local_login, sso: [{id, name, preset}], …}` |
| POST | `/api/vault/unlock` | `{passphrase}` or `{recovery_key}` |
| GET/POST | `/api/patients` | list / create |
| GET/DELETE | `/api/patients/{id}` | |
| POST | `/api/patients/{id}/import` | multipart `file` (repeatable): DICOM or .zip |
| GET/POST | `/api/patients/{id}/studies` | list / create |
| GET/DELETE | `/api/studies/{id}` | |
| GET | `/api/studies/{id}/similar` | the patient's other studies, best match for comparison first |
| GET/POST | `/api/studies/{id}/files` | list / multipart upload (`file`, optional `kind`) |
| DELETE | `/api/files/{id}` | |
| GET | `/api/files/{id}/content` | decrypted bytes |
| GET | `/api/files/{id}/thumbnail` | JPEG, when `has_thumbnail` |
| GET | `/api/activity` | `patient_id?`, `study_id?`, `before?`, `limit` → `{entries, next_before}`, newest first |
| GET | `/api/labs/info` | analyte catalog for matching tests |
| GET | `/api/patients/{id}/labs/analytes`, `/labs/analytes/{key}` | tests with latest value / one test's points |
| GET/POST | `/api/patients/{id}/labs/reports` | list / create a hand-entered report |
| POST | `/api/patients/{id}/labs/upload` | multipart `file`: one lab report PDF or photo → draft |
| GET/PUT/DELETE | `/api/labs/reports/{id}` | review and save (`save: true`), or discard |
| GET/POST | `/api/patients/{id}/vitals` | `{readings, latest, alerts, avg30, now}` / add a reading |
| PUT/DELETE | `/api/vitals/{id}` | the app sends every field, blanks as `null`, so an emptied field is cleared |
| GET | `/api/patients/{id}/vitals/export.csv` | every reading, oldest first |

A locked vault answers data endpoints with HTTP 423 `{"code": "locked"}`; the app then shows the unlock dialog.

## Building

Requires JDK 17 and the Android SDK (API 35).

```sh
./gradlew testDebugUnitTest assembleRelease
# APK: app/build/outputs/apk/release/
```

**Install the release APK.** GitHub Actions builds a minified release APK on every push and pull
request (`medvault-release-apk` artifact). It is signed when the repository has these Actions
secrets: `MEDVAULT_KEYSTORE_BASE64` (base64 of the .jks file), `MEDVAULT_KEYSTORE_PASSWORD`,
`MEDVAULT_KEY_ALIAS` and `MEDVAULT_KEY_PASSWORD`. Without them it is unsigned and Android won't
install it.

Pull requests also get a debug APK (`medvault-debug-apk`) for testing. Don't use it for real
records: debug builds trust user-installed CA certificates and can be inspected with a debugger.

**Screenshots.** The images above come from Robolectric tests in
`app/src/test/java/com/medvault/android/screenshots/` that run the real app against a stand-in
server with the same fictional sample vault as the web demo, in the dark theme. The normal test
run skips them. To render them:

```sh
./gradlew testDebugUnitTest -Pscreenshots --tests 'com.medvault.android.screenshots.*'
# PNGs: app/build/screenshots/
```

The *README screenshots* workflow does the same on pull requests that touch those tests (or on
demand) and uploads the images as the `readme-screenshots` artifact. Copy them into
`docs/screenshots/` to update the README.

CI actions are pinned to commit SHAs and the Gradle wrapper jar is checked against Gradle's
published checksums.
