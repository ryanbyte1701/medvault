"""Vitals from watches, rings, cuffs and health apps.

Wearables reach MedVault three ways, all ending in the same list of readings
(see ``vitals.apply_batch``):

* Health Connect (Android): the MedVault Android app reads blood pressure,
  SpO2, body temperature and resting heart rate that Samsung Health (Galaxy
  Watch, Galaxy Ring), Fitbit / Pixel Watch, Garmin Connect, Oura, Ultrahuman,
  RingConn, Withings, Omron and others write to Health Connect, and posts
  them to ``POST /api/patients/{pid}/vitals/sync``.
* Apple Health (iPhone, Apple Watch and anything that syncs into it): the
  export.zip from the Health app (profile picture > Export All Health Data),
  parsed here; a native iOS app can post to the same sync endpoint.
* A CSV file from a cuff or app (Omron Connect, Withings, Qardio, a
  spreadsheet, or MedVault's own vitals export), parsed here.

What is kept, so a watch does not bury the tab under thousands of points:

* blood pressure and body temperature: every reading;
* SpO2: each spot check when a source has four or fewer in a day, else one
  daily average for that source (watches and rings measure all night);
* pulse: the daily resting heart rate (continuous heart rate is not imported);
* skin / wrist temperature is left out: rings and watches report it as a
  change from your baseline, not a body temperature.

Every reading carries an external id (from Health Connect or HealthKit, or
built from the sample) so importing the same data again changes nothing.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from collections import defaultdict
from datetime import datetime

SPOT_SPO2_PER_DAY = 4
MAX_READINGS = 200_000  # per file, after summarizing
MAX_CSV_BYTES = 50 * 1024 * 1024


class ImportError_(ValueError):
    """A file we cannot read; the message is shown to the user."""


def _h(*parts) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()[:32]


# ------------------------------------------------------------------ summarize


def summarize(samples: list[dict], source: str) -> list[dict]:
    """Samples -> readings for ``vitals.apply_batch``.

    A sample is {kind: bp|spo2|temp|rhr, t: 'YYYY-MM-DDTHH:MM', app, device, ext?} with
    systolic/diastolic (bp), spo2 (percent), temp + temp_unit (temp) or pulse (rhr)."""
    out: list[dict] = []
    spo2_days: dict[tuple, list[dict]] = defaultdict(list)
    rhr_days: dict[tuple, list[dict]] = defaultdict(list)
    for s in samples:
        k = s["kind"]
        base = {k2: s[k2] for k2 in ("app", "device") if s.get(k2)}
        if k == "bp":
            out.append({**base, "external_id": s.get("ext") or f"bp|{_h(s['t'], s.get('app'), s['systolic'], s['diastolic'])}",
                        "taken_at": s["t"], "systolic": s["systolic"], "diastolic": s["diastolic"],
                        **({"pulse": s["pulse"]} if s.get("pulse") is not None else {})})
        elif k == "temp":
            out.append({**base, "external_id": s.get("ext") or f"temp|{_h(s['t'], s.get('app'), s['temp'])}",
                        "taken_at": s["t"], "temp": s["temp"], "temp_unit": s.get("temp_unit") or "C"})
        elif k == "spo2":
            spo2_days[(s["t"][:10], s.get("app") or "")].append(s)
        elif k == "rhr":
            rhr_days[(s["t"][:10], s.get("app") or "")].append(s)
    daily: dict[tuple, dict] = {}

    def day(key, s):
        if key not in daily:
            daily[key] = {"external_id": f"daily|{key[0]}|{_h(source, key[1])}", "taken_at": f"{key[0]}T00:00", "kind": "daily",
                          **({"app": key[1]} if key[1] else {}), **({"device": s["device"]} if s.get("device") else {})}
        return daily[key]

    for key, ss in spo2_days.items():
        if len(ss) <= SPOT_SPO2_PER_DAY:
            for s in ss:
                out.append({**{k2: s[k2] for k2 in ("app", "device") if s.get(k2)},
                            "external_id": s.get("ext") or f"spo2|{_h(s['t'], s.get('app'), s['spo2'])}", "taken_at": s["t"], "spo2": round(s["spo2"])})
        else:
            vals = [s["spo2"] for s in ss]
            d = day(key, ss[0])
            d["spo2"] = round(sum(vals) / len(vals))
            d["spo2_min"] = round(min(vals))
            d["spo2_samples"] = len(vals)
    for key, ss in rhr_days.items():
        vals = [s["pulse"] for s in ss]
        day(key, ss[0])["pulse"] = round(sum(vals) / len(vals))
    out.extend(daily.values())
    if len(out) > MAX_READINGS:
        raise ImportError_(f"This file has more than {MAX_READINGS:,} readings; export a shorter time range")
    out.sort(key=lambda r: r["taken_at"])
    return out


def describe(readings: list[dict]) -> dict:
    """Counts for the review screen."""
    n = lambda k: sum(1 for r in readings if r.get(k) is not None)  # noqa: E731
    apps: dict[str, int] = defaultdict(int)
    for r in readings:
        apps[r.get("app") or ""] += 1
    return {
        "readings": len(readings),
        "bp": n("systolic"), "pulse": n("pulse"), "spo2": n("spo2"), "temp": n("temp"),
        "daily": sum(1 for r in readings if r.get("kind") == "daily"),
        "first": readings[0]["taken_at"] if readings else None,
        "last": readings[-1]["taken_at"] if readings else None,
        "apps": sorted(({"name": k, "readings": v} for k, v in apps.items() if k), key=lambda x: -x["readings"]),
    }


# ------------------------------------------------------------------ Apple Health

HK = "HKQuantityTypeIdentifier"
HK_TYPES = {f"{HK}BloodPressureSystolic": "sys", f"{HK}BloodPressureDiastolic": "dia", f"{HK}OxygenSaturation": "spo2",
            f"{HK}BodyTemperature": "temp", f"{HK}RestingHeartRate": "rhr"}
_HK_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")
_HK_DEVICE = re.compile(r"\bname:([^,>]+)")


def _hk_time(s: str | None) -> str | None:
    """'2026-12-09 07:30:12 -0700' -> '2026-12-09T07:30' (the local time it was taken)."""
    m = _HK_DATE.match(s or "")
    return f"{m.group(1)}T{m.group(2)}:{m.group(3)}" if m else None


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def apple_health(fp) -> list[dict]:
    """Samples from Apple Health's export.xml (a binary file object), streamed:
    an export is often gigabytes, almost all of it step counts and heart rate."""
    import xml.etree.ElementTree as ET

    head = fp.read(256 * 1024)
    if b"<HealthData" not in head:
        raise ImportError_("This is not an Apple Health export (export.xml from the Health app)")
    if b"<!ENTITY" in head.upper():
        raise ImportError_("XML files with entities are not accepted")
    fp.seek(0)
    bp: dict[tuple, dict] = {}
    out: list[dict] = []
    depth = 0
    root = None
    try:
        for ev, el in ET.iterparse(fp, events=("start", "end")):
            if ev == "start":
                if root is None:
                    root = el
                depth += 1
                continue
            depth -= 1
            if el.tag == "Record":
                kind = HK_TYPES.get(el.get("type") or "")
                if kind:
                    _hk_record(el, kind, bp, out)
            if depth == 1 and root is not None:
                root.clear()  # drop finished top-level elements as we go
            elif el.tag == "Record":
                el.clear()
    except ET.ParseError as exc:
        if root is None:
            raise ImportError_("This Apple Health export could not be read") from exc
        raise ImportError_(f"This Apple Health export is damaged or cut off ({exc})") from exc
    for v in bp.values():
        if v.get("systolic") is not None and v.get("diastolic") is not None and v["systolic"] > v["diastolic"]:
            out.append(v)
    return out


def _hk_record(el, kind: str, bp: dict, out: list) -> None:
    t = _hk_time(el.get("startDate"))
    v = _num(el.get("value"))
    if not t or v is None:
        return
    app = (el.get("sourceName") or "").strip()[:80] or None
    dm = _HK_DEVICE.search(el.get("device") or "")
    base = {"t": t, "app": app, **({"device": dm.group(1).strip()[:120]} if dm else {})}
    if kind in ("sys", "dia"):
        # The two halves of a blood pressure reading are separate records (also
        # listed again inside their correlation); pair them by time and source.
        d = bp.setdefault((t, app), {"kind": "bp", **base})
        d["systolic" if kind == "sys" else "diastolic"] = round(v)
    elif kind == "spo2":
        unit = el.get("unit") or "%"
        pct = v * 100 if unit == "%" and v <= 1 else v
        if 50 <= pct <= 100:
            out.append({"kind": "spo2", "spo2": pct, **base})
    elif kind == "temp":
        unit = "F" if (el.get("unit") or "").lower() == "degf" else "C"
        out.append({"kind": "temp", "temp": round(v, 2), "temp_unit": unit, **base})
    elif kind == "rhr" and 20 <= v <= 250:
        out.append({"kind": "rhr", "pulse": v, **base})


def apple_health_zip(fp) -> list[dict]:
    try:
        z = zipfile.ZipFile(fp)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ImportError_("This ZIP file is damaged or incomplete") from exc
    with z:
        names = [m for m in z.infolist() if m.filename.replace("\\", "/").rsplit("/", 1)[-1] == "export.xml" and "__MACOSX" not in m.filename]
        if not names:
            raise ImportError_("No export.xml in this ZIP. Use Export All Health Data in the Health app and upload export.zip")
        if names[0].flag_bits & 0x1:
            raise ImportError_("The ZIP is password-protected")
        with z.open(names[0]) as src:
            return apple_health(_Seekable(src))


class _Seekable(io.RawIOBase):
    """A zip member read once, with one seek back to the start after the header sniff."""

    def __init__(self, src):
        self._src, self._head, self._pos, self._sniffed = src, b"", 0, False

    def readable(self):
        return True

    def read(self, n=-1):
        if not self._sniffed:
            self._head = self._src.read(n if n and n > 0 else 256 * 1024)
            self._sniffed = True
            return self._head
        if self._pos < len(self._head):
            chunk = self._head[self._pos:self._pos + (n if n and n > 0 else len(self._head))]
            self._pos += len(chunk)
            return chunk
        return self._src.read(n)

    def seek(self, pos, whence=0):
        if pos != 0 or whence != 0:
            raise io.UnsupportedOperation("seek")
        self._pos = 0
        return 0


# ------------------------------------------------------------------ CSV

_COLS = {
    "datetime": ("takenat", "datetime", "timestamp", "measuredat", "measurementdate", "measurementtime", "dateandtime", "datetimeutc", "dateutc", "localtime"),
    "date": ("date", "day", "measurementday"),
    "time": ("time", "hour"),
    "systolic": ("systolic", "sys", "systolicmmhg", "sysmmhg", "systole", "highbloodpressure", "upper"),
    "diastolic": ("diastolic", "dia", "diastolicmmhg", "diammhg", "diastole", "lowbloodpressure", "lower"),
    "pulse": ("pulse", "pulsebpm", "heartrate", "heartratebpm", "hr", "bpm", "pulserate", "restingheartrate"),
    "spo2": ("spo2", "spo2percent", "oxygen", "oxygensaturation", "bloodoxygen", "o2sat", "sao2"),
    "temp": ("temp", "temperature", "bodytemperature", "tempc", "tempf", "temperaturec", "temperaturef", "temperaturecelsius", "temperaturefahrenheit"),
    "notes": ("notes", "note", "comment", "comments", "memo"),
    "device": ("device", "devicename", "model"),
}
_DT_FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d", "%Y/%m/%d",
               "%b %d, %Y %I:%M %p", "%b %d %Y %I:%M %p", "%B %d, %Y %I:%M %p", "%d %b %Y %H:%M", "%b %d, %Y", "%B %d, %Y", "%d %b %Y")


def _key(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower().replace("₂", "2").replace("%", "percent").replace("°", ""))


def _map_header(header: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, h in enumerate(header):
        k = _key(h)
        k2 = re.sub(r"(mmhg|bpm|percent|celsius|fahrenheit|c|f)$", "", k)
        for field, names in _COLS.items():
            if field not in out and (k in names or k2 in names):
                out[field] = i
                break
    return out


def _dayfirst(values: list[str]) -> bool:
    """For 03/04/2026: day first if any row has a first number over 12."""
    for v in values:
        m = re.match(r"\s*(\d{1,2})[./-](\d{1,2})[./-]\d{2,4}", v or "")
        if m and int(m.group(1)) > 12:
            return True
        if m and int(m.group(2)) > 12:
            return False
    return "." in "".join(values[:5])  # 03.04.2026 is European


def _parse_dt(s: str, dayfirst: bool) -> str | None:
    s = re.sub(r"\s+", " ", (s or "").strip())
    s = re.sub(r"(Z|[+-]\d{2}:?\d{2}| ?UTC| ?GMT)$", "", s).strip()
    s = re.sub(r"\.\d+$", "", s)
    if not s:
        return None
    m = re.match(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})(?:,? (\d{1,2}):(\d{2})(?::\d{2})? ?([AaPp][Mm])?)?$", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (a, b) if dayfirst else (b, a)
        y += 2000 if y < 100 else 0
        hh, mm = int(m.group(4) or 0), int(m.group(5) or 0)
        if m.group(6):
            hh = hh % 12 + (12 if m.group(6).lower() == "pm" else 0)
        try:
            return datetime(y, mo, d, hh, mm).strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            return None
    for f in _DT_FORMATS:
        try:
            return datetime.strptime(s, f).strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            continue
    return None


def _cell_num(row: list[str], i: int | None) -> float | None:
    if i is None or i >= len(row):
        return None
    v = re.sub(r"[^0-9.,-]", "", row[i] or "").replace(",", ".")
    return _num(v) if v not in ("", "-", ".") else None


def csv_file(data: bytes) -> list[dict]:
    if len(data) > MAX_CSV_BYTES:
        raise ImportError_("This CSV file is too large (over 50 MB)")
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(enc)
            if "\x00" not in text:
                break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ImportError_("This CSV file could not be read")
    lines = text.splitlines()
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:20]), delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(lines, dialect) if any(c.strip() for c in r)]
    # The header is the first row that names a date and at least one measure.
    for hi, header in enumerate(rows[:15]):
        cols = _map_header(header)
        if ("datetime" in cols or "date" in cols) and any(k in cols for k in ("systolic", "pulse", "spo2", "temp")):
            break
    else:
        raise ImportError_("No date column and vitals columns found. The first row should name columns like Date, Systolic, Diastolic, Pulse, SpO2 or Temperature")
    header = rows[hi]
    body = rows[hi + 1:]
    tcol = cols.get("datetime", cols.get("date"))
    dayfirst = _dayfirst([r[tcol] for r in body[:200] if tcol < len(r)])
    temp_h = header[cols["temp"]].lower() if "temp" in cols else ""
    temp_unit = "F" if re.search(r"°?\s*f\b|fahrenheit|\(f\)", temp_h) else "C" if re.search(r"°?\s*c\b|celsius|\(c\)", temp_h) else None
    get = lambda r, k: r[cols[k]].strip() if k in cols and cols[k] < len(r) else ""  # noqa: E731
    out: list[dict] = []
    for r in body:
        when = get(r, "datetime") or get(r, "date")
        if "time" in cols and ":" not in when:
            when = f"{when} {get(r, 'time')}".strip()
        t = _parse_dt(when, dayfirst)
        if not t:
            continue
        rd: dict = {"taken_at": t}
        sys_, dia, pulse, spo2, temp = (_cell_num(r, cols.get(k)) for k in ("systolic", "diastolic", "pulse", "spo2", "temp"))
        if sys_ is not None and dia is not None:
            rd["systolic"], rd["diastolic"] = round(sys_), round(dia)
        if pulse is not None:
            rd["pulse"] = round(pulse)
        if spo2 is not None:
            rd["spo2"] = round(spo2 * 100 if spo2 <= 1 else spo2)
        if temp is not None:
            rd["temp"] = round(temp, 2)
            rd["temp_unit"] = temp_unit or ("F" if temp > 50 else "C")
        if len(rd) == 1:
            continue
        for k in ("notes", "device"):
            if get(r, k):
                rd[k] = get(r, k)
        rd["external_id"] = "csv|" + _h(t, rd.get("systolic"), rd.get("diastolic"), rd.get("pulse"), rd.get("spo2"), rd.get("temp"))
        out.append(rd)
    if not out:
        raise ImportError_("No readings found in this CSV file")
    if len(out) > MAX_READINGS:
        raise ImportError_(f"This file has more than {MAX_READINGS:,} readings")
    out.sort(key=lambda x: x["taken_at"])
    return out


# ------------------------------------------------------------------ dispatch


def parse_upload(fp, name: str) -> tuple[str, list[dict]]:
    """(source, readings) from an uploaded file object (seekable)."""
    head = fp.read(4096)
    fp.seek(0)
    low = (name or "").lower()
    if head[:4] == b"PK\x03\x04":
        return "apple_health_export", summarize(apple_health_zip(fp), "apple_health_export")
    if b"<HealthData" in head or (low.endswith(".xml") and b"<?xml" in head[:100]):
        return "apple_health_export", summarize(apple_health(fp), "apple_health_export")
    if low.endswith((".csv", ".txt", ".tsv")) or b"," in head or b";" in head or b"\t" in head:
        return "csv", csv_file(fp.read(MAX_CSV_BYTES + 1))
    raise ImportError_("Upload Apple Health's export.zip (or export.xml) or a CSV file")
