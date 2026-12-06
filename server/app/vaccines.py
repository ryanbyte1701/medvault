"""VacTrack: each patient's vaccinations (vaccine, dose, date, lot, who gave
it and where, next due) with reminders, in a Vaccines tab of the patient
record.

Records come from three places:
  * typed in by hand;
  * a photo or PDF of a vaccination card or registry printout, a SMART Health
    Card (file or QR code), FHIR JSON, C-CDA XML, HL7 v2 or CSV, read into a
    draft import that the user checks and saves (see vaccineparse.py);
  * a ZIP holding any of those, unpacked.

Storage
  vaccine_records  one row per record; kind is dose | import. Everything but
                   ids, kind, status and times is sealed with the master key.
Originals (card photos, PDFs, exports) go into the patient's "Vaccination
records" study (modality VACCINE, shown under Vaccines, not Scans). They are
normal encrypted files, so they are backed up and re-keyed like every other file.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time

from fastapi import APIRouter, Request
from fastapi.responses import Response

from . import dental as D
from . import labparse, media
from . import main as M
from . import vaccinecodes as vc
from . import vaccineparse as vp
from . import vaccineschedules as vs
from .store import seal, unseal

log = logging.getLogger("medvault.vaccines")
router = APIRouter()

KINDS = ("dose", "import")
VACCINE_MODALITY = "VACCINE"
MAX_DATA_FILE = D.MAX_DATA_FILE
MAX_ITEMS = 2000
MAX_QR = 16 * 1024


def _activity(request: Request, action: str, **details) -> None:
    fn = getattr(M, "log_event", None)
    if fn is None:
        return
    try:
        fn(request, action, **details)
    except Exception:  # never fail the request over the log
        log.exception("activity log write failed")


def _today() -> str:
    return time.strftime("%Y-%m-%d")


# ------------------------------------------------------------------ field rules

TEXT = {"vaccine": 160, "dose_number": 20, "lot": 40, "manufacturer": 120, "given_by": 120, "location": 160, "notes": 4000}


def _clean(pid: str, j: dict, existing: dict | None = None, where: str = "") -> dict:
    if not isinstance(j, dict):
        raise M.ApiError(400, "Expected an object")
    d = dict(existing or {})
    for k, n in TEXT.items():
        if k in j:
            d[k] = M._str(j[k], n)
    if d.get("lot"):
        d["lot"] = d["lot"].upper()
    if "date" in j:
        d["date"] = M._valid_date(M._str(j["date"], 10), f"{where}Date given")
    if "next_due" in j:
        d["next_due"] = M._valid_date(M._str(j["next_due"], 10), f"{where}Next due")
    if "cvx" in j:
        if j["cvx"] in (None, ""):
            d["cvx"] = None
        else:
            d["cvx"] = vc.norm_cvx(j["cvx"])
            if not d["cvx"]:
                raise M.ApiError(400, f"{where}CVX code not recognized")
    if "site" in j:
        d["site"] = D._enum(j["site"], vc.SITES, f"{where}Site")
    if "route" in j:
        d["route"] = D._enum(j["route"], vc.ROUTES, f"{where}Route")
    if "series_complete" in j:
        d["series_complete"] = D._bool(j["series_complete"])
    if "vaccine" in j and "cvx" not in j and d.get("vaccine"):
        rec = vc.recognize(d["vaccine"])  # "Tdap (Boostrix)" pins a code; a new name drops the old one
        d["cvx"] = rec["cvx"] if rec else None
    if "groups" in j and j["groups"] not in (None, "", []):
        gs = j["groups"] if isinstance(j["groups"], list) else [j["groups"]]
        if not all(isinstance(g, str) and g in vc.GROUPS for g in gs) or len(gs) > 6:
            raise M.ApiError(400, f"{where}Unknown vaccine group")
        d["groups"] = list(dict.fromkeys(gs))
    elif any(k in j for k in ("vaccine", "cvx")) or not d.get("groups"):
        d["groups"] = vc.classify(d.get("vaccine"), d.get("cvx"))
    if not d.get("vaccine") and d.get("cvx"):
        d["vaccine"] = vc.CVX_NAMES.get(d["cvx"]) or f"CVX {d['cvx']}"
    if not d.get("vaccine"):
        raise M.ApiError(400, f"{where}Enter the vaccine")
    if not d.get("date"):
        raise M.ApiError(400, f"{where}Enter the date the vaccine was given ({d['vaccine']})")
    if d.get("next_due") and d["next_due"] <= d["date"]:
        raise M.ApiError(400, f"{where}Next due must be after the date given")
    return d


# ------------------------------------------------------------------ rows


def _row(rid: str, kind: str | None = None):
    r = M.store.conn().execute("SELECT * FROM vaccine_records WHERE id=?", (rid,)).fetchone()
    if not r or (kind and r["kind"] != kind):
        raise M.ApiError(404, "Vaccination record not found")
    return r


def _blob(row, master: bytes) -> dict:
    return unseal(master, row["blob"], f"vaccine:{row['id']}")


def _insert(pid: str, kind: str, d: dict, master: bytes, status: str = "saved") -> str:
    rid = M.crypto.random_id() + M.crypto.random_id()
    now = time.time()
    M.store.conn().execute(
        "INSERT INTO vaccine_records(id,patient_id,kind,status,created_at,updated_at,blob) VALUES(?,?,?,?,?,?,?)",
        (rid, pid, kind, status, now, now, seal(master, d, f"vaccine:{rid}")),
    )
    return rid


def _update_blob(rid: str, d: dict, master: bytes, status: str | None = None) -> None:
    c = M.store.conn()
    if status:
        c.execute("UPDATE vaccine_records SET blob=?, status=?, updated_at=? WHERE id=?", (seal(master, d, f"vaccine:{rid}"), status, time.time(), rid))
    else:
        c.execute("UPDATE vaccine_records SET blob=?, updated_at=? WHERE id=?", (seal(master, d, f"vaccine:{rid}"), time.time(), rid))


def _out(row, master: bytes, full: bool = True) -> dict:
    d = _blob(row, master)
    out = {"id": row["id"], "kind": row["kind"], "patient_id": row["patient_id"], "status": row["status"],
           "created_at": M.iso(row["created_at"]), "updated_at": M.iso(row["updated_at"])}
    if row["kind"] == "import" and not full:
        out.update({k: d.get(k) for k in ("filenames", "format", "summary", "file_ids", "saved_counts", "issuer")})
        out["dose_count"] = len(d.get("doses") or [])
        return out
    out.update(d)
    if "file_id" in out and not D._file_ok(out.get("file_id")):
        out["file_id"] = None
    if "file_ids" in out:
        out["file_ids"] = [f for f in out["file_ids"] or [] if D._file_ok(f)]
    return out


def doses_of(pid: str, master: bytes) -> list[dict]:
    return [_out(r, master) for r in M.store.conn().execute("SELECT * FROM vaccine_records WHERE patient_id=? AND kind='dose' AND status='saved'", (pid,)).fetchall()]


def default_schedule() -> str:
    """The vault-wide recommendation schedule (Settings); patients can override it."""
    sid = M.store.get_config(vs.CONFIG_KEY, vs.DEFAULT)
    return sid if vs.valid(sid) else vs.DEFAULT


def schedule_for(patient: dict) -> tuple[str, bool]:
    """(schedule id, True if it is the patient's own choice rather than the default)."""
    own = patient.get("vaccine_schedule")
    return (own, True) if vs.valid(own) else (default_schedule(), False)


def due_counts(master: bytes) -> dict[str, int]:
    """Patient id -> number of vaccine groups overdue or due within 30 days,
    under each patient's recommendation schedule."""
    by: dict[str, list[dict]] = {}
    for r in M.store.conn().execute("SELECT id, patient_id, blob FROM vaccine_records WHERE kind='dose' AND status='saved'"):
        by.setdefault(r["patient_id"], []).append(unseal(master, r["blob"], f"vaccine:{r['id']}"))
    if not by:
        return {}
    today, out = _today(), {}
    for r in M.store.conn().execute("SELECT id, blob FROM patients"):
        if r["id"] not in by:
            continue
        p = unseal(master, r["blob"], f"patient:{r['id']}")
        sid, _own = schedule_for(p)
        out[r["id"]] = sum(1 for g in vc.summarize(by[r["id"]], today, sid, p.get("date_of_birth")) if g["status"] in ("overdue", "due_soon"))
    return out


def schedule_out(sid: str, own: bool) -> dict:
    s = vs.get(sid)
    return {"id": s["id"], "label": s["label"], "short": s["short"], "note": s["note"], "sources": s["sources"], "own": own}


# ------------------------------------------------------------------ files


def _docs_study(pid: str, master: bytes) -> str:
    """The patient's 'Vaccination records' study (cards and exports)."""
    for r in M.store.conn().execute("SELECT * FROM studies WHERE patient_id=?", (pid,)).fetchall():
        if unseal(master, r["blob"], f"study:{r['id']}").get("vaccine_docs"):
            return r["id"]
    return M._insert_study(pid, {"title": "Vaccination records", "modality": VACCINE_MODALITY, "vaccine_docs": True}, master)


def _process(sp, name: str, pid: str, master: bytes, res: dict, depth: int = 0) -> None:
    with sp.open() as fp:
        sniffed, _mime = media.sniff(fp, name)
        fp.seek(0)
        head = fp.read(256)
    if sniffed == "empty":
        res["skipped"].append(name)
        return
    kind = sniffed if sniffed in ("pdf", "image", "zip") else vp.data_kind(name, head)
    if kind is None or sniffed == "dicom":
        res["skipped"].append(name)
        return
    if kind == "zip":
        if depth > 1:
            res["skipped"].append(f"{name} (ZIP inside a ZIP inside a ZIP)")
            return
        for base, member in D._zip_members(sp, res["skipped"]):
            try:
                _process(member, base, pid, master, res, depth + 1)
            finally:
                member.close()
        return
    f = M._ingest(sp, name, pid, _docs_study(pid, master), master, "report" if kind in ("pdf", "image") else "other")
    res["file_ids"].append(f["id"])
    res["filenames"].append(f["filename"])
    if kind == "image":
        res["image_ids"].append(f["id"])
    data = D._read(sp, MAX_DATA_FILE)
    if data is None:
        res["warnings"].append(f"{name} is too large to read (over {MAX_DATA_FILE // (1024 * 1024)} MB); it was kept but not read.")
        return
    try:
        r = vp.parse_any(data, kind)
    except (vp.ParseError, D.dp.ParseError) as exc:
        res["warnings"].append(f"{name}: {exc}.")
        return
    except Exception:
        log.exception("vaccine parse failed")
        res["warnings"].append(f"{name} could not be read automatically.")
        return
    for d in r.get("doses") or []:
        d["file_id"] = f["id"]
    res["parsed"].append(r)


def _import(parts: list, qr: list[str], pid: str, patient: dict, master: bytes) -> dict:
    res = {"file_ids": [], "filenames": [], "image_ids": [], "parsed": [], "warnings": [], "skipped": []}
    for p in parts:
        _process(p.spool, p.filename or "vaccine-record", pid, master, res)
    qr_doses = 0
    if qr:
        try:
            r = vp.parse_shc(vp.shc_texts_to_jws(qr))
            for d in r["doses"]:
                d["file_id"] = res["image_ids"][0] if res["image_ids"] else None
            qr_doses = len(r["doses"])
            res["parsed"].append(r)
        except vp.ParseError as exc:
            res["warnings"].append(f"QR code: {exc}.")
    if not res["file_ids"] and not res["parsed"]:
        raise M.ApiError(400, "Nothing in this upload could be used. Upload a photo or PDF of a vaccination card, a SMART Health Card, or a FHIR, C-CDA, HL7 or CSV export.")
    merged = vp.merge(res["parsed"]) if res["parsed"] else vp.empty()
    if qr_doses:  # the QR code says it exactly; OCR of the same card photo is noise
        merged["doses"] = [d for d in merged["doses"] if d.get("cvx") or d.get("file_id") not in res["image_ids"] or d.get("confidence") == "high"]
        merged["warnings"] = [w for w in merged["warnings"] if not w.startswith(("No vaccinations", "This was read with OCR"))]
    warnings = res["warnings"] + merged["warnings"] + D._patient_warnings(patient, merged["patient"])
    if res["skipped"]:
        warnings.append(f"Skipped {len(res['skipped'])} file(s) that are not vaccination records: " + ", ".join(res["skipped"][:8]) + (" …" if len(res["skipped"]) > 8 else ""))
    have = _existing_keys(pid, master)
    for i, d in enumerate(merged["doses"]):
        d["order"] = i
        d["on_file"] = _key(d) in have
        d["include"] = not d["on_file"]
    blob = {
        "filenames": res["filenames"] + (["QR code"] if qr else []),
        "file_ids": res["file_ids"],
        "image_ids": res["image_ids"],
        "format": merged["format"],
        "method": merged["method"],
        "issuer": merged["issuer"],
        "parsed_patient": merged["patient"],
        "doses": merged["doses"],
        "warnings": warnings,
    }
    rid = _insert(pid, "import", blob, master, status="draft")
    return _out(_row(rid), master)


# ------------------------------------------------------------------ saving


def _key(d: dict) -> tuple:
    return (d.get("date"), tuple(sorted(d.get("groups") or [])) or (d.get("vaccine") or "").lower())


def _existing_keys(pid: str, master: bytes) -> set:
    return {_key(d) for d in doses_of(pid, master)}


def _save_import(row, d: dict, j: dict, master: bytes, request: Request) -> dict:
    rid, pid = row["id"], row["patient_id"]
    if row["status"] != "draft":
        raise M.ApiError(400, "This import was already saved")
    doses = j.get("doses", d.get("doses") or [])
    if not isinstance(doses, list) or len(doses) > MAX_ITEMS:
        raise M.ApiError(400, f"Expected a list of up to {MAX_ITEMS} doses")
    keep = ("date", "vaccine", "cvx", "groups", "dose_number", "lot", "manufacturer", "site", "route", "given_by", "location", "next_due", "notes")
    if not D._bool(j.get("save", True)):
        d["doses"] = [{**x, "include": x.get("include", True)} for x in doses if isinstance(x, dict)]
        _update_blob(rid, d, master)
        return _out(_row(rid), master)
    rows = []
    for i, x in enumerate(doses):
        if not isinstance(x, dict) or x.get("include") is False:
            continue
        c = _clean(pid, {k: x.get(k) for k in keep if k in x}, where=f"Row {i + 1}: ")
        fid = x.get("file_id")
        c["file_id"] = fid if fid in (d.get("file_ids") or []) else None
        c["source"] = f"import:{rid}"
        rows.append(c)
    have = _existing_keys(pid, master)
    counts = {"doses": 0, "duplicates": 0}
    c = M.store.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        for x in rows:
            k = _key(x)
            if k in have:
                counts["duplicates"] += 1
                continue
            _insert(pid, "dose", x, master)
            have.add(k)
            counts["doses"] += 1
        d.update(doses=[], warnings=[], saved_counts=counts, summary=f"{counts['doses']} doses")
        _update_blob(rid, d, master, "saved")
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _activity(request, "vaccine.import_save", patient_id=pid, record_id=rid, **counts)
    out = _out(_row(rid), master)
    out["added"] = counts
    return out


# ------------------------------------------------------------------ endpoints


@router.get("/api/vaccines/info")
def vaccine_info(request: Request):
    M.data_access(request)
    u = M.require_user(request)
    sid = default_schedule()
    return {
        "ocr": labparse.ocr_available(),
        "groups": vc.group_list(sid),
        "schedules": vs.public_list(),
        "default_schedule": sid,
        "can_set_default": u.get("role") == "admin",
        "vaccines": vc.catalog(),
        "cvx": [{"code": k, "name": v, "groups": vc.groups_for_cvx(k)} for k, v in sorted(vc.CVX_NAMES.items(), key=lambda kv: kv[1])],
        "sites": vc.SITES,
        "routes": vc.ROUTES,
        "formats": ["Photo or PDF of a vaccine card", "Registry printout", "SMART Health Card (file or QR code)", "FHIR JSON", "C-CDA XML", "HL7 v2", "CSV", "ZIP"],
    }


@router.put("/api/vaccines/settings")
async def put_vaccine_settings(request: Request):
    """{default_schedule}: whose recommendations drive reminders for patients
    who haven't been given their own. Administrators only."""
    M.data_access(request)
    u = M.require_user(request)
    if u.get("role") != "admin":
        raise M.ApiError(403, "Only an administrator can change the default vaccine schedule")
    j = await M.body_json(request, 4 * 1024)
    sid = j.get("default_schedule")
    if not vs.valid(sid):
        raise M.ApiError(400, "Unknown vaccine schedule")
    old = default_schedule()
    M.store.set_config(vs.CONFIG_KEY, sid)
    if old != sid:
        _activity(request, "vaccine.settings", setting="default schedule", value=sid, previous=old)
    return {"default_schedule": sid}


@router.get("/api/patients/{pid}/vaccines")
def vaccine_overview(pid: str, request: Request):
    master = M.data_access(request)
    patient = M._get_patient(pid, master)
    rows = M.store.conn().execute("SELECT * FROM vaccine_records WHERE patient_id=?", (pid,)).fetchall()
    doses = [_out(r, master) for r in rows if r["kind"] == "dose"]
    imports = [_out(r, master, full=False) for r in rows if r["kind"] == "import"]
    today = _today()
    sid, own = schedule_for(patient)
    dob = patient.get("date_of_birth")
    groups = vc.summarize(doses, today, sid, dob)
    docs = None
    for r in M.store.conn().execute("SELECT * FROM studies WHERE patient_id=?", (pid,)).fetchall():
        if unseal(master, r["blob"], f"study:{r['id']}").get("vaccine_docs"):
            docs = r["id"]
    upcoming = sorted(g["next_due"] for g in groups if g["next_due"])
    out = {
        "doses": sorted(doses, key=lambda x: (x.get("date") or "", x["created_at"] or ""), reverse=True),
        "groups": groups,
        "due": [g for g in groups if g["status"] in ("overdue", "due_soon")],
        "next_due": upcoming[0] if upcoming else None,
        "drafts": sorted([x for x in imports if x["status"] == "draft"], key=lambda x: x["created_at"]),
        "imports": sorted([x for x in imports if x["status"] == "saved"], key=lambda x: x["created_at"], reverse=True),
        "recommended": vc.recommended(doses, today, sid, dob),
        "schedule": schedule_out(sid, own),
        "age": vc.age_on(dob, today),
        "docs_study_id": docs,
        "today": today,
    }
    _activity(request, "vaccine.view", patient_id=pid, dedupe=M.VIEW_DEDUPE)
    return out


@router.post("/api/patients/{pid}/vaccines/import")
async def import_records(pid: str, request: Request):
    """Upload a vaccine card photo, a SMART Health Card or an export; returns a
    draft to review. Field qr (repeatable) carries QR code text read in the browser."""
    master = M.data_access(request)
    patient = M._get_patient(pid, master)
    form = await M._upload_form(request)
    try:
        parts = form.files_named("file")
        qr = [q[:MAX_QR] for q in form.fields.get("qr", []) if q and "shc:/" in q][:20]
        if not parts and not qr:
            raise M.ApiError(400, "Choose a photo of the vaccine card or a file with your vaccination records")
        for p in parts:
            if p.size == 0:
                raise M.ApiError(400, f"{M.clean_filename(p.filename)} is empty")
        out = await asyncio.to_thread(_import, parts, qr, pid, patient, master)
    finally:
        form.close()
    _activity(request, "vaccine.import", patient_id=pid, record_id=out["id"], files=len(out.get("file_ids") or []),
              doses=len(out.get("doses") or []), format=out.get("format"), qr=bool(qr) or None)
    return out


@router.post("/api/patients/{pid}/vaccines/dose")
async def create_dose(pid: str, request: Request):
    master = M.data_access(request)
    M._get_patient(pid, master)
    j = await M.body_json(request, 64 * 1024)
    d = _clean(pid, j)
    rid = _insert(pid, "dose", d, master)
    _activity(request, "vaccine.dose_create", patient_id=pid, record_id=rid)
    return _out(_row(rid), master)


@router.get("/api/vaccines/{rid}")
def get_record(rid: str, request: Request):
    master = M.data_access(request)
    return _out(_row(rid), master)


@router.put("/api/vaccines/{rid}")
async def update_record(rid: str, request: Request):
    master = M.data_access(request)
    row = _row(rid)
    pid, kind = row["patient_id"], row["kind"]
    j = await M.body_json(request, 2 * 1024 * 1024)
    old = _blob(row, master)
    if kind == "import":
        return _save_import(row, old, j, master, request)
    d = _clean(pid, j, old)
    _update_blob(rid, d, master)
    _activity(request, "vaccine.dose_update", patient_id=pid, record_id=rid, changed=M._changed(old, d))
    return _out(_row(rid), master)


@router.delete("/api/vaccines/{rid}")
def delete_record(rid: str, request: Request, keep_file: int = 0):
    master = M.data_access(request)
    row = _row(rid)
    pid, kind = row["patient_id"], row["kind"]
    d = _blob(row, master)
    c = M.store.conn()
    removed = 0
    c.execute("DELETE FROM vaccine_records WHERE id=?", (rid,))
    if kind == "import" and not keep_file and row["status"] == "draft":
        # A saved import's files back the doses it created; only drafts take theirs along.
        for fid in d.get("file_ids") or []:
            if fid and D._file_ok(fid):
                c.execute("DELETE FROM files WHERE id=?", (fid,))
                M._remove_blobs(fid)
                removed += 1
    _activity(request, f"vaccine.{kind}_delete", patient_id=pid, record_id=rid, files=removed or None)
    return {"ok": True}


EXPORT_COLS = ["date", "vaccine", "cvx", "groups", "dose_number", "manufacturer", "lot", "site", "route", "given_by", "location", "next_due", "notes"]


@router.get("/api/patients/{pid}/vaccines/export.csv")
def export_csv(pid: str, request: Request):
    master = M.data_access(request)
    p = M._get_patient(pid, master)
    doses = sorted(doses_of(pid, master), key=lambda x: x.get("date") or "")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for x in doses:
        row = {**x, "groups": "; ".join(vc.GROUPS.get(g, (g,))[0] for g in x.get("groups") or []),
               "site": vc.SITES.get(x.get("site"), x.get("site")), "route": vc.ROUTES.get(x.get("route"), x.get("route"))}
        w.writerow(["" if row.get(k) is None else row.get(k) for k in EXPORT_COLS])
    _activity(request, "vaccine.export", patient_id=pid, doses=len(doses))
    safe = re.sub(r"[^A-Za-z0-9]+", "-", p.get("name") or "patient").strip("-") or "patient"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{safe}-vaccinations.csv"', "Cache-Control": "no-store"})
