# MedVault

Self-hosted, encrypted vault for medical imaging, lab results, dental records, vaccinations and vitals (blood pressure, SpO2, temperature, imported from watches, rings and cuffs), with native
Android and iPhone/iPad apps. MedVault used to be called ScanVault.

| Folder | What it is |
| --- | --- |
| [`server/`](server/) | The server and web app (Python, Docker image `ghcr.io/ryanbyte1701/medvault`). Start with [server/README.md](server/README.md). |
| [`android/`](android/) | The Android app (Kotlin + Jetpack Compose). See [android/README.md](android/README.md). |
| [`apple/`](apple/) | The iPhone and iPad app (Swift + SwiftUI). See [apple/README.md](apple/README.md). |

Both folders keep their full history from the former `scanvault` and
`scanvault-android` repositories (`git log --follow` works across the move).

CI runs per folder: `.github/workflows/server.yml` for `server/**`, and
`android.yml` and `android-screenshots.yml` for `android/**`, and `apple.yml` for `apple/**`.
