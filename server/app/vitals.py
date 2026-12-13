"""Vitals: each patient's blood pressure (systolic/diastolic, pulse), SpO2
(blood oxygen) and body temperature readings over time, in a Vitals tab of the
patient record.

A reading is one sitting: any of blood pressure, pulse, SpO2 and temperature
taken at the same time, typed in by hand (from a home cuff, a pulse oximeter,
a thermometer, or a visit summary). Each reading is labeled against common
adult ranges (the 2025 AHA/ACC blood pressure categories, SpO2 95% and up,
fever from 38.0 °C / 100.4 °F) and the tab graphs each measure over time.

Storage
  vital_readings  one row per reading. Everything but ids and times (the
                  values, when it was taken, notes) is sealed with the master
                  key, so it is re-keyed, backed up and restored like the
                  other records.
Temperatures are kept in °C with the unit they were entered in, so they show
back the way they were typed.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import Response

from . import main as M
from . import vitalimport as VI
from .store import seal, unseal
from .vitalranges import (ARMS, BP_CATEGORIES, POSITIONS, RANGE, SOURCES, TEMP_SITES, TEXT, bp_category, c_to_f, f_to_c, info, pulse_level,
                          spo2_level, temp_level)

log = logging.getLogger("medvault.vitals")
router = APIRouter()

MAX_PER_PATIENT = 50_000

def _activity(request: Request, action: str, **details) -> None:
    fn = getattr(M, "log_event", None)
    if fn is None:
        return
    try:
        fn(request, action, **details)
    except Exception:  # never fail the request over the log
        log.exception("activity log write failed")


# ------------------------------------------------------------------ field rules

_TAKEN = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{1,2}):(\d{2}))?")


def _taken_at(v) -> str:
    """'2026-12-09T07:30' (local time, minutes). A date alone means noon-less: 00:00."""
    s = M._str(v, 40)
    m = _TAKEN.fullmatch(s or "")
    if not m:
        raise M.ApiError(400, "When must be a date and time like 2026-12-09T07:30")
    try:
        dt = datetime.fromisoformat(f"{m.group(1)}T{int(m.group(2) or 0):02d}:{m.group(3) or '00'}")
    except ValueError:
        raise M.ApiError(400, "When must be a date and time like 2026-12-09T07:30")
    if dt > datetime.now() + timedelta(days=1):
        raise M.ApiError(400, "When is in the future")
    if dt.year < 1900:
        raise M.ApiError(400, "When is too far in the past")
    return dt.strftime("%Y-%m-%dT%H:%M")


def _num(j: dict, k: str, what: str, integer: bool = True):
    v = j.get(k)
    if v in (None, ""):
        return None
    if isinstance(v, bool) or isinstance(v, (dict, list)):
        raise M.ApiError(400, f"{what} must be a number")
    try:
        f = float(str(v).strip().replace(",", "."))
    except ValueError:
        raise M.ApiError(400, f"{what} must be a number")
    if f != f or f in (float("inf"), float("-inf")):
        raise M.ApiError(400, f"{what} must be a number")
    return int(round(f)) if integer else f


def _check(k: str, v, what: str, unit: str):
    if v is None:
        return None
    lo, hi = RANGE[k]
    if not lo <= v <= hi:
        raise M.ApiError(400, f"{what} must be between {lo:g} and {hi:g} {unit}")
    return v


def _clean(j: dict, existing: dict | None = None) -> dict:
    if not isinstance(j, dict):
        raise M.ApiError(400, "Expected an object")
    d = dict(existing or {})
    if "taken_at" in j:
        d["taken_at"] = _taken_at(j["taken_at"])
    for k, what in (("systolic", "Systolic (top number)"), ("diastolic", "Diastolic (bottom number)"), ("pulse", "Pulse"), ("spo2", "SpO2")):
        if k in j:
            d[k] = _check(k, _num(j, k, what), what, "%" if k == "spo2" else "bpm" if k == "pulse" else "mmHg")
    if "temp" in j or "temp_unit" in j:
        unit = j.get("temp_unit", d.get("temp_unit") or "C")
        if unit not in ("C", "F"):
            raise M.ApiError(400, "Temperature unit must be C or F")
        t = _num(j, "temp", "Temperature", integer=False) if "temp" in j else (
            (c_to_f(d["temp_c"]) if unit == "F" else d["temp_c"]) if d.get("temp_c") is not None else None)
        if t is None:
            d["temp_c"], d["temp_unit"] = None, None
        else:
            c = f_to_c(t) if unit == "F" else round(t, 2)
            lo, hi = RANGE["temp_c"]
            if not lo <= c <= hi:
                rng = f"{c_to_f(lo):g}-{c_to_f(hi):g} °F" if unit == "F" else f"{lo:g}-{hi:g} °C"
                raise M.ApiError(400, f"Temperature must be {rng}" + (" (is the unit right?)" if unit == "C" and t > 90 or unit == "F" and t < 50 else ""))
            d["temp_c"], d["temp_unit"] = c, unit
    if "arm" in j:
        d["arm"] = _enum(j["arm"], ARMS, "Arm")
    if "position" in j:
        d["position"] = _enum(j["position"], POSITIONS, "Position")
    if "temp_site" in j:
        d["temp_site"] = _enum(j["temp_site"], TEMP_SITES, "Where the temperature was taken")
    for k, n in TEXT.items():
        if k in j:
            d[k] = M._str(j[k], n)
    if not d.get("taken_at"):
        raise M.ApiError(400, "Enter when the reading was taken")
    if (d.get("systolic") is None) != (d.get("diastolic") is None):
        raise M.ApiError(400, "Enter both blood pressure numbers (top and bottom), or neither")
    if d.get("systolic") is not None and d["systolic"] <= d["diastolic"]:
        raise M.ApiError(400, "The top blood pressure number (systolic) must be higher than the bottom one (diastolic)")
    if all(d.get(k) is None for k in ("systolic", "pulse", "spo2", "temp_c")):
        raise M.ApiError(400, "Enter at least one of blood pressure, pulse, SpO2 or temperature")
    if d.get("systolic") is None:
        d.pop("arm", None), d.pop("position", None)
    if d.get("temp_c") is None:
        d.pop("temp_site", None)
    return d


def _enum(v, allowed: dict, what: str):
    if v in (None, ""):
        return None
    if v not in allowed:
        raise M.ApiError(400, f"{what} must be one of {', '.join(allowed)}")
    return v


# ------------------------------------------------------------------ rows


def _row(rid: str):
    r = M.store.conn().execute("SELECT * FROM vital_readings WHERE id=?", (rid,)).fetchone()
    if not r:
        raise M.ApiError(404, "Reading not found")
    return r


def _blob(row, master: bytes) -> dict:
    return unseal(master, row["blob"], f"vital:{row['id']}")


def _label(d: dict) -> dict:
    """The reading with its labels: bp_category, spo2_level, temp_level, pulse_level."""
    d["bp_category"] = bp_category(d.get("systolic"), d.get("diastolic"))
    d["spo2_level"] = spo2_level(d.get("spo2"))
    d["temp_level"] = temp_level(d.get("temp_c"))
    d["pulse_level"] = pulse_level(d.get("pulse"))
    d["temp_f"] = c_to_f(d["temp_c"]) if d.get("temp_c") is not None else None
    return d


def _out(row, master: bytes) -> dict:
    d = _blob(row, master)
    d.pop("ext", None)  # the dedupe key stays on the server
    return _label({"id": row["id"], "patient_id": row["patient_id"], "created_at": M.iso(row["created_at"]), "updated_at": M.iso(row["updated_at"]), **d})


def readings_of(pid: str, master: bytes) -> list[dict]:
    rows = M.store.conn().execute("SELECT * FROM vital_readings WHERE patient_id=?", (pid,)).fetchall()
    return sorted((_out(r, master) for r in rows), key=lambda x: (x.get("taken_at") or "", x["created_at"] or ""), reverse=True)


def _alert(latest: dict) -> list[str]:
    """Measures whose most recent reading is out of range enough to point out."""
    out = []
    b = latest.get("bp")
    if b and b["bp_category"] in ("stage2", "severe", "low"):
        out.append(f"blood pressure {b['systolic']}/{b['diastolic']}")
    s = latest.get("spo2")
    if s and s["spo2_level"] in ("low", "very_low"):
        out.append(f"SpO2 {s['spo2']}%")
    t = latest.get("temp")
    if t and t["temp_level"] in ("fever", "high_fever", "low"):
        out.append(f"temperature {t['temp_f'] if t.get('temp_unit') == 'F' else t['temp_c']:g} °{t.get('temp_unit') or 'C'}")
    return out


def _latest(readings: list[dict]) -> dict:
    """Newest reading that has each measure (readings are newest first)."""
    pick = lambda k: next((r for r in readings if r.get(k) is not None), None)  # noqa: E731
    return {"bp": pick("systolic"), "pulse": pick("pulse"), "spo2": pick("spo2"), "temp": pick("temp_c")}


def patient_summary(master: bytes) -> dict[str, dict]:
    """Patient id -> {count, last, alerts} for the patient list and home page.
    Alerts only for readings from the last 14 days: an old fever is history."""
    by: dict[str, list[dict]] = {}
    for r in M.store.conn().execute("SELECT id, patient_id, blob FROM vital_readings"):
        by.setdefault(r["patient_id"], []).append(_label(unseal(master, r["blob"], f"vital:{r['id']}")))
    cutoff = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M")
    out = {}
    for pid, rs in by.items():
        rs.sort(key=lambda x: x.get("taken_at") or "", reverse=True)
        recent = [x for x in rs if (x.get("taken_at") or "") >= cutoff]
        out[pid] = {"count": len(rs), "last": rs[0].get("taken_at"), "alerts": _alert(_latest(recent))}
    return out


def _averages(readings: list[dict], days: int) -> dict:
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")
    rs = [r for r in readings if (r.get("taken_at") or "") >= cutoff]
    avg = lambda k: (lambda v: round(sum(v) / len(v), 1) if v else None)([r[k] for r in rs if r.get(k) is not None])  # noqa: E731
    bp = [r for r in rs if r.get("systolic") is not None]
    out = {"days": days, "systolic": avg("systolic"), "diastolic": avg("diastolic"), "pulse": avg("pulse"), "spo2": avg("spo2"), "temp_c": avg("temp_c"),
           "bp_count": len(bp), "count": len(rs)}
    out["bp_category"] = bp_category(round(out["systolic"]), round(out["diastolic"])) if bp else None
    return out


# ------------------------------------------------------------------ endpoints


@router.get("/api/vitals/info")
def vitals_info(request: Request):
    M.data_access(request)
    return info()


@router.get("/api/patients/{pid}/vitals")
def vitals_overview(pid: str, request: Request):
    master = M.data_access(request)
    M._get_patient(pid, master)
    readings = readings_of(pid, master)
    latest = _latest(readings)
    out = {
        "readings": readings,
        "latest": latest,
        "alerts": _alert(latest),
        "avg30": _averages(readings, 30),
        "now": datetime.now().strftime("%Y-%m-%dT%H:%M"),
    }
    _activity(request, "vital.view", patient_id=pid, dedupe=M.VIEW_DEDUPE)
    return out


@router.post("/api/patients/{pid}/vitals")
async def create_reading(pid: str, request: Request):
    master = M.data_access(request)
    M._get_patient(pid, master)
    j = await M.body_json(request, 64 * 1024)
    d = _clean(j)
    c = M.store.conn()
    if c.execute("SELECT COUNT(*) FROM vital_readings WHERE patient_id=?", (pid,)).fetchone()[0] >= MAX_PER_PATIENT:
        raise M.ApiError(400, f"This patient already has {MAX_PER_PATIENT:,} readings")
    rid = M.crypto.random_id() + M.crypto.random_id()
    now = time.time()
    c.execute("INSERT INTO vital_readings(id,patient_id,created_at,updated_at,blob) VALUES(?,?,?,?,?)",
              (rid, pid, now, now, seal(master, d, f"vital:{rid}")))
    _activity(request, "vital.create", patient_id=pid, record_id=rid,
              measures=", ".join(n for k, n in (("systolic", "blood pressure"), ("pulse", "pulse"), ("spo2", "SpO2"), ("temp_c", "temperature")) if d.get(k) is not None))
    return _out(_row(rid), master)


@router.get("/api/vitals/{rid}")
def get_reading(rid: str, request: Request):
    master = M.data_access(request)
    return _out(_row(rid), master)


@router.put("/api/vitals/{rid}")
async def update_reading(rid: str, request: Request):
    master = M.data_access(request)
    row = _row(rid)
    j = await M.body_json(request, 64 * 1024)
    old = _blob(row, master)
    d = _clean(j, old)
    if d.get("ext") and d != old:
        d["edited"] = True  # a later sync keeps your correction
    M.store.conn().execute("UPDATE vital_readings SET blob=?, updated_at=? WHERE id=?", (seal(master, d, f"vital:{rid}"), time.time(), rid))
    _activity(request, "vital.update", patient_id=row["patient_id"], record_id=rid, changed=M._changed(old, d))
    return _out(_row(rid), master)


@router.delete("/api/vitals/{rid}")
def delete_reading(rid: str, request: Request):
    master = M.data_access(request)
    row = _row(rid)
    d = _blob(row, master)
    c = M.store.conn()
    with _patient_lock(row["patient_id"]):
        c.execute("BEGIN IMMEDIATE")
        try:
            if d.get("ext"):
                _ignore(c, row["patient_id"], d["ext"], master)  # so the next sync does not bring it back
            c.execute("DELETE FROM vital_readings WHERE id=?", (rid,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    _activity(request, "vital.delete", patient_id=row["patient_id"], record_id=rid)
    return {"ok": True}


EXPORT_COLS = ["taken_at", "systolic", "diastolic", "bp_category", "pulse", "spo2", "temp_c", "temp_f", "temp_unit", "temp_site", "arm", "position", "device", "notes", "source", "app"]


@router.get("/api/patients/{pid}/vitals/export.csv")
def export_csv(pid: str, request: Request):
    master = M.data_access(request)
    p = M._get_patient(pid, master)
    rows = list(reversed(readings_of(pid, master)))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for x in rows:
        row = {**x, "bp_category": BP_CATEGORIES[x["bp_category"]][0] if x.get("bp_category") else None,
               "temp_site": TEMP_SITES.get(x.get("temp_site")), "arm": ARMS.get(x.get("arm")), "position": POSITIONS.get(x.get("position")),
               "source": SOURCES.get(x.get("source") or "manual")}
        w.writerow(["" if row.get(k) is None else row.get(k) for k in EXPORT_COLS])
    _activity(request, "vital.export", patient_id=pid, readings=len(rows))
    safe = re.sub(r"[^A-Za-z0-9]+", "-", p.get("name") or "patient").strip("-") or "patient"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{safe}-vitals.csv"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ wearables and imports
#
# Readings from Health Connect (the Android app), Apple Health (an export file,
# or a native iOS app) and CSV files all go through apply_batch. Each carries
# an external id; the server keeps it sealed in the reading as "ext" and
# matches on it, so syncing or importing the same data again changes nothing:
#   same id, same values      -> unchanged
#   same id, new values       -> updated (a daily average that grew), unless you edited the reading
#   new id, same time+values  -> duplicate (the same cuff reading through two apps)
#   id of a reading you deleted -> ignored (vital_ignored keeps a sealed tombstone)

MAX_BATCH = 5000
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_PENDING: dict[str, dict] = {}  # file imports waiting for review, in memory only
PENDING_TTL = 30 * 60
SYNC_FIELDS = ("taken_at", "systolic", "diastolic", "pulse", "spo2", "temp", "temp_unit", "temp_site", "arm", "position", "notes", "device")
COMPARE_SKIP = ("import_id", "imported_at", "import_name")


def _patient_lock(pid: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(pid, threading.Lock())


def _ignore(c, pid: str, ext: str, master: bytes) -> None:
    iid = M.crypto.random_id() + M.crypto.random_id()
    c.execute("INSERT INTO vital_ignored(id,patient_id,created_at,blob) VALUES(?,?,?,?)", (iid, pid, time.time(), seal(master, {"ext": ext}, f"vitalignore:{iid}")))


def _content_key(d: dict) -> tuple:
    return (d.get("taken_at"), d.get("systolic"), d.get("diastolic"), d.get("pulse"), d.get("spo2"),
            None if d.get("temp_c") is None else round(d["temp_c"], 1))


def _small_int(v, lo: int, hi: int):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return int(round(v)) if lo <= v <= hi else None


def _synced(j, source: str) -> dict:
    """One reading from a sync or file import, checked like a typed-in one."""
    if not isinstance(j, dict):
        raise M.ApiError(400, "Each reading must be an object")
    ext = M._str(j.get("external_id"), 200)
    if not ext:
        raise M.ApiError(400, "Each reading needs an external_id")
    d = _clean({k: j[k] for k in SYNC_FIELDS if k in j})
    d["source"] = source
    d["ext"] = f"{source}|{ext}"
    app = M._str(j.get("app"), 80)
    if app:
        d["app"] = app
    if j.get("kind") == "daily":
        d["kind"] = "daily"
        if (v := _small_int(j.get("spo2_min"), 50, 100)) is not None and d.get("spo2") is not None:
            d["spo2_min"] = v
        if (v := _small_int(j.get("spo2_samples"), 1, 100_000)) is not None and d.get("spo2") is not None:
            d["spo2_samples"] = v
    return d


def apply_batch(pid: str, source: str, readings: list, master: bytes, *, import_id: str | None, import_name: str | None, dry: bool = False) -> dict:
    """Add, update or skip each reading (see above). dry=True only counts."""
    res = {"added": 0, "updated": 0, "unchanged": 0, "duplicate": 0, "ignored": 0, "invalid": 0, "errors": []}
    c = M.store.conn()
    with _patient_lock(pid):
        by_ext: dict[str, tuple[str, dict]] = {}
        content: set[tuple] = set()
        for r in c.execute("SELECT id, blob FROM vital_readings WHERE patient_id=?", (pid,)):
            d = unseal(master, r["blob"], f"vital:{r['id']}")
            if d.get("ext"):
                by_ext[d["ext"]] = (r["id"], d)
            content.add(_content_key(d))
        ignored = {unseal(master, r["blob"], f"vitalignore:{r['id']}").get("ext")
                   for r in c.execute("SELECT id, blob FROM vital_ignored WHERE patient_id=?", (pid,))}
        count = c.execute("SELECT COUNT(*) FROM vital_readings WHERE patient_id=?", (pid,)).fetchone()[0]
        now = time.time()
        stamp = datetime.now().strftime("%Y-%m-%dT%H:%M")
        inserts, updates = [], []
        for i, j in enumerate(readings):
            try:
                d = _synced(j, source)
            except M.ApiError as exc:
                res["invalid"] += 1
                if len(res["errors"]) < 20:
                    res["errors"].append({"index": i, "taken_at": j.get("taken_at") if isinstance(j, dict) else None, "error": exc.msg})
                continue
            if d["ext"] in ignored:
                res["ignored"] += 1
                continue
            hit = by_ext.get(d["ext"])
            if hit:
                rid, old = hit
                same = {k: v for k, v in old.items() if k not in COMPARE_SKIP + ("edited",)} == d
                if old.get("edited") or same:
                    res["unchanged"] += 1
                    continue
                nd = {**d, **{k: old[k] for k in COMPARE_SKIP if k in old}}
                updates.append((rid, nd))
                by_ext[d["ext"]] = (rid, nd)
                content.add(_content_key(nd))
                res["updated"] += 1
                continue
            if _content_key(d) in content:
                res["duplicate"] += 1
                continue
            if count + len(inserts) >= MAX_PER_PATIENT:
                raise M.ApiError(400, f"This patient would have more than {MAX_PER_PATIENT:,} readings")
            if import_id:
                d.update(import_id=import_id, imported_at=stamp)
            if import_name:
                d["import_name"] = import_name
            rid = M.crypto.random_id() + M.crypto.random_id()
            inserts.append((rid, d))
            by_ext[d["ext"]] = (rid, d)
            content.add(_content_key(d))
            res["added"] += 1
        if dry or not (inserts or updates):
            return res
        c.execute("BEGIN IMMEDIATE")
        try:
            c.executemany("INSERT INTO vital_readings(id,patient_id,created_at,updated_at,blob) VALUES(?,?,?,?,?)",
                          [(rid, pid, now, now, seal(master, d, f"vital:{rid}")) for rid, d in inserts])
            c.executemany("UPDATE vital_readings SET blob=?, updated_at=? WHERE id=?", [(seal(master, d, f"vital:{rid}"), now, rid) for rid, d in updates])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return res


@router.post("/api/patients/{pid}/vitals/sync")
async def sync_readings(pid: str, request: Request):
    """Readings from a phone: Health Connect (MedVault for Android) or HealthKit
    (an iOS app). Body: {"source": "health_connect"|"healthkit"|"other",
    "readings": [{"external_id", "taken_at", "systolic", "diastolic", "pulse",
    "spo2", "temp", "temp_unit", "temp_site", "arm", "position", "device", "app", "kind": "daily"?,
    "spo2_min"?, "spo2_samples"?, "notes"?}, ...]} with at most 5,000 readings;
    send more in several calls. Safe to repeat."""
    master = M.data_access(request)
    M._get_patient(pid, master)
    j = await M.body_json(request, 8 * 1024 * 1024)
    source = j.get("source")
    if source not in ("health_connect", "healthkit", "other"):
        raise M.ApiError(400, "source must be health_connect, healthkit or other")
    readings = j.get("readings")
    if not isinstance(readings, list):
        raise M.ApiError(400, "readings must be a list")
    if len(readings) > MAX_BATCH:
        raise M.ApiError(413, f"Send at most {MAX_BATCH:,} readings at a time")
    res = await asyncio.to_thread(apply_batch, pid, source, readings, master, import_id=f"sync-{source}", import_name=SOURCES[source])
    if res["added"] or res["updated"]:
        _activity(request, "vital.sync", patient_id=pid, source=SOURCES[source], added=res["added"], updated=res["updated"])
    return res


def _sweep_pending() -> None:
    now = time.time()
    for k in [k for k, v in _PENDING.items() if v["expires"] < now]:
        _PENDING.pop(k, None)


@router.post("/api/patients/{pid}/vitals/import")
async def import_file(pid: str, request: Request):
    """Upload Apple Health's export.zip / export.xml or a CSV; returns what
    would be added, to confirm with POST .../vitals/import/{token}."""
    master = M.data_access(request)
    M._get_patient(pid, master)
    form = await M._upload_form(request)
    try:
        parts = form.files_named("file")
        if len(parts) != 1:
            raise M.ApiError(400, "Choose one file: Apple Health's export.zip or a CSV")
        p = parts[0]
        if p.size == 0:
            raise M.ApiError(400, f"{M.clean_filename(p.filename)} is empty")
        name = M.clean_filename(p.filename or "", "vitals")

        def work():
            with p.spool.open() as fp:
                return VI.parse_upload(fp, name)
        try:
            source, readings = await asyncio.to_thread(work)
        except VI.ImportError_ as exc:
            raise M.ApiError(400, str(exc))
    finally:
        form.close()
    if not readings:
        raise M.ApiError(400, "No blood pressure, SpO2, temperature or resting heart rate readings found in this file")
    dry = await asyncio.to_thread(apply_batch, pid, source, readings, master, import_id=None, import_name=None, dry=True)
    _sweep_pending()
    if len(_PENDING) >= 50:
        raise M.ApiError(429, "Too many imports waiting for review; try again in a few minutes")
    token = secrets.token_urlsafe(24)
    _PENDING[token] = {"pid": pid, "source": source, "name": name, "readings": readings, "expires": time.time() + PENDING_TTL}
    return {"token": token, "source": source, "source_label": SOURCES[source], "name": name, "summary": VI.describe(readings), "result": dry}


@router.post("/api/patients/{pid}/vitals/import/{token}")
async def confirm_import(pid: str, token: str, request: Request):
    master = M.data_access(request)
    M._get_patient(pid, master)
    _sweep_pending()
    pend = _PENDING.get(token)
    if not pend or pend["pid"] != pid:
        raise M.ApiError(404, "This import has expired; upload the file again")
    iid = "imp-" + M.crypto.random_id()
    res = await asyncio.to_thread(apply_batch, pid, pend["source"], pend["readings"], master, import_id=iid, import_name=pend["name"])
    _PENDING.pop(token, None)
    _activity(request, "vital.import", patient_id=pid, source=SOURCES[pend["source"]], file=pend["name"], added=res["added"], updated=res["updated"])
    return {**res, "import_id": iid if res["added"] else None}


@router.get("/api/patients/{pid}/vitals/imports")
def list_imports(pid: str, request: Request):
    """Each file import and each phone sync, with how many readings it added."""
    master = M.data_access(request)
    M._get_patient(pid, master)
    by: dict[str, dict] = {}
    for r in readings_of(pid, master):
        iid = r.get("import_id")
        if not iid:
            continue
        e = by.setdefault(iid, {"id": iid, "source": r.get("source"), "source_label": SOURCES.get(r.get("source"), ""), "name": r.get("import_name"),
                                "readings": 0, "first": r.get("taken_at"), "last": r.get("taken_at"), "imported_at": r.get("imported_at")})
        e["readings"] += 1
        e["first"] = min(e["first"] or "", r.get("taken_at") or "")
        e["last"] = max(e["last"] or "", r.get("taken_at") or "")
        e["imported_at"] = max(e["imported_at"] or "", r.get("imported_at") or "") or None
    return sorted(by.values(), key=lambda x: x["imported_at"] or "", reverse=True)


@router.delete("/api/patients/{pid}/vitals/imports/{iid}")
def undo_import(pid: str, iid: str, request: Request):
    """Remove every reading a file import (or a phone sync) added. A sync that
    is still turned on brings its readings back on its next run."""
    master = M.data_access(request)
    M._get_patient(pid, master)
    c = M.store.conn()
    with _patient_lock(pid):
        ids = [r["id"] for r in c.execute("SELECT id, blob FROM vital_readings WHERE patient_id=?", (pid,))
               if unseal(master, r["blob"], f"vital:{r['id']}").get("import_id") == iid]
        if not ids:
            raise M.ApiError(404, "Import not found")
        c.execute("BEGIN IMMEDIATE")
        try:
            c.executemany("DELETE FROM vital_readings WHERE id=?", [(x,) for x in ids])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    _activity(request, "vital.import_undo", patient_id=pid, readings=len(ids))
    return {"ok": True, "removed": len(ids)}
