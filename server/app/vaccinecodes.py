"""VacTrack's vaccine catalog: groups (what a dose protects against), CVX codes
(CDC's vaccine code set, used by FHIR, C-CDA, HL7 v2 and SMART Health Cards),
brand names as they are written on cards and registry printouts, and the
reminder logic that applies a recommendation schedule (vaccineschedules.py:
US CDC, Germany, France, UK, Europe general) to a patient's doses.

The reminders are deliberately simple and always editable: a date written on
the card (or typed in) wins over the rule, and the screen says that a doctor or
pharmacist decides what someone actually needs. Childhood schedules depend on
age, so for those groups only dates from the card are used.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from . import vaccineschedules as vs

# id: (label, CVX codes). A combination vaccine's code is listed in every group
# it covers (Pediarix counts for DTaP, hepatitis B and polio).
GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "covid": ("COVID-19", ("207", "208", "210", "211", "212", "213", "217", "218", "219", "221", "225", "226", "227", "228", "229", "230",
                           "300", "301", "302", "308", "309", "310", "311", "312", "313", "334", *(str(c) for c in range(500, 522)))),
    "flu": ("Flu (influenza)", ("15", "16", "88", "111", "123", "125", "126", "127", "128", "135", "140", "141", "144", "149", "150", "151", "153", "155",
                                "158", "160", "161", "166", "168", "171", "185", "186", "194", "197", "200", "201", "202", "205", "231", "320", "321",
                                "322", "323", "331", "333", "337", "338")),
    "tetanus": ("Tetanus, diphtheria (Td / Tdap)", ("09", "35", "112", "113", "115", "138", "139", "142", "196")),
    "dtap": ("DTaP (childhood)", ("01", "20", "22", "28", "50", "102", "106", "107", "110", "120", "130", "132", "146", "170", "195", "198")),
    "polio": ("Polio", ("02", "10", "89", "110", "120", "130", "132", "146", "170", "178", "179", "182", "195", "324")),
    "hib": ("Hib", ("17", "22", "46", "47", "48", "49", "50", "51", "102", "120", "132", "146", "148", "170", "198")),
    "hepb": ("Hepatitis B", ("08", "42", "43", "44", "45", "51", "102", "104", "110", "132", "146", "189", "193", "198", "220")),
    "hepa": ("Hepatitis A", ("31", "52", "83", "84", "85", "104", "169", "193")),
    "mmr": ("Measles, mumps, rubella (MMR)", ("03", "04", "05", "06", "07", "38", "94")),
    "varicella": ("Chickenpox (varicella)", ("21", "94")),
    "zoster": ("Shingles (zoster)", ("121", "187", "188")),
    "hpv": ("HPV", ("62", "118", "137", "165")),
    "pneumo": ("Pneumococcal", ("33", "100", "109", "133", "152", "177", "215", "216", "327")),
    "rsv": ("RSV", ("71", "93", "303", "304", "305", "306", "307", "314", "315", "326", "332")),
    "menacwy": ("Meningococcal ACWY", ("32", "103", "108", "114", "136", "147", "148", "167", "191", "192", "203", "316", "328")),
    "menb": ("Meningococcal B", ("162", "163", "164", "316", "328")),
    "rotavirus": ("Rotavirus", ("74", "116", "119", "122")),
    "typhoid": ("Typhoid", ("25", "41", "53", "91", "101", "190")),
    "yellow_fever": ("Yellow fever", ("37", "183", "184")),
    "je": ("Japanese encephalitis", ("39", "129", "134")),
    "rabies": ("Rabies", ("18", "40", "90", "175", "176")),
    "mpox": ("Mpox / smallpox", ("75", "105", "206", "325")),
    "cholera": ("Cholera", ("26", "172", "173", "174")),
    "tbe": ("Tick-borne encephalitis", ("77", "222", "223", "224")),
    "chikungunya": ("Chikungunya", ("317", "329")),
    "dengue": ("Dengue", ("56", "330")),
    "other": ("Other", ("19", "24", "54", "55", "66", "82", "143", "204", "214", "318", "319")),
}

# Short names for the codes people are most likely to have; shown in the
# vaccine picker and used when a file gives only a code.
CVX_NAMES = {
    "03": "MMR", "08": "Hep B, pediatric", "09": "Td (adult)", "10": "Polio (IPV)", "19": "BCG", "20": "DTaP", "21": "Varicella", "25": "Typhoid, oral",
    "33": "Pneumococcal PPSV23", "37": "Yellow fever", "43": "Hep B, adult", "45": "Hep B", "52": "Hep A, adult", "62": "HPV, quadrivalent",
    "83": "Hep A, pediatric", "85": "Hep A", "88": "Flu", "89": "Polio", "90": "Rabies", "94": "MMRV", "101": "Typhoid, injected (ViCPs)",
    "104": "Hep A + Hep B (Twinrix)", "106": "DTaP", "107": "DTaP", "108": "Meningococcal ACWY", "110": "DTaP + Hep B + IPV (Pediarix)",
    "113": "Td (adult)", "114": "Meningococcal ACWY (Menactra)", "115": "Tdap", "116": "Rotavirus, pentavalent", "119": "Rotavirus, monovalent",
    "120": "DTaP + Hib + IPV (Pentacel)", "121": "Shingles, live (Zostavax)", "122": "Rotavirus", "130": "DTaP + IPV", "133": "Pneumococcal PCV13",
    "134": "Japanese encephalitis", "135": "Flu, high-dose", "136": "Meningococcal ACWY (Menveo)", "137": "HPV", "139": "Td", "140": "Flu",
    "141": "Flu", "146": "DTaP + IPV + Hib + Hep B (Vaxelis)", "147": "Meningococcal ACWY", "149": "Flu, nasal spray", "150": "Flu",
    "152": "Pneumococcal conjugate", "153": "Flu (cell-based)", "155": "Flu (recombinant)", "158": "Flu", "161": "Flu, pediatric",
    "162": "Meningococcal B (Trumenba)", "163": "Meningococcal B (Bexsero)", "164": "Meningococcal B", "165": "HPV (Gardasil 9)",
    "168": "Flu, adjuvanted", "171": "Flu (cell-based)", "174": "Cholera", "175": "Rabies", "176": "Rabies", "185": "Flu (recombinant)",
    "186": "Flu (cell-based)", "187": "Shingles (Shingrix)", "188": "Shingles", "189": "Hep B (Heplisav-B)", "196": "Td", "197": "Flu, high-dose",
    "203": "Meningococcal ACWY (MenQuadfi)", "205": "Flu, adjuvanted", "206": "Mpox / smallpox (Jynneos)", "207": "COVID-19, Moderna",
    "208": "COVID-19, Pfizer-BioNTech", "210": "COVID-19, AstraZeneca", "211": "COVID-19, Novavax", "212": "COVID-19, Janssen (J&J)",
    "213": "COVID-19", "215": "Pneumococcal PCV15", "216": "Pneumococcal PCV20", "217": "COVID-19, Pfizer-BioNTech", "221": "COVID-19, Moderna",
    "229": "COVID-19, Moderna bivalent", "300": "COVID-19, Pfizer-BioNTech bivalent", "303": "RSV (Arexvy)", "305": "RSV (Abrysvo)",
    "306": "RSV antibody (Beyfortus)", "307": "RSV antibody (Beyfortus)", "309": "COVID-19, Pfizer-BioNTech", "311": "COVID-19, Moderna",
    "312": "COVID-19, Moderna", "313": "COVID-19, Novavax", "316": "Meningococcal ABCWY (Penbraya)", "326": "RSV (mRESVIA)",
    "327": "Pneumococcal PCV21 (Capvaxive)", "328": "Meningococcal ABCWY", "334": "COVID-19", "338": "Flu (mRNA)",
}

# Names as written on cards and printouts: (pattern, groups, display name,
# manufacturer, CVX if the name pins one). Combinations come before their parts.
_A = [
    (r"comirnaty|pfizer[- ]?biontech|biontech", ("covid",), "COVID-19", "Pfizer-BioNTech", None),
    (r"spikevax|mnexspike", ("covid",), "COVID-19", "Moderna", None),
    (r"nuvaxovid|novavax", ("covid",), "COVID-19", "Novavax", None),
    (r"janssen|johnson\s*&\s*johnson|j\s*&\s*j", ("covid",), "COVID-19", "Janssen", "212"),
    (r"covid(?:[- ]?19)?|sars[- ]?cov[- ]?2|coronavirus|cov-?19", ("covid",), "COVID-19", None, None),
    (r"(?:fluzone|flucelvax|fluad|flublok|afluria|fluarix|flulaval|flumist)(?:\s+(?:high[- ]dose|quadrivalent|trivalent|hd))?|influenza|flu\s*shot|\bflu\b|\biiv\d\b|\blaiv\b|\briv\d\b", ("flu",), "Flu", None, None),
    (r"vaxelis", ("dtap", "polio", "hib", "hepb"), "DTaP + IPV + Hib + Hep B (Vaxelis)", "MSP Vaccine Company", "146"),
    (r"pediarix", ("dtap", "hepb", "polio"), "DTaP + Hep B + IPV (Pediarix)", "GSK", "110"),
    (r"pentacel", ("dtap", "hib", "polio"), "DTaP + Hib + IPV (Pentacel)", "Sanofi Pasteur", "120"),
    (r"kinrix|quadracel|dtap[- ]?ipv", ("dtap", "polio"), "DTaP + IPV", None, "130"),
    (r"boostrix|adacel|\btdap\b", ("tetanus",), "Tdap", None, "115"),
    (r"daptacel|infanrix|\bdtap\b|\bdtp\b", ("dtap",), "DTaP", None, None),
    (r"tenivac|tdvax|\btd\b|tetanus", ("tetanus",), "Td", None, None),
    (r"twinrix", ("hepa", "hepb"), "Hep A + Hep B (Twinrix)", "GSK", "104"),
    (r"heplisav", ("hepb",), "Hep B (Heplisav-B)", "Dynavax", "189"),
    (r"engerix(?:[- ]?b)?|recombivax(?:[- ]?hb)?|prehevbrio|hep(?:atitis)?[- ]?b\b|\bhbv\b", ("hepb",), "Hep B", None, None),
    (r"havrix|vaqta|hep(?:atitis)?[- ]?a\b|\bhav\b", ("hepa",), "Hep A", None, None),
    (r"proquad|\bmmrv\b", ("mmr", "varicella"), "MMRV", "Merck", "94"),
    (r"priorix|m-?m-?r\s*ii|\bmmr\b|measles|mumps|rubella", ("mmr",), "MMR", None, "03"),
    (r"varivax|varicella|chicken\s*pox", ("varicella",), "Varicella", None, "21"),
    (r"shingrix|\brzv\b", ("zoster",), "Shingles (Shingrix)", "GSK", "187"),
    (r"zostavax", ("zoster",), "Shingles, live (Zostavax)", "Merck", "121"),
    (r"shingles|zoster", ("zoster",), "Shingles", None, None),
    (r"gardasil\s*-?\s*9|\b9vhpv\b", ("hpv",), "HPV (Gardasil 9)", "Merck", "165"),
    (r"gardasil|cervarix|\bhpv\b|papilloma", ("hpv",), "HPV", None, None),
    (r"prevnar\s*-?\s*20|\bpcv\s*-?\s*20\b", ("pneumo",), "Pneumococcal PCV20", "Pfizer", "216"),
    (r"vaxneuvance|\bpcv\s*-?\s*15\b", ("pneumo",), "Pneumococcal PCV15", "Merck", "215"),
    (r"capvaxive|\bpcv\s*-?\s*21\b", ("pneumo",), "Pneumococcal PCV21 (Capvaxive)", "Merck", "327"),
    (r"prevnar\s*-?\s*13|\bpcv\s*-?\s*13\b", ("pneumo",), "Pneumococcal PCV13", "Pfizer", "133"),
    (r"pneumovax|\bppsv\s*-?\s*23\b|\bppv\s*-?\s*23\b", ("pneumo",), "Pneumococcal PPSV23", "Merck", "33"),
    (r"pneumococcal|pneumonia|prevnar|\bpcv\b", ("pneumo",), "Pneumococcal", None, None),
    (r"arexvy", ("rsv",), "RSV (Arexvy)", "GSK", "303"),
    (r"abrysvo", ("rsv",), "RSV (Abrysvo)", "Pfizer", "305"),
    (r"mresvia", ("rsv",), "RSV (mRESVIA)", "Moderna", "326"),
    (r"beyfortus|nirsevimab", ("rsv",), "RSV antibody (Beyfortus)", "Sanofi", "306"),
    (r"\brsv\b|respiratory syncytial", ("rsv",), "RSV", None, None),
    (r"penbraya|penmenvy|menabcwy", ("menacwy", "menb"), "Meningococcal ABCWY", None, None),
    (r"bexsero", ("menb",), "Meningococcal B (Bexsero)", "GSK", "163"),
    (r"trumenba", ("menb",), "Meningococcal B (Trumenba)", "Pfizer", "162"),
    (r"men\s*-?\s*b\b|meningococcal\s*b\b", ("menb",), "Meningococcal B", None, None),
    (r"menquadfi", ("menacwy",), "Meningococcal ACWY (MenQuadfi)", "Sanofi Pasteur", "203"),
    (r"menveo", ("menacwy",), "Meningococcal ACWY (Menveo)", "GSK", "136"),
    (r"menactra", ("menacwy",), "Meningococcal ACWY (Menactra)", "Sanofi Pasteur", "114"),
    (r"menacwy|\bmcv\s*4\b|meningococcal|meningitis", ("menacwy",), "Meningococcal ACWY", None, None),
    (r"\bhib\b|haemophilus|acthib|pedvaxhib|hiberix", ("hib",), "Hib", None, None),
    (r"\bipv\b|ipol|polio", ("polio",), "Polio (IPV)", None, "10"),
    (r"rotateq|rotarix|rotavirus", ("rotavirus",), "Rotavirus", None, None),
    (r"vivotif", ("typhoid",), "Typhoid, oral", "Bavarian Nordic", "25"),
    (r"typhim|typhoid", ("typhoid",), "Typhoid", None, None),
    (r"yf-?vax|stamaril|yellow\s*fever", ("yellow_fever",), "Yellow fever", None, "37"),
    (r"ixiaro|japanese\s*encephalitis", ("je",), "Japanese encephalitis", "Valneva", "134"),
    (r"imovax|rabavert|rabies", ("rabies",), "Rabies", None, None),
    (r"jynneos|mpox|monkeypox|smallpox", ("mpox",), "Mpox / smallpox (Jynneos)", "Bavarian Nordic", "206"),
    (r"vaxchora|cholera|dukoral", ("cholera",), "Cholera", None, None),
    (r"ticovac|tick[- ]?borne", ("tbe",), "Tick-borne encephalitis", "Pfizer", None),
    (r"ixchiq|vimkunya|chikungunya", ("chikungunya",), "Chikungunya", None, None),
    (r"dengvaxia|qdenga|dengue", ("dengue",), "Dengue", None, None),
    (r"\bbcg\b|tuberculosis", ("other",), "BCG (tuberculosis)", None, "19"),
    (r"\bmoderna\b", ("covid",), "COVID-19", "Moderna", None),
]
ALIASES = [(re.compile(p, re.I), g, n, m, c) for p, g, n, m, c in _A]

MANUFACTURERS = {
    r"pfizer": "Pfizer", r"biontech": "Pfizer-BioNTech", r"moderna": "Moderna", r"novavax": "Novavax", r"janssen|j\s*&\s*j": "Janssen",
    r"astra\s*zeneca": "AstraZeneca", r"sanofi|pasteur": "Sanofi Pasteur", r"\bgsk\b|glaxo": "GSK", r"merck|\bmsd\b": "Merck",
    r"seqirus|csl": "Seqirus", r"dynavax": "Dynavax", r"bavarian\s*nordic": "Bavarian Nordic", r"valneva": "Valneva", r"emergent": "Emergent",
}
MVX = {"PFR": "Pfizer", "BNT": "Pfizer-BioNTech", "MOD": "Moderna", "NVX": "Novavax", "JSN": "Janssen", "ASZ": "AstraZeneca", "PMC": "Sanofi Pasteur",
       "SKB": "GSK", "MSD": "Merck", "SEQ": "Seqirus", "DVX": "Dynavax", "BN": "Bavarian Nordic", "VAL": "Valneva", "EMR": "Emergent", "MSP": "MSP Vaccine Company"}

SITES = {"left_arm": "Left arm", "right_arm": "Right arm", "left_thigh": "Left thigh", "right_thigh": "Right thigh", "left_buttock": "Left buttock",
         "right_buttock": "Right buttock", "nose": "Nose", "mouth": "Mouth", "other": "Other"}
ROUTES = {"im": "Injection into muscle (IM)", "sc": "Under the skin (SC)", "id": "Into the skin (ID)", "oral": "By mouth", "nasal": "Nasal spray", "other": "Other"}

# Reminder rules live in vaccineschedules.py, one set per country's
# recommendations; RULES and RULE_TEXT are the default schedule's (US CDC).
CODE_RULES = vs.CODE_RULES
RULES: dict[str, dict] = vs.SCHEDULES[vs.DEFAULT]["rules"]
RULE_TEXT = {g: r.get("text") for g, r in RULES.items()}

_CVX_GROUPS: dict[str, list[str]] = {}
for _g, (_l, _codes) in GROUPS.items():
    for _c in _codes:
        _CVX_GROUPS.setdefault(_c, []).append(_g)


def norm_cvx(v) -> str | None:
    s = re.sub(r"\D", "", str(v or ""))
    if not s or len(s) > 3:
        return None
    s = s.lstrip("0") or "0"
    s = s.zfill(2)
    return s if s in _CVX_GROUPS else None


def groups_for_cvx(code) -> list[str]:
    c = norm_cvx(code)
    return list(_CVX_GROUPS.get(c, [])) if c else []


def recognize(text: str | None) -> dict | None:
    """What a written vaccine name is: {groups, name, manufacturer, cvx, start, end}."""
    if not text:
        return None
    for rx, groups, name, mfr, cvx in ALIASES:
        m = rx.search(text)
        if m:
            return {"groups": list(groups), "name": name, "manufacturer": mfr, "cvx": cvx, "start": m.start(), "end": m.end()}
    return None


GENERIC = re.compile(r"(?i)^(covid(?:[- ]?19)?|sars[- ]?cov[- ]?2|coronavirus|cov-?19|flu(?:\s*shot)?|influenza|tdap|td|tetanus|dtap|dtp|hep(?:atitis)?[- ]?[ab]|hbv|hav|mmrv?|measles|mumps|rubella|"
                     r"varicella|chicken\s*pox|shingles|zoster|hpv|papilloma|pneumococcal|pneumonia|pcv|rsv|respiratory syncytial|polio|ipv|hib|haemophilus|rotavirus|typhoid|"
                     r"yellow\s*fever|rabies|cholera|dengue|chikungunya|men\s*-?\s*b|menacwy|mcv\s*4|meningococcal(?:\s*b)?|meningitis|smallpox|mpox|monkeypox|bcg|"
                     r"tuberculosis|japanese\s*encephalitis|tick[- ]?borne|moderna|pfizer[- ]?biontech|biontech|janssen|j\s*&\s*j|johnson\s*&\s*johnson)$")


def find_all(text: str | None, limit: int = 4) -> list[dict]:
    """Every vaccine name in a line, first-listed pattern first, without overlaps."""
    out, t = [], text or ""
    while len(out) < limit:
        r = recognize(t)
        if not r:
            break
        r["text"] = (text or "")[r["start"]:r["end"]]
        out.append(r)
        t = t[:r["start"]] + " " * (r["end"] - r["start"]) + t[r["end"]:]
    return out


def display_name(found: list[dict]) -> str | None:
    """'Flu (Fluzone High-Dose)' from the names found in a line."""
    if not found:
        return None
    name = found[0]["name"]
    for r in found:
        b = re.sub(r"\s+", " ", r["text"]).strip()
        if b and not GENERIC.match(b) and b.lower() not in name.lower() and set(r["groups"]) <= set(found[0]["groups"]) | {"other"}:
            return f"{name} ({b})"
    return name


def manufacturer(text: str | None) -> str | None:
    for rx, name in MANUFACTURERS.items():
        if re.search(rx, text or "", re.I):
            return name
    return None


def classify(name: str | None, cvx=None) -> list[str]:
    """Groups of a dose: from its CVX code, else from its name."""
    g = groups_for_cvx(cvx)
    if g:
        return g
    r = recognize(name)
    return r["groups"] if r else ["other"]


def catalog() -> list[dict]:
    """Choices for the vaccine picker: one per brand / common product."""
    seen, out = set(), []
    for _rx, groups, name, mfr, cvx in _A:
        if name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "groups": list(groups), "manufacturer": mfr, "cvx": cvx})
    return out


def group_list(schedule: str | None = None) -> list[dict]:
    rules = vs.get(schedule)["rules"]
    return [{"id": k, "label": v[0], "rule": (rules.get(k) or {}).get("text")} for k, v in GROUPS.items()]


def _season_start(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def _add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 February
        return d.replace(year=d.year + n, day=28)


def age_on(dob: str | None, on: str) -> int | None:
    """Whole years old on a date, or None without a (valid) date of birth."""
    try:
        b, d = date.fromisoformat(dob or ""), date.fromisoformat(on)
    except ValueError:
        return None
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def _at_ages(rule: dict, last: date, dob: str | None) -> date:
    """Next booster under a fixed-ages rule (France: 25, 45, 65, then every 10
    years): the next of those birthdays at least 5 years after the last dose,
    but no more than 20 years after it (the gap between the fixed ages), and
    every `years` years past the last fixed age. Without a date of birth:
    `years` after the last dose."""
    every = rule.get("years") or 10
    ages = rule.get("ages") or []
    try:
        b = date.fromisoformat(dob or "")
    except ValueError:
        return _add_years(last, every)
    if not ages or last >= _add_years(b, ages[-1]) - timedelta(days=5 * 365):
        start = _add_years(b, ages[-1]) if ages else last
        when = start
        while when < _add_years(last, 5):
            when = _add_years(when, every)
        return min(when, _add_years(last, every)) if last >= start else when
    soon = _add_years(last, 5)
    when = next((_add_years(b, a) for a in ages if _add_years(b, a) >= soon), _add_years(b, ages[-1]))
    return min(when, _add_years(last, 20))


def next_due(group: str, doses: list[dict], schedule: str | None = None, dob: str | None = None) -> tuple[str | None, str]:
    """(next due date or None, how it was decided) for one group's doses,
    oldest first, under a recommendation schedule (default US CDC). How:
    card | rule | complete | none."""
    dated = [d for d in doses if d.get("date")]
    if not dated:
        return None, "none"
    last = dated[-1]
    if last.get("next_due") and last["next_due"] > last["date"]:
        return last["next_due"], "card"
    if last.get("series_complete"):
        return None, "complete"
    sch = vs.get(schedule)
    rule = sch["rules"].get(group)
    if rule and sch["id"] != "card":
        rule = CODE_RULES.get(norm_cvx(last.get("cvx")) or "") or rule
    if not rule or rule["kind"] == "none":
        return None, "none"
    ld = date.fromisoformat(last["date"])
    kind = rule["kind"]
    if kind == "seasonal":
        return date(_season_start(ld) + 1, sch.get("season_month") or 9, 1).isoformat(), "rule"
    if kind == "years":
        return _add_years(ld, rule["years"]).isoformat(), "rule"
    if kind == "ages":
        return _at_ages(rule, ld, dob).isoformat(), "rule"
    if kind == "once":
        return None, "complete"
    n, gaps = rule["doses"], rule.get("gaps") or []
    if len(dated) >= n:
        return None, "complete"
    gap = gaps[min(len(dated) - 1, len(gaps) - 1)] if gaps else None
    return ((ld + timedelta(days=gap)).isoformat(), "rule") if gap else (None, "none")


def status(due: str | None, how: str, today: str) -> str:
    """overdue | due_soon | scheduled | complete | recorded."""
    if due:
        if due < today:
            return "overdue"
        if due <= (date.fromisoformat(today) + timedelta(days=30)).isoformat():
            return "due_soon"
        return "scheduled"
    return "complete" if how == "complete" else "recorded"


def summarize(doses: list[dict], today: str, schedule: str | None = None, dob: str | None = None) -> list[dict]:
    """Per group: dose count, last dose, next due and status. doses need
    date, groups, next_due, series_complete, cvx."""
    rules = vs.get(schedule)["rules"]
    by: dict[str, list[dict]] = {}
    for d in doses:
        for g in d.get("groups") or ["other"]:
            by.setdefault(g, []).append(d)
    out = []
    order = list(GROUPS)
    for g, ds in sorted(by.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99):
        ds = sorted(ds, key=lambda d: d.get("date") or "")
        due, how = next_due(g, ds, schedule, dob)
        last = next((d for d in reversed(ds) if d.get("date")), None)
        out.append({"id": g, "label": GROUPS.get(g, (g,))[0], "rule": (rules.get(g) or {}).get("text"), "doses": len(ds), "last_date": last.get("date") if last else None,
                    "last_vaccine": last.get("vaccine") if last else None, "next_due": due, "how": how, "status": status(due, how, today)})
    return out


def recommended(doses: list[dict], today: str, schedule: str | None = None, dob: str | None = None) -> list[dict]:
    """Vaccines the schedule recommends at this age with nothing on record.
    Needs a date of birth. Shown as suggestions, never counted as due: a
    missing record isn't a missing vaccination."""
    age = age_on(dob, today)
    if age is None:
        return []
    have = {g for d in doses for g in (d.get("groups") or [])}
    out = []
    for g, r in vs.get(schedule)["rules"].items():
        lo, hi = r.get("from"), r.get("to")
        if lo is None or g in have or age < lo or (hi is not None and age > hi):
            continue
        out.append({"id": g, "label": GROUPS.get(g, (g,))[0], "rule": r.get("text"), "doses": 0, "last_date": None, "last_vaccine": None,
                    "next_due": None, "how": "schedule", "status": "suggested"})
    order = list(GROUPS)
    return sorted(out, key=lambda x: order.index(x["id"]) if x["id"] in order else 99)
