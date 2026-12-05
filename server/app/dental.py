"""DentalVault: each patient's dentists, visits, procedures, restorations
(fillings, crowns, root canals, implants...) and dental invoices.

Records come from three places:
  * typed in by hand;
  * an export from the dental office (a ZIP, PDF, CSV, FHIR JSON or C-CDA XML)
    that is unpacked and read into a draft import, which the user checks and
    saves (see dentalparse.py for the formats);
  * a scanned or photographed invoice, read into a draft invoice.

Storage
  dental_records  one row per record; kind is dentist | visit | procedure |
                  restoration | invoice | import. Everything but ids, kind,
                  status and times is sealed with the master key.
Original documents (exports, invoices) go into the patient's "Dental records"
study (modality DENTAL, shown under Dental, not Scans); X-ray images from an
export go into a "Dental X-rays" study that shows under Scans with the viewer.
Both are normal encrypted files, so they are backed up and re-keyed like every
other file.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time
import zipfile
import zlib

from fastapi import APIRouter, Request
from fastapi.responses import Response

from . import dentalcodes as dc
from . import dentalparse as dp
from . import labparse, media
from . import main as M
from .spool import Spool, SpoolFull
from .store import seal, unseal

log = logging.getLogger("medvault.dental")
router = APIRouter()

KINDS = ("dentist", "visit", "procedure", "restoration", "invoice", "import")
DENTAL_MODALITY = "DENTAL"  # study holding exports and invoices
XRAY_MODALITY = "IO"  # DICOM's code for intra-oral radiography
MAX_DATA_FILE = 25 * 1024 * 1024  # a single CSV / JSON / XML / PDF that is read
MAX_ZIP_MEMBERS = 5000
MAX_ITEMS = 2000


def _activity(request: Request, action: str, **details) -> None:
    fn = getattr(M, "log_event", None)
    if fn is None:
        return
    try:
        fn(request, action, **details)
    except Exception:  # never fail the request over the log
        log.exception("activity log write failed")


# ------------------------------------------------------------------ field rules

def _money(v, what: str):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise M.ApiError(400, f"{what} must be an amount")
    f = dp.parse_money(v)
    if f is None or abs(f) > 1e8:
        raise M.ApiError(400, f"{what} must be an amount")
    return f


def _enum(v, allowed: dict, what: str, default=None):
    if v in (None, ""):
        return default
    if v not in allowed:
        raise M.ApiError(400, f"{what} must be one of {', '.join(allowed)}")
    return v


def _bool(v) -> bool:
    return v is True or v in ("1", "true", "on", 1)


def _tooth(v, what="Tooth"):
    if v in (None, ""):
        return None
    t = dc.norm_tooth(v)
    if not t:
        raise M.ApiError(400, f"{what} must be a tooth number 1-32 or a baby tooth A-T")
    return t


def _surfaces(v):
    if v in (None, ""):
        return None
    s = dc.norm_surfaces(v)
    if not s:
        raise M.ApiError(400, "Surfaces are letters M, O, D, B, L, F or I (for example MOD)")
    return s


def _code(v):
    if v in (None, ""):
        return None
    c = dc.norm_code(v)
    if not c:
        raise M.ApiError(400, "Procedure codes look like D2392")
    return c


def _ref(pid: str, v, kind: str, what: str):
    if v in (None, ""):
        return None
    r = M.store.conn().execute("SELECT kind, patient_id FROM dental_records WHERE id=?", (str(v),)).fetchone()
    if not r or r["kind"] != kind or r["patient_id"] != pid:
        raise M.ApiError(400, f"{what} not found")
    return str(v)


TEXT = {"name": 120, "practice": 160, "phone": 40, "email": 160, "address": 400, "website": 200, "npi": 20, "notes": 4000,
        "reason": 400, "description": 300, "invoice_number": 40, "provider": 120}


def _clean(kind: str, pid: str, j: dict, existing: dict | None = None) -> dict:
    if not isinstance(j, dict):
        raise M.ApiError(400, "Expected an object")
    d = dict(existing or {})
    S = lambda k: M._str(j[k], TEXT.get(k, 200))  # noqa: E731
    if kind == "dentist":
        for k in ("name", "practice", "phone", "email", "address", "website", "npi", "notes"):
            if k in j:
                d[k] = S(k)
        if "specialty" in j:
            d["specialty"] = _enum(j["specialty"], dc.SPECIALTIES, "Specialty", "general")
        for k in ("primary", "former"):
            if k in j:
                d[k] = _bool(j[k])
        if not (d.get("name") or d.get("practice")):
            raise M.ApiError(400, "Enter the dentist's name or the practice name")
    elif kind == "visit":
        if "date" in j:
            d["date"] = M._valid_date(M._str(j["date"], 10), "Visit date")
        if "next_visit" in j:
            d["next_visit"] = M._valid_date(M._str(j["next_visit"], 10), "Next visit")
        if "type" in j:
            d["type"] = _enum(j["type"], dc.VISIT_TYPES, "Visit type", "other")
        for k in ("reason", "notes"):
            if k in j:
                d[k] = S(k)
        if "dentist_id" in j:
            d["dentist_id"] = _ref(pid, j["dentist_id"], "dentist", "Dentist")
        if not d.get("date"):
            raise M.ApiError(400, "Enter the date of the visit")
    elif kind == "procedure":
        if "date" in j:
            d["date"] = M._valid_date(M._str(j["date"], 10), "Procedure date")
        if "code" in j:
            d["code"] = _code(j["code"])
        for k in ("description", "notes"):
            if k in j:
                d[k] = S(k)
        if "tooth" in j:
            d["tooth"] = _tooth(j["tooth"])
        if "surfaces" in j:
            d["surfaces"] = _surfaces(j["surfaces"])
        if "status" in j:
            d["status"] = _enum(j["status"], dc.PROCEDURE_STATUS, "Status", "completed")
        for k, w in (("fee", "Fee"), ("insurance_paid", "Insurance paid"), ("patient_paid", "Patient paid")):
            if k in j:
                d[k] = _money(j[k], w)
        if "visit_id" in j:
            d["visit_id"] = _ref(pid, j["visit_id"], "visit", "Visit")
        if "dentist_id" in j:
            d["dentist_id"] = _ref(pid, j["dentist_id"], "dentist", "Dentist")
        d.setdefault("status", "completed")
        if not d.get("description") and d.get("code"):
            d["description"] = dc.describe(d["code"])
        if not (d.get("code") or d.get("description")):
            raise M.ApiError(400, "Enter a procedure code or a description")
    elif kind == "restoration":
        if "type" in j:
            d["type"] = _enum(j["type"], dc.RESTORATION_TYPES, "Type")
        if "material" in j:
            d["material"] = _enum(j["material"], dc.MATERIALS, "Material")
        if "tooth" in j:
            d["tooth"] = _tooth(j["tooth"])
        if "teeth" in j:  # bridges and partials span teeth
            teeth = j["teeth"] if isinstance(j["teeth"], list) else re.split(r"[\s,\-]+", str(j["teeth"] or ""))
            d["teeth"] = [t for t in (_tooth(x) for x in teeth[:32] if str(x).strip()) if t] or None
        if "surfaces" in j:
            d["surfaces"] = _surfaces(j["surfaces"])
        if "date" in j:
            d["date"] = M._valid_date(M._str(j["date"], 10), "Date placed")
        if "status" in j:
            d["status"] = _enum(j["status"], dc.RESTORATION_STATUS, "Status", "current")
        if "notes" in j:
            d["notes"] = S("notes")
        if "dentist_id" in j:
            d["dentist_id"] = _ref(pid, j["dentist_id"], "dentist", "Dentist")
        if "procedure_id" in j:
            d["procedure_id"] = _ref(pid, j["procedure_id"], "procedure", "Procedure")
        d.setdefault("status", "current")
        if not d.get("type"):
            raise M.ApiError(400, "Choose what kind of restoration this is")
        if not (d.get("tooth") or d.get("teeth")) and d["type"] != "denture":
            raise M.ApiError(400, "Enter the tooth")
    elif kind == "invoice":
        if "date" in j:
            d["date"] = M._valid_date(M._str(j["date"], 10), "Invoice date")
        if "paid_date" in j:
            d["paid_date"] = M._valid_date(M._str(j["paid_date"], 10), "Paid date")
        for k in ("invoice_number", "notes"):
            if k in j:
                d[k] = S(k)
        for k, w in (("total", "Total"), ("insurance_paid", "Insurance paid"), ("adjustments", "Adjustments"), ("patient_due", "Patient portion"), ("paid", "Amount paid")):
            if k in j:
                d[k] = _money(j[k], w)
        if "dentist_id" in j:
            d["dentist_id"] = _ref(pid, j["dentist_id"], "dentist", "Dentist")
        if "visit_id" in j:
            d["visit_id"] = _ref(pid, j["visit_id"], "visit", "Visit")
        if "items" in j:
            if not isinstance(j["items"], list) or len(j["items"]) > 200:
                raise M.ApiError(400, "Expected a list of up to 200 invoice lines")
            d["items"] = [_item(x, i) for i, x in enumerate(j["items"]) if not (isinstance(x, dict) and x.get("include") is False)]
    return d


def _item(x, i: int) -> dict:
    if not isinstance(x, dict):
        raise M.ApiError(400, "Each invoice line must be an object")
    it = {
        "code": _code(x.get("code")),
        "description": M._str(x.get("description"), 300),
        "tooth": _tooth(x.get("tooth"), f"Tooth on line {i + 1}"),
        "surfaces": _surfaces(x.get("surfaces")),
        "fee": _money(x.get("fee"), f"Fee on line {i + 1}"),
        "date": M._valid_date(M._str(x.get("date"), 10), f"Date on line {i + 1}"),
    }
    if not (it["code"] or it["description"]):
        raise M.ApiError(400, f"Line {i + 1} needs a code or a description")
    it["description"] = it["description"] or dc.describe(it["code"])
    return it


# ------------------------------------------------------------------ rows

def _row(rid: str, kind: str | None = None):
    r = M.store.conn().execute("SELECT * FROM dental_records WHERE id=?", (rid,)).fetchone()
    if not r or (kind and r["kind"] != kind):
        raise M.ApiError(404, "Dental record not found")
    return r


def _blob(row, master: bytes) -> dict:
    return unseal(master, row["blob"], f"dental:{row['id']}")


def _insert(pid: str, kind: str, d: dict, master: bytes, status: str = "saved") -> str:
    rid = M.crypto.random_id() + M.crypto.random_id()
    now = time.time()
    M.store.conn().execute(
        "INSERT INTO dental_records(id,patient_id,kind,status,created_at,updated_at,blob) VALUES(?,?,?,?,?,?,?)",
        (rid, pid, kind, status, now, now, seal(master, d, f"dental:{rid}")),
    )
    return rid


def _update_blob(rid: str, d: dict, master: bytes, status: str | None = None) -> None:
    c = M.store.conn()
    if status:
        c.execute("UPDATE dental_records SET blob=?, status=?, updated_at=? WHERE id=?", (seal(master, d, f"dental:{rid}"), status, time.time(), rid))
    else:
        c.execute("UPDATE dental_records SET blob=?, updated_at=? WHERE id=?", (seal(master, d, f"dental:{rid}"), time.time(), rid))


def _file_ok(fid: str | None) -> bool:
    return bool(fid) and M.store.conn().execute("SELECT 1 FROM files WHERE id=?", (fid,)).fetchone() is not None


def _out(row, master: bytes, full: bool = True) -> dict:
    d = _blob(row, master)
    out = {"id": row["id"], "kind": row["kind"], "patient_id": row["patient_id"], "status": row["status"],
           "created_at": M.iso(row["created_at"]), "updated_at": M.iso(row["updated_at"])}
    if row["kind"] == "import" and not full:
        keep = ("filenames", "format", "summary", "file_ids", "saved_counts")
        out.update({k: d.get(k) for k in keep})
        out["procedure_count"] = len(d.get("procedures") or [])
        return out
    out.update(d)
    if "file_id" in out and not _file_ok(out.get("file_id")):
        out["file_id"] = None
    if "file_ids" in out:
        out["file_ids"] = [f for f in out["file_ids"] or [] if _file_ok(f)]
    if row["kind"] == "procedure":
        out["category"] = dc.category(d.get("code"))
    return out


def _all(pid: str, master: bytes) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    for r in M.store.conn().execute("SELECT * FROM dental_records WHERE patient_id=?", (pid,)).fetchall():
        out[r["kind"]].append(_out(r, master, full=r["kind"] != "import"))
    return out


# ------------------------------------------------------------------ files

def _docs_study(pid: str, master: bytes) -> str:
    """The patient's 'Dental records' study (exports and invoices)."""
    c = M.store.conn()
    for r in c.execute("SELECT * FROM studies WHERE patient_id=?", (pid,)).fetchall():
        if unseal(master, r["blob"], f"study:{r['id']}").get("dental_docs"):
            return r["id"]
    return M._insert_study(pid, {"title": "Dental records", "modality": DENTAL_MODALITY, "dental_docs": True}, master)


def _xray_study(pid: str, master: bytes) -> str:
    """A new 'Dental X-rays' study; dated once the records are read."""
    return M._insert_study(pid, {"title": "Dental X-rays", "modality": XRAY_MODALITY, "body_part": "Teeth", "dental_xrays": True}, master)


def _date_xray_study(sid: str, master: bytes, when: str | None, facility: str | None) -> None:
    r = M.store.conn().execute("SELECT * FROM studies WHERE id=?", (sid,)).fetchone()
    if not r:
        return
    sd = unseal(master, r["blob"], f"study:{sid}")
    sd.update(study_date=when or sd.get("study_date"), facility=facility or sd.get("facility"))
    M.store.conn().execute("UPDATE studies SET blob=? WHERE id=?", (seal(master, sd, f"study:{sid}"), sid))


def _spool_bytes(data: bytes) -> Spool:
    sp = Spool(M.store.tmp_dir)
    sp.write(data)
    return sp.finish()


def _read(sp: Spool, limit: int) -> bytes | None:
    with sp.open() as fp:
        data = fp.read(limit + 1)
    return None if len(data) > limit else data


def _classify(name: str, head: bytes, sniffed: str) -> str | None:
    """What to do with one file: pdf | image | dicom | csv | json | xml | text, or None to skip."""
    if sniffed in ("pdf", "image", "dicom", "zip"):
        return sniffed
    return dp.data_kind(name, head)


def _zip_members(sp: Spool, skipped: list):
    """(name, spool) for each useful file in a ZIP export. Spools are the
    caller's to close. Size limits as for imaging uploads (zip bombs)."""
    try:
        z = zipfile.ZipFile(sp.open())
    except (zipfile.BadZipFile, OSError, ValueError):
        raise M.ApiError(400, "This ZIP file is damaged or incomplete")
    used = 0
    with z:
        members = [m for m in z.infolist() if not m.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise M.ApiError(400, "The ZIP has too many files")
        for m in members:
            path = m.filename.replace("\\", "/")
            base = M.clean_filename(path, "")
            low = base.lower()
            if not base or base.startswith(".") or "__MACOSX" in path or base.upper() in M.SKIP_NAMES or (low.endswith(M.SKIP_EXT) and not low.endswith(".xml")) or M.VIEWER_DIRS.search("/" + path):
                skipped.append(m.filename)
                continue
            if m.flag_bits & 0x1:
                skipped.append(m.filename + " (password-protected)")
                continue
            if m.file_size > M.MAX_UPLOAD:
                raise M.ApiError(413, f"{base} inside the ZIP is larger than the upload limit")
            out = Spool(M.store.tmp_dir, limit=M.MAX_UPLOAD + 1)
            try:
                with z.open(m) as src:
                    while chunk := src.read(1 << 20):
                        out.write(chunk)
                        used += len(chunk)
                        if used > M.MAX_ZIP_TOTAL:
                            raise SpoolFull(M.MAX_ZIP_TOTAL)
                out.finish()
            except SpoolFull:
                out.close()
                raise M.ApiError(413, "The ZIP expands to more data than allowed (zip bomb protection)")
            except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, zlib.error) as exc:
                out.close()
                skipped.append(f"{m.filename} (unreadable: {exc.__class__.__name__})")
                continue
            yield base, out


def _process(sp: Spool, name: str, pid: str, master: bytes, res: dict, depth: int = 0) -> None:
    with sp.open() as fp:
        sniffed, _mime = media.sniff(fp, name)
        fp.seek(0)
        head = fp.read(256)
    kind = _classify(name, head, sniffed)
    if kind is None or sniffed == "empty":
        res["skipped"].append(name)
        return
    if kind == "zip":
        if depth > 1:
            res["skipped"].append(f"{name} (ZIP inside a ZIP inside a ZIP)")
            return
        for base, member in _zip_members(sp, res["skipped"]):
            try:
                _process(member, base, pid, master, res, depth + 1)
            finally:
                member.close()
        return
    if kind == "dicom" or (kind == "image" and depth > 0):
        # X-rays and photos in an export: kept as images for the viewer.
        # DICOM finds (or makes) its own study from its tags.
        try:
            if kind == "image" and not res["xray_sid"]:
                res["xray_sid"] = _xray_study(pid, master)
            f = M._ingest(sp, name, pid, res["xray_sid"] if kind == "image" else None, master, "image")
        except M.ApiError as exc:
            res["skipped"].append(f"{name} ({exc.msg})")
            return
        if f["study_id"] not in res["image_studies"]:
            res["image_studies"].append(f["study_id"])
        res["image_count"] += 0 if f.get("duplicate") else 1
        return
    # Documents: keep the original, then read it.
    f = M._ingest(sp, name, pid, _docs_study(pid, master), master, "report" if kind in ("pdf", "image") else "other")
    res["file_ids"].append(f["id"])
    res["filenames"].append(f["filename"])
    data = _read(sp, MAX_DATA_FILE)
    if data is None:
        res["warnings"].append(f"{name} is too large to read (over {MAX_DATA_FILE // (1024 * 1024)} MB); it was kept but not read.")
        return
    try:
        r = dp.parse_any(data, kind)
    except dp.ParseError as exc:
        res["warnings"].append(f"{name}: {exc}.")
        return
    except Exception:
        log.exception("dental parse failed")
        res["warnings"].append(f"{name} could not be read automatically.")
        return
    res["parsed"].append(r)


def _match_dentist(pid: str, guess: dict, master: bytes) -> str | None:
    norm = lambda s: re.sub(r"[^a-z]", "", (s or "").lower().replace("dr.", "").replace("dds", "").replace("dmd", ""))  # noqa: E731
    gn, gp = norm(guess.get("name")), norm(guess.get("practice"))
    if not (gn or gp):
        return None
    for r in M.store.conn().execute("SELECT * FROM dental_records WHERE patient_id=? AND kind='dentist'", (pid,)).fetchall():
        d = _blob(r, master)
        if (gn and norm(d.get("name")) == gn) or (not gn and gp and norm(d.get("practice")) == gp):
            return r["id"]
    return None


def _patient_warnings(patient: dict, found: dict) -> list[str]:
    w = []
    dob, name = found.get("dob"), found.get("name")
    toks = lambda n: {t for t in re.split(r"[^a-z]+", (n or "").lower()) if len(t) > 1}  # noqa: E731
    if dob and patient.get("date_of_birth") and dob != patient["date_of_birth"]:
        w.append(f"The records give a date of birth of {dob}, not {patient.get('name')}'s ({patient['date_of_birth']}). Check that this is the right patient.")
    elif name and patient.get("name") and not (toks(name) & toks(patient["name"])):
        w.append(f"The records are for {name}, which does not look like {patient.get('name')}. Check that this is the right patient.")
    return w


def _import(parts: list, pid: str, patient: dict, master: bytes) -> dict:
    res = {"file_ids": [], "filenames": [], "xray_sid": None, "image_studies": [], "image_count": 0, "parsed": [], "warnings": [], "skipped": []}
    for p in parts:
        _process(p.spool, p.filename or "dental-export", pid, master, res)
    merged = dp.merge(res["parsed"]) if res["parsed"] else dp.empty()
    if res["xray_sid"]:
        dates = [x["date"] for x in merged["procedures"] if x.get("date") and x.get("status") == "completed"]
        _date_xray_study(res["xray_sid"], master, max(dates) if dates else None, merged["dentist"].get("practice"))
    xray_studies = res["image_studies"]
    if not res["file_ids"] and not res["image_count"]:
        raise M.ApiError(400, "Nothing in this upload could be used. Upload a ZIP, PDF, CSV, JSON or XML export, or a photo of your records.")
    warnings = res["warnings"] + merged["warnings"] + _patient_warnings(patient, merged["patient"])
    if res["skipped"]:
        warnings.append(f"Skipped {len(res['skipped'])} file(s) that are not records or images: " + ", ".join(res["skipped"][:8]) + (" …" if len(res["skipped"]) > 8 else ""))
    if not merged["procedures"] and res["image_count"] and not res["parsed"]:
        warnings = [w for w in warnings if not w.startswith("No procedures")]
    for i, p in enumerate(merged["procedures"]):
        p["order"] = i
    blob = {
        "filenames": res["filenames"],
        "file_ids": res["file_ids"],
        "xray_study_ids": xray_studies,
        "image_count": res["image_count"],
        "format": merged["format"],
        "method": merged["method"],
        "dentist": {k: v for k, v in merged["dentist"].items() if v},
        "dentist_match": _match_dentist(pid, merged["dentist"], master),
        "parsed_patient": merged["patient"],
        "procedures": merged["procedures"],
        "visits": merged["visits"],
        "warnings": warnings,
    }
    rid = _insert(pid, "import", blob, master, status="draft")
    return _out(_row(rid), master)


def _invoice_scan(sp: Spool, filename: str, pid: str, patient: dict, master: bytes) -> dict:
    with sp.open() as fp:
        kind, _ = media.sniff(fp, filename)
    if kind not in ("pdf", "image"):
        raise M.ApiError(400, "Upload the invoice as a PDF or a photo")
    f = M._ingest(sp, filename, pid, _docs_study(pid, master), master, "report")
    data = _read(sp, MAX_DATA_FILE)
    warnings: list[str] = []
    parsed: dict = {"items": [], "dentist": {}, "patient": {}}
    if data is None:
        warnings.append("The file is too large to read automatically. Enter the amounts by hand.")
    else:
        try:
            parsed = dp.parse_invoice(data, kind)
            warnings += parsed.pop("warnings", [])
        except dp.ParseError as exc:
            warnings.append(f"{exc}. Enter the amounts by hand.")
        except Exception:
            log.exception("invoice parse failed")
            warnings.append("The invoice could not be read automatically. Enter the amounts by hand.")
    warnings += _patient_warnings(patient, parsed.get("patient") or {})
    d = {
        "date": parsed.get("date"),
        "invoice_number": parsed.get("invoice_number"),
        "total": parsed.get("total"),
        "insurance_paid": parsed.get("insurance_paid"),
        "adjustments": parsed.get("adjustments"),
        "patient_due": parsed.get("patient_due"),
        "paid": parsed.get("paid"),
        "items": [{k: it.get(k) for k in ("code", "description", "tooth", "surfaces", "fee", "date")} for it in parsed.get("items") or []][:200],
        "file_id": f["id"],
        "filename": f["filename"],
        "method": parsed.get("method"),
        "dentist_guess": {k: v for k, v in (parsed.get("dentist") or {}).items() if v},
        "dentist_id": _match_dentist(pid, parsed.get("dentist") or {}, master),
        "warnings": warnings,
    }
    rid = _insert(pid, "invoice", d, master, status="draft")
    return _out(_row(rid), master)


# ------------------------------------------------------------------ saving

def _dentist_from(pid: str, j, master: bytes) -> str | None:
    """An existing dentist id, or a new dentist from the draft's details."""
    if isinstance(j, str) and j:
        return _ref(pid, j, "dentist", "Dentist")
    if isinstance(j, dict) and (j.get("name") or j.get("practice")):
        if j.get("id"):
            return _ref(pid, j["id"], "dentist", "Dentist")
        d = _clean("dentist", pid, {k: j.get(k) for k in ("name", "practice", "phone", "email", "address", "website", "npi", "specialty") if k in j})
        if not M.store.conn().execute("SELECT 1 FROM dental_records WHERE patient_id=? AND kind='dentist'", (pid,)).fetchone():
            d["primary"] = True
        return _insert(pid, "dentist", d, master)
    return None


def _existing_procs(pid: str, master: bytes) -> dict:
    out = {}
    for r in M.store.conn().execute("SELECT * FROM dental_records WHERE patient_id=? AND kind='procedure'", (pid,)).fetchall():
        d = _blob(r, master)
        out[(d.get("date"), d.get("code"), d.get("tooth"), d.get("surfaces"))] = r["id"]
    return out


def _visits_by_date(pid: str, master: bytes) -> dict:
    out = {}
    for r in M.store.conn().execute("SELECT * FROM dental_records WHERE patient_id=? AND kind='visit'", (pid,)).fetchall():
        d = _blob(r, master)
        out.setdefault(d.get("date"), r["id"])
    return out


def _visit_type(codes: list[str]) -> str:
    cats = {dc.category(c) for c in codes if c}
    if cats & {"restorative", "endodontic", "implant", "bridge", "surgery", "prosthodontic"}:
        return "treatment"
    if cats & {"preventive"}:
        return "checkup"
    if cats == {"diagnostic"}:
        return "exam"
    if cats & {"orthodontic"}:
        return "ortho"
    return "other"


def _add_procedures(pid: str, rows: list[dict], dentist_id: str | None, master: bytes, source: str, visits_info: list[dict] | None = None, make_restorations: bool = True) -> dict:
    """Create visits (one per date), procedures and restorations. Skips
    procedures already on file (same date, code, tooth and surfaces)."""
    have = _existing_procs(pid, master)
    visits = _visits_by_date(pid, master)
    reasons = {v["date"]: v for v in visits_info or [] if v.get("date")}
    counts = {"visits": 0, "procedures": 0, "restorations": 0, "duplicates": 0}
    by_date: dict = {}
    for p in rows:
        by_date.setdefault(p.get("date"), []).append(p)
    for when in reasons:
        by_date.setdefault(when, [])
    for when, procs in sorted(by_date.items(), key=lambda kv: kv[0] or ""):
        vid = None
        if when:
            vid = visits.get(when)
            if not vid and (any(p.get("status") == "completed" for p in procs) or when in reasons):
                info = reasons.get(when, {})
                vid = _insert(pid, "visit", {"date": when, "type": _visit_type([p.get("code") for p in procs]), "reason": M._str(info.get("reason"), 400),
                                             "dentist_id": dentist_id, "source": source}, master)
                visits[when] = vid
                counts["visits"] += 1
        for p in procs:
            key = (p.get("date"), p.get("code"), p.get("tooth"), p.get("surfaces"))
            if key in have:
                counts["duplicates"] += 1
                continue
            d = _clean("procedure", pid, {k: p.get(k) for k in ("date", "code", "description", "tooth", "surfaces", "status", "fee", "insurance_paid", "patient_paid", "notes")})
            if p.get("status") != "planned" and vid:
                d["visit_id"] = vid
            d["dentist_id"] = dentist_id
            d["source"] = source
            prid = _insert(pid, "procedure", d, master)
            have[key] = prid
            counts["procedures"] += 1
            kind, mat = dc.restoration_for(d.get("code"))
            if make_restorations and kind and d.get("status") == "completed" and d.get("tooth"):
                _insert(pid, "restoration", {"type": kind, "material": mat, "tooth": d["tooth"], "surfaces": d.get("surfaces"), "date": d.get("date"),
                                             "status": "current", "dentist_id": dentist_id, "procedure_id": prid, "source": source}, master)
                counts["restorations"] += 1
    return counts


# ------------------------------------------------------------------ endpoints


@router.get("/api/dental/info")
def dental_info(request: Request):
    M.data_access(request)
    return {
        "ocr": labparse.ocr_available(),
        "codes": dc.catalog(),
        "categories": [{"id": k, "label": lbl} for _lo, _hi, k, lbl in dc.CATEGORIES],
        "restoration_types": dc.RESTORATION_TYPES,
        "materials": dc.MATERIALS,
        "specialties": dc.SPECIALTIES,
        "visit_types": dc.VISIT_TYPES,
        "procedure_status": dc.PROCEDURE_STATUS,
        "restoration_status": dc.RESTORATION_STATUS,
        "formats": ["ZIP", "PDF", "photo", "CSV", "FHIR JSON", "C-CDA XML", "TXT", "X-ray images", "DICOM"],
    }


@router.get("/api/patients/{pid}/dental")
def dental_overview(pid: str, request: Request):
    master = M.data_access(request)
    M._get_patient(pid, master)
    a = _all(pid, master)
    sortkey = lambda x: (x.get("date") or "", x["created_at"] or "")  # noqa: E731
    xrays = []
    for r in M.store.conn().execute("SELECT * FROM studies WHERE patient_id=?", (pid,)).fetchall():
        sd = unseal(master, r["blob"], f"study:{r['id']}")
        if sd.get("dental_xrays") or (sd.get("modality") or "").upper() in ("IO", "PX"):
            xrays.append(M._study_out(r, master))
    xrays.sort(key=lambda s: s.get("study_date") or "", reverse=True)
    docs = None
    for r in M.store.conn().execute("SELECT * FROM studies WHERE patient_id=?", (pid,)).fetchall():
        if unseal(master, r["blob"], f"study:{r['id']}").get("dental_docs"):
            docs = r["id"]
    today = time.strftime("%Y-%m-%d")
    upcoming = sorted([v["next_visit"] for v in a["visit"] if v.get("next_visit") and v["next_visit"] >= today])
    out = {
        "dentists": sorted(a["dentist"], key=lambda d: (bool(d.get("former")), not d.get("primary"), (d.get("name") or d.get("practice") or "").lower())),
        "visits": sorted(a["visit"], key=sortkey, reverse=True),
        "procedures": sorted(a["procedure"], key=sortkey, reverse=True),
        "restorations": sorted(a["restoration"], key=sortkey, reverse=True),
        "invoices": sorted([x for x in a["invoice"] if x["status"] == "saved"], key=sortkey, reverse=True),
        "drafts": sorted([x for x in a["invoice"] + a["import"] if x["status"] == "draft"], key=lambda x: x["created_at"]),
        "imports": sorted([x for x in a["import"] if x["status"] == "saved"], key=lambda x: x["created_at"], reverse=True),
        "xray_studies": xrays,
        "docs_study_id": docs,
        "next_visit": upcoming[0] if upcoming else None,
    }
    inv = out["invoices"]
    out["totals"] = {
        "billed": round(sum(x.get("total") or 0 for x in inv), 2),
        "insurance": round(sum(x.get("insurance_paid") or 0 for x in inv), 2),
        "patient": round(sum(x.get("patient_due") or 0 for x in inv), 2),
        "paid": round(sum(x.get("paid") or 0 for x in inv), 2),
    }
    _activity(request, "dental.view", patient_id=pid, dedupe=M.VIEW_DEDUPE)
    return out


@router.post("/api/patients/{pid}/dental/import")
async def import_export(pid: str, request: Request):
    """Upload what the dental office gave you; returns a draft to review."""
    master = M.data_access(request)
    patient = M._get_patient(pid, master)
    form = await M._upload_form(request)
    try:
        parts = form.files_named("file")
        if not parts:
            raise M.ApiError(400, "Choose the file from your dentist")
        for p in parts:
            if p.size == 0:
                raise M.ApiError(400, f"{M.clean_filename(p.filename)} is empty")
        out = await asyncio.to_thread(_import, parts, pid, patient, master)
    finally:
        form.close()
    _activity(request, "dental.import", patient_id=pid, record_id=out["id"], files=len(out.get("file_ids") or []), images=out.get("image_count"),
              procedures=len(out.get("procedures") or []), format=out.get("format"))
    return out


@router.post("/api/patients/{pid}/dental/invoices/scan")
async def scan_invoice(pid: str, request: Request):
    master = M.data_access(request)
    patient = M._get_patient(pid, master)
    form = await M._upload_form(request)
    try:
        parts = form.files_named("file")
        if len(parts) != 1:
            raise M.ApiError(400, "Upload one invoice at a time")
        p = parts[0]
        if p.size == 0:
            raise M.ApiError(400, f"{M.clean_filename(p.filename)} is empty")
        out = await asyncio.to_thread(_invoice_scan, p.spool, p.filename or "invoice.jpg", pid, patient, master)
    finally:
        form.close()
    _activity(request, "dental.invoice_scan", patient_id=pid, record_id=out["id"], file_id=out.get("file_id"))
    return out


@router.post("/api/patients/{pid}/dental/{kind}")
async def create_record(pid: str, kind: str, request: Request):
    master = M.data_access(request)
    if kind not in ("dentist", "visit", "procedure", "restoration", "invoice"):
        raise M.ApiError(404, "Unknown kind of dental record")
    M._get_patient(pid, master)
    j = await M.body_json(request, 512 * 1024)
    d = _clean(kind, pid, j)
    if kind == "dentist" and d.get("primary"):
        _clear_primary(pid, master)
    if kind == "dentist" and not M.store.conn().execute("SELECT 1 FROM dental_records WHERE patient_id=? AND kind='dentist'", (pid,)).fetchone():
        d["primary"] = True
    if kind == "invoice" and not (d.get("date")):
        raise M.ApiError(400, "Enter the invoice date")
    rid = _insert(pid, kind, d, master)
    added = None
    if kind == "procedure" and _bool(j.get("add_restoration")):
        rk, mat = dc.restoration_for(d.get("code"))
        if rk and d.get("tooth") and d.get("status") == "completed":
            _insert(pid, "restoration", {"type": rk, "material": mat, "tooth": d["tooth"], "surfaces": d.get("surfaces"), "date": d.get("date"),
                                         "status": "current", "dentist_id": d.get("dentist_id"), "procedure_id": rid}, master)
            added = rk
    _activity(request, f"dental.{kind}_create", patient_id=pid, record_id=rid, restoration=added)
    return _out(_row(rid), master)


def _clear_primary(pid: str, master: bytes, keep: str | None = None) -> None:
    for r in M.store.conn().execute("SELECT * FROM dental_records WHERE patient_id=? AND kind='dentist'", (pid,)).fetchall():
        if r["id"] == keep:
            continue
        d = _blob(r, master)
        if d.get("primary"):
            d["primary"] = False
            _update_blob(r["id"], d, master)


@router.get("/api/dental/{rid}")
def get_record(rid: str, request: Request):
    master = M.data_access(request)
    return _out(_row(rid), master)


@router.put("/api/dental/{rid}")
async def update_record(rid: str, request: Request):
    master = M.data_access(request)
    row = _row(rid)
    pid, kind = row["patient_id"], row["kind"]
    j = await M.body_json(request, 2 * 1024 * 1024)
    old = _blob(row, master)
    if kind == "import":
        return _save_import(row, old, j, master, request)
    d = _clean(kind, pid, j, old)
    status = None
    counts = None
    if kind == "invoice" and row["status"] == "draft":
        if _bool(j.get("save")):
            if not d.get("date"):
                raise M.ApiError(400, "Enter the invoice date")
            if "dentist" in j and not d.get("dentist_id"):
                d["dentist_id"] = _dentist_from(pid, j["dentist"], master)
            d.pop("warnings", None)
            status = "saved"
            if _bool(j.get("add_procedures")) and d.get("items"):
                rows = [{**it, "date": it.get("date") or d["date"], "status": "completed", "fee": it.get("fee")} for it in d["items"]]
                counts = _add_procedures(pid, rows, d.get("dentist_id"), master, source=f"invoice:{rid}")
                if not d.get("visit_id"):
                    d["visit_id"] = _visits_by_date(pid, master).get(d["date"])
    if kind == "dentist" and d.get("primary") and not old.get("primary"):
        _clear_primary(pid, master, keep=rid)
    _update_blob(rid, d, master, status)
    action = "dental.invoice_save" if status == "saved" else f"dental.{kind}_update"
    _activity(request, action, patient_id=pid, record_id=rid, changed=M._changed(old, d), **(counts or {}))
    out = _out(_row(rid), master)
    if counts:
        out["added"] = counts
    return out


def _save_import(row, d: dict, j: dict, master: bytes, request: Request) -> dict:
    rid, pid = row["id"], row["patient_id"]
    if row["status"] != "draft":
        raise M.ApiError(400, "This import was already saved")
    procs = j.get("procedures", d.get("procedures") or [])
    if not isinstance(procs, list) or len(procs) > MAX_ITEMS:
        raise M.ApiError(400, f"Expected a list of up to {MAX_ITEMS} procedures")
    rows = []
    for i, p in enumerate(procs):
        if not isinstance(p, dict) or p.get("include") is False:
            continue
        try:
            c = _clean("procedure", pid, {k: p.get(k) for k in ("date", "code", "description", "tooth", "surfaces", "status", "fee", "insurance_paid", "patient_paid")})
        except M.ApiError as exc:
            raise M.ApiError(400, f"Row {i + 1}: {exc.msg}")
        if not c.get("date") and c.get("status") == "completed":
            raise M.ApiError(400, f"Row {i + 1} ({c.get('description') or c.get('code')}) needs a date")
        rows.append(c)
    if not _bool(j.get("save", True)):
        d["procedures"] = [{**p, "include": p.get("include", True)} for p in procs if isinstance(p, dict)]
        _update_blob(rid, d, master)
        return _out(_row(rid), master)
    c = M.store.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        dentist_id = _dentist_from(pid, j.get("dentist") if "dentist" in j else (d.get("dentist_match") or d.get("dentist")), master)
        counts = _add_procedures(pid, rows, dentist_id, master, source=f"import:{rid}", visits_info=d.get("visits"),
                                 make_restorations=j.get("make_restorations", True) is not False)
        d.update(procedures=[], visits=[], warnings=[], saved_counts=counts, dentist_id=dentist_id,
                 summary=f"{counts['procedures']} procedures, {counts['visits']} visits, {counts['restorations']} restorations")
        _update_blob(rid, d, master, "saved")
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _activity(request, "dental.import_save", patient_id=pid, record_id=rid, **counts)
    out = _out(_row(rid), master)
    out["added"] = counts
    return out


@router.delete("/api/dental/{rid}")
def delete_record(rid: str, request: Request, keep_file: int = 0):
    master = M.data_access(request)
    row = _row(rid)
    pid, kind = row["patient_id"], row["kind"]
    d = _blob(row, master)
    c = M.store.conn()
    removed = 0
    c.execute("DELETE FROM dental_records WHERE id=?", (rid,))
    # Unlink anything that pointed at this record.
    field = {"dentist": "dentist_id", "visit": "visit_id", "procedure": "procedure_id"}.get(kind)
    if field:
        for r in c.execute("SELECT * FROM dental_records WHERE patient_id=?", (pid,)).fetchall():
            b = _blob(r, master)
            if b.get(field) == rid:
                b[field] = None
                _update_blob(r["id"], b, master)
    if kind in ("invoice", "import") and not keep_file:
        fids = [d.get("file_id")] if kind == "invoice" else list(d.get("file_ids") or [])
        for fid in fids:
            if fid and _file_ok(fid):
                c.execute("DELETE FROM files WHERE id=?", (fid,))
                M._remove_blobs(fid)
                removed += 1
    _activity(request, f"dental.{kind}_delete", patient_id=pid, record_id=rid, files=removed or None)
    return {"ok": True}


EXPORT_COLS = ["date", "code", "description", "category", "tooth", "surfaces", "status", "fee", "insurance_paid", "patient_paid", "dentist", "notes"]


@router.get("/api/patients/{pid}/dental/export.csv")
def export_csv(pid: str, request: Request):
    master = M.data_access(request)
    p = M._get_patient(pid, master)
    a = _all(pid, master)
    names = {x["id"]: x.get("name") or x.get("practice") for x in a["dentist"]}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for x in sorted(a["procedure"], key=lambda x: x.get("date") or ""):
        row = {**x, "dentist": names.get(x.get("dentist_id"))}
        w.writerow(["" if row.get(k) is None else row.get(k) for k in EXPORT_COLS])
    _activity(request, "dental.export", patient_id=pid, procedures=len(a["procedure"]))
    safe = re.sub(r"[^A-Za-z0-9]+", "-", p.get("name") or "patient").strip("-") or "patient"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{safe}-dental-history.csv"', "Cache-Control": "no-store"})
