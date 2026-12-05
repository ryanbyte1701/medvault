"""Read dental records out of the files a dental office hands you.

Everything runs on this server. What is read is a draft: the user checks it
before anything is saved.

Supported
  ZIP         unpacked; every file below is read, X-ray images and DICOM are kept
              as images (see dental.py).
  PDF         treatment history, ledger, walkout statement, invoice or treatment
              plan. Text PDFs are read directly; scans need Tesseract (OCR).
  Photo       of any of the above (OCR).
  CSV / TSV   a procedure history export (Dentrix, Eaglesoft, Open Dental and
              most others can export one). Columns are matched by name.
  JSON        FHIR R4 (a Bundle or list of Procedure, Encounter, Practitioner,
              Organization, Claim / ExplanationOfBenefit resources), as patient
              portals and insurers export, or a plain list of procedures.
  XML         C-CDA / CCD continuity-of-care documents (procedures coded in CDT).
  TXT         plain text, read like a text PDF.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date

from . import dentalcodes as dc

MAX_ROWS = 2000


class ParseError(Exception):
    pass


# ------------------------------------------------------------------ values

_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DATE_PATTERNS = [
    re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),
    re.compile(r"\b(?P<m>\d{1,2})[/\-.](?P<d>\d{1,2})[/\-.](?P<y>\d{4}|\d{2})\b"),
    re.compile(r"\b(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<d>\d{1,2}),?\s+(?P<y>\d{4})\b"),
    re.compile(r"\b(?P<d>\d{1,2})\s+(?P<mon>[A-Za-z]{3})[a-z]*\.?,?\s+(?P<y>\d{4})\b"),
]
MONEY_RE = re.compile(r"(?<![\w.])\(?-?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?(?![\w])")
PHONE_RE = re.compile(r"\(?\b(\d{3})\)?[\s.\-]?(\d{3})[\s.\-](\d{4})\b")
EMAIL_RE = re.compile(r"\b[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+\b")
DEGREE_RE = re.compile(r"(?:Dr\.?\s+)?([A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]*){0,3}),?\s+(D\.?D\.?S\.?|D\.?M\.?D\.?|R\.?D\.?H\.?|M\.?S\.?D\.?)(?![A-Za-z])")
PRACTICE_RE = re.compile(r"\b(dental|dentistry|orthodontic|orthodontics|endodontic|endodontics|periodontic|periodontics|oral surgery|smiles?|family dental)\b", re.I)


def parse_date(s) -> str | None:
    """ISO date from the usual ways offices print one (US month/day order)."""
    if s is None:
        return None
    s = str(s).strip()
    if re.fullmatch(r"\d{8}(\d{4,6})?([+\-]\d{4})?", s):  # HL7 / C-CDA 20260314[hhmm]
        s = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    for rx in DATE_PATTERNS:
        m = rx.search(s)
        if not m:
            continue
        g = m.groupdict()
        try:
            y = int(g["y"])
            if y < 100:
                y += 2000 if y < 70 else 1900
            mo = _MONTHS.get(g["mon"][:3].lower()) if g.get("mon") else int(g["m"])
            if not mo:
                continue
            d = date(y, mo, int(g["d"]))
        except (ValueError, TypeError):
            continue
        if 1900 <= d.year <= 2100:
            return d.isoformat()
    return None


def parse_money(s) -> float | None:
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return round(float(s), 2)
    t = str(s).strip()
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-") or t.endswith("-")
    t = re.sub(r"[^\d.]", "", t)
    if not t or t.count(".") > 1:
        return None
    try:
        v = round(float(t), 2)
    except ValueError:
        return None
    return -v if neg else v


def _phone(s: str) -> str | None:
    m = PHONE_RE.search(s or "")
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}" if m else None


def fdi_to_universal(code: str) -> str | None:
    """ISO 3950 / FDI two-digit tooth number (used by FHIR) to Universal."""
    if not re.fullmatch(r"[1-8][1-8]", code or ""):
        return None
    q, n = int(code[0]), int(code[1])
    if q == 1:
        return str(9 - n)
    if q == 2:
        return str(8 + n)
    if q == 3:
        return str(25 - n)
    if q == 4:
        return str(24 + n)
    if n > 5:
        return None
    return {5: chr(ord("A") + 5 - n), 6: chr(ord("F") + n - 1), 7: chr(ord("K") + 5 - n), 8: chr(ord("P") + n - 1)}[q]


def _proc(date_=None, code=None, description=None, tooth=None, surfaces=None, fee=None, status=None, provider=None, confidence="high", **extra) -> dict | None:
    code = dc.norm_code(code)
    description = re.sub(r"\s+", " ", (description or "")).strip(" -:;,|") or None
    if not code and not description:
        return None
    st = (status or "").lower()
    status = "planned" if st in ("planned", "proposed", "tp", "treatment plan", "pending", "scheduled", "preparation") else "declined" if st in ("declined", "refused", "rejected") else "completed"
    d = {
        "date": parse_date(date_) if date_ else None,
        "code": code,
        "description": description or dc.describe(code),
        "tooth": dc.norm_tooth(tooth),
        "surfaces": dc.norm_surfaces(surfaces),
        "fee": parse_money(fee),
        "status": status,
        "provider": (str(provider).strip()[:120] or None) if provider else None,
        "confidence": confidence,
    }
    for k in ("insurance_paid", "patient_paid"):
        if extra.get(k) not in (None, ""):
            d[k] = parse_money(extra[k])
    kind, _ = dc.restoration_for(code)
    d["restoration"] = kind
    return d


def _dedupe(procs: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in procs:
        k = (p.get("date"), p.get("code"), p.get("description") if not p.get("code") else None, p.get("tooth"), p.get("surfaces"))
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out[:MAX_ROWS]


def empty() -> dict:
    return {"format": None, "method": None, "dentist": {}, "patient": {}, "procedures": [], "visits": [], "warnings": []}


# ------------------------------------------------------------------ CSV / tabular

_COLS = {
    "date": ("date", "service date", "date of service", "dos", "proc date", "procedure date", "completed", "completed date", "visit date", "treatment date", "entry date"),
    "code": ("code", "cdt", "cdt code", "proc code", "procedure code", "ada code", "ada", "adacode", "proccode", "service code"),
    "description": ("description", "procedure", "desc", "service", "treatment", "procedure description", "proc description", "name"),
    "tooth": ("tooth", "th", "tooth #", "tooth number", "tooth num", "toothnum", "site", "tooth/site"),
    "surfaces": ("surface", "surf", "surfaces", "surf/quad"),
    "fee": ("fee", "amount", "charge", "charges", "billed", "fee amount", "procedure fee", "procfee", "total"),
    "insurance_paid": ("insurance paid", "ins paid", "insurance", "ins pmt", "insurance payment", "ins portion", "insurance portion"),
    "patient_paid": ("patient paid", "pat paid", "patient payment", "pt paid", "patient portion", "pat portion"),
    "provider": ("provider", "dentist", "doctor", "prov", "provider name", "dr"),
    "status": ("status", "proc status", "procedure status", "state"),
}


def _colkey(h: str) -> str | None:
    n = re.sub(r"[^a-z0-9#/ ]", "", (h or "").lower()).strip()
    n = re.sub(r"\s+", " ", n)
    for key, names in _COLS.items():
        if n in names:
            return key
    return None


def rows_to_procs(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows[:MAX_ROWS]:
        if not isinstance(r, dict):
            continue
        m: dict = {}
        for h, v in r.items():
            k = _colkey(str(h))
            if k and k not in m and v not in (None, ""):
                m[k] = v if not isinstance(v, (dict, list)) else None
        if not (m.get("code") or m.get("description")):
            continue
        code = m.get("code")
        if code and not dc.norm_code(code) and not m.get("description"):
            m["description"], code = str(code), None
        p = _proc(m.get("date"), code, m.get("description"), m.get("tooth"), m.get("surfaces"), m.get("fee"), m.get("status"), m.get("provider"),
                  "high" if m.get("date") else "medium", insurance_paid=m.get("insurance_paid"), patient_paid=m.get("patient_paid"))
        if p:
            out.append(p)
    return out


def parse_csv(data: bytes) -> dict:
    out = empty()
    out["format"] = "csv"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    out["procedures"] = _dedupe(rows_to_procs(rows))
    if not out["procedures"]:
        out["warnings"].append("No procedures were recognized in the spreadsheet. It needs columns such as Date, Code and Description.")
    return out


# ------------------------------------------------------------------ FHIR / JSON


def _coding(cc) -> tuple[str | None, str | None, str | None]:
    """(code, display, system) of a FHIR CodeableConcept, preferring CDT."""
    if not isinstance(cc, dict):
        return None, None, None
    best = (None, None, None)
    for c in cc.get("coding") or []:
        if not isinstance(c, dict):
            continue
        code, sys_ = str(c.get("code") or ""), str(c.get("system") or "")
        if "cdt" in sys_.lower() or "ada.org" in sys_ or dc.norm_code(code) and code.upper().startswith("D"):
            return dc.norm_code(code) or code, c.get("display"), sys_
        if best[0] is None:
            best = (code or None, c.get("display"), sys_)
    return best[0], best[1] or cc.get("text"), best[2]


def _fhir_tooth(sites) -> tuple[str | None, str | None]:
    tooth = surf = None
    for s in sites if isinstance(sites, list) else [sites]:
        if not isinstance(s, dict):
            continue
        s = s.get("concept", s) if isinstance(s.get("concept"), dict) else s  # R5 CodeableReference
        for c in s.get("coding") or []:
            code, sys_ = str(c.get("code") or ""), str(c.get("system") or "")
            if "ex-tooth" in sys_ or "3950" in sys_:
                tooth = tooth or fdi_to_universal(code)
            elif "surface" in sys_:
                surf = (surf or "") + code.replace("V", "B")
            else:
                tooth = tooth or dc.norm_tooth(code)
        if not tooth and s.get("text"):
            m = re.search(r"(?:tooth|#)\s*#?\s*(\d{1,2}|[A-T])\b", s["text"], re.I)
            tooth = dc.norm_tooth(m.group(1)) if m else None
    return tooth, surf


def _fhir_name(res: dict) -> str | None:
    names = res.get("name")
    if isinstance(names, str):
        return names
    for n in names or []:
        if not isinstance(n, dict):
            continue
        if n.get("text"):
            return n["text"]
        parts = [*(n.get("prefix") or []), *(n.get("given") or []), n.get("family") or "", *(n.get("suffix") or [])]
        s = " ".join(str(p) for p in parts if p).strip()
        if s:
            return s
    return None


def _telecom(res: dict, system: str) -> str | None:
    for t in res.get("telecom") or []:
        if isinstance(t, dict) and t.get("system") == system and t.get("value"):
            return str(t["value"])
    return None


def _address(res: dict) -> str | None:
    a = res.get("address")
    a = a[0] if isinstance(a, list) and a else a
    if not isinstance(a, dict):
        return None
    if a.get("text"):
        return a["text"]
    parts = [", ".join(a.get("line") or []), a.get("city"), " ".join(x for x in (a.get("state"), a.get("postalCode")) if x)]
    return ", ".join(p for p in parts if p) or None


def _fhir_date(res: dict, *keys) -> str | None:
    for k in keys:
        v = res.get(k)
        if isinstance(v, dict):
            v = v.get("start") or v.get("end")
        if v:
            d = parse_date(str(v)[:10])
            if d:
                return d
    return None


def parse_fhir(resources: list[dict]) -> dict:
    out = empty()
    out["format"] = "fhir"
    by_ref: dict = {}
    for r in resources:
        if isinstance(r, dict) and r.get("resourceType") and r.get("id"):
            by_ref[f"{r['resourceType']}/{r['id']}"] = r
    practitioners = [r for r in resources if r.get("resourceType") == "Practitioner"]
    orgs = [r for r in resources if r.get("resourceType") == "Organization"]
    d = out["dentist"]
    if practitioners:
        p = practitioners[0]
        d["name"] = _fhir_name(p)
        d["phone"] = _phone(_telecom(p, "phone") or "")
        d["email"] = _telecom(p, "email")
        d["address"] = _address(p)
        for ident in p.get("identifier") or []:
            if isinstance(ident, dict) and "npi" in str(ident.get("system", "")).lower():
                d["npi"] = str(ident.get("value"))[:10]
    if orgs:
        o = orgs[0]
        d["practice"] = o.get("name")
        d["phone"] = d.get("phone") or _phone(_telecom(o, "phone") or "")
        d["address"] = d.get("address") or _address(o)
        d["website"] = _telecom(o, "url")
    for pt in (r for r in resources if r.get("resourceType") == "Patient"):
        out["patient"] = {"name": _fhir_name(pt), "dob": parse_date(pt.get("birthDate"))}
        break

    def who(res: dict) -> str | None:
        for k in ("performer", "participant", "provider", "careTeam"):
            for x in res.get(k) if isinstance(res.get(k), list) else [res.get(k)] if res.get(k) else []:
                if not isinstance(x, dict):
                    continue
                ref = x.get("actor") or x.get("individual") or x.get("provider") or x
                if isinstance(ref, dict):
                    if ref.get("display"):
                        return ref["display"]
                    tgt = by_ref.get(str(ref.get("reference", "")))
                    if tgt:
                        return _fhir_name(tgt) or tgt.get("name")
        return None

    procs = []
    for r in resources:
        t = r.get("resourceType")
        if t == "Procedure":
            code, disp, _ = _coding(r.get("code"))
            tooth, surf = _fhir_tooth(r.get("bodySite"))
            st = {"preparation": "planned", "not-done": "declined"}.get(r.get("status"), "completed")
            p = _proc(_fhir_date(r, "performedDateTime", "performedPeriod", "occurrenceDateTime", "occurrencePeriod"), code if dc.norm_code(code) else None,
                      disp or (r.get("code") or {}).get("text"), tooth, surf, None, st, who(r))
            if p:
                procs.append(p)
        elif t in ("Claim", "ExplanationOfBenefit"):
            when = _fhir_date(r, "billablePeriod", "created")
            for it in r.get("item") or []:
                if not isinstance(it, dict):
                    continue
                code, disp, _ = _coding(it.get("productOrService"))
                tooth, surf = _fhir_tooth(it.get("bodySite"))
                sub = it.get("subSite") or []
                if sub and not surf:
                    surf = "".join(str((c.get("coding") or [{}])[0].get("code", "")) for c in sub if isinstance(c, dict))
                fee = (it.get("net") or it.get("unitPrice") or {}).get("value")
                paid = None
                for adj in it.get("adjudication") or []:
                    cat_codes = [c.get("code") for c in ((adj.get("category") or {}).get("coding") or []) if isinstance(c, dict)]
                    if "benefit" in cat_codes:
                        paid = (adj.get("amount") or {}).get("value")
                p = _proc(_fhir_date(it, "servicedDate", "servicedPeriod") or when, code if dc.norm_code(code) else None, disp, tooth, surf, fee, "completed", who(r), insurance_paid=paid)
                if p:
                    procs.append(p)
        elif t == "Encounter":
            v = {"date": _fhir_date(r, "period", "actualPeriod"), "reason": None, "provider": who(r)}
            types = r.get("type") or []
            if types:
                v["reason"] = _coding(types[0])[1]
            rc = r.get("reasonCode") or []
            if rc and not v["reason"]:
                v["reason"] = _coding(rc[0])[1]
            if v["date"]:
                out["visits"].append(v)
    # Claims repeat what Procedures already say: prefer the Procedure, keep the fee.
    merged: dict = {}
    for p in procs:
        k = (p["date"], p["code"], p["tooth"])
        if k in merged:
            for f in ("fee", "insurance_paid", "surfaces", "provider", "description"):
                if merged[k].get(f) in (None, "") and p.get(f) not in (None, ""):
                    merged[k][f] = p[f]
        else:
            merged[k] = p
    out["procedures"] = _dedupe(list(merged.values()))
    return out


def parse_json(data: bytes) -> dict:
    try:
        j = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ParseError("This JSON file could not be read") from exc
    resources: list = []
    if isinstance(j, dict) and j.get("resourceType") == "Bundle":
        resources = [e.get("resource") for e in j.get("entry") or [] if isinstance(e, dict) and isinstance(e.get("resource"), dict)]
    elif isinstance(j, dict) and j.get("resourceType"):
        resources = [j]
    elif isinstance(j, list) and j and all(isinstance(x, dict) and x.get("resourceType") for x in j):
        resources = j
    if resources:
        return parse_fhir(resources)
    out = empty()
    out["format"] = "json"
    rows = None
    if isinstance(j, list):
        rows = j
    elif isinstance(j, dict):
        for k in ("procedures", "treatments", "history", "services", "items", "records", "lines"):
            if isinstance(j.get(k), list):
                rows = j[k]
                break
        for k in ("dentist", "provider", "practice", "office", "doctor"):
            if isinstance(j.get(k), dict):
                src = j[k]
                d = out["dentist"]
                d["name"] = d.get("name") or src.get("name") or src.get("dentist")
                d["practice"] = d.get("practice") or src.get("practice") or src.get("office") or (src.get("name") if k in ("practice", "office") else None)
                d["phone"] = d.get("phone") or _phone(str(src.get("phone") or ""))
                d["email"] = d.get("email") or src.get("email")
                d["address"] = d.get("address") or (src.get("address") if isinstance(src.get("address"), str) else None)
        for k in ("visits", "appointments", "encounters"):
            if isinstance(j.get(k), list):
                for v in j[k][:MAX_ROWS]:
                    if isinstance(v, dict) and parse_date(v.get("date") or v.get("start")):
                        out["visits"].append({"date": parse_date(v.get("date") or v.get("start")), "reason": v.get("reason") or v.get("type") or v.get("description"), "provider": v.get("provider") or v.get("dentist")})
    out["procedures"] = _dedupe(rows_to_procs(rows or []))
    if not out["procedures"] and not out["visits"]:
        out["warnings"].append("No procedures were recognized in the JSON file.")
    return out


# ------------------------------------------------------------------ C-CDA XML

CDT_OID = "2.16.840.1.113883.6.13"


def parse_ccda(data: bytes) -> dict:
    import xml.etree.ElementTree as ET

    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        raise ParseError("XML files with a DOCTYPE or entities are not accepted")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ParseError("This XML file could not be read") from exc
    local = lambda el: el.tag.rsplit("}", 1)[-1]  # noqa: E731
    out = empty()
    out["format"] = "ccda"

    def kids(el, name):
        return [c for c in el if local(c) == name]

    def find(el, *path):
        cur = [el]
        for name in path:
            cur = [c for e in cur for c in kids(e, name)]
        return cur[0] if cur else None

    def pname(el) -> str | None:
        if el is None:
            return None
        parts = [(c.text or "").strip() for c in el if local(c) in ("prefix", "given", "family", "suffix")]
        s = " ".join(p for p in parts if p) or (el.text or "").strip()
        return s or None

    def when(el) -> str | None:
        et = find(el, "effectiveTime")
        if et is None:
            return None
        v = et.get("value") or (find(et, "low").get("value") if find(et, "low") is not None else None)
        return parse_date(v) if v else None

    rt = find(root, "recordTarget", "patientRole", "patient")
    if rt is not None:
        bt = find(rt, "birthTime")
        out["patient"] = {"name": pname(find(rt, "name")), "dob": parse_date(bt.get("value")) if bt is not None and bt.get("value") else None}
    for el in root.iter():
        if local(el) not in ("procedure", "act", "observation"):
            continue
        code = find(el, "code")
        if code is None or code.get("codeSystem") != CDT_OID:
            continue
        desc = code.get("displayName")
        ot = find(code, "originalText")
        if not desc and ot is not None:
            desc = "".join(ot.itertext()).strip()
        tooth = None
        ts = find(el, "targetSiteCode")
        if ts is not None:
            tooth = dc.norm_tooth(ts.get("code")) or (dc.norm_tooth(re.sub(r"\D", "", ts.get("displayName") or "")) if re.search(r"tooth", ts.get("displayName") or "", re.I) else None)
        perf = find(el, "performer", "assignedEntity")
        provider = pname(find(perf, "assignedPerson", "name")) if perf is not None else None
        status_el = find(el, "statusCode")
        status = "planned" if el.get("moodCode") in ("INT", "RQO", "PRP", "PRMS", "APT") else "completed"
        if status_el is not None and status_el.get("code") == "cancelled":
            status = "declined"
        p = _proc(when(el), code.get("code"), desc, tooth, None, None, status, provider)
        if p:
            out["procedures"].append(p)
        if perf is not None and not out["dentist"].get("name"):
            org = find(perf, "representedOrganization")
            tel = find(perf, "telecom")
            out["dentist"] = {
                "name": provider,
                "practice": pname(find(org, "name")) if org is not None else None,
                "phone": _phone((tel.get("value") or "") if tel is not None else ""),
            }
    out["procedures"] = _dedupe(out["procedures"])
    if not out["procedures"]:
        out["warnings"].append("No dental procedures (CDT codes) were found in the XML document.")
    return out


# ------------------------------------------------------------------ PDF / text / photo

_KEYWORDS = re.compile(r"\b(exam|evaluation|prophy|prophylaxis|cleaning|x-?rays?|bitewings?|radiograph|pano|panoramic|fluoride|sealant|filling|composite|amalgam|resin|crown|root canal|endodontic|extraction|implant|bridge|pontic|veneer|onlay|inlay|scaling|root planing|perio(dontal)? maint|night ?guard|whitening|denture|buildup|core)\b", re.I)
_PLANNED = re.compile(r"\b(treatment plan|proposed|planned|estimate|pre-?treatment|recommended treatment)\b", re.I)
_HISTORY = re.compile(r"\b(completed|history|ledger|services rendered|procedures performed|walkout|charges)\b", re.I)
_SURF_STOP = {"OF", "DO", "I", "OD", "ID", "LB"}


def text_lines(data: bytes, kind: str) -> tuple[list[str], str]:
    """Lines of text from a PDF, photo or text file, and how they were read."""
    if kind == "text":
        try:
            t = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            t = data.decode("latin-1")
        return [ln.strip() for ln in t.splitlines() if ln.strip()], "text"
    from . import labparse

    try:
        pages, method = labparse.extract(data, kind)
    except labparse.ParseError as exc:
        raise ParseError(str(exc)) from exc
    lines = []
    for words in pages:
        for line in labparse.lines_of(words):
            cells = labparse.cells_of(line)
            lines.append("  ".join(c[1] for c in cells))
    return lines, method


def _line_proc(line: str, cur_date: str | None, planned: bool) -> dict | None:
    m = dc.CODE_RE.search(line)
    code = m.group(1) if m else None
    if not code and not _KEYWORDS.search(line):
        return None
    rest = line
    d = None
    for rx in DATE_PATTERNS:
        dm = rx.search(rest)
        if dm:
            d = parse_date(dm.group(0))
            rest = rest.replace(dm.group(0), " ")
            break
    amounts = [parse_money(x) for x in MONEY_RE.findall(rest)]
    rest = MONEY_RE.sub(" ", rest)
    if code:
        rest = rest.replace(code, " ")
    elif not amounts:
        return None  # a sentence that mentions a crown is not a procedure line
    tooth = surf = None
    tm = re.search(r"(?:#|\btooth\s*#?|\bth\.?\s*#?)\s*(\d{1,2}|[A-T])\b", rest, re.I)
    if tm:
        tooth = dc.norm_tooth(tm.group(1))
        rest = rest[: tm.start()] + " " + rest[tm.end():]
    toks = rest.split()
    if not tooth:
        for i, t in enumerate(toks):
            if re.fullmatch(r"\d{1,2}", t) and dc.norm_tooth(t) and (i == 0 or not re.fullmatch(r"[\d,]+", toks[i - 1])):
                tooth = dc.norm_tooth(t)
                toks[i] = ""
                break
    if tooth:
        for i, t in enumerate(toks):
            if t and t not in _SURF_STOP and dc.SURFACES_RE.fullmatch(t):
                surf = t
                toks[i] = ""
                break
    desc = " ".join(t for t in toks if t)
    desc = re.sub(r"\s{2,}", " ", desc).strip(" -:;,|/")
    desc = re.sub(r"^(?:\d+\s+)+", "", desc)  # line numbers, quantities
    if len(desc) < 3 or not re.search(r"[A-Za-z]{3}", desc):
        desc = None
    status = "planned" if planned else "completed"
    conf = "high" if code and (d or cur_date) else "medium" if code else "low"
    # A planned row without its own date is not tied to the last visit printed above it.
    p = _proc(d or (None if planned else cur_date), code, desc, tooth, surf, amounts[0] if amounts else None, status, None, conf)
    if p and len(amounts) >= 3:
        p["insurance_paid"], p["patient_paid"] = amounts[1], amounts[2]
    return p


def _contacts(lines: list[str]) -> dict:
    d: dict = {}
    text = "\n".join(lines[:60])
    m = DEGREE_RE.search(text)
    if m:
        d["name"] = f"Dr. {m.group(1).strip()}" if not m.group(2).upper().startswith("R") else m.group(1).strip()
    for ln in lines[:12]:
        if PRACTICE_RE.search(ln) and not re.search(r"statement|invoice|receipt|patient|insurance|plan\b|history|ledger", ln, re.I):
            d["practice"] = re.sub(r"\s{2,}.*$", "", ln).strip()[:120]
            break
    d["phone"] = _phone(text)
    em = EMAIL_RE.search(text)
    d["email"] = em.group(0) if em else None
    nm = re.search(r"\bNPI\b[:#\s]*(\d{10})", text)
    d["npi"] = nm.group(1) if nm else None
    return {k: v for k, v in d.items() if v}


def _patient(lines: list[str]) -> dict:
    text = "\n".join(lines[:60])
    out = {}
    m = re.search(r"\bpatient(?: name)?\s*[:#]\s*([A-Za-z][A-Za-z ,.'\-]{2,60}?)(?:\s{2,}|$|\n|\s+(?:DOB|Birth|Date|Acct|Account|ID)\b)", text, re.I | re.M)
    if m:
        out["name"] = m.group(1).strip(" ,")
    m = re.search(r"\b(?:DOB|birth ?date|date of birth)\s*[:#]?\s*([0-9/\-.]{6,10})", text, re.I)
    if m:
        out["dob"] = parse_date(m.group(1))
    return {k: v for k, v in out.items() if v}


def parse_lines(lines: list[str]) -> dict:
    out = empty()
    out["format"] = "text"
    out["dentist"] = _contacts(lines)
    out["patient"] = _patient(lines)
    cur_date = None
    planned = False
    for ln in lines:
        if len(ln) < 80 and not dc.CODE_RE.search(ln):
            if _PLANNED.search(ln):
                planned = True
            elif _HISTORY.search(ln):
                planned = False
        d = None
        for rx in DATE_PATTERNS:
            dm = rx.search(ln)
            if dm:
                d = parse_date(dm.group(0))
                break
        p = _line_proc(ln, cur_date, planned)
        if p:
            out["procedures"].append(p)
        if d and not re.search(r"\b(birth|dob|printed|statement date|due)\b", ln, re.I):
            cur_date = d
    out["procedures"] = _dedupe(out["procedures"])
    return out


def parse_document(data: bytes, kind: str) -> dict:
    lines, method = text_lines(data, kind)
    out = parse_lines(lines)
    out["format"] = "pdf" if kind == "pdf" else "photo" if kind == "image" else "text"
    out["method"] = method
    if method == "ocr":
        out["warnings"].append("This file was read with OCR. Check every row against the original.")
    if not out["procedures"]:
        out["warnings"].append("No procedures were recognized. You can add them by hand.")
    return out


# ------------------------------------------------------------------ invoices

_INV_FIELDS = [
    ("patient_due", re.compile(r"\b(amount due|balance due|patient (?:portion|responsibility|balance|due|est\.?(?:imate)?)|pay this amount|please pay|you owe|your portion|estimated patient)\b", re.I)),
    ("insurance_paid", re.compile(r"\b(insurance (?:paid|payment|portion|est\.?(?:imate)?|coverage)|ins\.? (?:paid|pmt|payment|portion|est\.?))\b", re.I)),
    ("paid", re.compile(r"\b(payment received|amount paid|paid today|patient payment|payments?(?: received)?|paid)\b", re.I)),
    ("adjustments", re.compile(r"\b(adjustments?|discount|write[- ]?off)\b", re.I)),
    ("total", re.compile(r"\b(total charges|total fees?|total amount|charges|subtotal|grand total|total)\b", re.I)),
]


def parse_invoice_lines(lines: list[str]) -> dict:
    base = parse_lines(lines)
    out = {"dentist": base["dentist"], "patient": base["patient"], "items": [], "warnings": []}
    text = "\n".join(lines)
    m = re.search(r"\b(?:invoice|statement|receipt|bill|claim)\s*(?:no\.?|number|#|num)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{2,24})", text, re.I)
    out["invoice_number"] = m.group(1) if m else None
    m = re.search(r"\b(?:invoice date|statement date|date of service|service date|date)\s*[:#]?\s*(\S+(?:\s+\d{1,2},?\s+\d{4})?)", text, re.I)
    out["date"] = parse_date(m.group(1)) if m else None
    if not out["date"]:
        for ln in lines:
            if re.search(r"\b(birth|dob)\b", ln, re.I):
                continue
            d = parse_date(ln)
            if d:
                out["date"] = d
                break
    for ln in lines:
        if dc.CODE_RE.search(ln):
            continue
        amts = MONEY_RE.findall(ln)
        if not amts:
            continue
        for key, rx in _INV_FIELDS:
            if rx.search(ln):
                if out.get(key) is None:
                    v = parse_money(amts[-1])
                    out[key] = abs(v) if v is not None and key in ("paid", "adjustments", "insurance_paid") else v
                break
    items = [p for p in base["procedures"] if p.get("fee") is not None or p.get("code")]
    for p in items:
        p["date"] = p.get("date") or out["date"]
    out["items"] = items
    if out.get("total") is None and items and all(p.get("fee") is not None for p in items):
        out["total"] = round(sum(p["fee"] for p in items), 2)
    if not out["date"]:
        out["date"] = next((p["date"] for p in items if p.get("date")), None)
    if out.get("total") is None and out.get("patient_due") is None:
        out["warnings"].append("No total was found. Enter the amounts from the invoice.")
    return out


def parse_invoice(data: bytes, kind: str) -> dict:
    lines, method = text_lines(data, kind)
    out = parse_invoice_lines(lines)
    out["method"] = method
    if method == "ocr":
        out["warnings"].insert(0, "This invoice was read with OCR. Check the amounts against the original.")
    return out


# ------------------------------------------------------------------ dispatch


def data_kind(name: str, head: bytes) -> str | None:
    """csv / json / xml / text for the structured files sniff() calls 'other'."""
    n = (name or "").lower()
    h = head.lstrip(b"\xef\xbb\xbf \r\n\t")[:64]
    if n.endswith((".csv", ".tsv")):
        return "csv"
    if n.endswith(".json") or h[:1] in (b"{", b"["):
        return "json"
    if n.endswith((".xml", ".ccd", ".ccda", ".cda")) or h.startswith(b"<?xml") or h.startswith(b"<ClinicalDocument"):
        return "xml"
    if n.endswith(".txt"):
        return "text"
    return None


def parse_any(data: bytes, kind: str) -> dict:
    if kind == "csv":
        return parse_csv(data)
    if kind == "json":
        return parse_json(data)
    if kind == "xml":
        return parse_ccda(data)
    if kind in ("pdf", "image", "text"):
        return parse_document(data, kind)
    raise ParseError("This file type is not supported")


def merge(results: list[dict]) -> dict:
    """Combine what several files of one export say."""
    out = empty()
    fmts = []
    for r in results:
        if r.get("format") and r["format"] not in fmts:
            fmts.append(r["format"])
        if r.get("method") == "ocr":
            out["method"] = "ocr"
        elif r.get("method") and not out["method"]:
            out["method"] = r["method"]
        for k, v in (r.get("dentist") or {}).items():
            if v and not out["dentist"].get(k):
                out["dentist"][k] = v
        for k, v in (r.get("patient") or {}).items():
            if v and not out["patient"].get(k):
                out["patient"][k] = v
        out["procedures"] += r.get("procedures") or []
        out["visits"] += r.get("visits") or []
        out["warnings"] += [w for w in r.get("warnings") or [] if w not in out["warnings"]]
    out["format"] = ", ".join(fmts) or None
    out["procedures"] = _dedupe(sorted(out["procedures"], key=lambda p: (p.get("date") or "9999", p.get("code") or "")))
    seen = set()
    out["visits"] = [v for v in sorted(out["visits"], key=lambda v: v["date"]) if not (v["date"] in seen or seen.add(v["date"]))]
    if out["procedures"]:
        out["warnings"] = [w for w in out["warnings"] if not w.startswith("No procedures")]
    return out
