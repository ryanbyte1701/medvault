#!/usr/bin/env python3
"""MedVault emergency restore: decrypt a backup WITHOUT running MedVault.

    pip install cryptography
    python3 tools/restore.py --key medvault-recovery-key.txt \
        --backup scanvault-backup-20261126-213000Z.svb --out ./restored

Instead of --key you can pass --passphrase (you will be prompted). That only
works for backups made with "passphrase restore" turned on in Settings.

Output:
    restored/
      patients.json                 # every patient, study, file and lab result record
      activity-log.json             # who did what and when (decrypted)
      Jane Doe (1980-04-02)/
        2026-03-14 MR Knee - Lakeside Imaging/
          report.pdf
          IM000001.dcm ...
        lab-results.csv             # LabsVault values, one row per result
        dental.json                 # DentalVault: dentists, visits, procedures, restorations, invoices
        vaccinations.json           # VacTrack: every dose (vaccine, date, lot, who gave it, next due)
        vitals.csv                  # Vitals: blood pressure, pulse, SpO2, temperature readings
Add --vault-only to just extract the encrypted vault (to import into a new
MedVault via setup > Restore instead).
"""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import audit, backup, crypto  # noqa: E402


def safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name or "").strip(" .")
    return name[:120] or "unnamed"


def unique(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup", required=True, type=Path)
    ap.add_argument("--key", type=Path, help="recovery key text file")
    ap.add_argument("--passphrase", action="store_true", help="prompt for the encryption key instead (only if the backup allows it)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--vault-only", action="store_true")
    a = ap.parse_args()
    try:
        return restore(ap, a)
    except crypto.CryptoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: {exc.filename or exc}: file not found", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


def restore(ap, a) -> int:
    hdr = backup.read_header(a.backup)
    print(f"Backup of vault {hdr['vault_id']} made {hdr['created']} (key fingerprint {hdr['fingerprint']})")
    if a.key:
        mk = backup.master_key_for(a.backup, recovery_text=a.key.read_text(errors="replace"))
    elif a.passphrase:
        mk = backup.master_key_for(a.backup, passphrase=getpass.getpass("Encryption key: "))
    else:
        ap.error("give --key FILE or --passphrase")

    a.out.mkdir(parents=True, exist_ok=True)
    # The extracted vault is still encrypted (sealed records, .enc blobs), so
    # it is kept next to the output rather than in the system temp dir.
    work = a.out / ".vault" if a.vault_only else Path(tempfile.mkdtemp(prefix=".sv-restore-", dir=a.out))
    try:
        backup.extract_archive(a.backup, mk, work)
        if a.vault_only:
            print(f"Encrypted vault extracted to {work}")
            return 0
        return export(mk, work, a.out)
    finally:
        if not a.vault_only:
            shutil.rmtree(work, ignore_errors=True)


LAB_COLS = ["date", "name", "loinc", "value", "unit", "flag", "ref_low", "ref_high", "ref_text", "lab_name", "source"]


def lab_results(db, mk: bytes, pid: str, failed: list) -> list[dict]:
    """Saved LabsVault results for one patient (none in backups made before LabsVault)."""
    try:
        reports = db.execute("SELECT * FROM lab_reports WHERE patient_id=? AND status='saved'", (pid,)).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for rep in reports:
        try:
            rd = crypto.open_json(mk, rep["blob"], f"labreport:{rep['id']}")
        except crypto.CryptoError as exc:
            failed.append(f"lab report {rep['id']}: {exc}")
            continue
        for r in db.execute("SELECT * FROM lab_results WHERE report_id=?", (rep["id"],)):
            try:
                d = crypto.open_json(mk, r["blob"], f"labresult:{r['id']}")
            except crypto.CryptoError as exc:
                failed.append(f"lab result {r['id']}: {exc}")
                continue
            out.append({**d, "lab_name": rd.get("lab_name"), "report_id": rep["id"]})
    out.sort(key=lambda d: (d.get("date") or "", d.get("name") or ""))
    return out


def dental_records(db, mk: bytes, pid: str, failed: list) -> dict:
    """DentalVault records of one patient, grouped by kind (saved ones only)."""
    out: dict = {}
    try:
        rows = db.execute("SELECT * FROM dental_records WHERE patient_id=? AND status='saved'", (pid,)).fetchall()
    except sqlite3.OperationalError:
        return out  # made before DentalVault existed
    for r in rows:
        try:
            d = crypto.open_json(mk, r["blob"], f"dental:{r['id']}")
        except crypto.CryptoError as exc:
            failed.append(f"dental record {r['id']}: {exc}")
            continue
        out.setdefault(r["kind"] + "s", []).append({"id": r["id"], **d})
    for v in out.values():
        v.sort(key=lambda d: d.get("date") or "")
    return out


def vaccinations(db, mk: bytes, pid: str, failed: list) -> list[dict]:
    """VacTrack doses of one patient, oldest first (saved ones only)."""
    try:
        rows = db.execute("SELECT * FROM vaccine_records WHERE patient_id=? AND kind='dose' AND status='saved'", (pid,)).fetchall()
    except sqlite3.OperationalError:
        return []  # made before VacTrack existed
    out = []
    for r in rows:
        try:
            out.append({"id": r["id"], **crypto.open_json(mk, r["blob"], f"vaccine:{r['id']}")})
        except crypto.CryptoError as exc:
            failed.append(f"vaccination {r['id']}: {exc}")
    return sorted(out, key=lambda d: d.get("date") or "")


VITAL_COLS = ["taken_at", "systolic", "diastolic", "pulse", "spo2", "temp_c", "temp_unit", "temp_site", "arm", "position", "device", "notes"]


def vitals(db, mk: bytes, pid: str, failed: list) -> list[dict]:
    """Vitals readings of one patient, oldest first."""
    try:
        rows = db.execute("SELECT * FROM vital_readings WHERE patient_id=?", (pid,)).fetchall()
    except sqlite3.OperationalError:
        return []  # made before Vitals existed
    out = []
    for r in rows:
        try:
            out.append({"id": r["id"], **crypto.open_json(mk, r["blob"], f"vital:{r['id']}")})
        except crypto.CryptoError as exc:
            failed.append(f"vitals reading {r['id']}: {exc}")
    return sorted(out, key=lambda d: d.get("taken_at") or "")


def export(mk: bytes, work: Path, out: Path) -> int:
    db = sqlite3.connect(work / "scanvault.db")
    db.row_factory = sqlite3.Row
    index, failed = [], []
    n = 0
    try:
        for p in db.execute("SELECT * FROM patients"):
            try:
                pd = crypto.open_json(mk, p["blob"], f"patient:{p['id']}")
            except crypto.CryptoError as exc:
                failed.append(f"patient {p['id']}: {exc}")
                continue
            pdir = out / safe(f"{pd.get('name')}" + (f" ({pd['date_of_birth']})" if pd.get("date_of_birth") else ""))
            prec = {**pd, "id": p["id"], "studies": []}
            for s in db.execute("SELECT * FROM studies WHERE patient_id=?", (p["id"],)):
                try:
                    sd = crypto.open_json(mk, s["blob"], f"study:{s['id']}")
                except crypto.CryptoError as exc:
                    failed.append(f"study {s['id']}: {exc}")
                    continue
                label = " ".join(x for x in (sd.get("study_date") or sd.get("uploaded"), sd.get("title")) if x)
                if sd.get("facility"):
                    label += f" - {sd['facility']}"
                sdir = pdir / safe(label)
                sdir.mkdir(parents=True, exist_ok=True)
                srec = {**sd, "id": s["id"], "files": []}
                for f in db.execute("SELECT * FROM files WHERE study_id=?", (s["id"],)):
                    dst = None
                    try:
                        fd = crypto.open_json(mk, f["blob"], f"file:{f['id']}")
                        src = work / "files" / f["id"][:2] / f"{f['id']}.enc"
                        dst = unique(sdir / safe(fd.get("filename") or f["id"]))
                        with open(src, "rb") as i, open(dst, "wb") as o:
                            crypto.decrypt_stream(mk, i, o, f"file:{f['id']}".encode())
                    except (crypto.CryptoError, OSError) as exc:
                        if dst is not None:
                            dst.unlink(missing_ok=True)
                        failed.append(f"file {f['id']} ({sd.get('title')}): {exc}")
                        continue
                    sha = fd.get("sha256") or (f["sha256"] if not str(f["sha256"]).startswith("h1:") else None)
                    srec["files"].append({**fd, "id": f["id"], "kind": f["kind"], "sha256": sha, "path": str(dst.relative_to(out))})
                    n += 1
                prec["studies"].append(srec)
            prec["lab_results"] = lab_results(db, mk, p["id"], failed)
            if prec["lab_results"]:
                pdir.mkdir(parents=True, exist_ok=True)
                with open(pdir / "lab-results.csv", "w", newline="") as fh:
                    w = csv.writer(fh)
                    w.writerow(LAB_COLS)
                    for r in prec["lab_results"]:
                        w.writerow([r.get(k, "") if r.get(k) is not None else "" for k in LAB_COLS])
            dental = dental_records(db, mk, p["id"], failed)
            if dental:
                prec["dental"] = dental
                pdir.mkdir(parents=True, exist_ok=True)
                (pdir / "dental.json").write_text(json.dumps(dental, indent=2))
            vax = vaccinations(db, mk, p["id"], failed)
            if vax:
                prec["vaccinations"] = vax
                pdir.mkdir(parents=True, exist_ok=True)
                (pdir / "vaccinations.json").write_text(json.dumps(vax, indent=2))
            vit = vitals(db, mk, p["id"], failed)
            if vit:
                prec["vitals"] = len(vit)
                pdir.mkdir(parents=True, exist_ok=True)
                with open(pdir / "vitals.csv", "w", newline="") as fh:
                    w = csv.writer(fh)
                    w.writerow(VITAL_COLS)
                    for x in vit:
                        w.writerow(["" if x.get(k) is None else x.get(k) for k in VITAL_COLS])
            index.append(prec)
        export_activity(mk, db, out)
    finally:
        db.close()
        (out / "patients.json").write_text(json.dumps(index, indent=2))
    print(f"Restored {len(index)} patients and {n} files to {out}")
    if failed:
        print(f"{len(failed)} item(s) could not be restored:", file=sys.stderr)
        for line in failed:
            print("  " + line, file=sys.stderr)
        return 1
    return 0


def export_activity(mk: bytes, db: sqlite3.Connection, out: Path) -> None:
    """Decrypt the activity log (if the backup has one) into activity-log.json."""
    try:
        cfg = db.execute("SELECT value FROM config WHERE key=?", (audit.KEYS_CFG,)).fetchone()
        rows = db.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()
    except sqlite3.OperationalError:
        return  # made before the activity log existed
    if not cfg or not rows:
        return
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    keys = crypto.open_json(mk, audit._unb64(json.loads(cfg[0])["sealed"]), "audit-keys")
    priv = X25519PrivateKey.from_private_bytes(audit._unb64(keys["priv"]))
    entries, prev, broken = [], audit.GENESIS, []
    for r in rows:
        try:
            d = audit.decrypt_details(priv, r["blob"], r["seq"])
        except crypto.CryptoError:
            d = None
        h = audit.chain_hash(r["prev"], r["seq"], r["ts"], r["action"], r["user_id"], r["patient_id"], r["study_id"], r["blob"])
        if r["prev"] != prev or h != r["hash"]:
            broken.append(r["seq"])
        prev = r["hash"]
        entries.append({"seq": r["seq"], "at": r["ts"], "action": r["action"], "label": audit.label(r["action"]), "user_id": r["user_id"],
                        "patient_id": r["patient_id"], "study_id": r["study_id"], "details": d, "hash": r["hash"]})
    (out / "activity-log.json").write_text(json.dumps({"chain_ok": not broken, "broken_at": broken[:50], "entries": entries}, indent=2))
    print(f"Wrote {len(entries)} activity log entries" + (f" ({len(broken)} fail the hash chain check)" if broken else ""))


if __name__ == "__main__":
    sys.exit(main())
