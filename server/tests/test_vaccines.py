"""VacTrack: reading vaccine cards and exports, review and save, reminders,
and that vaccination data is encrypted, re-keyed, backed up and restored like
everything else."""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

import vaccine_samples as S
from conftest import SETUP

from app import main
from app import vaccinecodes as vc
from app import vaccineparse as vp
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


def _import(c, B, pid, files, data=None):
    # A browser's FormData is always multipart, even with only the QR text in it.
    parts = [("file", f) for f in files] or [("unused", ("", b"", "text/plain"))]
    r = c.post(f"/api/patients/{pid}/vaccines/import", files=parts, data=data, headers=B)
    assert r.status_code == 200, r.text
    return r.json()


def _one(doses, group):
    return next(d for d in doses if group in d["groups"])


# ------------------------------------------------------------------ catalog and reminders


def test_codes_names_and_reminders():
    assert vc.norm_cvx("008") == "08" and vc.norm_cvx(3) == "03" and vc.norm_cvx("9999") is None and vc.norm_cvx("x") is None
    assert vc.groups_for_cvx("110") == ["dtap", "polio", "hepb"]  # Pediarix counts for each
    assert vc.recognize("Boostrix")["groups"] == ["tetanus"] and vc.recognize("2nd dose COVID-19 Pfizer")["groups"] == ["covid"]
    assert vc.recognize("Twinrix")["groups"] == ["hepa", "hepb"] and vc.recognize("ProQuad")["groups"] == ["mmr", "varicella"]
    assert vc.recognize("Tdap")["name"] == "Tdap" and vc.recognize("Td")["name"] == "Td"
    assert vc.display_name(vc.find_all("Flu shot (Fluzone High-Dose)")) == "Flu (Fluzone High-Dose)"
    assert vc.recognize("Customer since 2019") is None
    # Flu is due each fall; Td every ten years; Shingrix two doses; a date on the card wins.
    assert vc.next_due("flu", [{"date": "2025-10-04"}]) == ("2026-09-01", "rule")
    assert vc.next_due("flu", [{"date": "2026-02-10"}]) == ("2026-09-01", "rule")
    assert vc.next_due("tetanus", [{"date": "2016-08-15"}]) == ("2026-08-15", "rule")
    assert vc.next_due("zoster", [{"date": "2026-03-03", "cvx": "187"}]) == ("2026-05-02", "rule")
    assert vc.next_due("zoster", [{"date": "2026-03-03"}, {"date": "2026-05-04"}]) == (None, "complete")
    assert vc.next_due("hepb", [{"date": "2025-01-01", "cvx": "189"}, {"date": "2025-02-01", "cvx": "189"}]) == (None, "complete")
    assert vc.next_due("mmr", [{"date": "1981-05-10"}]) == (None, "none")
    assert vc.next_due("covid", [{"date": "2025-10-01", "next_due": "2026-04-01"}]) == ("2026-04-01", "card")
    assert vc.next_due("tetanus", [{"date": "2016-08-15", "series_complete": True}]) == (None, "complete")
    assert vc.status("2026-01-01", "rule", "2026-02-01") == "overdue" and vc.status("2026-02-20", "rule", "2026-02-01") == "due_soon"
    assert vc.status("2027-01-01", "rule", "2026-02-01") == "scheduled" and vc.status(None, "none", "2026-02-01") == "recorded"


# ------------------------------------------------------------------ parsing


def test_parse_card_pdf():
    r = vp.parse_any(S.card_pdf(), "pdf")
    assert r["method"] == "text" and r["patient"]["dob"] == "1980-04-02"
    ds = r["doses"]
    assert [(d["date"], d["vaccine"], d["manufacturer"], d["lot"], d["dose_number"]) for d in ds if "covid" in d["groups"]] == [
        ("2021-01-12", "COVID-19", "Pfizer", "EN6201", "1"), ("2021-02-02", "COVID-19", "Pfizer", "EL9269", "2"), ("2021-11-03", "COVID-19", "Moderna", "039K20A", None)]
    assert ds[0]["location"] == "CVS Pharmacy #4410"
    flu = _one(ds, "flu")
    assert (flu["vaccine"], flu["lot"], flu["date"], flu["next_due"], flu["location"]) == ("Flu (Fluzone High-Dose)", "UT7834AA", "2025-10-04", "2026-09-01", "Desert Family Medicine")


def test_parse_registry_skips_the_forecast():
    r = vp.parse_any(S.registry_pdf(), "pdf")
    ds = r["doses"]
    assert r["patient"] == {"name": "DOE, JANE", "dob": "1980-04-02"}
    assert len(ds) == 5 and not any(d["date"] == "1999-04-01" for d in ds)
    assert [d["dose_number"] for d in ds if "hepb" in d["groups"]] == ["1", "2"]
    assert _one(ds, "tetanus")["vaccine"] == "Tdap (Boostrix)" and _one(ds, "zoster")["cvx"] == "187"


def test_parse_structured_formats():
    r = vp.parse_any(S.fhir_bundle(), "json")
    assert len(r["doses"]) == 1  # the not-done one is left out
    d = r["doses"][0]
    assert (d["vaccine"], d["cvx"], d["lot"], d["site"], d["route"], d["dose_number"], d["given_by"]) == ("Shingles (Shingrix)", "187", "X7K2M", "left_arm", "im", "2", "Banner Pharmacy")

    for r in (vp.parse_any(S.shc_file(), "json"), vp.parse_any(S.shc_qr_text().encode(), "shc")):
        assert r["format"] == "smart-health-card" and r["issuer"] == "https://example.org/issuer"
        assert [(d["date"], d["cvx"], d["lot"]) for d in r["doses"]] == [("2021-01-12", "208", "EN6201"), ("2021-02-02", "208", "EL9269")]
        assert any("not checked" in w for w in r["warnings"])

    r = vp.parse_any(S.ccda(), "xml")
    assert len(r["doses"]) == 1  # the planned (INT) one is left out
    d = r["doses"][0]
    assert (d["cvx"], d["date"], d["lot"], d["site"], d["route"], d["location"]) == ("216", "2024-09-15", "LM4410", "right_arm", "im", "Desert Family Medicine")

    r = vp.parse_any(S.hl7(), "hl7")
    assert len(r["doses"]) == 1  # "no vaccine administered" is left out
    d = r["doses"][0]
    assert (d["cvx"], d["groups"], d["date"], d["lot"], d["manufacturer"], d["site"]) == ("303", ["rsv"], "2025-03-10", "AB12C", "GlaxoSmithKline", "right_arm")

    r = vp.parse_any(S.history_csv(), "csv")
    assert [d["groups"][0] for d in r["doses"]] == ["hepa", "typhoid", "yellow_fever"]
    assert r["doses"][0]["next_due"] == "2025-07-20" and r["doses"][2]["date"] == "2025-01-20"


def test_bad_inputs():
    with pytest.raises(vp.ParseError):
        vp.parse_ccda(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ClinicalDocument>&a;</ClinicalDocument>')
    with pytest.raises(vp.ParseError):
        vp.parse_shc(["not.a.card"])
    with pytest.raises(vp.ParseError):
        vp.shc_texts_to_jws(["shc:/1/2/5676"])  # half of a two-part card
    with pytest.raises(vp.ParseError):
        vp.parse_hl7(b"hello")


# ------------------------------------------------------------------ API


def test_import_review_and_save(vault):
    c, B, _ = vault
    p = _patient(c, B)
    pid = p["id"]
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("card.pdf", S.card_pdf())
        z.writestr("export/immunizations.json", S.fhir_bundle())
        z.writestr("readme.exe", b"MZ junk")
    d = _import(c, B, pid, [("records.zip", zb.getvalue(), "application/zip")])
    assert d["status"] == "draft" and d["kind"] == "import" and sorted(d["filenames"]) == ["card.pdf", "immunizations.json"]
    assert len(d["doses"]) == 5 and all(x["include"] for x in d["doses"])
    assert any("Skipped" in w for w in d["warnings"])
    got = c.get(f"/api/patients/{pid}", headers=B).json()
    assert got["vaccine_draft_count"] == 1 and got["scan_count"] == 0  # the card is not a scan
    studies = c.get(f"/api/patients/{pid}/studies", headers=B).json()
    assert {s["modality"] for s in studies} == {"VACCINE"}

    rows = d["doses"]
    rows[0]["include"] = False
    _one(rows, "flu")["lot"] = "ut7834ab"
    r = c.put(f"/api/vaccines/{d['id']}", json={"doses": rows, "save": True}, headers=B)
    assert r.status_code == 200, r.text
    assert r.json()["added"] == {"doses": 4, "duplicates": 0}
    ov = c.get(f"/api/patients/{pid}/vaccines", headers=B).json()
    assert ov["drafts"] == [] and len(ov["doses"]) == 4 and ov["imports"][0]["summary"] == "4 doses"
    assert _one(ov["doses"], "flu")["lot"] == "UT7834AB" and _one(ov["doses"], "flu")["file_id"]
    g = {x["id"]: x for x in ov["groups"]}
    assert g["covid"]["doses"] == 2 and g["flu"]["next_due"] == "2026-09-01" and g["flu"]["how"] == "card"
    assert g["zoster"]["status"] == "recorded" or g["zoster"]["how"] in ("rule", "complete")

    # The same card again: everything is already on file and unticked.
    d2 = _import(c, B, pid, [("card.pdf", S.card_pdf(), "application/pdf")])
    assert sum(1 for x in d2["doses"] if x["on_file"]) == 3 and not any(x["include"] for x in d2["doses"] if x["on_file"])
    r = c.put(f"/api/vaccines/{d2['id']}", json={"doses": [{**x, "include": True} for x in d2["doses"]], "save": True}, headers=B).json()
    assert r["added"]["duplicates"] == 3
    assert c.put(f"/api/vaccines/{d['id']}", json={"save": True}, headers=B).status_code == 400  # saved already


def test_qr_code_text_and_smart_health_card(vault):
    c, B, _ = vault
    p = _patient(c, B)
    d = _import(c, B, p["id"], [], data={"qr": S.shc_qr_text()})
    assert d["format"] == "smart-health-card" and len(d["doses"]) == 2 and d["issuer"] == "https://example.org/issuer"
    d = _import(c, B, p["id"], [("card.smart-health-card", S.shc_file(), "application/smart-health-card")])
    assert [x["cvx"] for x in d["doses"]] == ["208", "208"]
    r = c.post(f"/api/patients/{p['id']}/vaccines/import", files=[("unused", ("", b"", "text/plain"))], data={"qr": "hello"}, headers=B)
    assert r.status_code == 400


def test_bad_uploads_and_wrong_patient(vault):
    c, B, _ = vault
    p = _patient(c, B)
    r = c.post(f"/api/patients/{p['id']}/vaccines/import", files=[("file", ("prog.exe", b"MZ\x90\x00junk", "application/octet-stream"))], headers=B)
    assert r.status_code == 400
    r = c.post(f"/api/patients/{p['id']}/vaccines/import", files=[("file", ("bad.zip", b"PK\x03\x04broken", "application/zip"))], headers=B)
    assert r.status_code == 400
    q = _patient(c, B, name="Sam Roe", date_of_birth="1990-01-01")
    d = _import(c, B, q["id"], [("card.pdf", S.card_pdf(), "application/pdf")])
    assert any("date of birth" in w for w in d["warnings"])
    # Discarding a draft removes its files.
    fid = d["file_ids"][0]
    assert c.delete(f"/api/vaccines/{d['id']}", headers=B).status_code == 200
    assert c.get(f"/api/files/{fid}", headers=B).status_code == 404


def test_manual_doses_reminders_and_validation(vault):
    c, B, _ = vault
    p = _patient(c, B)
    pid = p["id"]
    post = lambda j: c.post(f"/api/patients/{pid}/vaccines/dose", json=j, headers=B)  # noqa: E731
    d = post({"vaccine": "Tdap (Boostrix)", "date": "2014-06-01", "lot": "ab12", "site": "left_arm", "route": "im", "given_by": "Dr. Patel"})
    assert d.status_code == 200, d.text
    d = d.json()
    assert d["groups"] == ["tetanus"] and d["lot"] == "AB12" and d["cvx"] == "115"
    s = post({"cvx": "187", "date": "2026-01-10"}).json()
    assert s["vaccine"] == "Shingles (Shingrix)" and s["groups"] == ["zoster"]
    ov = c.get(f"/api/patients/{pid}/vaccines", headers=B).json()
    g = {x["id"]: x for x in ov["groups"]}
    assert g["tetanus"]["status"] == "overdue" and g["tetanus"]["next_due"] == "2024-06-01"
    assert g["zoster"]["next_due"] == "2026-03-11" and {x["id"] for x in ov["due"]} >= {"tetanus"}
    assert c.get(f"/api/patients/{pid}", headers=B).json()["vaccine_due_count"] >= 1
    # "No more reminders" on the last dose stops the Td reminder.
    r = c.put(f"/api/vaccines/{d['id']}", json={"series_complete": True}, headers=B).json()
    assert r["series_complete"] is True
    g = {x["id"]: x for x in c.get(f"/api/patients/{pid}/vaccines", headers=B).json()["groups"]}
    assert g["tetanus"]["status"] == "complete"
    for body, msg in [
        ({"date": "2026-01-01"}, "vaccine"),
        ({"vaccine": "Flu"}, "date"),
        ({"vaccine": "Flu", "date": "2026-13-01"}, "date"),
        ({"vaccine": "Flu", "date": "2026-01-01", "site": "ear"}, "site"),
        ({"vaccine": "Flu", "date": "2026-01-01", "cvx": "9999"}, "cvx"),
        ({"vaccine": "Flu", "date": "2026-01-01", "next_due": "2025-01-01"}, "after"),
        ({"vaccine": "Flu", "date": "2026-01-01", "groups": ["spaceship"]}, "group"),
    ]:
        r = post(body)
        assert r.status_code == 400 and msg.lower() in r.json()["error"].lower(), (body, r.text)
    csv_text = c.get(f"/api/patients/{pid}/vaccines/export.csv", headers=B).text
    assert csv_text.splitlines()[0].startswith("date,vaccine,cvx") and "Tdap (Boostrix)" in csv_text and "Left arm" in csv_text
    assert c.delete(f"/api/vaccines/{s['id']}", headers=B).status_code == 200
    assert c.get(f"/api/vaccines/{s['id']}", headers=B).status_code == 404


def test_vaccines_are_encrypted_rekeyed_backed_up_and_restored(vault, tmp_path):
    import json
    import subprocess
    import sys

    from conftest import ROOT

    c, B, _ = vault
    p = _patient(c, B)
    pid = p["id"]
    c.post(f"/api/patients/{pid}/vaccines/dose", json={"vaccine": "Secretvax", "date": "2025-01-01", "lot": "QZ9981"}, headers=B)
    d = _import(c, B, pid, [("card.pdf", S.card_pdf(), "application/pdf")])
    c.put(f"/api/vaccines/{d['id']}", json={"save": True}, headers=B)
    raw = (main.store.dir / "scanvault.db").read_bytes()
    assert b"Secretvax" not in raw and b"QZ9981" not in raw and b"EN6201" not in raw
    r = c.post("/api/vault/rekey", json={"passphrase": PASS, "new_passphrase": "rotated-quartz-passphrase-9"}, headers=B)
    assert r.status_code == 200, r.text
    ov = c.get(f"/api/patients/{pid}/vaccines", headers=B).json()
    assert len(ov["doses"]) == 5
    svb = c.get("/api/backups/download", headers=B).content
    for x in ov["doses"]:
        c.delete(f"/api/vaccines/{x['id']}", headers=B)
    assert c.get(f"/api/patients/{pid}/vaccines", headers=B).json()["doses"] == []
    r = c.post("/api/backups/restore", files={"backup_file": ("b.svb", svb)}, data={"confirm": "REPLACE"}, headers=B)
    assert r.status_code == 200, r.text
    assert len(c.get(f"/api/patients/{pid}/vaccines", headers=B).json()["doses"]) == 5

    svbf = tmp_path / "b.svb"
    svbf.write_bytes(svb)
    keyf = tmp_path / "key.txt"
    keyf.write_text(c.post("/api/vault/recovery-key", json={"passphrase": "rotated-quartz-passphrase-9"}, headers=B).text)
    out = tmp_path / "out"
    cp = subprocess.run([sys.executable, str(ROOT / "tools" / "restore.py"), "--backup", str(svbf), "--key", str(keyf), "--out", str(out)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    vax = json.loads(next(out.glob("*/vaccinations.json")).read_text())
    assert len(vax) == 5 and "Secretvax" in {x["vaccine"] for x in vax}


def test_vaccine_actions_reach_the_activity_log(vault, monkeypatch):
    c, B, _ = vault
    seen = []
    monkeypatch.setattr(main, "log_event", lambda request, action, **kw: seen.append((action, kw)), raising=False)
    p = _patient(c, B)
    d = _import(c, B, p["id"], [("history.csv", S.history_csv(), "text/csv")])
    c.put(f"/api/vaccines/{d['id']}", json={"save": True}, headers=B)
    c.get(f"/api/patients/{p['id']}/vaccines/export.csv", headers=B)
    acts = [a for a, _ in seen if a.startswith("vaccine.")]
    assert acts == ["vaccine.import", "vaccine.import_save", "vaccine.export"]
    assert "HA123" not in repr(seen) and "Havrix" not in repr(seen)
    from app import audit

    assert audit.label("vaccine.dose_create") == "Added a vaccination"


# ------------------------------------------------------------------ recommendation schedules


def test_schedules_change_the_reminders():
    from app import vaccineschedules as vs

    flu = [{"date": "2025-10-04"}]
    # Flu: each fall, from September in the US and October in Europe.
    assert vc.next_due("flu", flu) == vc.next_due("flu", flu, "us_cdc") == ("2026-09-01", "rule")
    assert vc.next_due("flu", flu, "de_stiko") == vc.next_due("flu", flu, "uk_nhs") == ("2026-10-01", "rule")
    # Tetanus: every 10 years (US, Germany), fixed ages in France, no routine adult boosters in the UK.
    td = [{"date": "2016-08-15"}]
    assert vc.next_due("tetanus", td, "de_stiko") == ("2026-08-15", "rule")
    assert vc.next_due("tetanus", td, "uk_nhs") == (None, "none")
    assert vc.next_due("tetanus", td, "fr", "1980-04-02") == ("2025-04-02", "rule")  # the 45th birthday
    assert vc.next_due("tetanus", [{"date": "2046-01-01"}], "fr", "1980-04-02") == ("2055-04-02", "rule")  # 65, then every 10 years
    assert vc.next_due("tetanus", [{"date": "2000-01-01"}], "fr", "1980-04-02") == ("2005-04-02", "rule")  # 25
    assert vc.next_due("tetanus", td, "fr") == ("2026-08-15", "rule")  # no date of birth: 10 years
    # One-dose vaccines are complete once given; "card only" uses nothing but card dates.
    assert vc.next_due("pneumo", [{"date": "2024-10-01", "cvx": "216"}], "de_stiko") == (None, "complete")
    assert vc.next_due("tetanus", td, "card") == (None, "none")
    assert vc.next_due("zoster", [{"date": "2026-03-03", "cvx": "187"}], "card") == (None, "none")
    # A date on the card wins everywhere.
    for sid in vs.SCHEDULES:
        assert vc.next_due("covid", [{"date": "2025-10-01", "next_due": "2026-04-01"}], sid) == ("2026-04-01", "card")
    # What is recommended at an age, with nothing on record, differs by country.
    rec = lambda sid, dob, doses=(): {g["id"] for g in vc.recommended(list(doses), "2026-12-06", sid, dob)}  # noqa: E731
    assert rec("us_cdc", "1970-01-01") >= {"flu", "covid", "tetanus", "zoster", "pneumo"} and "rsv" not in rec("us_cdc", "1970-01-01")
    assert rec("de_stiko", "1970-01-01") == {"tetanus"}  # 56: flu, COVID, shingles and pneumococcal start at 60
    assert rec("fr", "1960-01-01") == {"tetanus", "flu", "covid", "zoster", "pneumo"}  # 66
    assert "zoster" not in rec("uk_nhs", "1940-01-01") and "rsv" in rec("uk_nhs", "1940-01-01")  # 86: shingles only to 79
    assert "flu" not in rec("us_cdc", "1950-01-01", [{"groups": ["flu"], "date": "2025-10-01"}])
    assert rec("us_cdc", None) == set() and rec("card", "1940-01-01") == set()
    # Every schedule cites where its rules come from.
    for sid, s in vs.SCHEDULES.items():
        assert sid == "card" or (s["sources"] and all(x["url"].startswith("https://") for x in s["sources"]))


def test_schedule_per_patient_and_default(vault, monkeypatch):
    c, B, _ = vault
    pid = _patient(c, B)["id"]  # born 1980
    c.post(f"/api/patients/{pid}/vaccines/dose", json={"vaccine": "Tdap", "date": "2016-08-15"}, headers=B)
    ov = lambda: c.get(f"/api/patients/{pid}/vaccines", headers=B).json()  # noqa: E731
    td = lambda: next(g for g in ov()["groups"] if g["id"] == "tetanus")  # noqa: E731
    o = ov()
    assert o["schedule"]["id"] == "us_cdc" and o["schedule"]["own"] is False and o["age"] is not None
    assert td()["next_due"] == "2026-08-15" and td()["status"] == "overdue"
    info = c.get("/api/vaccines/info", headers=B).json()
    assert info["default_schedule"] == "us_cdc" and info["can_set_default"] and {"us_cdc", "eu_general", "de_stiko", "fr", "uk_nhs", "card"} <= {s["id"] for s in info["schedules"]}

    # The patient's own pick.
    r = c.put(f"/api/patients/{pid}", json={"vaccine_schedule": "uk_nhs"}, headers=B)
    assert r.status_code == 200 and r.json()["vaccine_schedule"] == "uk_nhs"
    assert ov()["schedule"]["own"] is True and td()["status"] == "recorded"
    assert c.get(f"/api/patients/{pid}", headers=B).json()["vaccine_due_count"] == 0
    assert c.put(f"/api/patients/{pid}", json={"vaccine_schedule": "mars"}, headers=B).status_code == 400

    # Back to the default, then change the default for everyone.
    c.put(f"/api/patients/{pid}", json={"vaccine_schedule": None}, headers=B)
    assert c.put("/api/vaccines/settings", json={"default_schedule": "fr"}, headers=B).json() == {"default_schedule": "fr"}
    assert ov()["schedule"] == {**ov()["schedule"], "id": "fr", "own": False} and td()["next_due"] == "2025-04-02"
    assert c.get(f"/api/patients/{pid}", headers=B).json()["vaccine_due_count"] == 1
    assert c.put("/api/vaccines/settings", json={"default_schedule": "nope"}, headers=B).status_code == 400
    seen = []
    monkeypatch.setattr(main, "log_event", lambda request, action, **kw: seen.append((action, kw)), raising=False)
    c.put("/api/vaccines/settings", json={"default_schedule": "de_stiko"}, headers=B)
    assert seen == [("vaccine.settings", {"setting": "default schedule", "value": "de_stiko", "previous": "fr"})]

    # Only an administrator changes the default.
    real = main.require_user
    monkeypatch.setattr(main, "require_user", lambda req: {**real(req), "role": "user"})
    assert c.put("/api/vaccines/settings", json={"default_schedule": "us_cdc"}, headers=B).status_code == 403
    assert c.get("/api/vaccines/info", headers=B).json()["can_set_default"] is False
