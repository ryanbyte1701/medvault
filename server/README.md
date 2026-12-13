# MedVault

Self-hosted, encrypted vault for medical imaging. Upload the DICOM studies,
film photos and PDF reports that imaging centers hand you, keep organized
local copies per patient, and back them up **encrypted** to Google Drive,
OneDrive, Dropbox, Box, S3-compatible storage (AWS, Backblaze B2, Wasabi,
Cloudflare R2, Synology C2, MinIO), SFTP/SCP, SMB shares, WebDAV/Nextcloud or
a USB disk.

- **Multi-patient**: one record per person (you, kids, parents), each with a
  timeline of studies.
- **Any upload**: single DICOMs, whole CD/zip exports (DICOMDIR, viewers and
  autorun junk are skipped), JPG/PNG/HEIC photos, PDF reports. DICOMs are grouped
  into studies by `StudyInstanceUID`. Date, modality, center and description are
  filled in from the tags. Reports uploaded together with one DICOM study join it.
- **Viewer**: true window/level on the original DICOM pixel values (drag
  sideways for window and up/down for level, or type values; CT presets for
  brain, subdural, stroke, soft tissue, mediastinum, liver, lung and bone). It
  also has zoom toward the cursor, Ctrl+scroll, pinch, double-tap, pan, invert,
  scroll or slider through a series, a frame slider for multi-frame files,
  fullscreen and keyboard shortcuts. Photos get the same tools in the browser.
  PDFs open inline.
- **LabsVault (lab results)**: upload a Labcorp, Quest or Sonora Quest report
  PDF (or a photo or scan of one) and MedVault reads each test, value, unit,
  reference range, flag and collection date, matches tests to LOINC codes,
  and lets you check and correct everything before it is saved. Each test
  gets a graph over time with its reference range. Reading happens on your
  server; nothing is sent anywhere.
- **DentalVault (dental records)**: a Dental tab in each patient record for
  dentists, visits, procedures (CDT codes, tooth, surfaces, fees), and
  fillings, crowns, root canals, implants, bridges and other work on a tooth
  chart. Upload what the dental office gives you and MedVault unpacks and
  reads it: ZIP exports, PDF treatment histories, ledgers and statements (or
  photos of them), CSV exports, FHIR JSON and C-CDA XML. X-rays in an export
  open in the viewer. Scan or photograph an invoice and the date, amounts and
  lines are read for you. You check everything before it is saved. See
  [DentalVault](#dentalvault).
- **VacTrack (vaccinations)**: a Vaccines tab in each patient record with every
  dose (vaccine, dose number, date, lot, manufacturer, site, who gave it and
  where) and when the next one is due. Take a photo of a vaccine card or upload
  a registry printout, a SMART Health Card (the file, or the QR code on the
  card), FHIR JSON, C-CDA XML, HL7 or CSV, and MedVault reads it for you to
  check. Overdue and upcoming vaccines show on the tab and the home page. See
  [VacTrack](#vactrack).
- **Vitals**: a Vitals tab in each patient record for blood pressure
  (systolic/diastolic, pulse), SpO2 and body temperature readings. Each reading
  is labeled against common adult ranges and each measure is graphed over time.
  Out-of-range readings from the last two weeks show on the home page. Import
  them from watches, rings and cuffs: Health Connect sync in the Android app
  (Samsung Galaxy Watch and Ring, Fitbit and Pixel Watch, Garmin, Oura,
  Ultrahuman, RingConn, Withings, Omron and more), an Apple Health export
  (Apple Watch, iPhone), or a CSV. See [Vitals](#vitals).
- **Compare side by side**: put two studies of the same patient next to each
  other (prior on the left, current on the right). Suggested matches come first:
  same type of scan and body part, closest in time. Zoom, pan, window/level,
  invert and slice scrolling stay linked; unlink to line up anatomy, then relink
  and both sides keep that offset. Stacks top and bottom on a phone.
- **Themes**: light, dark or match device, with a choice of dark color (six
  presets or any custom color). Saved per account, so it follows you across
  devices.
- **Mobile and web**: responsive UI, installable as a PWA (Add to Home Screen),
  with a "Take photo" button for paper reports and films. A REST API with
  Bearer tokens serves native clients.
- **Encrypted at rest**: every file, preview, patient/study/lab record and stored
  cloud credential is encrypted with AES-256-GCM.
- **Encrypted backups**: one archive per run, encrypted before it leaves the
  box, with schedule and retention per destination.
- **Optional AI explanations**: with your own API key (Claude by default, or
  any OpenAI-compatible server including a local Ollama), get a plain-language,
  non-medical explanation or a translation of a report and its images. Off by
  default; every request shows exactly what will be sent and waits for your OK.
  See [AI explanations](#ai-explanations-optional).
- **Your key**: you set the encryption key at first run and download a
  **recovery key file** for emergency restore. `tools/restore.py` decrypts
  any backup into plain folders without MedVault running at all.
- **Activity log**: who did what and when (sign-ins and failed attempts,
  uploads, edits, deletes, views, downloads, backups, restores, key and
  sign-in setting changes), filterable by person, patient, study, type and
  date, exportable as CSV or JSON. Encrypted, tamper-evident, and part of
  every backup.

## Screenshots

All screenshots use the default dark theme and the built-in sample vault
(fictional patients and synthetic scans, no real data).

![Home dashboard: vault status, backup health, quick upload and recent studies](docs/screenshots/home.png)

<table>
<tr>
<td width="50%"><img src="docs/screenshots/patient-timeline.png" alt="Patient record with a timeline of studies"><br><sub><b>Patient timeline.</b> One record per person, studies newest first.</sub></td>
<td width="50%"><img src="docs/screenshots/viewer.png" alt="DICOM viewer showing a chest CT with the lung window preset"><br><sub><b>DICOM viewer.</b> True window/level in HU (here the Lung preset, -600/1500).</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/study.png" alt="Study page with the report and image series"><br><sub><b>Study.</b> Reports and images, with tags filled in from DICOM.</sub></td>
<td><img src="docs/screenshots/patients.png" alt="Patients list with search and totals"><br><sub><b>Patients.</b> Search by name, MRN or date of birth.</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/backups.png" alt="Backup destinations with schedule, retention and history"><br><sub><b>Backups.</b> Per-destination schedule, retention and run history.</sub></td>
<td><img src="docs/screenshots/settings.png" alt="Settings with theme, dark color presets and encryption details"><br><sub><b>Settings.</b> Theme, dark color presets and key fingerprint.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/compare.png" alt="Prior and current knee MRI side by side with linked window/level and slices"><br><sub><b>Compare.</b> Prior and current study side by side, zoom, window/level and slices linked.</sub></td>
</tr>
</table>

<p>
<img src="docs/screenshots/mobile-home.png" width="16%" alt="Phone: home dashboard">
<img src="docs/screenshots/mobile-patient.png" width="16%" alt="Phone: patient record">
<img src="docs/screenshots/mobile-study.png" width="16%" alt="Phone: study">
<img src="docs/screenshots/mobile-viewer.png" width="16%" alt="Phone: DICOM viewer">
<img src="docs/screenshots/mobile-compare.png" width="16%" alt="Phone: two studies compared, stacked">
<img src="docs/screenshots/mobile-backups.png" width="16%" alt="Phone: backups">
</p>

## DentalVault

Open a patient and choose the **Dental** tab.

- **Upload from dentist** takes one or more files. A ZIP is unpacked (viewer
  programs, `__MACOSX` and other junk are skipped, with the same zip-bomb limits
  as imaging uploads). What is read:

  | File | What MedVault reads |
  | --- | --- |
  | PDF (text) | Treatment history, ledger, walkout statement or treatment plan: date, CDT code, description, tooth, surfaces, fee; dentist name (DDS/DMD), practice, phone, NPI; patient name and date of birth (to warn if it is someone else). Rows under a "Treatment plan" heading are marked planned. |
  | PDF scan or photo | The same, through Tesseract OCR (on the server, as for lab reports). |
  | CSV / TSV | Columns matched by name (Date, Code / Proc Code / ADA Code, Description, Tooth, Surface, Fee, Provider, Status, Insurance Paid…). |
  | JSON | FHIR R4: Procedure, Encounter, Practitioner, Organization, Claim and ExplanationOfBenefit (FDI tooth numbers are converted to Universal). A plain list of procedures also works. |
  | XML | C-CDA / CCD documents: procedures coded in CDT, performer and organization. Files with a DOCTYPE or entities are refused. |
  | JPG/PNG/DICOM in a ZIP | Kept as a "Dental X-rays" study (modality IO), shown under Scans and in the viewer. |

  The review screen lists every procedure found; untick, edit or add rows and
  choose or create the dentist. Saving creates one visit per date, the
  procedures, and an entry on the tooth chart for each filling, crown, root
  canal, implant, bridge, veneer, sealant or extraction (from the CDT code).
  Procedures already on file (same date, code, tooth and surfaces) are skipped,
  so uploading the same export twice adds nothing.
- **Scan invoice** takes a photo or PDF and reads the invoice or statement
  number, date, total, insurance payment, adjustments, patient portion and
  amount paid, plus any lines with procedure codes. Saving can also add those
  lines to the procedure history.
- Everything can also be added and edited by hand. **Export CSV** downloads the
  procedure history. The originals are kept, encrypted, in a "Dental records"
  study of the patient, and all dental data is part of backups, key changes and
  `tools/restore.py` (which writes `dental.json` per patient).

<table>
<tr>
<td colspan="2"><img src="docs/screenshots/dental.png" alt="Dental tab with the tooth chart, planned treatment and the list of fillings and crowns"><br><sub><b>DentalVault.</b> Tooth chart from the procedure codes, planned treatment, visits, invoices and dentists.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/dental-import-review.png" alt="Reviewing procedures read from a dentist's ZIP export"><br><sub><b>Upload from dentist.</b> A ZIP export unpacked and read, ready to check.</sub></td>
<td width="50%"><img src="docs/screenshots/dental-invoice.png" alt="Reviewing a scanned dental invoice"><br><sub><b>Scan invoice.</b> Date, amounts and lines read from a statement.</sub></td>
</tr>
</table>

## VacTrack

Open a patient and choose the **Vaccines** tab.

- **Upload records** (or **Photo of a card** on a phone) takes one or more files.
  ZIPs are unpacked with the same limits as dental exports. What is read:

  | File | What MedVault reads |
  | --- | --- |
  | Photo or PDF of a vaccine card or registry printout | Each row with a vaccine name (generic or brand: Comirnaty, Spikevax, Fluzone, Boostrix, Shingrix, Prevnar 20, Gardasil 9, Arexvy…) and a date: dose number, lot, manufacturer and the clinic or pharmacy; a "next dose due" line; patient name and date of birth (to warn if it is someone else). Rows under a "Recommended" or forecast heading are left out. Photos and scans go through Tesseract OCR on the server; handwriting reads poorly, so check every row. |
  | SMART Health Card | A `.smart-health-card` file, or the `shc:/` QR code on a state or pharmacy card. The web app reads the QR code in the browser where it can (BarcodeDetector) and sends only its text. The issuer is shown; the signature is not checked, because that would tell the issuer about the lookup. |
  | JSON | FHIR R4 Immunization resources (Bundle, list or one): CVX code, date, lot, manufacturer, site, route, performer, dose number. Not-done entries are left out. |
  | XML | C-CDA / CCD immunizations (CVX-coded `substanceAdministration`); planned ones are left out. DOCTYPE and entities are refused. |
  | HL7 v2 | VXU / RSP messages from immunization registries (RXA and RXR segments). |
  | CSV / TSV | Columns matched by name (Vaccine, Date Given, Dose, Lot Number, Manufacturer, Site, Route, Given By, Location, Next Due, CVX). |

  The review screen lists every dose found; untick, edit or add rows. Doses
  already on file (same date and vaccine group) are unticked and skipped, so the
  same card can be uploaded twice. Combination vaccines count for each disease
  they cover (Pediarix counts for DTaP, hepatitis B and polio).
- **Next due** comes from the date written on the card when there is one,
  otherwise from a simple adult rule: flu and COVID-19 each fall, a tetanus
  booster every 10 years, and the remaining doses of Shingrix, hepatitis A,
  hepatitis B and Jynneos. Childhood vaccines depend on age, so only dates from
  the card are used for them. "No more reminders" on a dose stops a reminder.
  These are reminders, not medical advice.
- Everything can also be added and edited by hand. **Export CSV** downloads every
  dose. The originals are kept, encrypted, in a "Vaccination records" study of
  the patient, and all vaccination data is part of backups, key changes and
  `tools/restore.py` (which writes `vaccinations.json` per patient).

<table>
<tr>
<td width="50%"><img src="docs/screenshots/vaccines.png" alt="Vaccines tab with a tetanus booster overdue and doses grouped by vaccine"><br><sub><b>VacTrack.</b> Doses by vaccine, what is due, lots and where each was given.</sub></td>
<td width="50%"><img src="docs/screenshots/vaccines-review.png" alt="Reviewing doses read from a vaccine card"><br><sub><b>Upload records.</b> A vaccine card read, ready to check.</sub></td>
</tr>
</table>

## Vitals

Open a patient and choose the **Vitals** tab.

- **Add reading** records one sitting: any of blood pressure (systolic and
  diastolic, with arm and position), pulse, SpO2 and temperature (°F or °C,
  and where it was taken), plus a note. Leave out what you did not measure.
  Values outside what a person can have (a systolic of 400, 98.6 typed as °C)
  are refused with a hint.
- The tiles at the top show the latest of each measure and its label, and the
  30-day average blood pressure. Labels are for adults at rest:

  | Measure | Ranges |
  | --- | --- |
  | Blood pressure (2025 AHA/ACC) | Normal under 120/80 · Elevated 120-129 and under 80 · Stage 1 130-139 or 80-89 · Stage 2 140/90 and up · Severe over 180 or over 120 · Low under 90/60. The higher category of the two numbers wins. |
  | SpO2 | Normal 95-100% · Low 90-94% · Very low under 90% |
  | Temperature | Normal 35.0-37.4 °C (95.0-99.3 °F) · Slightly raised 37.5-37.9 °C · Fever from 38.0 °C (100.4 °F) · High fever from 39.5 °C (103.1 °F) |
  | Pulse | Normal resting 60-100 bpm |

  These are general ranges, not medical advice; your doctor may set other targets.
- **Over time** has one chart per measure (7 days to all), with the normal range
  shaded and out-of-range points in red. Hover or tab to a point for the whole
  reading. Every reading is also in the table below, and **Edit** changes or
  deletes one. Temperatures show in °F or °C as you choose (kept on the device).
- If the latest blood pressure (stage 2, severe or low), SpO2 (under 95%) or
  temperature (fever or low) from the last 14 days is out of range, the tab and
  the home page say so.
- **Export CSV** downloads every reading. Readings are sealed with the vault key
  like everything else, and are part of backups, key changes and
  `tools/restore.py` (which writes `vitals.csv` per patient).

### Vitals from watches, rings and cuffs

**Import** on the Vitals tab, or Health Connect in the Android app, brings in
blood pressure, SpO2, body temperature and resting heart rate recorded by other
devices and apps:

| From | How |
| --- | --- |
| Android: Samsung Health (Galaxy Watch, Galaxy Ring), Fitbit and Pixel Watch, Garmin Connect, Oura, Ultrahuman, RingConn, Withings, OMRON connect and any other app that shares with Health Connect | In the MedVault Android app, open the patient, then **⋮ > Health Connect (vitals)**, allow access and **Sync now**. It syncs again when you open the app, and every few hours in the background if Health Connect allows it. |
| Apple Watch, iPhone and apps that write to Apple Health (Withings, Omron, Oura, Garmin and others) | In the Health app, tap your picture, then **Export All Health Data**. Upload export.zip (or the export.xml in it) with **Import**. Exports of several gigabytes are fine: the file is streamed and only vitals are kept. |
| A cuff's app (Omron Connect, Withings, Qardio), a spreadsheet, or MedVault's own **Export CSV** | **Import** a CSV whose first row names columns such as Date, Time, Systolic, Diastolic, Pulse, SpO2 and Temperature. US and European dates both work. |

What is kept, so a watch does not bury the tab: every blood pressure and body
temperature reading; SpO2 spot checks, or one **daily average** (with the
lowest value) when a watch or ring measures all night; resting heart rate once
a day. Continuous heart rate, steps and skin or wrist temperature (a change from
your baseline, not a body temperature) are left out.

- A file import shows what it found and how much is new before anything is
  saved. Importing or syncing the same data again adds nothing. The same cuff
  reading arriving through two apps is added once. A reading you edit keeps
  your edit, and a reading you delete stays deleted, through later syncs.
- Imported readings show where they came from ("Oura via Health Connect").
  **Import > Imported** lists each file and sync, and **Remove** takes out
  everything one of them added.
- Nothing goes to a cloud service: the phone reads Health Connect and sends
  the readings straight to your server, where they are sealed with the vault
  key like everything else. The file you upload is read in an encrypted
  scratch file and not kept.

Why not log in to Garmin, Fitbit, Oura and others directly? Their web APIs need a
developer app registered by each server owner (Oura, the Garmin personal API),
a security review (Google Health API, which replaced the Fitbit Web API in
November 2026), or do not exist (Apple Health). Their phone apps all share with
Health Connect or Apple Health, which needs no account and keeps the data off
other servers.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/vitals.png" alt="Vitals tab with latest blood pressure, pulse, SpO2 and temperature and their charts"><br><sub><b>Vitals.</b> Latest readings with their ranges, and each one over time.</sub></td>
<td width="50%"><img src="docs/screenshots/vitals-add.png" alt="Adding a blood pressure reading"><br><sub><b>Add reading.</b> Fill in only what you measured.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/vitals-import-review.png" alt="Reviewing an Apple Health export before importing it: 169 new readings from Oura, an Apple Watch, an Omron cuff and a thermometer"><br><sub><b>Import.</b> An Apple Health export, checked before anything is saved.</sub></td>
<td width="50%"><img src="docs/screenshots/vitals-imported.png" alt="Vitals tab with readings from an Omron cuff, an Oura ring and an Apple Watch, and from a Galaxy Ring through Health Connect"><br><sub><b>Imported.</b> Cuff, watch and ring readings side by side.</sub></td>
</tr>
</table>

## Upgrading from ScanVault

MedVault used to be called ScanVault. The vault format is unchanged, so an
existing install upgrades in place:

- **Image**: switch `image:` to `ghcr.io/ryanbyte1701/medvault:latest`. Keep your
  existing volume or `/volume1/docker/scanvault` folders. Only the image name
  changes, so there's no need to move data.
- **Settings**: every `SCANVAULT_*` variable still works. When both are set,
  `MEDVAULT_*` wins. The log lists any old names still in use, so you can rename
  them whenever it suits you.
- **Single sign-on**: the server accepts both `medvault://` and `scanvault://`
  app redirects, so the old Android app keeps signing in until you replace it.
  If you set `MEDVAULT_SSO_APP_REDIRECTS` yourself, add `medvault://` to it.
- **Android**: MedVault is a new app (`com.medvault.android`). Install it, sign
  in again, then uninstall ScanVault (see [android/README.md](../android/README.md)).
- **Kept as they were**, because changing them would break existing data:
  backup file names (`scanvault-backup-…svb`), the recovery key's
  `BEGIN SCANVAULT RECOVERY KEY` marker, the `scanvault.db` file inside `/data`,
  and the default backup folder for destinations saved without one.

## Quick start

```bash
git clone https://github.com/ryanbyte1701/medvault && cd medvault/server
docker compose up -d --build
open http://localhost:8080
```

First run walks you through:

0. **Setup code**: printed in the container log (`docker logs medvault`) when
   MedVault starts unconfigured. It stops anyone else on the network, or a
   web page in your browser, from claiming the vault before you do. You can
   preset it with `MEDVAULT_SETUP_CODE`.
1. **Sign-in**: username and password for the web/mobile UI.
2. **Encryption key**: a passphrase of 12+ characters (or click *Generate*
   for six words from the EFF list, about 77 bits). It is separate from the
   sign-in password.
3. **Recovery key file**: download `medvault-recovery-key.txt`, then
   upload it back to prove you saved it. Print it or keep it offline.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/setup-encryption-key.png" alt="First-run setup: set the encryption key"></td>
<td width="50%"><img src="docs/screenshots/setup-recovery-key.png" alt="First-run setup: save the recovery key file"></td>
</tr>
</table>

Data lives in the `medvault-data` volume (`/data` in the container).

The compose file publishes the port on `127.0.0.1` only. To use MedVault from
other devices put an HTTPS reverse proxy in front of it (Caddy, Traefik, nginx,
Tailscale Serve, your NAS's proxy). `FORWARDED_ALLOW_IPS` says who may set
`X-Forwarded-Proto`; the compose file trusts `127.0.0.1` and the Docker bridge
(`172.16.0.0/12`), which is where a proxy on the same host connects from. Set
it to your proxy's address if the proxy runs elsewhere. Over plain `http://`
the setup screen warns you that keys would cross the network in clear.

A bare `docker run -p 8080:8080` publishes plain HTTP on every interface of
the host. Use `-p 127.0.0.1:8080:8080` and a proxy instead, as the compose
files do.

**Synology NAS:** see [deploy/synology/README.md](deploy/synology/README.md)
for a Container Manager project with `/volume1` paths, PUID/PGID, a DSM reverse
proxy with HTTPS, and backup tips. Prebuilt multi-arch images (amd64 and arm64)
are published to `ghcr.io/ryanbyte1701/medvault` on every merge to `main`.

The container starts as root only to set the owner of `/data` to
`PUID:PGID` (default `10001`), then drops to that user. The compose files run
it with a read-only root filesystem, a small `/tmp` tmpfs, all capabilities
dropped except the few the entrypoint needs, and `no-new-privileges`.

### Locking and restarts

The master key only lives in memory. After a container restart the vault is
**locked**: sign in, then enter the encryption key (or upload the recovery
key file) to unlock. Scheduled backups pause while locked.

For unattended servers you can opt into auto-unlock with a Docker secret
(`MEDVAULT_PASSPHRASE_FILE`, see `docker-compose.yml`). The trade-off is that
anyone who has the host disk also has the key. A missing or unreadable file is
logged and the vault stays locked.

`MEDVAULT_AUTO_LOCK_MINUTES` (default `0`, off) locks the vault after that
many idle minutes. Sessions last at most 30 days and end after
`MEDVAULT_SESSION_IDLE_DAYS` (default 14) without use. Changing the sign-in
password signs out every other device; Settings also has *Sign out other
devices*. Sign-in, unlock and key checks are rate limited (5 free failures,
then growing delays, per client and per account). A browser or app that has
signed in to that account before holds its own random device token and is
limited per device instead, so failed guesses from strangers can't lock you
out of your own vault. Changing the password retires every device token.

New encryption keys are checked for strength: four or more random words, or
a long mix of letters, digits and symbols. Common passwords and repeated
characters are refused.

### Phones

Open the server's address on the phone and use **Add to Home Screen**. Outside
your LAN, put MedVault behind HTTPS (Caddy, Traefik, Tailscale Serve,
Cloudflare Tunnel) and set `MEDVAULT_PUBLIC_URL`.

### Single sign-on (SSO)

MedVault can sign you in through any OpenID Connect provider: Google,
Microsoft (personal or Entra ID), Authentik, Authelia, Keycloak, Synology SSO
Server, or anything else that publishes `/.well-known/openid-configuration`.
Password sign-in keeps working unless you turn it off.

1. **Settings > Single sign-on > Add provider.** Pick a preset, copy the
   redirect URI it shows (`<your address>/api/auth/sso/callback`) into the
   provider's app registration, and paste the client ID and secret back.
   MedVault checks the provider's configuration before saving.
2. **Link my account.** You confirm your MedVault password (adding a
   provider, linking an account and turning password sign-in off all ask for
   it, unless you signed in with SSO in the last 10 minutes), then sign in at
   the provider once; that identity is now
   tied to your MedVault login. Only linked identities can sign in, so being
   known to the provider is never enough on its own.
3. Optionally untick **Allow password sign-in**. MedVault refuses to do this
   until an account is linked, and turns it back on if the last link is
   removed. If the provider is ever down, start the container with
   `MEDVAULT_FORCE_LOCAL_LOGIN=1` to get password sign-in back.

**SSO does not unlock the vault.** It replaces the sign-in password only. The
encryption key never goes to the identity provider, so after a restart you
still enter the encryption key (or upload the recovery key file, or use
`MEDVAULT_PASSPHRASE_FILE`) exactly as before.

Notes:

- Set `MEDVAULT_PUBLIC_URL` when MedVault sits behind a reverse proxy, so the
  redirect URI matches what you registered.
- Self-hosted providers need a certificate MedVault trusts. For a private CA
  (for example a Synology self-signed certificate), mount the CA file and set
  `REQUESTS_CA_BUNDLE=/path/to/ca.pem`. Plain `http://` issuers are refused
  unless you set `MEDVAULT_OIDC_ALLOW_HTTP=1` (trusted LAN only).
- Instead of the UI you can configure one provider with environment variables:
  `MEDVAULT_OIDC_ISSUER`, `MEDVAULT_OIDC_CLIENT_ID`,
  `MEDVAULT_OIDC_CLIENT_SECRET` or `MEDVAULT_OIDC_CLIENT_SECRET_FILE`,
  and optionally `MEDVAULT_OIDC_NAME`, `MEDVAULT_OIDC_PRESET`
  (`google`, `microsoft`, `authentik`, `authelia`, `keycloak`, `synology`,
  `generic`) and `MEDVAULT_OIDC_SCOPES`.
- Client secrets entered in the UI are stored in the server's database (inside
  the `/data` volume and inside encrypted backups), not under the vault key,
  because sign-in has to work while the vault is locked. Use
  `MEDVAULT_OIDC_CLIENT_SECRET_FILE` with a Docker secret if you prefer.
- An identity signs in only through the provider entry it was linked with.
  Unlinking it, removing or disabling its provider, or pointing the provider
  at a different issuer or client ID ends the sessions it created.
- SAML is not supported. Every provider listed above speaks OpenID Connect.

### Directory sign-in (LDAPS)

If you already have a directory (Active Directory, Synology Directory Server,
Synology LDAP Server, FreeIPA or OpenLDAP), people can sign in with their
directory username and password on the normal sign-in form. The Android app
works with no changes because it uses the same password sign-in.

1. **Settings > Single sign-on > Directory sign-in > Set up.** Pick the
   directory type, enter the server (`ldaps://host`, or `ldap://host` for
   StartTLS), a service account and the base DN, and optionally the groups
   whose members may sign in. **Save and test** connects before saving.
2. **Link my account** with your directory username and password once. As with
   OIDC, only linked directory accounts can sign in.

How it is protected:

- **Always encrypted.** MedVault speaks LDAPS or LDAP with StartTLS (TLS 1.2+)
  and never plain LDAP. The certificate is checked against trusted CAs (the
  system's, or a CA certificate you paste) and the host name, or against a
  pinned SHA-256 fingerprint for a self-signed NAS certificate. The check runs
  before any password is sent. **Read from server** shows the fingerprint the
  server presents; compare it with the one your directory shows.
- MedVault finds the person with the service account, requires exactly one
  match (usernames are escaped against LDAP filter injection), checks the
  allowed groups (nested groups on Active Directory), then binds as that
  person. Empty passwords are refused, so an anonymous bind can't pass for a
  sign-in. Links use the account's permanent ID (`objectGUID`, `entryUUID` or
  `ipaUniqueID`), so a renamed account stays linked and a reused username does
  not inherit access.
- Failed attempts count against the same per-address and per-account limits as
  MedVault passwords. Setting up, changing or linking the directory needs your
  MedVault password (or an SSO sign-in in the last 10 minutes). Pointing it at
  a different server or base DN unlinks everyone; disabling, unlinking or
  removing it signs out the sessions it created.
- The service account password is stored like OIDC client secrets (in the
  database, write-only in the API). To keep it out of the database, use
  `MEDVAULT_LDAP_BIND_PASSWORD_FILE` with a Docker secret. The whole
  configuration can also come from `MEDVAULT_LDAP_URL`, `_BIND_DN`, `_BASE_DN`,
  `_PRESET` (`active_directory`, `synology_ldap`, `freeipa`, `openldap`),
  `_PIN_SHA256`, `_GROUPS` (separated by `;`) and `_NAME`.
- Directory sign-in never unlocks the vault. After a restart you still enter
  the encryption key.

## AI explanations (optional)

Off until an administrator turns it on in **Settings > AI explanations**. Then
each study has an **Explain or translate** button that can:

- **Explain** a report (and, if you pick them, some of its images) in plain,
  everyday language: what the terms and measurements mean, what the report
  itself flags for follow-up, and questions to ask your doctor. The model is
  told not to diagnose, judge severity or suggest treatment, and every answer
  carries a "not medical advice" notice.
- **Translate** a report into another language (machine translation; the
  original stays authoritative).

**Providers.** Anthropic Claude (default model `claude-opus-5-5`, with
Anthropic's server-side fallback if the model declines) or any server with an
OpenAI-style `/chat/completions` API: OpenAI, Azure, OpenRouter, or a model on
your own network such as Ollama (`http://ollama:11434/v1`), LM Studio or vLLM.
A local model keeps records on your network. Plain `http://` is accepted only
for local and private addresses.

**What protects the records.**

- **Nothing is sent automatically.** A request has two steps. *Prepare* builds
  the exact payload on the server and shows it to you: the report text (which
  you can edit), every image as it will be sent, and the instructions to the
  model. *Send* sends that payload and nothing else, only after you tick the
  confirmation. A preview is single-use, expires after 15 minutes, is tied to
  your session, and is discarded if the vault locks or the AI settings change.
- **Identifiers are removed first** (on by default). From report text:
  the patient's name, birth date and MRN, accession and study numbers, the
  referring clinician and facility (taken from the vault's own records and
  DICOM tags), plus labeled fields such as `MRN:`, `DOB:` or `Patient:`,
  clinician names (`Dr. …`, `… MD`, `signed by …`), phone numbers, e-mail
  addresses, street addresses, ZIP codes and every full date (the year is kept,
  as in `[DATE 2024]`). This is best-effort pattern matching, which is why you
  review the text before it goes. File names are never sent.
- **Images are re-rendered from pixels.** DICOM images go out as JPEGs made
  from the pixel data only, so the DICOM header (name, ID, dates, institution)
  never leaves. Text that a scanner burned into the pixels does; images flagged
  `BurnedInAnnotation=YES` get a warning. Photos are re-encoded without their
  EXIF data (location, camera, time). Scanned PDFs without a text layer can't
  be cleaned, so they are left out unless you turn off identifier removal.
- **The API key** is sealed with the vault's master key like backup
  credentials, is write-only through the API, and is re-encrypted when the
  master key is replaced. Changing the provider or endpoint drops the saved
  key, so a new endpoint can't receive the old one. Changing AI settings needs
  an administrator and their password (or a fresh SSO sign-in).
- **Audit log.** Every settings change, connection test and request is
  recorded (who, when, endpoint, model, which study and files, how many
  characters and images, whether identifiers were removed or the text edited,
  a SHA-256 of the payload, and the outcome), encrypted like other records.
  The report text and the answer are not stored. See **Settings > AI
  explanations > Activity log** or `GET /api/ai/audit`.
- Report text is wrapped as data and the model is told to ignore instructions
  inside it. Answers are shown as plain text, never as HTML.
- `MEDVAULT_AI=off` removes the feature entirely, for deployments where
  policy forbids sending records to any outside service.

**HIPAA and BAAs.** Sending a patient's records to an AI provider is a
disclosure to that provider. For your own or your family's records that is
your choice. A covered entity (a practice, clinic or billing service) must not
send PHI to a provider without a **business associate agreement**, even with
identifiers removed, because removal here is best-effort and doesn't meet
HIPAA's de-identification standard on its own. Anthropic and OpenAI offer BAAs
(and zero data retention) to eligible API customers; check your provider's
data use and retention terms first. A model that runs on your own network
avoids the question.

## LabsVault: lab results

Each patient record has two tabs: **Scans** (imaging studies) and **Labs**
(lab results). Open a patient, switch to **Labs** and drop in a lab report PDF.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/labs.png" alt="Lab results: tests grouped by panel with latest value, flag and a sparkline"><br><sub><b>Lab results.</b> Latest value, flag and trend for every test.</sub></td>
<td width="50%"><img src="docs/screenshots/labs-trend.png" alt="Glucose over time with the reference range shaded"><br><sub><b>Trend.</b> One test over time, reference range shaded, out-of-range points marked.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/labs-review.png" alt="Review screen with every value read from the PDF, editable"><br><sub><b>Review.</b> Nothing is graphed until you check what was read and save it.</sub></td>
</tr>
</table>

- **Labcorp** (both the "Result / Flag / Units / Reference Interval" layout
  and the newer "Current Result and Flag / Previous Result and Date" one),
  **Quest Diagnostics** and **Sonora Quest Laboratories** ("In Range / Out Of
  Range / Reference Range / Lab") are recognized by their table layout. Other
  labs fall back to a generic reader, and you can always type results in.
- **Scans and photos** are read with Tesseract OCR, which the Docker image
  includes (build with `--build-arg MEDVAULT_OCR=0` to leave it out). OCR
  results are marked for extra checking.
- **Review first.** A new report is a draft. You see every row next to a link
  to the PDF, can fix values, units, ranges and flags, untick rows, add rows,
  pick the right test for anything not recognized, and only then save. A
  warning appears if the report's name or date of birth doesn't match the
  patient you are saving to.
- **Previous results** that Labcorp prints beside each value can be kept too,
  so a single report already gives a short trend.
- **Tests are matched** to about 80 common analytes (metabolic panel, lipids,
  CBC, A1c, thyroid, vitamins, iron and more) with LOINC codes, so "GLUCOSE",
  "Glucose, Serum" and "Glucose 01" land on the same graph.
- **Stored like everything else**: values and report details are sealed with
  the master key, the original PDF is kept as an encrypted file in a "lab
  report" study on the patient's timeline, and both are included in backups,
  key changes and `tools/restore.py` (which writes `lab-results.csv` per
  patient). **Export CSV** on the Labs page downloads every value.

Nothing leaves the server: parsing and OCR run locally.

## Backup destinations

Every backup is a single `scanvault-backup-<vault id>-YYYYMMDD-HHMMSSZ-<rand>.svb`
file, encrypted with your master key before upload. Each destination has its
own schedule (hours, `0` = manual; a failed run is retried after an hour) and
retention (keep last N). Retention only deletes backups of the same vault, so
several servers can share a folder. Backups from 0.1 (no vault id in the name)
are never pruned automatically.

The archive is streamed straight into the encryption (no plaintext tar on
disk) and is a consistent snapshot: files deleted while a backup runs are
removed only after it finishes. Session tokens are never included.

| Destination | Auth options | Notes |
|---|---|---|
| **Google Drive** | Google account (OAuth, `drive.file` scope) or service account JSON | For OAuth create a *Web application* client in Google Cloud Console, enable the Drive API, add the redirect URI shown in the form, then click *Connect*. Service accounts need a Shared Drive folder shared with them. Uploads are resumable in 8 MiB chunks. |
| **Box** | Box account (OAuth 2.0) or Custom App with Client Credentials Grant | Rotating refresh tokens are persisted after each use. Files over 50 MB use chunked upload sessions with SHA-1 digests. |
| **OneDrive** | Microsoft account or work/school (Entra ID app, delegated `Files.ReadWrite.AppFolder offline_access`) | Register an app, add the redirect URI shown in the form as a *Web* platform, create a client secret, then click *Connect*. Backups go to the app's own folder (`Apps/<app name>`); the token can't read the rest of the drive. Upload sessions in 10 MiB chunks. Rotated refresh tokens are saved. **Upgrading from 0.1:** add the narrower permission to the app registration and click *Connect* again; backups made before the upgrade stay in the drive root (they aren't listed or pruned any more, so move them into `Apps/<app name>` or delete them yourself). |
| **Dropbox** | Dropbox app (scoped, App folder or Full Dropbox), offline refresh token | Permissions: `files.content.write`, `files.content.read`, `files.metadata.read`. Files over 150 MB use upload sessions. |
| **S3 / object storage** | Access key + secret (required; the host's own credentials are never used) | Presets for Amazon S3, Backblaze B2, Wasabi, Cloudflare R2, Synology C2 and MinIO, or any `https://` endpoint URL. Multipart uploads, optional storage class and prefix. Bucket versioning or object lock is recommended. With a write-only key set *Keep last* to 0 and expire old backups with a lifecycle rule. |
| **SFTP / SCP** | Password and/or private key (Ed25519, ECDSA, RSA) | The first *Test* only fetches and pins the server's host key, without signing in; compare the fingerprint it shows with the server's, then press *Test* again. A changed key blocks the connection, and changing the host or port asks for the password or key again. Both protocols upload to `.part` and rename only a complete file; failed uploads are cleaned up. |
| **SMB share** | Username + password (`DOMAIN\user` supported) | SMB 2/3 to Windows, Synology, QNAP, TrueNAS or Samba, SMB3 encryption is required unless you turn it off. Writes `.part` then renames. |
| **WebDAV / Nextcloud** | Username + password or app password | HTTPS only. Nextcloud/ownCloud (`…/remote.php/dav/files/USER`), Synology WebDAV Server, Koofr, pCloud and others. A self-signed certificate is pinned by SHA-256 fingerprint on the first *Test* instead of turning checks off. Creates folders and uploads `.part` then MOVE. |
| **USB / local disk** | None | Any folder mounted into the container under `/backups` (USB drive, second disk, NFS mount); other paths are refused. By default it refuses to run if no disk is mounted there, so backups never fill the system drive. |

You can also click **Download backup** to save an encrypted `.svb` locally.

## Emergency restore

**Into MedVault**: on a fresh install choose *Restore from a backup*, enter
the setup code, upload the `.svb` and your recovery key file, and choose a new
sign-in. Restored destinations start paused, so the new server doesn't write
to (and prune) the old one's destinations until you turn them back on.

By default backups can only be opened with the recovery key file. Settings ›
Encryption › *Allow restoring backups with the encryption key alone* adds a
passphrase-wrapped copy of the key to new backups (convenient, but a stolen
backup can then be attacked by guessing the passphrase offline).

**Over a running vault** (Backups › Restore): patients, studies and files are
replaced with the backup's; logins, sessions, the current encryption key,
settings, destinations and backup history stay as they are.

**Without MedVault** (e.g. years later, server gone):

```bash
pip install cryptography
python3 tools/restore.py --backup scanvault-backup-20261126-213000Z.svb \
    --key medvault-recovery-key.txt --out ./restored
```

This writes `restored/<Patient (DOB)>/<date title - center>/<files>` plus a
`patients.json` index (always written, even if some files fail; those are
listed and the tool exits with status 1). Use `--passphrase` instead of `--key`
to be prompted for the encryption key, for backups made with passphrase
restore turned on.

## Security design

- **Master key (MK)**: 32 random bytes. The passphrase is stretched with scrypt
  (N=2^17, r=8, p=1; older keystores are upgraded at the next unlock) and wraps
  the MK with AES-256-GCM in `keystore.json`. Changing the passphrase re-wraps
  the MK, so data, backups and the recovery file stay valid.
- **Key rotation**: Settings › Encryption › *Replace the master key* re-encrypts
  every file, preview and record under a new MK and issues a new recovery key
  file. The old recovery file then opens nothing made afterwards (it still
  opens backups made before). The change is journaled, so an interrupted
  rotation is finished or rolled back at the next start.
- **Recovery key file**: the MK in base32 with a 4-byte checksum and a
  fingerprint, so typos and mismatched vaults are caught.
- **Files**: streamed AES-256-GCM in 1 MiB chunks with a per-file HKDF subkey.
  The nonce encodes the chunk counter and a final-chunk flag, which detects
  truncation and reordering. The file id is bound as associated data, so blobs
  can't be swapped between records.
- **Metadata**: patient names, DOB, MRN, notes, study details, file names,
  file digests and DICOM tags are sealed per row (bound to the row id). The
  database keeps only a keyed HMAC of each file's SHA-256 for duplicate
  detection, so it can't be used to confirm that a known document is in the
  vault. Row counts, sizes and timestamps are not hidden.
- **Processing**: uploads are streamed (after authentication, with size
  limits) into scratch files encrypted with a random key that exists only in
  memory and are unlinked on creation; zip members and DICOM decoding use the
  same scratch files, so no plaintext reaches the disk. Zip and DICOM
  decompression bombs are refused (per-member and total limits, frame size
  checks, one frame decoded at a time).
- **Web**: HttpOnly SameSite=Strict session cookie plus a required
  `X-MedVault` header on every cookie-authenticated state-changing request.
  The browser never sees the session token (it is only returned in JSON to API
  clients). JSON endpoints only accept `application/json`. Content-Security-Policy
  and (over HTTPS) HSTS on every page. Decrypted content, thumbnails and
  renders are `no-store`. Uploaded content is served inline only for images
  and PDFs; everything else is forced to download. The service worker never
  caches `/api/` responses. `/api/docs` is off unless `MEDVAULT_API_DOCS=1`.
  The container runs as a non-root user.
- **SSO**: OpenID Connect authorization code flow with PKCE (S256), `state`
  and `nonce`. ID tokens are checked against the provider's JWKS (asymmetric
  algorithms only), issuer, audience, expiry and nonce. The browser that
  started a sign-in is bound to it with a short-lived cookie; the session is
  then issued by a same-origin request that trades a one-time, 2-minute ticket.
  Identities are matched by issuer and subject, never by e-mail.

### HIPAA and privacy notes

- Keeping your own or your family's records generally isn't covered by HIPAA.
  If a covered entity (a practice, clinic or billing service) uses MedVault for
  patients, it is responsible for HIPAA's administrative, physical and technical
  safeguards. That includes a BAA with Google or Box even though they only
  receive ciphertext, plus access logging, its own risk analysis and backups of
  the recovery key.
- Cloud providers see backup sizes, times and file names (which contain no PHI).
- There is no key escrow. If you lose both the encryption key and the recovery
  key file, the data cannot be recovered.
- The optional AI explanations send what you approve to the AI provider you
  configure. A covered entity needs a BAA with that provider first; see
  [AI explanations](#ai-explanations-optional).

### Activity log

Each entry's details (names, file names, address, browser) are encrypted to
the log's own X25519 public key, so sign-ins and failed attempts are recorded
even while the vault is locked; the private key is sealed with the master key,
so reading the log needs the vault unlocked. Only the time, action name and
the random user, patient and study ids stay in the clear, like the ids the
other tables already keep. Entries form a SHA-256 hash chain, and while the
vault is unlocked each new entry (and, at unlock, the newest entry written
while locked) is signed with an HMAC key that is also sealed with the master
key. **Activity > Check integrity** walks the chain and reports edited,
reordered, missing or truncated entries. Views are recorded at most once per
person and item per 15 minutes; DICOM slice rendering and thumbnails are not
logged. Administrators see everyone's activity; other accounts see their own.
Restoring over a running vault keeps the local log and adds a restore entry;
a fresh-install restore brings back the backup's log. `tools/restore.py`
writes the decrypted log to `activity-log.json`.

## API (for the Android app and scripts)

Interactive docs: set `MEDVAULT_API_DOCS=1`, then `http://localhost:8080/api/docs`.
Authenticate with `POST /api/auth/login {username, password}` → `{token, expires_at}`
(the token is in the body for API clients, i.e. requests without the browser's
`X-MedVault` header), then send `Authorization: Bearer <token>`. Errors are
`{"error": "...", "code"?: "..."}`, including validation errors (400). Too many
failed sign-ins or key checks return **429** with `Retry-After`. A successful
password sign-in also returns `device`: send it back as `device` in later
`/api/auth/login` bodies so the per-account lockout never applies to this
app (each device gets its own token). Changes return **503**
`{code: "maintenance"}` while the master key is being changed; sign-in and
reads keep working until the re-encryption itself starts. One upload request
takes at most 500 files.
A locked vault returns **423** `{code: "locked"}`; unlock with
`POST /api/vault/unlock {passphrase}`.

**Activity log.** `GET /api/activity` returns `{entries, next_before}`,
newest first, with filters `user_id`, `patient_id`, `study_id`, `action` (a
name like `file.download`, a prefix like `file.`, or several, comma
separated), `q` (text search), `since`, `until` (dates or ISO times), `limit`
and `before` (paging). `GET /api/activity/filters` lists people and actions,
`GET /api/activity/export?format=csv|json` downloads it (same filters), and
`GET /api/activity/verify` checks the chain (administrators). Send a
`User-Agent` starting with `MedVault-Android` so entries show the app.

**SSO from an app.** `GET /api/status` lists `sso: [{id, name, preset}]` and
`local_login`. To sign in with a provider:

1. Make a PKCE pair: `code_verifier` (43 to 128 random URL-safe characters)
   and `code_challenge = base64url(sha256(code_verifier))` without padding.
2. Open `GET /api/auth/sso/{id}/start?app_redirect=medvault://sso&app_state=<random>&code_challenge=<challenge>`
   in a browser tab (Android Custom Tab, iOS ASWebAuthenticationSession).
   `app_redirect` must start with a prefix from `MEDVAULT_SSO_APP_REDIRECTS`
   (default `medvault://`).
3. After the provider, MedVault shows its own confirmation page ("Sign in
   to the MedVault app?") in the tab. Only when the person taps Continue does
   it redirect to `medvault://sso?ticket=…&state=<app_state>`. Failures and
   Cancel go to `medvault://sso?error=…&state=…`. Check `state`, and ignore
   callbacks when no sign-in is in progress.
4. `POST /api/auth/sso/exchange {ticket, code_verifier}` within 2 minutes
   returns `{token, expires_at, unlocked}`, the same as password sign-in.
   Unlock the vault with the encryption key as usual if `unlocked` is false.

What protects this flow: PKCE stops another app that *intercepts* the
redirect from using the ticket. It does not stop another app on the phone from
*starting its own* sign-in, because no app owns the `medvault://` scheme. The
confirmation page is the defence against that, and Google and Microsoft are
also asked to show their account picker (`prompt=select_account`). If you
control a fixed domain for the app, you can instead list a verified Android App
Link such as `https://app.example.com/sso` in `MEDVAULT_SSO_APP_REDIRECTS`;
https entries match scheme, host and port exactly.

| Method | Path | |
|---|---|---|
| GET | `/api/health`, `/api/status` | liveness; setup/lock/auth state |
| GET/POST | `/api/patients` | list (with `study_count`, `file_count`) / create `{name, date_of_birth?, sex?, mrn?, notes?}` |
| GET/PUT/DELETE | `/api/patients/{id}` | |
| GET/POST | `/api/patients/{id}/studies` | `{title, modality?, study_date?, facility?, description?}` |
| POST | `/api/patients/{id}/import` | multipart `file` (repeatable). Auto-groups DICOM, expands zips. |
| GET/PUT/DELETE | `/api/studies/{id}` | |
| GET/POST | `/api/studies/{id}/files` | list / multipart `file` (repeatable) |
| GET | `/api/files/{id}`, `/content`, `/thumbnail` | metadata, decrypted bytes, JPEG preview |
| GET | `/api/files/{id}/render?wc=&ww=&frame=` | DICOM rendered with a window center/width in modality units (HU for CT). `X-Window-*`, `X-Default-*`, `X-Min/Max`, `X-Frames`, `X-Modality` headers |
| GET | `/api/auth/sso/{id}/start` | begin SSO sign-in (browser navigation; apps add `app_redirect`, `app_state`, `code_challenge`) |
| POST | `/api/auth/sso/exchange` | `{ticket, code_verifier?}` → session |
| GET/PUT/DELETE | `/api/ldap/config` | directory sign-in settings (bind password write-only; PUT tests the connection and needs `password`) |
| POST | `/api/ldap/link` | `{directory_username, directory_password, password}` |
| POST | `/api/ldap/fingerprint` | `{url}` → `{sha256}` of the certificate the server presents |
| POST | `/api/auth/sso/{id}/link` | signed in: returns `{url}` to link a provider account |
| GET | `/api/sso/config` | providers (secrets write-only), redirect URI, presets, your linked accounts |
| POST/PUT/DELETE | `/api/sso/providers[/{id}]` | `{preset, name, issuer?, fields?, client_id, client_secret?, scopes?, enabled?}` |
| PUT | `/api/sso/settings` | `{local_login: bool}` |
| DELETE | `/api/sso/identities/{id}` | unlink |
| GET | `/api/vaccines/info` | VacTrack: OCR available?, vaccine groups with reminder rules, vaccine names, CVX codes, sites, routes |
| GET | `/api/patients/{id}/vaccines` | `{doses, groups: [{id, label, doses, last_date, next_due, how, status}], due, next_due, drafts, imports}` |
| POST | `/api/patients/{id}/vaccines/import` | multipart `file` (repeatable) and/or `qr` (SMART Health Card QR text) → draft with `doses`, `warnings` |
| POST | `/api/patients/{id}/vaccines/dose` | `{vaccine, date, cvx?, groups?, dose_number?, lot?, manufacturer?, site?, route?, given_by?, location?, next_due?, series_complete?, notes?}` |
| GET/PUT/DELETE | `/api/vaccines/{id}` | a dose, or a draft import (PUT `{doses, save: true}` saves it) |
| GET | `/api/patients/{id}/vaccines/export.csv` | every saved dose |
| GET | `/api/vitals/info` | Vitals: arms, positions, temperature sites, labels and ranges |
| GET | `/api/patients/{id}/vitals` | `{readings, latest: {bp, pulse, spo2, temp}, alerts, avg30}`; each reading has `bp_category`, `spo2_level`, `temp_level`, `pulse_level` |
| POST | `/api/patients/{id}/vitals` | `{taken_at: "2026-12-09T07:30", systolic?, diastolic?, pulse?, spo2?, temp?, temp_unit?: "C"\|"F", temp_site?, arm?, position?, device?, notes?}` (at least one measure) |
| GET/PUT/DELETE | `/api/vitals/{id}` | one reading (PUT changes only the fields sent) |
| GET | `/api/patients/{id}/vitals/export.csv` | every reading, oldest first |
| POST | `/api/patients/{id}/vitals/sync` | From a phone: `{source: "health_connect"\|"healthkit"\|"other", readings: [{external_id, taken_at, systolic?, diastolic?, pulse?, spo2?, temp?, temp_unit?, temp_site?, arm?, position?, device?, app?, kind?: "daily", spo2_min?, spo2_samples?, notes?}]}`, at most 5,000 per call. Safe to repeat: returns `{added, updated, unchanged, duplicate, ignored, invalid, errors}` |
| POST | `/api/patients/{id}/vitals/import` | multipart `file` (Apple Health export.zip / export.xml, or CSV): `{token, source, name, summary, result}`; nothing saved yet |
| POST | `/api/patients/{id}/vitals/import/{token}` | saves a reviewed import (tokens last 30 minutes) |
| GET | `/api/patients/{id}/vitals/imports` | each file import and phone sync, with its reading count and dates |
| DELETE | `/api/patients/{id}/vitals/imports/{import_id}` | removes every reading that import (or sync) added |
| GET | `/api/labs/info` | LabsVault: OCR available?, known labs, analyte catalog (`key`, `name`, `loinc`, `panel`) |
| POST | `/api/patients/{id}/labs/upload` | multipart `file` (one PDF or photo) → draft report with parsed `rows`, `warnings` |
| GET/POST | `/api/patients/{id}/labs/reports` | list / create a hand-entered report `{lab?, collected?, rows?, save?}` |
| GET/PUT/DELETE | `/api/labs/reports/{id}` | PUT `{collected, reported?, lab?, ordering_provider?, rows: [{name, value, unit?, ref_low?, ref_high?, ref_text?, flag?, analyte?, include?}], save: true, import_previous?}`; DELETE also removes the PDF unless `?keep_file=1` |
| GET | `/api/patients/{id}/labs/analytes` | every test with `latest`, `count`, `spark` |
| GET | `/api/patients/{id}/labs/analytes/{key}` | `{name, loinc, units, points: [{date, value, value_num, unit, ref_low, ref_high, flag, lab_name, source}]}` |
| GET | `/api/patients/{id}/labs/export.csv` | all saved values |
| GET/PUT | `/api/prefs` | `{theme: system\|light\|dark, dark_color: "#rrggbb"}` per user |
| POST | `/api/auth/logout-others` | sign out every other session |
| GET/PUT | `/api/vault/settings` | `{passphrase_restore: bool}` |
| POST | `/api/vault/rekey` | `{passphrase, new_passphrase?}` → `{recovery_key, fingerprint}` |
| GET/POST/PUT/DELETE | `/api/backups/targets[/{id}]` | destinations (secrets are write-only) |
| POST | `/api/backups/run`, `/api/backups/targets/{id}/run`, `/test` | |
| GET | `/api/backups/runs`, `/api/backups/download` | history; encrypted `.svb` download |
| GET/PUT | `/api/ai/settings` | `{enabled, provider: anthropic\|openai, base_url?, model, api_key? (write-only), clear_key?, default_language, password}`; GET returns `key_set`, never the key. PUT is admin-only and needs `password` |
| POST | `/api/ai/test` | admin: one-word test request, no record data |
| POST | `/api/ai/prepare` | `{study_id, file_ids, task: explain\|translate, language?, remove_identifiers? (default true), question?}` → the exact payload for review: `{token, provider, endpoint, model, text, context, question, images: [{label, data_url}], pdfs, removed, warnings, instructions, disclaimer}`. Sends nothing |
| POST | `/api/ai/send` | `{token, confirm: true, text?}` (text: the reviewed, possibly edited report text) → `{text, model, disclaimer, truncated}`. The token is single-use and expires in 15 minutes |
| GET | `/api/ai/audit?limit=` | AI activity log, newest first |

Files: `{id, study_id, patient_id, filename, content_type, size_bytes, kind: image|report|dicom|other, has_thumbnail, sha256, uploaded_at, dicom?}`.

## Development

```bash
pip install -r requirements-dev.txt
MEDVAULT_DATA=./data uvicorn app.main:app --reload --port 8080
pytest -q                     # crypto, API, restore tool, every backup destination
python3 tools/build_demo.py preview/index.html   # self-contained clickable demo, sample data only
python3 tools/screenshots.py  # regenerate docs/screenshots (needs playwright; dark theme, sample data)
```
