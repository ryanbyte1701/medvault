# Changelog

Each release has a `## [x.y.z]` section. The release workflow
(`.github/workflows/release.yml`) copies that section into the GitHub release
when the `vx.y.z` tag is pushed.

## [1.0.0] - 2026-12-13

The first tagged release of MedVault, formerly ScanVault. One version number now
covers the server and web app, the Android app and the iPhone/iPad app.

### Get it

- **Server and web app**: `ghcr.io/ryanbyte1701/medvault:1.0.0` (also `:1.0`
  and `:latest`), for amd64 and arm64, so it runs on Intel/AMD and ARM Synology
  models. On Synology, set `MEDVAULT_TAG=1.0.0` in `.env` to stay on this release.
- **Android**: `medvault-android-1.0.0.apk` below (Android 8.0 or newer), with
  its SHA-256.
- **iPhone and iPad**: build from source with Xcode; see
  [apple/README.md](apple/README.md). There's no App Store build yet.

### New

- **Vitals**: blood pressure (arm and position), pulse, SpO2 and temperature
  (°F or °C) per patient, labelled against the 2025 AHA/ACC blood pressure
  categories and adult ranges, with trend charts, CSV export and out-of-range
  readings in *Needs attention* on the home page. Included in backups and
  emergency restore.
- **VacTrack**: every vaccine dose per patient, imported from photos or PDFs of
  vaccine cards (OCR), SMART Health Card QR codes, FHIR, C-CDA, HL7 v2 and CSV,
  with next-due reminders and due/overdue badges.
- **DentalVault**: dentists, visits, procedures, a tooth chart of restorations
  and invoices, imported from dentist exports (ZIP, PDF, CSV, FHIR, C-CDA) and
  scanned invoices. X-rays in an export open in the viewer.
- **Wearable import**: bring in vitals from watches, rings and cuffs.
  - **Android**: Health Connect sync (Samsung Galaxy Watch and Ring, Fitbit and
    Pixel Watch, Garmin, Oura, Ultrahuman, RingConn, Withings, Omron).
  - **iPhone and iPad**: Apple Health sync of blood pressure, SpO2, body
    temperature and resting heart rate into a patient's Vitals. Read-only,
    deduplicated, and syncs when the app opens or on demand.
  - **Web**: Apple Health export and CSV import on the Vitals tab, with review
    and undo.
  - A sync API for phone apps, and readings show which app they came from.
- **Home dashboard**: server, vault, backups and storage status, care overview,
  latest records and *Needs attention*.
- **Android**: a Vitals tab next to Scans and Labs, with charts, alerts on the
  patient list and CSV export.
- **iPhone and iPad app** (new): password and SSO sign-in, vault unlock,
  patients, studies, uploads from the camera, photos and files, image and DICOM
  viewers, labs, vitals, activity log and settings. Same security design as
  Android: secrets in the Keychain only, certificate pinning on first use, plain
  http on the LAN only, app lock and privacy cover.
- **Synology**: the compose file reads settings from `.env` and secrets from
  files, has a healthcheck and SSO/LDAPS options, and still starts without `.env`.

### Upgrading

- **From ScanVault**: the vault format is unchanged and the server upgrades in
  place. Switch the image to `ghcr.io/ryanbyte1701/medvault`; `SCANVAULT_*`
  settings keep working. The Android app is a new app (`com.medvault.android`):
  install it, sign in, then remove ScanVault. Details in
  [server/README.md](server/README.md#upgrading-from-scanvault).
- New tables (vitals, vaccines, dental) are created on first start. Take a
  backup before upgrading, as always.
- Phones syncing wearable data need this server version; older servers tell
  the app to update the server.
