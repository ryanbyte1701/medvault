"""Read vaccination records out of what people actually have.

Everything runs on this server. What is read is a draft: the user checks it
before anything is saved.

Supported
  Photo / PDF  of a vaccination card (CDC card, yellow card, a pharmacy
               printout) or a state immunization registry printout. Text PDFs
               are read directly; photos and scans need Tesseract (OCR).
               Handwriting reads poorly, so every row is checked by the user.
  SMART Health Card  a .smart-health-card file, or the shc:/ text in the QR
               code of a state or pharmacy vaccine card (the web app reads the
               QR code in the browser and sends its text). The signature is not
               checked, since that would tell the issuer about the lookup.
  JSON         FHIR R4 Immunization resources (a Bundle, a list, or one), as
               patient portals and registries export.
  XML          C-CDA / CCD immunizations (CVX-coded).
  HL7 v2       VXU / RSP messages from immunization registries (RXA segments).
  CSV / TSV    columns matched by name (Vaccine, Date, Dose, Lot, Manufacturer,
               Site, Route, Given by, Location, Next due, CVX).
  TXT          read like a text PDF.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import zlib

from . import dentalparse as dp
from . import vaccinecodes as vc

MAX_ROWS = 2000
MAX_SHC = 5 * 1024 * 1024
CVX_OID = "2.16.840.1.113883.12.292"
parse_date = dp.parse_date


class ParseError(Exception):
    pass


def empty() -> dict:
    return {"format": None, "method": None, "issuer": None, "patient": {}, "doses": [], "warnings": []}


_ROUTE_CODES = {"IM": "im", "C28161": "im", "SC": "sc", "SQ": "sc", "C38299": "sc", "ID": "id", "C38238": "id", "PO": "oral", "C38288": "oral",
                "NS": "nasal", "IN": "nasal", "NASINHLC": "nasal", "NASINH": "nasal", "C38284": "nasal"}
_SITE_CODES = {"LA": "left_arm", "LD": "left_arm", "LLA": "left_arm", "RA": "right_arm", "RD": "right_arm", "RLA": "right_arm",
               "LT": "left_thigh", "LVL": "left_thigh", "RT": "right_thigh", "RVL": "right_thigh", "LG": "left_buttock", "RG": "right_buttock"}


def norm_route(v) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    if s.upper() in _ROUTE_CODES:
        return _ROUTE_CODES[s.upper()]
    t = s.lower()
    for k, words in (("im", ("intramuscular", "muscle")), ("sc", ("subcut", "under the skin")), ("id", ("intradermal",)), ("oral", ("oral", "mouth")), ("nasal", ("nasal", "intranasal", "nose"))):
        if any(w in t for w in words):
            return k
    return None


def norm_site(v) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    if s.upper() in _SITE_CODES:
        return _SITE_CODES[s.upper()]
    t = s.lower()
    side = "left" if re.search(r"\bleft\b|\bl\b", t) else "right" if re.search(r"\bright\b|\br\b", t) else None
    part = "arm" if re.search(r"arm|deltoid", t) else "thigh" if re.search(r"thigh|vastus|leg", t) else "buttock" if re.search(r"glut|buttock", t) else None
    if side and part:
        return f"{side}_{part}"
    if "nose" in t or "nasal" in t:
        return "nose"
    if "mouth" in t or "oral" in t:
        return "mouth"
    return None


def _clip(v, n=120) -> str | None:
    if v is None or isinstance(v, (dict, list)):
        return None
    s = re.sub(r"\s+", " ", str(v)).strip(" -:;,|")
    return s[:n] or None


def dose(date_=None, vaccine=None, cvx=None, lot=None, manufacturer=None, dose_number=None, site=None, route=None, given_by=None,
         location=None, next_due=None, confidence="high") -> dict | None:
    """One dose as read; None if it names no vaccine."""
    code = vc.norm_cvx(cvx)
    name = _clip(vaccine)
    rec = vc.recognize(name) if name else None
    if code and code in vc.CVX_NAMES and (not name or not rec or name == name.lower() or name == name.upper() or name.startswith(("COVID-19, mRNA", "Influenza,"))):
        name = vc.CVX_NAMES[code]  # a coded name reads better than "zoster recombinant"
    if not name and not code:
        return None
    if not name:
        name = f"CVX {code}"
    groups = vc.groups_for_cvx(code) or (rec["groups"] if rec else ["other"])
    if not code and rec and rec.get("cvx"):
        code = rec["cvx"]
    mfr = _clip(manufacturer) or vc.manufacturer(name) or (rec or {}).get("manufacturer")
    dn = _clip(dose_number, 20)
    if dn:
        m = re.match(r"^(\d)(?:st|nd|rd|th)?\b", dn, re.I)
        dn = m.group(1) if m else {"first": "1", "second": "2", "third": "3", "fourth": "4"}.get(dn.lower().split(" ")[0], dn)
    return {
        "date": parse_date(date_) if date_ else None,
        "vaccine": name,
        "cvx": code,
        "groups": groups,
        "manufacturer": mfr,
        "lot": (_clip(lot, 40) or "").upper() or None,
        "dose_number": dn,
        "site": norm_site(site),
        "route": norm_route(route),
        "given_by": _clip(given_by),
        "location": _clip(location, 160),
        "next_due": parse_date(next_due) if next_due else None,
        "confidence": confidence,
    }


def dedupe(doses: list[dict]) -> list[dict]:
    seen, out = set(), []
    for d in doses:
        k = (d.get("date"), tuple(sorted(d.get("groups") or [])), None if d.get("date") else (d.get("vaccine") or "").lower())
        if k in seen:
            continue
        seen.add(k)
        out.append(d)
    return out[:MAX_ROWS]


# ------------------------------------------------------------------ FHIR / SMART Health Cards


def _fhir_name(res: dict) -> str | None:
    return dp._fhir_name(res)


def _cc(cc) -> tuple[str | None, str | None]:
    """(CVX code, display) of a CodeableConcept."""
    if not isinstance(cc, dict):
        return None, None
    code = disp = None
    for c in cc.get("coding") or []:
        if not isinstance(c, dict):
            continue
        sys_ = str(c.get("system") or "").lower()
        if "cvx" in sys_ or CVX_OID in sys_:
            code = code or c.get("code")
            disp = disp or c.get("display")
        else:
            disp = disp or c.get("display")
    return code, cc.get("text") or disp


def _code_of(cc) -> str | None:
    if not isinstance(cc, dict):
        return None
    for c in cc.get("coding") or []:
        if isinstance(c, dict) and c.get("code"):
            return str(c["code"])
    return None


def parse_fhir(resources: list[dict]) -> dict:
    out = empty()
    out["format"] = "fhir"
    by_ref = {}
    for i, r in enumerate(resources):
        if isinstance(r, dict):
            if r.get("resourceType") and r.get("id"):
                by_ref[f"{r['resourceType']}/{r['id']}"] = r
            by_ref[f"resource:{i}"] = r  # SMART Health Cards use these
    for pt in (r for r in resources if isinstance(r, dict) and r.get("resourceType") == "Patient"):
        out["patient"] = {k: v for k, v in {"name": _fhir_name(pt), "dob": parse_date(pt.get("birthDate"))}.items() if v}
        break

    def name_of(ref) -> str | None:
        if not isinstance(ref, dict):
            return None
        if ref.get("display"):
            return ref["display"]
        tgt = by_ref.get(str(ref.get("reference", "")))
        if isinstance(tgt, dict):
            n = tgt.get("name")
            return n if isinstance(n, str) else _fhir_name(tgt)
        return None

    for r in resources:
        if not isinstance(r, dict) or r.get("resourceType") != "Immunization":
            continue
        if r.get("status") in ("not-done", "entered-in-error"):
            continue
        code, disp = _cc(r.get("vaccineCode"))
        when = r.get("occurrenceDateTime") or r.get("occurrenceString") or r.get("date")
        mf = r.get("manufacturer")
        if isinstance(mf, dict) and isinstance(mf.get("reference"), dict):  # R5 CodeableReference
            mf = mf["reference"]
        performer = None
        for p in r.get("performer") or []:
            if isinstance(p, dict):
                performer = performer or name_of(p.get("actor"))
        dnum = None
        for pa in r.get("protocolApplied") or []:
            if isinstance(pa, dict):
                dnum = pa.get("doseNumberPositiveInt") or pa.get("doseNumberString") or pa.get("doseNumber")
                break
        d = dose(str(when)[:10] if when else None, disp, code, r.get("lotNumber"), name_of(mf), dnum, _code_of(r.get("site")) or (r.get("site") or {}).get("text"),
                 _code_of(r.get("route")) or (r.get("route") or {}).get("text"), performer, name_of(r.get("location")))
        if d:
            out["doses"].append(d)
    out["doses"] = dedupe(out["doses"])
    if not out["doses"]:
        out["warnings"].append("No vaccinations (FHIR Immunization records) were found in the file.")
    return out


def _b64url(s: str) -> bytes:
    s = re.sub(r"\s", "", s)
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def shc_texts_to_jws(texts: list[str]) -> list[str]:
    """JWS strings from shc:/ QR texts (single or multi-part)."""
    single, parts = [], {}
    for t in texts:
        for m in re.finditer(r"shc:/(?:(\d+)/(\d+)/)?(\d+)", t or ""):
            digits = m.group(3)
            if len(digits) % 2:
                raise ParseError("The SMART Health Card QR text is damaged")
            jws = "".join(chr(int(digits[i:i + 2]) + 45) for i in range(0, len(digits), 2))
            if m.group(1):
                parts.setdefault(int(m.group(2)), {})[int(m.group(1))] = jws
            else:
                single.append(jws)
    for total, got in parts.items():
        if len(got) != total:
            raise ParseError(f"Only {len(got)} of the {total} QR codes of this SMART Health Card were scanned")
        single.append("".join(got[i] for i in range(1, total + 1)))
    return single


def jws_payload(jws: str) -> dict:
    try:
        h, p, _sig = jws.strip().split(".")
        header = json.loads(_b64url(h))
        raw = _b64url(p)
        if header.get("zip") == "DEF":
            d = zlib.decompressobj(-15)
            raw = d.decompress(raw, MAX_SHC)
            if d.unconsumed_tail:
                raise ParseError("The SMART Health Card is too large")
        return json.loads(raw)
    except ParseError:
        raise
    except (ValueError, zlib.error, UnicodeDecodeError) as exc:
        raise ParseError("This SMART Health Card could not be read") from exc


def parse_shc(jwss: list[str]) -> dict:
    results = []
    issuers = []
    for jws in jwss:
        pl = jws_payload(jws)
        bundle = (((pl.get("vc") or {}).get("credentialSubject") or {}).get("fhirBundle")) if isinstance(pl, dict) else None
        if not isinstance(bundle, dict):
            raise ParseError("This SMART Health Card holds no health records")
        res = [e.get("resource") for e in bundle.get("entry") or [] if isinstance(e, dict) and isinstance(e.get("resource"), dict)]
        results.append(parse_fhir(res))
        if pl.get("iss"):
            issuers.append(str(pl["iss"])[:200])
    out = merge(results)
    out["format"] = "smart-health-card"
    out["issuer"] = issuers[0] if issuers else None
    if issuers:
        out["warnings"].append(f"SMART Health Card issued by {issuers[0]}. Its digital signature was not checked on this server.")
    return out


def parse_json(data: bytes) -> dict:
    try:
        j = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ParseError("This JSON file could not be read") from exc
    if isinstance(j, dict) and isinstance(j.get("verifiableCredential"), list):
        return parse_shc([str(x) for x in j["verifiableCredential"] if isinstance(x, str)])
    resources: list = []
    if isinstance(j, dict) and j.get("resourceType") == "Bundle":
        resources = [e.get("resource") for e in j.get("entry") or [] if isinstance(e, dict) and isinstance(e.get("resource"), dict)]
    elif isinstance(j, dict) and j.get("resourceType"):
        resources = [j]
    elif isinstance(j, list) and j and all(isinstance(x, dict) and x.get("resourceType") for x in j):
        resources = j
    if resources:
        return parse_fhir(resources)
    rows = j if isinstance(j, list) else next((j[k] for k in ("immunizations", "vaccinations", "vaccines", "doses", "records") if isinstance(j, dict) and isinstance(j.get(k), list)), [])
    out = empty()
    out["format"] = "json"
    out["doses"] = dedupe(rows_to_doses(rows))
    if not out["doses"]:
        out["warnings"].append("No vaccinations were recognized in the JSON file.")
    return out


# ------------------------------------------------------------------ CSV

_COLS = {
    "vaccine": ("vaccine", "vaccine name", "immunization", "immunisation", "vaccination", "product", "product name", "vaccine type", "name", "description", "vaccine group"),
    "date": ("date", "date given", "date administered", "administered", "administration date", "vaccination date", "date of vaccination", "given", "date received", "dose date", "service date"),
    "cvx": ("cvx", "cvx code", "code", "vaccine code"),
    "dose_number": ("dose", "dose number", "dose #", "series", "dose no", "dose in series"),
    "lot": ("lot", "lot number", "lot #", "lot no", "batch", "batch number"),
    "manufacturer": ("manufacturer", "mfr", "maker", "brand"),
    "site": ("site", "body site", "injection site", "administration site"),
    "route": ("route", "administration route"),
    "given_by": ("given by", "administered by", "provider", "vaccinator", "clinician", "nurse", "pharmacist", "healthcare professional"),
    "location": ("location", "clinic", "clinic site", "facility", "pharmacy", "place", "where", "administered at", "organization"),
    "next_due": ("next due", "next dose", "next dose due", "due date", "return date", "due"),
}


def _colkey(h: str) -> str | None:
    n = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9# ]", " ", (h or "").lower())).strip()
    for key, names in _COLS.items():
        if n in names:
            return key
    return None


def rows_to_doses(rows: list) -> list[dict]:
    out = []
    for r in rows[:MAX_ROWS]:
        if not isinstance(r, dict):
            continue
        m: dict = {}
        for h, v in r.items():
            k = _colkey(str(h))
            if k and k not in m and v not in (None, "") and not isinstance(v, (dict, list)):
                m[k] = v
        d = dose(m.get("date"), m.get("vaccine"), m.get("cvx"), m.get("lot"), m.get("manufacturer"), m.get("dose_number"), m.get("site"), m.get("route"),
                 m.get("given_by"), m.get("location"), m.get("next_due"), "high" if m.get("date") else "medium")
        if d:
            out.append(d)
    return out


def parse_csv(data: bytes) -> dict:
    out = empty()
    out["format"] = "csv"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    out["doses"] = dedupe(rows_to_doses(list(csv.DictReader(io.StringIO(text), dialect=dialect))))
    if not out["doses"]:
        out["warnings"].append("No vaccinations were recognized in the spreadsheet. It needs columns such as Vaccine and Date.")
    return out


# ------------------------------------------------------------------ C-CDA


def parse_ccda(data: bytes) -> dict:
    import xml.etree.ElementTree as ET

    if b"<!doctype" in data[:4096].lower() or b"<!entity" in data.lower():
        raise ParseError("XML files with a DOCTYPE or entities are not accepted")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ParseError("This XML file could not be read") from exc
    local = lambda el: el.tag.rsplit("}", 1)[-1]  # noqa: E731
    out = empty()
    out["format"] = "ccda"

    def find(el, *path):
        cur = [el]
        for name in path:
            cur = [c for e in cur for c in e if local(c) == name]
        return cur[0] if cur else None

    def pname(el) -> str | None:
        if el is None:
            return None
        parts = [(c.text or "").strip() for c in el if local(c) in ("prefix", "given", "family", "suffix")]
        return " ".join(p for p in parts if p) or (el.text or "").strip() or None

    pt = find(root, "recordTarget", "patientRole", "patient")
    if pt is not None:
        bt = find(pt, "birthTime")
        out["patient"] = {k: v for k, v in {"name": pname(find(pt, "name")), "dob": parse_date(bt.get("value")) if bt is not None and bt.get("value") else None}.items() if v}
    for el in root.iter():
        if local(el) != "substanceAdministration" or el.get("negationInd") == "true" or el.get("moodCode") not in (None, "EVN"):
            continue
        mat = find(el, "consumable", "manufacturedProduct", "manufacturedMaterial")
        code = find(mat, "code") if mat is not None else None
        if code is None or code.get("codeSystem") != CVX_OID:
            continue
        desc = code.get("displayName")
        ot = find(code, "originalText")
        if not desc and ot is not None:
            desc = "".join(ot.itertext()).strip()
        et = find(el, "effectiveTime")
        when = None
        if et is not None:
            when = et.get("value") or (find(et, "low").get("value") if find(et, "low") is not None else None)
        lot = find(mat, "lotNumberText")
        mfr = find(el, "consumable", "manufacturedProduct", "manufacturerOrganization", "name")
        route = find(el, "routeCode")
        site = find(el, "approachSiteCode")
        perf = find(el, "performer", "assignedEntity")
        d = dose(when, desc, code.get("code"), lot.text if lot is not None else None, mfr.text if mfr is not None else None, None,
                 site.get("displayName") if site is not None else None, (route.get("code") or route.get("displayName")) if route is not None else None,
                 pname(find(perf, "assignedPerson", "name")) if perf is not None else None,
                 pname(find(perf, "representedOrganization", "name")) if perf is not None else None)
        if d:
            out["doses"].append(d)
    out["doses"] = dedupe(out["doses"])
    if not out["doses"]:
        out["warnings"].append("No vaccinations (CVX-coded immunizations) were found in the XML document.")
    return out


# ------------------------------------------------------------------ HL7 v2


def parse_hl7(data: bytes) -> dict:
    text = data.decode("utf-8", "replace")
    out = empty()
    out["format"] = "hl7"
    segs = [s for s in re.split(r"[\r\n]+", text) if s.strip()]
    if not segs or not segs[0].startswith("MSH"):
        raise ParseError("This is not an HL7 message")
    fs = segs[0][3] if len(segs[0]) > 3 else "|"
    comp = segs[0][4] if len(segs[0]) > 4 else "^"
    f = lambda seg, i: (seg.split(fs) + [""] * 40)[i]  # noqa: E731
    c = lambda v, i: (v.split(comp) + [""] * 10)[i]  # noqa: E731
    cur = None
    for s in segs:
        t = s[:3]
        if t == "PID" and not out["patient"]:
            nm = f(s, 5)
            out["patient"] = {k: v for k, v in {"name": " ".join(x for x in (c(nm, 1), c(nm, 0)) if x) or None, "dob": parse_date(f(s, 7)[:8])}.items() if v}
        elif t == "RXA":
            cur = None
            if f(s, 20).upper() in ("RE", "NA") or c(f(s, 5), 0) == "998":
                continue
            code = f(s, 5)
            cvx = c(code, 3) if c(code, 5).upper() == "CVX" and c(code, 2).upper() != "CVX" else c(code, 0)
            mfr = f(s, 17)
            prov = f(s, 10)
            loc = f(s, 11) or f(s, 27)
            cur = dose(f(s, 3)[:8], c(code, 1) or None, cvx, c(f(s, 15), 0), c(mfr, 1) or vc.MVX.get(c(mfr, 0).upper()), None, None, None,
                       " ".join(x for x in (c(prov, 2), c(prov, 1)) if x) or None, c(loc, 3) or c(loc, 0) or None)
            if cur:
                out["doses"].append(cur)
        elif t == "RXR" and cur:
            cur["route"] = norm_route(c(f(s, 1), 0)) or norm_route(c(f(s, 1), 1))
            cur["site"] = norm_site(c(f(s, 2), 0)) or norm_site(c(f(s, 2), 1))
    out["doses"] = dedupe(out["doses"])
    if not out["doses"]:
        out["warnings"].append("No vaccinations (RXA segments) were found in the HL7 message.")
    return out


# ------------------------------------------------------------------ cards, printouts, photos

_DOSE_RE = re.compile(r"\b(1st|2nd|3rd|[4-9]th|first|second|third|fourth|booster|dose\s*#?\s*\d)\b", re.I)
_LOT_RE = re.compile(r"\blot\s*(?:no\.?|number|#)?\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{2,15})\b", re.I)
_LOTISH = re.compile(r"^(?=[A-Z0-9\-]*\d)(?=[A-Z0-9\-]*[A-Z])[A-Z0-9][A-Z0-9\-]{3,13}$")
_NEXT_RE = re.compile(r"\b(next (?:dose )?(?:due|dose|appointment)|return (?:on|date)|come back|due (?:on|date))\b", re.I)
_SKIP_SECTION = re.compile(r"\b(recommend(?:ed|ations)?|forecast|vaccines? due|due now|overdue|not yet given|upcoming)\b", re.I)
_GIVEN_SECTION = re.compile(r"\b(history|administered|vaccines? given|immunizations? received|record of)\b", re.I)
_SKIP_LINE = re.compile(r"\b(birth|dob|printed|print date|issued|report date|date of report)\b", re.I)


def _dates_in(line: str) -> list[tuple[int, int, str]]:
    out = []
    taken: list[tuple[int, int]] = []
    for rx in dp.DATE_PATTERNS:
        for m in rx.finditer(line):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            d = parse_date(m.group(0))
            if d:
                out.append((m.start(), m.end(), d))
                taken.append((m.start(), m.end()))
    return sorted(out)


def _line_dose(line: str, prev: dict | None, ocr: bool) -> tuple[list[dict], dict | None]:
    """Doses on one line, and the vaccine to carry to the next line."""
    found = vc.find_all(line)
    rec = None
    if found:
        rec = {**found[0], "name": vc.display_name(found)}
    dates = _dates_in(line)
    nxt = None
    nm = _NEXT_RE.search(line)
    if nm:
        after = [d for d in dates if d[0] > nm.start()]
        if after:
            nxt = after[0][2]
            dates = [d for d in dates if d[0] < nm.start()]
    if not dates:
        return [], rec or prev
    use = rec
    conf = "high" if not ocr else "medium"
    if not use:
        if prev and _DOSE_RE.search(line):
            use, conf = prev, "low"
        else:
            return [], prev
    spans = [(a, b) for a, b, _d in dates] + [(r["start"], r["end"]) for r in found]
    if nm:
        spans.append((nm.start(), len(line)))
    rest = line
    for a, b in sorted(spans, reverse=True):
        rest = rest[:a] + " " * (b - a) + rest[b:]
    lot = None
    lm = _LOT_RE.search(rest)
    if lm:
        lot = lm.group(1)
        rest = rest.replace(lm.group(0), " ")
    else:
        for tok in rest.split():
            t = tok.strip(",;:()[]")
            if _LOTISH.fullmatch(t) and not re.fullmatch(r"(?i)(dose|covid|pcv|iiv|riv|ppsv|mcv)\-?\d+", t) and not re.fullmatch(r"\d+(st|nd|rd|th)", t, re.I):
                lot = t
                rest = rest.replace(tok, " ", 1)
                break
    dnum = None
    dm = _DOSE_RE.search(rest)
    if dm:
        dnum = re.sub(r"(?i)dose\s*#?\s*", "", dm.group(1))
        rest = rest.replace(dm.group(0), " ")
    else:
        sm = re.search(r"(?<![\w#/])([1-9])(?![\w/])", rest)  # a Series column
        if sm:
            dnum = sm.group(1)
            rest = rest[:sm.start()] + " " + rest[sm.end():]
    mfr = vc.manufacturer(line)
    loc = re.sub(r"(?i)\b(dose|lot|vaccine|mfr|manufacturer|product|name|date|other)\b", " ", rest)
    for rx in vc.MANUFACTURERS:
        loc = re.sub(r"(?i)" + rx, " ", loc)
    loc = re.sub(r"(?i)\b(pasteur|biontech|high[- ]dose)\b", " ", loc)
    loc = re.sub(r"\(\s*\)|(?<!\w)[-/](?!\w)", " ", loc)
    loc = " ".join(t for t in loc.split() if len(t.strip("()-/,")) > 2 or t.startswith("#"))
    loc = loc.strip(" -:;,|/")
    if len(loc) < 3 or not re.search(r"[A-Za-z]{3}", loc):
        loc = None
    out = []
    for _a, _b, when in dates:
        d = dose(when, use["name"], use.get("cvx"), lot, mfr or use.get("manufacturer"), dnum, None, None, None, loc, nxt if len(dates) == 1 else None, conf)
        if d:
            out.append(d)
    return out, rec or prev


def parse_lines(lines: list[str], ocr: bool = False) -> dict:
    out = empty()
    out["format"] = "text"
    out["patient"] = dp._patient(lines)
    if not out["patient"].get("dob"):
        for ln in lines[:40]:
            if re.search(r"\b(birth|dob)\b", ln, re.I):
                ds = _dates_in(ln)
                if ds:
                    out["patient"]["dob"] = ds[0][2]
                    break
    prev = None
    skipping = False
    for ln in lines:
        if len(ln) < 70 and not _dates_in(ln):
            if _SKIP_SECTION.search(ln):
                skipping = True
            elif _GIVEN_SECTION.search(ln):
                skipping = False
        if skipping or _SKIP_LINE.search(ln):
            continue
        if _NEXT_RE.search(ln) and not vc.recognize(ln) and out["doses"]:
            ds = [d for d in _dates_in(ln)]
            if ds:
                out["doses"][-1]["next_due"] = ds[-1][2]
            continue
        got, prev = _line_dose(ln, prev, ocr)
        out["doses"] += got
    out["doses"] = dedupe(out["doses"])
    return out


def parse_document(data: bytes, kind: str) -> dict:
    try:
        lines, method = dp.text_lines(data, kind)
    except dp.ParseError as exc:
        raise ParseError(str(exc)) from exc
    joined = "\n".join(lines)
    if "shc:/" in joined:
        return parse_shc(shc_texts_to_jws([joined.replace(" ", "")]))
    out = parse_lines(lines, ocr=method == "ocr")
    out["format"] = "pdf" if kind == "pdf" else "photo" if kind == "image" else "text"
    out["method"] = method
    if method == "ocr":
        out["warnings"].append("This was read with OCR. Handwriting on vaccine cards is often misread: check every row against the card.")
    if not out["doses"]:
        out["warnings"].append("No vaccinations were recognized. You can add them by hand.")
    return out


# ------------------------------------------------------------------ dispatch


def data_kind(name: str, head: bytes) -> str | None:
    n = (name or "").lower()
    h = head.lstrip(b"\xef\xbb\xbf \r\n\t")[:64]
    if n.endswith((".smart-health-card", ".shc")):
        return "json"
    if n.endswith((".hl7", ".vxu")) or h.startswith(b"MSH|"):
        return "hl7"
    if h.startswith(b"shc:/"):
        return "shc"
    return dp.data_kind(name, head)


def parse_any(data: bytes, kind: str) -> dict:
    if kind == "csv":
        return parse_csv(data)
    if kind == "json":
        return parse_json(data)
    if kind == "xml":
        return parse_ccda(data)
    if kind == "hl7":
        return parse_hl7(data)
    if kind == "shc":
        return parse_shc(shc_texts_to_jws([data.decode("ascii", "replace")]))
    if kind in ("pdf", "image", "text"):
        return parse_document(data, kind)
    raise ParseError("This file type is not supported")


def merge(results: list[dict]) -> dict:
    out = empty()
    fmts = []
    for r in results:
        if r.get("format") and r["format"] not in fmts:
            fmts.append(r["format"])
        if r.get("method") == "ocr" or (r.get("method") and not out["method"]):
            out["method"] = r["method"]
        out["issuer"] = out["issuer"] or r.get("issuer")
        for k, v in (r.get("patient") or {}).items():
            if v and not out["patient"].get(k):
                out["patient"][k] = v
        out["doses"] += r.get("doses") or []
        out["warnings"] += [w for w in r.get("warnings") or [] if w not in out["warnings"]]
    out["format"] = ", ".join(fmts) or None
    out["doses"] = dedupe(sorted(out["doses"], key=lambda d: (d.get("date") or "9999", d.get("vaccine") or "")))
    if out["doses"]:
        out["warnings"] = [w for w in out["warnings"] if not w.startswith("No vaccinations")]
    return out
