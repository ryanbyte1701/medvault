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

import csv
import io
import logging
import re
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import Response

from . import main as M
from .store import seal, unseal
from .vitalranges import (ARMS, BP_CATEGORIES, POSITIONS, RANGE, TEMP_SITES, TEXT, bp_category, c_to_f, f_to_c, info, pulse_level, spo2_level,
                          temp_level)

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
    M.store.conn().execute("UPDATE vital_readings SET blob=?, updated_at=? WHERE id=?", (seal(master, d, f"vital:{rid}"), time.time(), rid))
    _activity(request, "vital.update", patient_id=row["patient_id"], record_id=rid, changed=M._changed(old, d))
    return _out(_row(rid), master)


@router.delete("/api/vitals/{rid}")
def delete_reading(rid: str, request: Request):
    M.data_access(request)
    row = _row(rid)
    M.store.conn().execute("DELETE FROM vital_readings WHERE id=?", (rid,))
    _activity(request, "vital.delete", patient_id=row["patient_id"], record_id=rid)
    return {"ok": True}


EXPORT_COLS = ["taken_at", "systolic", "diastolic", "bp_category", "pulse", "spo2", "temp_c", "temp_f", "temp_unit", "temp_site", "arm", "position", "device", "notes"]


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
               "temp_site": TEMP_SITES.get(x.get("temp_site")), "arm": ARMS.get(x.get("arm")), "position": POSITIONS.get(x.get("position"))}
        w.writerow(["" if row.get(k) is None else row.get(k) for k in EXPORT_COLS])
    _activity(request, "vital.export", patient_id=pid, readings=len(rows))
    safe = re.sub(r"[^A-Za-z0-9]+", "-", p.get("name") or "patient").strip("-") or "patient"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{safe}-vitals.csv"', "Cache-Control": "no-store"})
