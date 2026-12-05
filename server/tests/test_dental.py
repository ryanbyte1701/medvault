"""DentalVault: reading dentist exports and invoices, review and save, the
records themselves, and that dental data is encrypted, re-keyed, backed up
and restored like everything else."""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

import dental_samples as S
from conftest import SETUP

from app import dentalcodes as dc
from app import dentalparse as dp
from app import main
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


def _import(c, B, pid, files):
    r = c.post(f"/api/patients/{pid}/dental/import", files=[("file", f) for f in files], headers=B)
    assert r.status_code == 200, r.text
    return r.json()


def _by_code(rows, code):
    return next(r for r in rows if r.get("code") == code)


# ------------------------------------------------------------------ codes and parsing


def test_codes_teeth_and_surfaces():
    assert dc.norm_code("d2392") == "D2392" and dc.norm_code("2392") == "D2392" and dc.norm_code("X123") is None
    assert dc.category("D2740") == "restorative" and dc.category("D7140") == "surgery"
    assert dc.restoration_for("D2740") == ("crown", "porcelain")
    assert dc.restoration_for("D2783")[0] == "crown"  # not listed, known by its range
    assert dc.restoration_for("D1110") == (None, None)
    assert dc.norm_tooth("#14") == "14" and dc.norm_tooth("Tooth 03") == "3" and dc.norm_tooth("t") == "T" and dc.norm_tooth("33") is None
    assert dc.norm_surfaces("dom") == "MOD" and dc.norm_surfaces("XYZ") is None
    assert [dp.fdi_to_universal(x) for x in ("18", "11", "21", "28", "38", "31", "41", "48", "55", "65", "75", "85")] == \
        ["1", "8", "9", "16", "17", "24", "25", "32", "A", "J", "K", "T"]


def test_dates_and_money():
    assert dp.parse_date("03/14/2025") == "2025-03-14"
    assert dp.parse_date("3/4/25") == "2025-03-04"
    assert dp.parse_date("Mar 14, 2025") == "2025-03-14"
    assert dp.parse_date("2026-01-12T09:00:00-07:00") == "2026-01-12"
    assert dp.parse_date("20250610") == "2025-06-10"
    assert dp.parse_date("13/45/2025") is None
    assert dp.parse_money("$1,250.00") == 1250.0 and dp.parse_money("($780.00)") == -780.0 and dp.parse_money("abc") is None


def test_parse_history_pdf():
    r = dp.parse_any(S.history_pdf(), "pdf")
    assert r["method"] == "text"
    assert r["dentist"]["name"] == "Dr. Maria Lopez" and r["dentist"]["practice"] == "Sunrise Family Dental"
    assert r["dentist"]["phone"] == "(602) 555-0142" and r["dentist"]["npi"] == "1234567890"
    assert r["patient"] == {"name": "DOE, JANE", "dob": "1980-04-02"}
    procs = r["procedures"]
    assert len(procs) == 9
    f = _by_code(procs, "D2392")
    assert (f["date"], f["tooth"], f["surfaces"], f["fee"], f["restoration"]) == ("2025-04-02", "14", "MO", 215.0, "filling")
    cr = _by_code(procs, "D2740")
    assert (cr["tooth"], cr["fee"], cr["restoration"]) == ("30", 1250.0, "crown")
    plan = _by_code(procs, "D2750")
    assert plan["status"] == "planned" and plan["tooth"] == "18" and plan["date"] is None
    assert all(p["status"] == "completed" for p in procs if p["code"] != "D2750")


def test_parse_csv_fhir_and_ccda():
    r = dp.parse_any(S.history_csv(), "csv")
    assert len(r["procedures"]) == 5
    am = _by_code(r["procedures"], "D2161")
    assert (am["tooth"], am["surfaces"], am["fee"], am["provider"]) == ("2", "MODL", 205.0, "Dr. Maria Lopez")
    assert _by_code(r["procedures"], "D6010")["status"] == "planned"

    r = dp.parse_any(S.fhir_bundle(), "json")
    assert r["format"] == "fhir" and r["dentist"]["practice"] == "Desert Endodontics" and r["dentist"]["npi"] == "9876543210"
    assert len(r["procedures"]) == 1  # the claim line merges into the procedure
    rc = r["procedures"][0]
    assert (rc["code"], rc["tooth"], rc["fee"], rc["insurance_paid"], rc["date"]) == ("D3320", "12", 950.0, 475.0, "2026-01-12")
    assert r["visits"][0]["reason"] == "Root canal consult"

    r = dp.parse_any(S.ccda(), "xml")
    assert r["dentist"]["practice"] == "Sunrise Family Dental"
    ex = _by_code(r["procedures"], "D7140")
    assert (ex["tooth"], ex["date"], ex["restoration"]) == ("1", "2025-06-10", "extraction")
    assert _by_code(r["procedures"], "D9944")["status"] == "planned"


def test_xml_with_entities_is_refused():
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ClinicalDocument>&a;</ClinicalDocument>'
    with pytest.raises(dp.ParseError):
        dp.parse_ccda(bomb)


def test_parse_invoice_pdf():
    r = dp.parse_invoice(S.invoice_pdf(), "pdf")
    assert (r["invoice_number"], r["date"], r["total"], r["insurance_paid"], r["adjustments"], r["paid"], r["patient_due"]) == \
        ("ST-88213", "2025-09-18", 1560.0, 780.0, 120.0, 200.0, 460.0)
    assert [i["code"] for i in r["items"]] == ["D2740", "D2950"]
    assert r["dentist"]["practice"] == "Sunrise Family Dental"


# ------------------------------------------------------------------ API


def test_import_zip_review_and_save(vault):
    c, B, _ = vault
    p = _patient(c, B)
    d = _import(c, B, p["id"], [("export.zip", S.export_zip(), "application/zip")])
    assert d["status"] == "draft" and d["kind"] == "import"
    assert sorted(d["filenames"]) == ["TreatmentHistory.pdf", "history.csv"]
    assert d["image_count"] == 2
    assert "csv" in d["format"] and "pdf" in d["format"]
    assert d["dentist"]["practice"] == "Sunrise Family Dental"
    assert len(d["procedures"]) == 14  # 9 from the PDF and 5 from the CSV
    assert any("Skipped" in w for w in d["warnings"])
    # The X-rays are a normal imaging study (Scans), with thumbnails.
    ov = c.get(f"/api/patients/{p['id']}/dental", headers=B).json()
    assert len(ov["drafts"]) == 1 and len(ov["xray_studies"]) == 1
    xs = ov["xray_studies"][0]
    assert xs["modality"] == "IO" and xs["file_count"] == 2 and xs["study_date"] == "2025-11-20"
    studies = c.get(f"/api/patients/{p['id']}/studies", headers=B).json()
    assert {s["modality"] for s in studies} == {"IO", "DENTAL"}
    got = c.get(f"/api/patients/{p['id']}", headers=B).json()
    assert got["scan_count"] == 1 and got["dental_draft_count"] == 1

    # Untick one row, then save.
    rows = d["procedures"]
    _by_code(rows, "D0274")["include"] = False
    r = c.put(f"/api/dental/{d['id']}", json={"procedures": rows, "save": True}, headers=B)
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert added == {"visits": 6, "procedures": 13, "restorations": 7, "duplicates": 0}
    ov = c.get(f"/api/patients/{p['id']}/dental", headers=B).json()
    assert len(ov["dentists"]) == 1 and ov["dentists"][0]["primary"] and ov["dentists"][0]["name"] == "Dr. Maria Lopez"
    assert ov["drafts"] == [] and ov["imports"][0]["summary"].startswith("13 procedures")
    assert [v["date"] for v in ov["visits"]] == ["2025-11-20", "2025-09-18", "2025-04-02", "2025-03-14", "2024-02-15", "2024-01-09"]
    assert {v["type"] for v in ov["visits"]} == {"treatment", "checkup", "exam"}
    crowns = [x for x in ov["restorations"] if x["type"] == "crown"]
    assert len(crowns) == 1 and crowns[0]["tooth"] == "30" and crowns[0]["material"] == "porcelain"
    assert {x["tooth"] for x in ov["restorations"] if x["type"] == "filling"} == {"14", "19", "2"}
    planned = [x for x in ov["procedures"] if x["status"] == "planned"]
    assert {x["code"] for x in planned} == {"D2750", "D6010"} and not any(x.get("visit_id") for x in planned)
    assert all(x.get("visit_id") for x in ov["procedures"] if x["status"] == "completed")

    # The same records again add nothing new.
    d2 = _import(c, B, p["id"], [("history.csv", S.history_csv(), "text/csv")])
    r = c.put(f"/api/dental/{d2['id']}", json={"save": True}, headers=B).json()
    assert r["added"]["procedures"] == 0 and r["added"]["duplicates"] == 5
    got = c.get(f"/api/patients/{p['id']}", headers=B).json()
    assert got["dental_visit_count"] == 6 and got["dental_draft_count"] == 0
    # A saved import can't be saved twice.
    assert c.put(f"/api/dental/{d['id']}", json={"save": True}, headers=B).status_code == 400


def test_import_single_files_and_bad_input(vault):
    c, B, _ = vault
    p = _patient(c, B)
    d = _import(c, B, p["id"], [("bundle.json", S.fhir_bundle(), "application/json")])
    assert d["procedures"][0]["code"] == "D3320" and d["dentist"]["name"].startswith("Dr. Alan Chen")
    d = _import(c, B, p["id"], [("ccd.xml", S.ccda(), "application/xml")])
    assert {x["code"] for x in d["procedures"]} == {"D7140", "D9944"}
    r = c.post(f"/api/patients/{p['id']}/dental/import", files=[("file", ("prog.exe", b"MZ\x90\x00junk", "application/octet-stream"))], headers=B)
    assert r.status_code == 400
    r = c.post(f"/api/patients/{p['id']}/dental/import", files=[("file", ("bad.zip", b"PK\x03\x04broken", "application/zip"))], headers=B)
    assert r.status_code == 400
    # Records for someone else are flagged.
    q = _patient(c, B, name="Sam Roe", date_of_birth="1990-01-01")
    d = _import(c, B, q["id"], [("history.pdf", S.history_pdf(), "application/pdf")])
    assert any("date of birth" in w for w in d["warnings"])


def test_zip_bomb_is_refused(vault, monkeypatch):
    c, B, _ = vault
    p = _patient(c, B)
    monkeypatch.setattr(main, "MAX_ZIP_TOTAL", 1000)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.csv", "Date,Code\n" + "01/01/2025,D1110\n" * 2000)
    r = c.post(f"/api/patients/{p['id']}/dental/import", files=[("file", ("b.zip", b.getvalue(), "application/zip"))], headers=B)
    assert r.status_code == 413


def test_scan_invoice_review_and_save(vault):
    c, B, _ = vault
    p = _patient(c, B)
    r = c.post(f"/api/patients/{p['id']}/dental/invoices/scan", files=[("file", ("statement.pdf", S.invoice_pdf(), "application/pdf"))], headers=B)
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["status"] == "draft" and inv["total"] == 1560.0 and inv["patient_due"] == 460.0 and inv["file_id"]
    assert len(inv["items"]) == 2 and inv["dentist_guess"]["practice"] == "Sunrise Family Dental"
    assert c.get(f"/api/files/{inv['file_id']}/content", headers=B).content[:4] == b"%PDF"
    r = c.put(f"/api/dental/{inv['id']}", json={"save": True, "add_procedures": True, "dentist": inv["dentist_guess"], "paid_date": "2025-09-18"}, headers=B)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "saved" and j["added"]["procedures"] == 2 and j["added"]["restorations"] == 2 and j["visit_id"] and j["dentist_id"]
    ov = c.get(f"/api/patients/{p['id']}/dental", headers=B).json()
    assert ov["totals"] == {"billed": 1560.0, "insurance": 780.0, "patient": 460.0, "paid": 200.0}
    assert len(ov["invoices"]) == 1 and ov["dentists"][0]["practice"] == "Sunrise Family Dental"
    # Only PDFs and photos.
    r = c.post(f"/api/patients/{p['id']}/dental/invoices/scan", files=[("file", ("x.csv", b"a,b\n1,2\n", "text/csv"))], headers=B)
    assert r.status_code == 400
    # Deleting the invoice removes its file too.
    assert c.delete(f"/api/dental/{inv['id']}", headers=B).status_code == 200
    assert c.get(f"/api/files/{inv['file_id']}", headers=B).status_code == 404


def test_manual_records_and_validation(vault):
    c, B, _ = vault
    p = _patient(c, B)
    pid = p["id"]
    post = lambda kind, j: c.post(f"/api/patients/{pid}/dental/{kind}", json=j, headers=B)  # noqa: E731
    dr = post("dentist", {"name": "Dr. Maria Lopez", "practice": "Sunrise Family Dental", "specialty": "general", "phone": "602-555-0142"}).json()
    assert dr["primary"] is True
    dr2 = post("dentist", {"name": "Dr. Alan Chen", "specialty": "endodontist", "primary": True}).json()
    assert c.get(f"/api/dental/{dr['id']}", headers=B).json()["primary"] is False and dr2["primary"]
    v = post("visit", {"date": "2026-02-01", "type": "checkup", "dentist_id": dr["id"], "next_visit": "2099-08-01"}).json()
    pr = post("procedure", {"date": "2026-02-01", "code": "d2391", "tooth": "#19", "surfaces": "o", "fee": "$170.00", "visit_id": v["id"], "add_restoration": True}).json()
    assert (pr["code"], pr["tooth"], pr["surfaces"], pr["fee"], pr["description"], pr["category"]) == ("D2391", "19", "O", 170.0, "White (composite) filling, back tooth, 1 surface", "restorative")
    ov = c.get(f"/api/patients/{pid}/dental", headers=B).json()
    assert ov["restorations"][0]["type"] == "filling" and ov["restorations"][0]["procedure_id"] == pr["id"]
    assert ov["next_visit"] == "2099-08-01"
    br = post("restoration", {"type": "bridge", "teeth": "3-4-5", "material": "zirconia", "date": "2020-05-05"}).json()
    assert br["teeth"] == ["3", "4", "5"]
    for kind, body, msg in [
        ("visit", {}, "date"),
        ("procedure", {"tooth": "40", "code": "D1110"}, "tooth"),
        ("procedure", {"code": "ABC"}, "D2392"),
        ("procedure", {"code": "D1110", "fee": "lots"}, "amount"),
        ("restoration", {"type": "crown"}, "tooth"),
        ("restoration", {"type": "spaceship", "tooth": "3"}, "Type"),
        ("dentist", {"phone": "1"}, "name"),
        ("procedure", {"code": "D1110", "visit_id": "nope"}, "Visit"),
        ("spaceship", {}, "Unknown"),
    ]:
        r = post(kind, body)
        assert r.status_code in (400, 404) and msg.lower() in r.json()["error"].lower(), (kind, body, r.text)
    # Deleting a dentist unlinks it from their visits.
    assert c.delete(f"/api/dental/{dr['id']}", headers=B).status_code == 200
    assert c.get(f"/api/dental/{v['id']}", headers=B).json()["dentist_id"] is None
    # Records of another patient can't be linked.
    q = _patient(c, B, name="Sam Roe")
    r = c.post(f"/api/patients/{q['id']}/dental/procedure", json={"code": "D1110", "visit_id": v["id"]}, headers=B)
    assert r.status_code == 400
    # Edit
    r = c.put(f"/api/dental/{pr['id']}", json={"status": "planned", "notes": "redo"}, headers=B).json()
    assert r["status"] == "planned" and r["notes"] == "redo"
    csv_text = c.get(f"/api/patients/{pid}/dental/export.csv", headers=B).text
    assert csv_text.splitlines()[0].startswith("date,code,description") and "D2391" in csv_text


def test_dental_is_encrypted_rekeyed_backed_up_and_restored(vault, tmp_path):
    import subprocess
    import sys

    from conftest import ROOT

    c, B, j = vault
    p = _patient(c, B)
    pid = p["id"]
    c.post(f"/api/patients/{pid}/dental/dentist", json={"name": "Dr. Secretname Lopez"}, headers=B)
    d = _import(c, B, pid, [("history.pdf", S.history_pdf(), "application/pdf")])
    c.put(f"/api/dental/{d['id']}", json={"save": True}, headers=B)
    raw = (main.store.dir / "scanvault.db").read_bytes()
    assert b"Secretname" not in raw and b"D2392" not in raw and b"Sunrise" not in raw
    r = c.post("/api/vault/rekey", json={"passphrase": PASS, "new_passphrase": "rotated-quartz-passphrase-9"}, headers=B)
    assert r.status_code == 200, r.text
    ov = c.get(f"/api/patients/{pid}/dental", headers=B).json()
    assert len(ov["procedures"]) == 9
    svb = c.get("/api/backups/download", headers=B).content
    for x in ov["procedures"]:
        c.delete(f"/api/dental/{x['id']}", headers=B)
    assert c.get(f"/api/patients/{pid}/dental", headers=B).json()["procedures"] == []
    r = c.post("/api/backups/restore", files={"backup_file": ("b.svb", svb)}, data={"confirm": "REPLACE"}, headers=B)
    assert r.status_code == 200, r.text
    assert len(c.get(f"/api/patients/{pid}/dental", headers=B).json()["procedures"]) == 9

    # Emergency restore tool writes dental.json next to the files.
    svbf = tmp_path / "b.svb"
    svbf.write_bytes(svb)
    keyf = tmp_path / "key.txt"
    keyf.write_text(c.post("/api/vault/recovery-key", json={"passphrase": "rotated-quartz-passphrase-9"}, headers=B).text)
    out = tmp_path / "out"
    cp = subprocess.run([sys.executable, str(ROOT / "tools" / "restore.py"), "--backup", str(svbf), "--key", str(keyf), "--out", str(out)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    import json

    dental = json.loads(next(out.glob("*/dental.json")).read_text())
    assert len(dental["procedures"]) == 9 and {x["name"] for x in dental["dentists"]} >= {"Dr. Secretname Lopez"}


def test_dental_actions_reach_the_activity_log(vault, monkeypatch):
    c, B, _ = vault
    seen = []
    monkeypatch.setattr(main, "log_event", lambda request, action, **kw: seen.append((action, kw)), raising=False)
    p = _patient(c, B)
    d = _import(c, B, p["id"], [("history.csv", S.history_csv(), "text/csv")])
    c.put(f"/api/dental/{d['id']}", json={"save": True}, headers=B)
    c.get(f"/api/patients/{p['id']}/dental/export.csv", headers=B)
    acts = [a for a, _ in seen if a.startswith("dental.")]
    assert acts == ["dental.import", "dental.import_save", "dental.export"]
    assert "D2161" not in repr(seen) and "MODL" not in repr(seen)
    from app import audit

    assert audit.label("dental.restoration_create") == "Added a filling, crown or other restoration"
