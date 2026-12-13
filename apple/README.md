# MedVault for iPhone and iPad

Native iOS and iPadOS client (Swift + SwiftUI, iOS 17 or later) for a self-hosted
[MedVault](../server) server. It talks to the same API as the [Android app](../android) and keeps
the same security posture: the server does all encryption and backups, and the device only holds
a session token. It also runs on Apple silicon Macs as a "Designed for iPad" app.

## What it does

- **Sign in** to your server (`https://…`; `http://` only on your own network, if you allow it)
  with a password or any single sign-on provider the server offers. SSO runs in a secure browser
  sheet (`ASWebAuthenticationSession`) with PKCE and the `medvault://sso` redirect the server
  already allows, so nothing new needs registering with your identity provider.
- **Unlock the vault** with its passphrase or recovery key after the server restarts.
- **Patients**: list, search, add, delete. iPad shows patients and records side by side.
- Each patient has **Scans**, **Labs** and **Vitals** tabs:
  - **Scans**: studies newest first; add a study; import DICOM files or a zipped imaging CD.
    In a study, upload from the **camera**, the **photo library** or **Files**, tagged `image`,
    `report`, `dicom` or `other` (or automatically). Long-press a file to delete it.
  - **Viewer**: images full screen with pinch and double-tap zoom; **DICOM** rendered by the
    server with a true window/level (drag to adjust, CT presets, slice slider); PDFs and other
    files in Quick Look.
  - **Labs (LabsVault)**: every test with its latest value, flag and sparkline, grouped by panel;
    a trend chart with the reference range shaded; upload a report PDF or photo, then review every
    row (value, unit, flag, include or not) before saving.
  - **Vitals**: latest blood pressure, pulse, SpO2 and temperature with their category, a trend
    chart per measure, the 30-day average, all readings, and a form to add one.
- **Apple Health**: in a patient's Vitals tab, *Add › Apple Health…* links this device's Apple
  Health to that patient. MedVault then reads blood pressure, blood oxygen (SpO2), body
  temperature and resting heart rate (from Apple Watch, Oura, Withings, OMRON, Qardio, Ultrahuman,
  RingConn or any app that writes them to Health) and sends them to `POST
  /api/patients/{id}/vitals/sync`. Same rules as the server's Apple Health export import and the
  Android Health Connect sync: every blood pressure and body temperature reading; SpO2 as spot
  checks when an app has 4 or fewer in a day, otherwise one daily average (with the day's low) per
  app; resting heart rate merged into that daily reading; finger and toe (skin) temperatures,
  heart rate samples and sleeping wrist temperature are skipped. The first sync reads the last
  year; later ones re-read from two days before the previous sync. The server dedupes, so syncing
  twice never adds a reading twice. MedVault only reads (it never writes to Health), keeps nothing
  read on the device, and syncs when you open it (at most hourly) or on *Sync now*, because iOS
  only lets apps read Health while the device is unlocked. Needs a server with wearable import.
- **Activity**: the server's activity log, for everything or for one patient or study. Requests
  carry a `MedVault-iOS/<version>` User-Agent, so the log shows "iPhone/iPad app".
- **Settings**: auto-lock delay, light/dark theme, approved certificates, sign out.

Not yet in this first version (they are in the Android app): side-by-side study comparison and
AI explanations.

## Privacy on the device

- **App lock**: after 1 minute in the background by default (immediately, 1, 5 or 15 minutes in
  Settings), the app locks and opens again with Face ID, Touch ID or the device passcode. The lock
  screen sits in its own window above everything, sheets and viewers included. Settings warns
  when the device has no passcode, because then the app can't lock itself.
- The app is **hidden in the app switcher** snapshot, and **hidden while the screen is recorded
  or mirrored** (iOS doesn't let apps block screenshots).
- **Secrets in the Keychain**: server address, username, session token, device token, approved
  certificates and http-allowed hosts are Keychain items readable only while the device is
  unlocked and never synced or restored to another device (`WhenUnlockedThisDeviceOnly`). Only
  the theme and lock delay go to UserDefaults.
- **No disk caches**: the URL session has no URL cache, no cookie store and no credential store.
  Thumbnails, images and rendered DICOM frames stay in memory.
- **Files on disk** (upload bodies, a PDF open in Quick Look, camera photos waiting to upload) use
  `NSFileProtectionComplete`, so they can't be read while the device is locked, and live in
  folders excluded from backups. Quick Look copies are deleted when the viewer closes, and
  everything is cleared on launch and sign-out. Camera photos come back from the camera in memory
  and are only ever written as protected files.
- The vault passphrase and recovery key are never stored on the device.

## Network security

- Servers must use **https**. A plain `http://` address works only if you allow http for that
  server on the sign-in screen, and only when every address the name resolves to is private
  (192.168.x, 10.x, 172.16–31.x, 100.64/10 VPN ranges, IPv6 ULA/link-local) with no proxy in the
  way. App Transport Security allows only local-network http (`NSAllowsLocalNetworking`). The vault
  passphrase and recovery key are never sent over http.
- Only the system's trusted certificate authorities are trusted. For a server with a self-signed
  or private-CA certificate, the app shows the certificate's SHA-256 fingerprint and remembers it,
  for that host and port only, once you approve it. (Single sign-on happens in Safari's engine,
  which doesn't know about approved certificates, so SSO needs a certificate the device trusts:
  install your private CA profile on the device, or use password sign-in.)
- Redirects are never followed, and server replies are size-limited while they stream in.

## Building

Requires a Mac with Xcode 16 or later and [XcodeGen](https://github.com/yonaskolb/XcodeGen)
(the Xcode project is generated from `project.yml` and not committed).

```sh
brew install xcodegen
cd apple
xcodegen generate
open MedVault.xcodeproj
```

To run it on your own iPhone or iPad, pick your team under *Signing & Capabilities* (a free Apple
ID works for personal installs) or set `DEVELOPMENT_TEAM` in `project.yml`, change the bundle id
`com.medvault.ios` if Xcode asks for a unique one, and run. The app uses the HealthKit
capability; if your team can't use it, remove the two `healthkit` keys from
`MedVault/Resources/MedVault.entitlements` (everything but Apple Health keeps working). Command-line tests:

```sh
xcodebuild test -project MedVault.xcodeproj -scheme MedVault \
  -destination 'platform=iOS Simulator,name=iPhone 16' CODE_SIGNING_ALLOWED=NO
```

CI (`.github/workflows/apple.yml`) generates the project, runs the unit tests on an iPhone
simulator and builds for devices on every push and pull request that touches `apple/`.

## Layout

| Folder | What's in it |
| --- | --- |
| `MedVault/App` | App entry, app-wide state (`AppModel`), app lock and privacy cover |
| `MedVault/Core` | API client, transport (TLS pinning, size limits, no redirects), cleartext policy, Keychain, protected files, PKCE/SSO, models |
| `MedVault/UI` | SwiftUI screens |
| `MedVault/Resources` | Info.plist, entitlements, asset catalog |
| `MedVaultTests` | Unit tests for the core (no server needed) |
