"""Dental procedure codes (CDT, the D0000-D9999 codes US dental offices bill
with), teeth and restoration types for DentalVault.

The names below are short plain-language labels written for MedVault, not the
ADA's official descriptors. A code that is not listed still works: its range
says what category it is, and whatever description the office printed is kept.
"""
from __future__ import annotations

import re

# Category of each code range (first match wins).
CATEGORIES = [
    (0, 999, "diagnostic", "Exams and X-rays"),
    (1000, 1999, "preventive", "Cleanings and prevention"),
    (2000, 2999, "restorative", "Fillings and crowns"),
    (3000, 3999, "endodontic", "Root canals"),
    (4000, 4999, "periodontic", "Gum treatment"),
    (5000, 5899, "prosthodontic", "Dentures and partials"),
    (5900, 5999, "maxillofacial", "Maxillofacial prosthetics"),
    (6000, 6199, "implant", "Implants"),
    (6200, 6999, "bridge", "Bridges"),
    (7000, 7999, "surgery", "Extractions and oral surgery"),
    (8000, 8999, "orthodontic", "Orthodontics"),
    (9000, 9999, "other", "Other services"),
]

# code -> (label, restoration type or None, material or None)
CODES: dict[str, tuple[str, str | None, str | None]] = {
    "D0120": ("Periodic exam", None, None),
    "D0140": ("Limited (problem-focused) exam", None, None),
    "D0150": ("Comprehensive exam", None, None),
    "D0180": ("Comprehensive periodontal exam", None, None),
    "D0210": ("Full mouth X-rays", None, None),
    "D0220": ("Periapical X-ray, first image", None, None),
    "D0230": ("Periapical X-ray, each additional", None, None),
    "D0272": ("Bitewing X-rays, two images", None, None),
    "D0274": ("Bitewing X-rays, four images", None, None),
    "D0330": ("Panoramic X-ray", None, None),
    "D0364": ("Cone beam CT, partial", None, None),
    "D0367": ("Cone beam CT, both jaws", None, None),
    "D1110": ("Adult cleaning", None, None),
    "D1120": ("Child cleaning", None, None),
    "D1206": ("Fluoride varnish", None, None),
    "D1208": ("Fluoride treatment", None, None),
    "D1351": ("Sealant", "sealant", "resin"),
    "D1354": ("Caries-arresting medicament", None, None),
    "D2140": ("Silver (amalgam) filling, 1 surface", "filling", "amalgam"),
    "D2150": ("Silver (amalgam) filling, 2 surfaces", "filling", "amalgam"),
    "D2160": ("Silver (amalgam) filling, 3 surfaces", "filling", "amalgam"),
    "D2161": ("Silver (amalgam) filling, 4+ surfaces", "filling", "amalgam"),
    "D2330": ("White (composite) filling, front tooth, 1 surface", "filling", "composite"),
    "D2331": ("White (composite) filling, front tooth, 2 surfaces", "filling", "composite"),
    "D2332": ("White (composite) filling, front tooth, 3 surfaces", "filling", "composite"),
    "D2335": ("White (composite) filling, front tooth, 4+ surfaces", "filling", "composite"),
    "D2391": ("White (composite) filling, back tooth, 1 surface", "filling", "composite"),
    "D2392": ("White (composite) filling, back tooth, 2 surfaces", "filling", "composite"),
    "D2393": ("White (composite) filling, back tooth, 3 surfaces", "filling", "composite"),
    "D2394": ("White (composite) filling, back tooth, 4+ surfaces", "filling", "composite"),
    "D2510": ("Metal inlay, 1 surface", "inlay_onlay", "gold"),
    "D2610": ("Porcelain inlay, 1 surface", "inlay_onlay", "porcelain"),
    "D2642": ("Porcelain onlay, 2 surfaces", "inlay_onlay", "porcelain"),
    "D2740": ("Crown, porcelain/ceramic", "crown", "porcelain"),
    "D2750": ("Crown, porcelain fused to high noble metal", "crown", "pfm"),
    "D2751": ("Crown, porcelain fused to base metal", "crown", "pfm"),
    "D2752": ("Crown, porcelain fused to noble metal", "crown", "pfm"),
    "D2790": ("Crown, full cast high noble metal (gold)", "crown", "gold"),
    "D2791": ("Crown, full cast base metal", "crown", "metal"),
    "D2792": ("Crown, full cast noble metal", "crown", "metal"),
    "D2794": ("Crown, titanium", "crown", "metal"),
    "D2799": ("Temporary crown", "crown", "temporary"),
    "D2920": ("Re-cement crown", None, None),
    "D2930": ("Prefabricated stainless steel crown, baby tooth", "crown", "stainless_steel"),
    "D2931": ("Prefabricated stainless steel crown, permanent tooth", "crown", "stainless_steel"),
    "D2940": ("Protective (sedative) filling", "filling", "temporary"),
    "D2950": ("Core buildup", "post_core", None),
    "D2952": ("Post and core, cast", "post_core", "metal"),
    "D2954": ("Post and core, prefabricated", "post_core", None),
    "D2960": ("Veneer, resin (chairside)", "veneer", "composite"),
    "D2961": ("Veneer, resin (lab)", "veneer", "composite"),
    "D2962": ("Veneer, porcelain", "veneer", "porcelain"),
    "D3110": ("Pulp cap, direct", None, None),
    "D3220": ("Pulpotomy", None, None),
    "D3310": ("Root canal, front tooth", "root_canal", None),
    "D3320": ("Root canal, premolar", "root_canal", None),
    "D3330": ("Root canal, molar", "root_canal", None),
    "D3346": ("Root canal retreatment, front tooth", "root_canal", None),
    "D3347": ("Root canal retreatment, premolar", "root_canal", None),
    "D3348": ("Root canal retreatment, molar", "root_canal", None),
    "D3410": ("Apicoectomy, front tooth", None, None),
    "D4341": ("Deep cleaning (scaling and root planing), 4+ teeth per quadrant", None, None),
    "D4342": ("Deep cleaning (scaling and root planing), 1-3 teeth per quadrant", None, None),
    "D4355": ("Full mouth debridement", None, None),
    "D4910": ("Periodontal maintenance", None, None),
    "D5110": ("Complete denture, upper", "denture", None),
    "D5120": ("Complete denture, lower", "denture", None),
    "D5213": ("Partial denture, upper, metal frame", "denture", None),
    "D5214": ("Partial denture, lower, metal frame", "denture", None),
    "D6010": ("Implant placement", "implant", "titanium"),
    "D6056": ("Implant abutment, prefabricated", "implant", None),
    "D6057": ("Implant abutment, custom", "implant", None),
    "D6058": ("Implant crown, porcelain/ceramic", "implant", "porcelain"),
    "D6065": ("Implant crown, porcelain/ceramic", "implant", "porcelain"),
    "D6066": ("Implant crown, porcelain fused to metal", "implant", "pfm"),
    "D6240": ("Bridge pontic (false tooth), porcelain fused to high noble metal", "bridge", "pfm"),
    "D6245": ("Bridge pontic (false tooth), porcelain/ceramic", "bridge", "porcelain"),
    "D6740": ("Bridge crown (abutment), porcelain/ceramic", "bridge", "porcelain"),
    "D6750": ("Bridge crown (abutment), porcelain fused to high noble metal", "bridge", "pfm"),
    "D7140": ("Extraction, erupted tooth", "extraction", None),
    "D7210": ("Surgical extraction", "extraction", None),
    "D7220": ("Wisdom tooth removal, soft tissue", "extraction", None),
    "D7230": ("Wisdom tooth removal, partly bony", "extraction", None),
    "D7240": ("Wisdom tooth removal, fully bony", "extraction", None),
    "D7953": ("Bone graft for ridge preservation", None, None),
    "D8080": ("Comprehensive orthodontic treatment, adolescent", None, None),
    "D8090": ("Comprehensive orthodontic treatment, adult", None, None),
    "D8680": ("Orthodontic retainer", None, None),
    "D9110": ("Emergency treatment of dental pain", None, None),
    "D9215": ("Local anesthesia", None, None),
    "D9230": ("Nitrous oxide", None, None),
    "D9310": ("Consultation", None, None),
    "D9944": ("Night guard, hard", None, None),
    "D9945": ("Night guard, soft", None, None),
    "D9972": ("Teeth whitening, in office", None, None),
}

# Code ranges for codes not listed above that still place something on a tooth.
_RANGE_TYPES = [
    (2140, 2161, "filling", "amalgam"),
    (2330, 2394, "filling", "composite"),
    (2410, 2430, "filling", "gold"),
    (2510, 2664, "inlay_onlay", None),
    (2710, 2799, "crown", None),
    (2930, 2934, "crown", "stainless_steel"),
    (2950, 2957, "post_core", None),
    (2960, 2962, "veneer", None),
    (3310, 3348, "root_canal", None),
    (5110, 5226, "denture", None),
    (6010, 6199, "implant", None),
    (6205, 6254, "bridge", None),
    (6545, 6794, "bridge", None),
    (7111, 7250, "extraction", None),
]

RESTORATION_TYPES = {
    "filling": "Filling",
    "crown": "Crown",
    "root_canal": "Root canal",
    "bridge": "Bridge",
    "implant": "Implant",
    "veneer": "Veneer",
    "inlay_onlay": "Inlay / onlay",
    "post_core": "Post / core buildup",
    "sealant": "Sealant",
    "extraction": "Extraction (missing tooth)",
    "denture": "Denture / partial",
    "other": "Other",
}

MATERIALS = {
    "composite": "Composite (white)",
    "amalgam": "Amalgam (silver)",
    "porcelain": "Porcelain / ceramic",
    "zirconia": "Zirconia",
    "pfm": "Porcelain fused to metal",
    "gold": "Gold",
    "metal": "Metal",
    "stainless_steel": "Stainless steel",
    "glass_ionomer": "Glass ionomer",
    "resin": "Resin",
    "titanium": "Titanium",
    "temporary": "Temporary",
    "other": "Other",
}

SPECIALTIES = {
    "general": "General dentist",
    "hygienist": "Hygienist",
    "orthodontist": "Orthodontist",
    "periodontist": "Periodontist",
    "endodontist": "Endodontist",
    "oral_surgeon": "Oral surgeon",
    "pediatric": "Pediatric dentist",
    "prosthodontist": "Prosthodontist",
    "other": "Other",
}

VISIT_TYPES = {
    "checkup": "Checkup and cleaning",
    "exam": "Exam",
    "treatment": "Treatment",
    "emergency": "Emergency",
    "consult": "Consultation",
    "follow_up": "Follow-up",
    "ortho": "Orthodontic adjustment",
    "other": "Other",
}

PROCEDURE_STATUS = {"completed": "Done", "planned": "Planned", "declined": "Declined"}
RESTORATION_STATUS = {"current": "In place", "replaced": "Replaced", "failed": "Failed", "removed": "Removed"}

CODE_RE = re.compile(r"\b(D\d{4})\b")
SURFACES_RE = re.compile(r"^[MODBLFI]{1,5}$")
# Universal numbering: permanent teeth 1-32, baby teeth A-T.
TEETH = [str(i) for i in range(1, 33)] + [chr(c) for c in range(ord("A"), ord("T") + 1)]


def norm_code(code: str | None) -> str | None:
    if not code:
        return None
    s = re.sub(r"\s+", "", str(code)).upper()
    if re.fullmatch(r"\d{4}", s):  # some exports drop the D
        s = "D" + s
    if re.fullmatch(r"D\d{4}", s):
        return s
    return None


def category(code: str | None) -> str | None:
    c = norm_code(code)
    if not c:
        return None
    n = int(c[1:])
    for lo, hi, key, _label in CATEGORIES:
        if lo <= n <= hi:
            return key
    return None


def describe(code: str | None) -> str | None:
    c = norm_code(code)
    return CODES[c][0] if c in CODES else None


def restoration_for(code: str | None) -> tuple[str | None, str | None]:
    """(restoration type, material) a procedure code leaves on a tooth."""
    c = norm_code(code)
    if not c:
        return None, None
    if c in CODES:
        return CODES[c][1], CODES[c][2]
    n = int(c[1:])
    for lo, hi, kind, mat in _RANGE_TYPES:
        if lo <= n <= hi:
            return kind, mat
    return None, None


def norm_tooth(t) -> str | None:
    if t is None:
        return None
    s = str(t).strip().upper().lstrip("#").strip()
    s = re.sub(r"^(TOOTH|TH)\s*#?\s*", "", s)
    if s.isdigit():
        s = str(int(s))
    return s if s in TEETH else None


def norm_surfaces(s) -> str | None:
    if not s:
        return None
    v = re.sub(r"[^A-Za-z]", "", str(s)).upper()
    if not v or not SURFACES_RE.fullmatch(v):
        return None
    # keep the conventional order, no repeats
    return "".join(ch for ch in "MODBLFI" if ch in v)


def catalog() -> list[dict]:
    out = []
    for code, (label, kind, mat) in sorted(CODES.items()):
        out.append({"code": code, "label": label, "category": category(code), "restoration": kind, "material": mat})
    return out
