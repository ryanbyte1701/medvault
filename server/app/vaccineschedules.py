"""VacTrack's recommendation schedules: which government's adult vaccine
recommendations drive the reminders. Chosen per patient, with a default for
the whole vault (Settings, admin only); the default default is the US CDC
schedule, which is what VacTrack used before there was a choice.

There is no single EU schedule. Each member state sets its own, and the ECDC
only compares them (ECDC Vaccine Scheduler). So the EU choices are Germany
(STIKO) and France (Calendrier des vaccinations), plus a "Europe, general"
option for every other country: the common ground of those schedules (the ages
most of them share), for people whose country isn't listed. The UK is listed
too because it is often grouped with Europe and differs a lot (no 10-yearly
tetanus boosters).

Only adult, routine, general-population recommendations are modelled (no
pregnancy, occupation, travel or risk-group rules). Childhood schedules depend
on exact age in months and differ by country in many ways, so for childhood
vaccines only dates from the card are used, under every schedule.

The data was checked in December 2026. Recommendations change every year,
and the screen always says a doctor or pharmacist decides; a "next due" date
written on the card wins over every rule here.

Rule (one per vaccine group, a plain dict so the preview can use it as JSON):
  kind     seasonal  once each season, from season_month (1st of the month)
           years     every `years` years after the last dose
           ages      at fixed ages (`ages`), then every `years` years
           series    `doses` doses, `gaps` days before each next dose
           once      a single dose; complete once it is recorded
           none      nothing routine after the primary series
  from/to  ages (years) the routine recommendation covers; a group with
           `from` that has nothing on record is listed as "recommended for
           this age" (never counted as due: we don't know what wasn't written
           down). Rules for doses already recorded apply at any age.
  text     what the screen shows.
"""
from __future__ import annotations

DEFAULT = "us_cdc"
CONFIG_KEY = "vaccine_schedule"

# Finishing a series that was started follows the product's label, so these
# are the same everywhere (and a specific product can change them, below).
_SERIES = {
    "hepa": {"kind": "series", "doses": 2, "gaps": [180], "text": "2 doses, 6 months apart"},
    "hepb": {"kind": "series", "doses": 3, "gaps": [28, 140], "text": "Usually 3 doses (Heplisav-B: 2)"},
    "mpox": {"kind": "series", "doses": 2, "gaps": [28], "text": "2 doses, 4 weeks apart"},
}
# A specific product changes the rule (Heplisav-B is two doses; Zostavax was
# one; Twinrix's adult schedule is 0, 1 and 6 months).
CODE_RULES: dict[str, dict] = {
    "189": {"kind": "series", "doses": 2, "gaps": [28]},
    "121": {"kind": "series", "doses": 1, "gaps": []},
    "206": {"kind": "series", "doses": 2, "gaps": [28]},
    "104": {"kind": "series", "doses": 3, "gaps": [28, 150]},
}


def _zoster(age: int, to: int | None = None, extra: str = "") -> dict:
    r = {"kind": "series", "doses": 2, "gaps": [60], "from": age, "text": f"Shingrix, 2 doses 2 to 6 months apart, from age {age}{extra}"}
    if to:
        r["to"] = to
    return r


SCHEDULES: dict[str, dict] = {
    "us_cdc": {
        "label": "United States (CDC)",
        "short": "US CDC",
        "season_month": 9,
        "note": "CDC adult schedule. After a court stay in March 2026, the adult schedule in force is the January 2025 one plus ACIP's April 2025 RSV change.",
        "sources": [
            {"title": "CDC: Adult Immunization Schedule by Age", "url": "https://www.cdc.gov/vaccines/hcp/imz-schedules/adult-age.html"},
            {"title": "Congressional Research Service IN12684: Changes to CDC Vaccine Recommendations in 2025 and 2026",
             "url": "https://www.congress.gov/crs_external_products/IN/PDF/IN12684/IN12684.2.pdf"},
        ],
        "rules": {
            "flu": {"kind": "seasonal", "from": 18, "text": "Every fall, everyone 6 months and older"},
            "covid": {"kind": "seasonal", "from": 18, "text": "Each season (65 and older: 2 doses 6 months apart); recommendations changed in 2025, ask your doctor"},
            "tetanus": {"kind": "years", "years": 10, "from": 18, "text": "Td or Tdap booster every 10 years"},
            "zoster": _zoster(50),
            "pneumo": {"kind": "once", "from": 50, "text": "One dose of PCV20 or PCV21 from age 50"},
            "rsv": {"kind": "once", "from": 75, "text": "One dose from age 75 (from 50 with some conditions)"},
            "hepb": {**_SERIES["hepb"], "from": 19, "to": 59, "text": "All adults 19 to 59: usually 3 doses (Heplisav-B: 2)"},
        },
    },
    "eu_general": {
        "label": "Europe, general (other EU countries)",
        "short": "Europe",
        "season_month": 10,
        "note": "There is no single EU schedule: each country sets its own (compare them in the ECDC Vaccine Scheduler). "
                "These are the ages most EU schedules share. Pick Germany or France if that is where you live.",
        "sources": [
            {"title": "ECDC Vaccine Scheduler (national schedules of EU/EEA countries)", "url": "https://vaccine-schedule.ecdc.europa.eu/"},
            {"title": "Council Recommendation 2009/1019/EU on seasonal influenza vaccination (65 and older)", "url": "https://eur-lex.europa.eu/eli/reco/2009/1019/oj"},
        ],
        "rules": {
            "flu": {"kind": "seasonal", "from": 65, "text": "Every autumn from age 65"},
            "covid": {"kind": "seasonal", "from": 65, "text": "Every autumn from age 65 in most EU countries"},
            "tetanus": {"kind": "years", "years": 10, "from": 18, "text": "Booster about every 10 years (some countries: fixed ages instead)"},
            "zoster": _zoster(65),
            "pneumo": {"kind": "once", "from": 65, "text": "One dose of a conjugate vaccine from age 65"},
            "rsv": {"kind": "once", "from": 75, "text": "One dose from age 75 where offered"},
        },
    },
    "de_stiko": {
        "label": "Germany (STIKO)",
        "short": "Germany",
        "season_month": 10,
        "note": "Standard vaccinations for adults from the STIKO recommendations 2026 (Epidemiologisches Bulletin 4/2026).",
        "sources": [
            {"title": "RKI: STIKO recommendations 2026, Epidemiologisches Bulletin 4/2026",
             "url": "https://www.rki.de/EN/Topics/Infectious-diseases/Immunisation/STIKO/STIKO-recommendations/stiko-recommendations-node.html"},
            {"title": "Deutsches Ärzteblatt: STIKO-Impfempfehlungen 2026 veröffentlicht",
             "url": "https://www.aerzteblatt.de/themen/impfen/stiko-impfempfehlungen-2026-veroeffentlicht-was-sich-im-impfalltag-aendert-490719d8-8889-4bd4-aaec-940f5c988771"},
        ],
        "rules": {
            "flu": {"kind": "seasonal", "from": 60, "text": "Every autumn from age 60"},
            "covid": {"kind": "seasonal", "from": 60, "text": "Every autumn from age 60"},
            "tetanus": {"kind": "years", "years": 10, "from": 18, "text": "Td booster every 10 years (once as Tdap)"},
            "zoster": _zoster(60),
            "pneumo": {"kind": "once", "from": 60, "text": "One dose of PCV20 from age 60"},
            "rsv": {"kind": "once", "from": 75, "text": "One dose from age 75 (from 60 with some conditions)"},
        },
    },
    "fr": {
        "label": "France (Calendrier des vaccinations)",
        "short": "France",
        "season_month": 10,
        "note": "Calendrier des vaccinations 2026 (Ministère de la Santé). Diphtheria-tetanus-polio-pertussis boosters are at fixed ages, not every 10 years.",
        "sources": [
            {"title": "Santé.fr: Le calendrier des vaccinations", "url": "https://www.sante.fr/le-calendrier-des-vaccinations"},
            {"title": "Inserm: Vaccinations recommandées adultes 2026", "url": "https://pro.inserm.fr/wp-content/uploads/2026/04/VACCINATIONS_RECOMMANDEES_ADULTES_2026.pdf"},
        ],
        "rules": {
            "flu": {"kind": "seasonal", "from": 65, "text": "Every autumn from age 65"},
            "covid": {"kind": "seasonal", "from": 65, "text": "Every autumn from age 65 (80 and older: also in spring)"},
            "tetanus": {"kind": "ages", "ages": [25, 45, 65], "years": 10, "from": 25, "text": "dTcaP booster at 25, 45 and 65, then every 10 years"},
            "zoster": _zoster(65),
            "pneumo": {"kind": "once", "from": 65, "text": "One dose of PCV20 or PCV21 from age 65"},
            "rsv": {"kind": "once", "from": 75, "text": "One dose from age 75 (from 65 with some conditions)"},
        },
    },
    "uk_nhs": {
        "label": "United Kingdom (NHS / UKHSA)",
        "short": "UK",
        "season_month": 10,
        "note": "UKHSA complete routine immunisation schedule (from 1 July 2026). COVID-19 eligibility is set by JCVI each season.",
        "sources": [
            {"title": "UKHSA: Complete routine immunisation schedule",
             "url": "https://www.gov.uk/government/publications/the-complete-routine-immunisation-schedule/complete-routine-immunisation-schedule-from-1-july-2026"},
            {"title": "NHS: NHS vaccinations and when to have them", "url": "https://www.nhs.uk/vaccinations/nhs-vaccinations-and-when-to-have-them/"},
        ],
        "rules": {
            "flu": {"kind": "seasonal", "from": 65, "text": "Every autumn from age 65"},
            "covid": {"kind": "seasonal", "from": 75, "text": "Every autumn from age 75 (JCVI decides each season)"},
            "tetanus": {"kind": "none", "text": "No routine adult boosters once 5 doses are on record"},
            "zoster": _zoster(65, 79, " (until 79)"),
            "pneumo": {"kind": "once", "from": 65, "text": "One dose at 65"},
            "rsv": {"kind": "once", "from": 75, "text": "One dose from age 75"},
        },
    },
    "card": {
        "label": "Card dates only (no schedule)",
        "short": "Card only",
        "season_month": 9,
        "note": "No reminders from a schedule: only next-due dates written on the card or typed in.",
        "sources": [],
        "rules": {},
    },
}
for _id, _s in SCHEDULES.items():
    _s["id"] = _id
    if _id != "card":
        for _g, _r in _SERIES.items():
            _s["rules"].setdefault(_g, _r)


def get(sid: str | None) -> dict:
    return SCHEDULES.get(sid or "") or SCHEDULES[DEFAULT]


def valid(sid) -> bool:
    return isinstance(sid, str) and sid in SCHEDULES


def public_list() -> list[dict]:
    return [{k: s[k] for k in ("id", "label", "short", "note", "sources", "season_month", "rules")} for s in SCHEDULES.values()]
