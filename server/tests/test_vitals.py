"""Vitals: blood pressure, pulse, SpO2 and temperature readings, their
labels, and that they are encrypted, re-keyed, backed up and restored like
everything else."""
import pytest
from fastapi.testclient import TestClient

from conftest import SETUP

from app import main
from app import vitals as V
from app.store import Store

PASS = "lantern-orbit-cedar-quill-x"
PW = "pw-1234567890"


@pytest.fixture()
def vault(tmp_path):
    old = main.store
    main.store = Store(tmp_path / "data")
    main.vault.lock()
    main._state["setup_code"] = None
    main._state["maintenance"] = None
    main._clear_caches()
    try:
        with TestClient(main.app) as c:
            r = c.post("/api/setup", json={"username": "ryan", "password": PW, "passphrase": PASS}, headers=SETUP)
            assert r.status_code == 200, r.text
            j = r.json()
            yield c, {"Authorization": f"Bearer {j['token']}"}, j
    finally:
        main.store = old
        main.vault.lock()


def _patient(c, B, **kw):
    return c.post("/api/patients", json={"name": "Jane Doe", "date_of_birth": "1980-04-02", **kw}, headers=B).json()


def test_categories():
    assert V.bp_category(118, 76) == "normal"
    assert V.bp_category(124, 78) == "elevated"
    assert V.bp_category(124, 82) == "stage1"  # the higher category of the two wins
    assert V.bp_category(134, 70) == "stage1"
    assert V.bp_category(142, 85) == "stage2"
    assert V.bp_category(120, 92) == "stage2"
    assert V.bp_category(185, 100) == "severe" and V.bp_category(160, 121) == "severe"
    assert V.bp_category(88, 58) == "low"
    assert V.bp_category(None, 80) is None
    assert [V.spo2_level(v) for v in (99, 95, 94, 90, 89)] == ["normal", "normal", "low", "low", "very_low"]
    assert [V.temp_level(c) for c in (34.9, 36.8, 37.6, 38.0, 39.6)] == ["low", "normal", "raised", "fever", "high_fever"]
    assert V.f_to_c(100.4) == 38.0 and V.c_to_f(37.0) == 98.6
    assert [V.pulse_level(v) for v in (52, 72, 110)] == ["low", "normal", "high"]


def test_add_list_edit_delete_and_export(vault):
    c, B, _ = vault
    pid = _patient(c, B)["id"]
    post = lambda j: c.post(f"/api/patients/{pid}/vitals", json=j, headers=B)  # noqa: E731
    a = post({"taken_at": "2026-11-01T07:30", "systolic": 128, "diastolic": 82, "pulse": 71, "arm": "left", "position": "sitting"})
    assert a.status_code == 200, a.text
    a = a.json()
    assert a["bp_category"] == "stage1" and a["pulse_level"] == "normal" and a["spo2_level"] is None
    b = post({"taken_at": "2026-11-03 21:05", "spo2": "97", "pulse": 80}).json()
    assert b["taken_at"] == "2026-11-03T21:05" and b["spo2_level"] == "normal"
    t = post({"taken_at": "2026-11-04T09:00", "temp": "101.2", "temp_unit": "F", "temp_site": "oral"}).json()
    assert t["temp_c"] == 38.44 and t["temp_f"] == 101.2 and t["temp_level"] == "fever" and t["temp_unit"] == "F"
    ov = c.get(f"/api/patients/{pid}/vitals", headers=B).json()
    assert [r["id"] for r in ov["readings"]] == [t["id"], b["id"], a["id"]]  # newest first
    assert ov["latest"]["bp"]["id"] == a["id"] and ov["latest"]["spo2"]["id"] == b["id"] and ov["latest"]["temp"]["id"] == t["id"]
    assert ov["latest"]["pulse"]["id"] == b["id"]
    p = c.get(f"/api/patients/{pid}", headers=B).json()
    assert p["vital_count"] == 3 and p["vital_last"] == "2026-11-04T09:00"

    # Editing keeps what is not sent; switching the unit keeps the temperature.
    e = c.put(f"/api/vitals/{a['id']}", json={"systolic": 145, "notes": "after coffee"}, headers=B).json()
    assert e["systolic"] == 145 and e["diastolic"] == 82 and e["bp_category"] == "stage2" and e["notes"] == "after coffee" and e["arm"] == "left"
    e = c.put(f"/api/vitals/{t['id']}", json={"temp_unit": "C"}, headers=B).json()
    assert e["temp_c"] == 38.44 and e["temp_unit"] == "C"
    # Clearing blood pressure drops its arm and position too.
    e = c.put(f"/api/vitals/{a['id']}", json={"systolic": None, "diastolic": None}, headers=B).json()
    assert e.get("systolic") is None and "arm" not in e and e["pulse"] == 71

    csv_text = c.get(f"/api/patients/{pid}/vitals/export.csv", headers=B).text
    lines = csv_text.splitlines()
    assert lines[0].startswith("taken_at,systolic,diastolic,bp_category") and len(lines) == 4
    assert lines[1].startswith("2026-11-01T07:30") and "Mouth" in csv_text and "after coffee" in csv_text

    assert c.delete(f"/api/vitals/{b['id']}", headers=B).status_code == 200
    assert c.get(f"/api/vitals/{b['id']}", headers=B).status_code == 404
    assert c.delete(f"/api/vitals/{b['id']}", headers=B).status_code == 404
    # Deleting the patient takes their readings along.
    c.delete(f"/api/patients/{pid}", headers=B)
    assert main.store.conn().execute("SELECT COUNT(*) FROM vital_readings").fetchone()[0] == 0


def test_validation(vault):
    c, B, _ = vault
    pid = _patient(c, B)["id"]
    when = "2026-11-01T08:00"
    for body, msg in [
        ({"systolic": 120, "diastolic": 80}, "when"),
        ({"taken_at": "yesterday", "spo2": 97}, "date and time"),
        ({"taken_at": "2026-02-30T08:00", "spo2": 97}, "date and time"),
        ({"taken_at": "2999-01-01T08:00", "spo2": 97}, "future"),
        ({"taken_at": when}, "at least one"),
        ({"taken_at": when, "systolic": 120}, "both"),
        ({"taken_at": when, "systolic": 80, "diastolic": 120}, "higher"),
        ({"taken_at": when, "systolic": 400, "diastolic": 80}, "between"),
        ({"taken_at": when, "spo2": 101}, "between"),
        ({"taken_at": when, "spo2": "ninety"}, "number"),
        ({"taken_at": when, "pulse": True}, "number"),
        ({"taken_at": when, "temp": 98.6}, "unit right"),  # °F typed as °C
        ({"taken_at": when, "temp": 37, "temp_unit": "K"}, "unit"),
        ({"taken_at": when, "temp": 37, "temp_site": "toe"}, "temperature was taken"),
        ({"taken_at": when, "systolic": 120, "diastolic": 80, "arm": "leg"}, "arm"),
    ]:
        r = c.post(f"/api/patients/{pid}/vitals", json=body, headers=B)
        assert r.status_code == 400 and msg.lower() in r.json()["error"].lower(), (body, r.text)
    assert c.post("/api/patients/nope/vitals", json={"taken_at": when, "spo2": 97}, headers=B).status_code == 404
    # A date alone is midnight.
    r = c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-11-01", "spo2": 97}, headers=B).json()
    assert r["taken_at"] == "2026-11-01T00:00"


def test_alerts_and_averages(vault):
    from datetime import datetime, timedelta

    c, B, _ = vault
    pid = _patient(c, B)["id"]
    at = lambda d: (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M")  # noqa: E731
    post = lambda j: c.post(f"/api/patients/{pid}/vitals", json=j, headers=B).json()  # noqa: E731
    post({"taken_at": at(40), "temp": 39.0})  # an old fever is not an alert
    post({"taken_at": at(5), "systolic": 150, "diastolic": 95})
    post({"taken_at": at(2), "systolic": 130, "diastolic": 85, "spo2": 88})
    ov = c.get(f"/api/patients/{pid}/vitals", headers=B).json()
    assert ov["alerts"] == ["SpO2 88%", "temperature 39 °C"]  # the tab shows the latest of each, however old
    assert ov["avg30"]["systolic"] == 140 and ov["avg30"]["diastolic"] == 90 and ov["avg30"]["bp_category"] == "stage2" and ov["avg30"]["bp_count"] == 2
    p = c.get(f"/api/patients/{pid}", headers=B).json()
    assert p["vital_alerts"] == ["SpO2 88%"]  # home page: last 14 days only, and the latest BP is stage 1


def test_vitals_are_encrypted_rekeyed_backed_up_and_restored(vault, tmp_path):
    import csv
    import subprocess
    import sys

    from conftest import ROOT

    c, B, _ = vault
    pid = _patient(c, B)["id"]
    r = c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-10-01T08:00", "systolic": 131, "diastolic": 87, "notes": "Zebrafinch cuff"}, headers=B)
    assert r.status_code == 200, r.text
    c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-10-02T08:00", "spo2": 96}, headers=B)
    raw = (main.store.dir / "scanvault.db").read_bytes()
    assert b"Zebrafinch" not in raw and b"2026-10-01T08:00" not in raw
    r = c.post("/api/vault/rekey", json={"passphrase": PASS, "new_passphrase": "rotated-quartz-passphrase-9"}, headers=B)
    assert r.status_code == 200, r.text
    ov = c.get(f"/api/patients/{pid}/vitals", headers=B).json()
    assert len(ov["readings"]) == 2 and ov["readings"][1]["notes"] == "Zebrafinch cuff"
    svb = c.get("/api/backups/download", headers=B).content
    for x in ov["readings"]:
        c.delete(f"/api/vitals/{x['id']}", headers=B)
    assert c.get(f"/api/patients/{pid}/vitals", headers=B).json()["readings"] == []
    r = c.post("/api/backups/restore", files={"backup_file": ("b.svb", svb)}, data={"confirm": "REPLACE"}, headers=B)
    assert r.status_code == 200, r.text
    assert len(c.get(f"/api/patients/{pid}/vitals", headers=B).json()["readings"]) == 2

    svbf = tmp_path / "b.svb"
    svbf.write_bytes(svb)
    keyf = tmp_path / "key.txt"
    keyf.write_text(c.post("/api/vault/recovery-key", json={"passphrase": "rotated-quartz-passphrase-9"}, headers=B).text)
    out = tmp_path / "out"
    cp = subprocess.run([sys.executable, str(ROOT / "tools" / "restore.py"), "--backup", str(svbf), "--key", str(keyf), "--out", str(out)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    rows = list(csv.DictReader(next(out.glob("*/vitals.csv")).open()))
    assert [r["taken_at"] for r in rows] == ["2026-10-01T08:00", "2026-10-02T08:00"] and rows[0]["systolic"] == "131" and rows[1]["spo2"] == "96"


def test_vitals_actions_reach_the_activity_log(vault, monkeypatch):
    c, B, _ = vault
    seen = []
    monkeypatch.setattr(main, "log_event", lambda request, action, **kw: seen.append((action, kw)), raising=False)
    pid = _patient(c, B)["id"]
    r = c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-10-01T08:00", "systolic": 131, "diastolic": 87, "spo2": 93}, headers=B).json()
    c.put(f"/api/vitals/{r['id']}", json={"spo2": 94}, headers=B)
    c.get(f"/api/patients/{pid}/vitals/export.csv", headers=B)
    c.delete(f"/api/vitals/{r['id']}", headers=B)
    acts = [(a, kw) for a, kw in seen if a.startswith("vital.")]
    assert [a for a, _ in acts] == ["vital.create", "vital.update", "vital.export", "vital.delete"]
    assert acts[0][1]["measures"] == "blood pressure, SpO2" and acts[1][1]["changed"] == ["spo2"]
    details = repr([{k: v for k, v in kw.items() if k not in ("patient_id", "record_id")} for _, kw in acts])
    assert "131" not in details and "94" not in details
    from app import audit

    assert audit.label("vital.create") == "Added a vitals reading"


def test_full_payload_with_nulls(vault):
    """The Android app sends every field on add and edit, blanks as null, so an
    edit that empties a field clears it."""
    c, B, _ = vault
    p = _patient(c, B)
    blank = {k: None for k in ("systolic", "diastolic", "pulse", "spo2", "temp", "temp_site", "arm", "position", "device", "notes")}
    r = c.post(f"/api/patients/{p['id']}/vitals", headers=B, json={**blank, "taken_at": "2026-12-08T21:00", "systolic": 150, "diastolic": 95,
                                                                   "arm": "left", "temp": 100.9, "temp_unit": "F", "temp_site": "oral"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["bp_category"] == "stage2" and v["temp_level"] == "fever" and v["arm"] == "left" and v["temp_unit"] == "F"
    r = c.put(f"/api/vitals/{v['id']}", headers=B, json={**blank, "taken_at": "2026-12-08T21:00", "spo2": 97})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["spo2"] == 97 and e.get("systolic") is None and e.get("temp_c") is None and e.get("arm") is None and e.get("temp_site") is None
