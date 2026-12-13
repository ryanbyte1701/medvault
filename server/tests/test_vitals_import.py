"""Vitals from wearables: the phone sync endpoint (Health Connect / HealthKit),
Apple Health export and CSV imports, dedupe, undo, and that it all stays
encrypted, survives a re-key and a backup restore."""
import io
import zipfile
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import SETUP

from app import main
from app import vitalimport as VI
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


def _patient(c, B):
    return c.post("/api/patients", json={"name": "Jane Doe", "date_of_birth": "1980-04-02"}, headers=B).json()["id"]


def _ov(c, B, pid):
    return c.get(f"/api/patients/{pid}/vitals", headers=B).json()


# ------------------------------------------------------------------ Apple Health

APPLE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT Record ((MetadataEntry|HeartRateVariabilityMetadataList)*)>
]>
<HealthData locale="en_US">
 <ExportDate value="2026-12-01 10:00:00 -0700"/>
 <Me HKCharacteristicTypeIdentifierDateOfBirth="1980-04-02"/>
 <Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone" unit="count" startDate="2026-11-20 08:00:00 -0700" endDate="2026-11-20 08:10:00 -0700" value="420"/>
 <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Apple Watch" unit="count/min" startDate="2026-11-20 08:00:00 -0700" endDate="2026-11-20 08:00:00 -0700" value="88"/>
 <Record type="HKQuantityTypeIdentifierBloodPressureSystolic" sourceName="OMRON connect" unit="mmHg" startDate="2026-11-20 07:31:00 -0700" endDate="2026-11-20 07:31:00 -0700" value="128"/>
 <Record type="HKQuantityTypeIdentifierBloodPressureDiastolic" sourceName="OMRON connect" unit="mmHg" startDate="2026-11-20 07:31:00 -0700" endDate="2026-11-20 07:31:00 -0700" value="84"/>
 <Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="OMRON connect" startDate="2026-11-20 07:31:00 -0700" endDate="2026-11-20 07:31:00 -0700">
  <Record type="HKQuantityTypeIdentifierBloodPressureSystolic" sourceName="OMRON connect" unit="mmHg" startDate="2026-11-20 07:31:00 -0700" endDate="2026-11-20 07:31:00 -0700" value="128"/>
  <Record type="HKQuantityTypeIdentifierBloodPressureDiastolic" sourceName="OMRON connect" unit="mmHg" startDate="2026-11-20 07:31:00 -0700" endDate="2026-11-20 07:31:00 -0700" value="84"/>
 </Correlation>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Ryan's Apple Watch" device="&lt;&lt;HKDevice: 0x1&gt;, name:Apple Watch, manufacturer:Apple Inc., model:Watch&gt;" unit="%" startDate="2026-11-20 02:00:00 -0700" endDate="2026-11-20 02:00:00 -0700" value="0.95"/>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Ryan's Apple Watch" unit="%" startDate="2026-11-20 03:00:00 -0700" endDate="2026-11-20 03:00:00 -0700" value="0.96"/>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Ryan's Apple Watch" unit="%" startDate="2026-11-20 04:00:00 -0700" endDate="2026-11-20 04:00:00 -0700" value="0.97"/>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Ryan's Apple Watch" unit="%" startDate="2026-11-20 05:00:00 -0700" endDate="2026-11-20 05:00:00 -0700" value="0.93"/>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Ryan's Apple Watch" unit="%" startDate="2026-11-20 06:00:00 -0700" endDate="2026-11-20 06:00:00 -0700" value="0.99"/>
 <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Oura" unit="%" startDate="2026-11-21 06:00:00 -0700" endDate="2026-11-21 06:00:00 -0700" value="0.97"/>
 <Record type="HKQuantityTypeIdentifierRestingHeartRate" sourceName="Ryan's Apple Watch" unit="count/min" startDate="2026-11-20 00:00:00 -0700" endDate="2026-11-20 23:59:00 -0700" value="58"/>
 <Record type="HKQuantityTypeIdentifierBodyTemperature" sourceName="Kinsa" unit="degF" startDate="2026-11-22 21:15:00 -0700" endDate="2026-11-22 21:15:00 -0700" value="100.9"/>
 <Record type="HKQuantityTypeIdentifierAppleSleepingWristTemperature" sourceName="Ryan's Apple Watch" unit="degC" startDate="2026-11-22 02:00:00 -0700" endDate="2026-11-22 06:00:00 -0700" value="35.1"/>
</HealthData>
"""


def _zip(name="apple_health_export/export.xml", data=APPLE):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
        z.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
    return buf.getvalue()


def test_apple_health_export_is_summarized():
    src, rs = VI.parse_upload(io.BytesIO(_zip()), "export.zip")
    assert src == "apple_health_export"
    bp = [r for r in rs if r.get("systolic")]
    assert len(bp) == 1 and bp[0]["systolic"] == 128 and bp[0]["diastolic"] == 84 and bp[0]["taken_at"] == "2026-11-20T07:31" and bp[0]["app"] == "OMRON connect"
    daily = [r for r in rs if r.get("kind") == "daily"]
    # Five watch SpO2 samples in a night -> one daily average (with the lowest), merged with that day's resting heart rate.
    assert len(daily) == 1 and daily[0]["spo2"] == 96 and daily[0]["spo2_min"] == 93 and daily[0]["spo2_samples"] == 5 and daily[0]["pulse"] == 58
    assert daily[0]["device"] == "Apple Watch" and daily[0]["taken_at"] == "2026-11-20T00:00"
    spot = [r for r in rs if r.get("spo2") and r.get("kind") != "daily"]
    assert len(spot) == 1 and spot[0]["app"] == "Oura" and spot[0]["spo2"] == 97  # one sample: kept as a spot check
    t = [r for r in rs if r.get("temp")]
    assert len(t) == 1 and t[0]["temp"] == 100.9 and t[0]["temp_unit"] == "F"  # wrist temperature is not body temperature
    assert len(rs) == 4
    # A bare export.xml works too, and gives the same external ids (so the two dedupe).
    src2, rs2 = VI.parse_upload(io.BytesIO(APPLE.encode()), "export.xml")
    assert sorted(r["external_id"] for r in rs2) == sorted(r["external_id"] for r in rs)


def test_apple_health_bad_files():
    with pytest.raises(VI.ImportError_, match="No export.xml"):
        VI.parse_upload(io.BytesIO(_zip(name="other.xml")), "x.zip")
    with pytest.raises(VI.ImportError_, match="entities"):
        VI.apple_health(io.BytesIO(b'<?xml version="1.0"?><!DOCTYPE HealthData [<!ENTITY a "aaaa">]><HealthData>&a;</HealthData>'))
    with pytest.raises(VI.ImportError_, match="cut off"):
        VI.apple_health(io.BytesIO(APPLE.encode()[:2500]))


# ------------------------------------------------------------------ CSV

def test_csv_formats():
    omron = b"Measurement Date,Time,SYS(mmHg),DIA(mmHg),Pulse(bpm),Irregular heartbeat detected,Device\n" \
            b"11/20/2026,07:31,128,84,66,No,BP7350\n11/21/2026,7:45 AM,135,88,70,No,BP7350\n"
    rs = VI.csv_file(omron)
    assert [(r["taken_at"], r["systolic"], r["diastolic"], r["pulse"]) for r in rs] == [("2026-11-20T07:31", 128, 84, 66), ("2026-11-21T07:45", 135, 88, 70)]
    assert rs[0]["device"] == "BP7350"
    withings = 'Date;"Heart rate";Systolic;Diastolic;Comments\n"21.11.2026 08:10";72;122;79;\n"25.11.2026 08:00";70;119;77;after run\n'.encode()
    rs = VI.csv_file(withings)
    assert rs[0]["taken_at"] == "2026-11-21T08:10" and rs[1]["notes"] == "after run" and rs[1]["pulse"] == 70
    temps = "Date,SpO2 (%),Temperature (°F)\n2026-11-22 21:15,0.97,100.9\n2026-11-23,98,\n".encode()
    rs = VI.csv_file(temps)
    assert rs[0]["spo2"] == 97 and rs[0]["temp"] == 100.9 and rs[0]["temp_unit"] == "F" and rs[1]["taken_at"] == "2026-11-23T00:00"
    with pytest.raises(VI.ImportError_, match="No date column"):
        VI.csv_file(b"name,value\na,1\n")


def test_csv_roundtrip_of_our_own_export(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-11-01T07:30", "systolic": 128, "diastolic": 82, "pulse": 71}, headers=B)
    c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-11-04T09:00", "temp": "101.2", "temp_unit": "F"}, headers=B)
    exported = c.get(f"/api/patients/{pid}/vitals/export.csv", headers=B).content
    other = _patient(c, B)
    r = c.post(f"/api/patients/{other}/vitals/import", files={"file": ("vitals.csv", exported, "text/csv")}, headers=B).json()
    assert r["source"] == "csv" and r["summary"]["readings"] == 2 and r["result"]["added"] == 2
    c.post(f"/api/patients/{other}/vitals/import/{r['token']}", headers=B)
    rs = _ov(c, B, other)["readings"]
    assert rs[0]["temp_f"] == 101.2 and rs[1]["systolic"] == 128 and rs[1]["pulse"] == 71
    # Importing it into the first patient finds the readings already there.
    r = c.post(f"/api/patients/{pid}/vitals/import", files={"file": ("vitals.csv", exported, "text/csv")}, headers=B).json()
    assert r["result"]["added"] == 0 and r["result"]["duplicate"] == 2


# ------------------------------------------------------------------ import flow

def test_import_review_confirm_and_undo(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    up = lambda: c.post(f"/api/patients/{pid}/vitals/import", files={"file": ("export.zip", _zip(), "application/zip")}, headers=B)  # noqa: E731
    r = up()
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source_label"] == "Apple Health export" and j["summary"]["bp"] == 1 and j["summary"]["daily"] == 1 and j["result"]["added"] == 4
    assert {a["name"] for a in j["summary"]["apps"]} == {"OMRON connect", "Ryan's Apple Watch", "Oura", "Kinsa"}
    assert _ov(c, B, pid)["readings"] == []  # nothing saved until confirmed
    assert c.post(f"/api/patients/{pid}/vitals/import/nope", headers=B).status_code == 404
    done = c.post(f"/api/patients/{pid}/vitals/import/{j['token']}", headers=B).json()
    assert done["added"] == 4 and done["import_id"].startswith("imp-")
    assert c.post(f"/api/patients/{pid}/vitals/import/{j['token']}", headers=B).status_code == 404  # one use
    ov = _ov(c, B, pid)
    assert len(ov["readings"]) == 4 and all(x["source"] == "apple_health_export" for x in ov["readings"])
    assert "ext" not in ov["readings"][0]
    d = next(x for x in ov["readings"] if x.get("kind") == "daily")
    assert d["spo2"] == 96 and d["pulse"] == 58 and d["app"] == "Ryan's Apple Watch"
    # The same export again adds nothing.
    again = up().json()
    assert again["result"]["added"] == 0 and again["result"]["unchanged"] == 4
    imps = c.get(f"/api/patients/{pid}/vitals/imports", headers=B).json()
    assert len(imps) == 1 and imps[0]["readings"] == 4 and imps[0]["name"] == "export.zip" and imps[0]["first"] == "2026-11-20T00:00"
    c.post(f"/api/patients/{pid}/vitals", json={"taken_at": "2026-11-25T08:00", "spo2": 98}, headers=B)
    r = c.delete(f"/api/patients/{pid}/vitals/imports/{imps[0]['id']}", headers=B).json()
    assert r["removed"] == 4 and len(_ov(c, B, pid)["readings"]) == 1  # the hand-typed one stays
    assert c.delete(f"/api/patients/{pid}/vitals/imports/{imps[0]['id']}", headers=B).status_code == 404


def test_import_rejects_other_files(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    r = c.post(f"/api/patients/{pid}/vitals/import", files={"file": ("x.png", b"\x89PNG\r\n\x1a\n\x00\x00", "image/png")}, headers=B)
    assert r.status_code == 400 and "export.zip" in r.json()["error"]
    r = c.post(f"/api/patients/{pid}/vitals/import", files={"file": ("x.zip", _zip(name="nothing.txt"), "application/zip")}, headers=B)
    assert r.status_code == 400 and "export.xml" in r.json()["error"]


# ------------------------------------------------------------------ phone sync

def _day(n):
    return (datetime.now() - timedelta(days=n)).strftime("%Y-%m-%d")


def test_sync_dedupes_updates_and_respects_edits_and_deletes(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    sync = lambda rs, source="health_connect": c.post(f"/api/patients/{pid}/vitals/sync", json={"source": source, "readings": rs}, headers=B)  # noqa: E731
    batch = [
        {"external_id": "hc-bp-1", "taken_at": f"{_day(3)}T07:30", "systolic": 131, "diastolic": 85, "app": "Samsung Health", "device": "Galaxy Watch7"},
        {"external_id": f"daily-{_day(2)}-oura", "kind": "daily", "taken_at": f"{_day(2)}T00:00", "spo2": 95, "spo2_min": 91, "spo2_samples": 240, "pulse": 54, "app": "Oura"},
        {"external_id": "hc-temp-1", "taken_at": f"{_day(1)}T21:00", "temp": 38.4, "temp_unit": "C", "app": "Withings"},
        {"external_id": "bad-1", "taken_at": f"{_day(1)}T21:00", "systolic": 80, "diastolic": 120},
        {"taken_at": f"{_day(1)}T21:00", "spo2": 97},
    ]
    r = sync(batch)
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["added"] == 3 and r["invalid"] == 2 and r["errors"][0]["index"] == 3 and "higher" in r["errors"][0]["error"]
    ov = _ov(c, B, pid)
    assert len(ov["readings"]) == 3 and ov["alerts"] == ["temperature 38.4 °C"]
    d = next(x for x in ov["readings"] if x.get("kind") == "daily")
    assert d["spo2_min"] == 91 and d["spo2_samples"] == 240 and d["source"] == "health_connect" and d["app"] == "Oura"
    # Again: nothing changes. A daily average that grew is updated in place.
    assert sync(batch[:3]).json()["unchanged"] == 3
    grown = {**batch[1], "spo2": 96, "spo2_samples": 300}
    r = sync([grown]).json()
    assert r["updated"] == 1 and r["added"] == 0
    assert next(x for x in _ov(c, B, pid)["readings"] if x.get("kind") == "daily")["spo2"] == 96
    # A reading you corrected keeps your correction.
    bp = next(x for x in _ov(c, B, pid)["readings"] if x.get("systolic"))
    c.put(f"/api/vitals/{bp['id']}", json={"notes": "cuff slipped", "systolic": 129}, headers=B)
    assert sync([{**batch[0], "systolic": 132}]).json()["unchanged"] == 1
    bp2 = c.get(f"/api/vitals/{bp['id']}", headers=B).json()
    assert bp2["systolic"] == 129 and bp2["edited"] is True
    # A reading you deleted does not come back.
    t = next(x for x in _ov(c, B, pid)["readings"] if x.get("temp_c"))
    c.delete(f"/api/vitals/{t['id']}", headers=B)
    assert sync([batch[2]]).json()["ignored"] == 1
    # The same cuff reading through another app (new id, same time and values) is a duplicate.
    r = sync([{"external_id": "hk-uuid-9", "taken_at": f"{_day(3)}T07:30", "systolic": 129, "diastolic": 85}], source="healthkit").json()
    assert r["duplicate"] == 1 and r["added"] == 0
    r = sync([{"external_id": "hk-uuid-10", "taken_at": f"{_day(4)}T07:30", "systolic": 120, "diastolic": 80}], source="healthkit").json()
    assert r["added"] == 1
    imps = c.get(f"/api/patients/{pid}/vitals/imports", headers=B).json()
    assert {(i["id"], i["source_label"]) for i in imps} == {("sync-health_connect", "Health Connect"), ("sync-healthkit", "Apple Health")}


def test_sync_validation(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    post = lambda j: c.post(f"/api/patients/{pid}/vitals/sync", json=j, headers=B)  # noqa: E731
    assert post({"source": "fitbit", "readings": []}).status_code == 400
    assert post({"source": "health_connect", "readings": "x"}).status_code == 400
    assert post({"source": "health_connect", "readings": [{}] * 5001}).status_code == 413
    assert c.post("/api/patients/nope/vitals/sync", json={"source": "health_connect", "readings": []}, headers=B).status_code == 404
    assert c.post(f"/api/patients/{pid}/vitals/sync", json={"source": "health_connect", "readings": []}).status_code in (401, 403)


def test_synced_readings_are_encrypted_and_survive_rekey_and_restore(vault):
    c, B, _ = vault
    pid = _patient(c, B)
    rs = [{"external_id": "zz-unique-quokka", "taken_at": "2026-10-01T08:00", "systolic": 131, "diastolic": 87, "app": "Quokka Health"}]
    assert c.post(f"/api/patients/{pid}/vitals/sync", json={"source": "health_connect", "readings": rs}, headers=B).json()["added"] == 1
    rid = _ov(c, B, pid)["readings"][0]["id"]
    rs2 = [{"external_id": "zz-deleted-wombat", "taken_at": "2026-10-02T08:00", "spo2": 96}]
    c.post(f"/api/patients/{pid}/vitals/sync", json={"source": "health_connect", "readings": rs2}, headers=B)
    c.delete(f"/api/vitals/{[x for x in _ov(c, B, pid)['readings'] if x['id'] != rid][0]['id']}", headers=B)
    main.store.conn().execute("PRAGMA wal_checkpoint(FULL)")
    raw = (main.store.dir / "scanvault.db").read_bytes()
    assert b"quokka" not in raw and b"Quokka" not in raw and b"wombat" not in raw
    r = c.post("/api/vault/rekey", json={"passphrase": PASS, "new_passphrase": "rotated-quartz-passphrase-9"}, headers=B)
    assert r.status_code == 200, r.text
    sync = lambda: c.post(f"/api/patients/{pid}/vitals/sync", json={"source": "health_connect", "readings": rs + rs2}, headers=B).json()  # noqa: E731
    r = sync()
    assert r["unchanged"] == 1 and r["ignored"] == 1  # dedupe and tombstones still work after a re-key
    svb = c.get("/api/backups/download", headers=B).content
    c.delete(f"/api/vitals/{rid}", headers=B)
    r = c.post("/api/backups/restore", files={"backup_file": ("b.svb", svb)}, data={"confirm": "REPLACE"}, headers=B)
    assert r.status_code == 200, r.text
    r = sync()
    assert r["unchanged"] == 1 and r["ignored"] == 1


def test_import_actions_reach_the_activity_log(vault, monkeypatch):
    c, B, _ = vault
    seen = []
    monkeypatch.setattr(main, "log_event", lambda request, action, **kw: seen.append((action, kw)), raising=False)
    pid = _patient(c, B)
    c.post(f"/api/patients/{pid}/vitals/sync", json={"source": "health_connect", "readings": [{"external_id": "a", "taken_at": "2026-10-01T08:00", "spo2": 93}]}, headers=B)
    j = c.post(f"/api/patients/{pid}/vitals/import", files={"file": ("export.zip", _zip(), "application/zip")}, headers=B).json()
    iid = c.post(f"/api/patients/{pid}/vitals/import/{j['token']}", headers=B).json()["import_id"]
    c.delete(f"/api/patients/{pid}/vitals/imports/{iid}", headers=B)
    acts = [(a, kw) for a, kw in seen if a.startswith("vital.")]
    assert [a for a, _ in acts] == ["vital.sync", "vital.import", "vital.import_undo"]
    assert acts[0][1]["source"] == "Health Connect" and acts[1][1]["added"] == 4 and acts[2][1]["readings"] == 4
    assert "93" not in repr(acts)
