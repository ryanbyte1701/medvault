"""Vitals ranges and labels (no app imports, so tools/build_demo.py can use it).

Adult resting ranges: blood pressure categories from the 2025 AHA/ACC
guideline (normal under 120/80, elevated 120-129/<80, stage 1 130-139 or
80-89, stage 2 140/90 and up, severe over 180 or over 120), SpO2 95% and up,
fever from 38.0 °C (100.4 °F), resting pulse 60-100.
"""
from __future__ import annotations

# Plausible ranges: wider than anything you would see in a living person at
# home, narrow enough to catch typos (a missing digit, °F typed as °C).
RANGE = {
    "systolic": (50, 300),
    "diastolic": (20, 200),
    "pulse": (20, 250),
    "spo2": (50, 100),
    "temp_c": (30.0, 45.0),
}
ARMS = {"left": "Left arm", "right": "Right arm", "wrist": "Wrist"}
POSITIONS = {"sitting": "Sitting", "standing": "Standing", "lying": "Lying down"}
TEMP_SITES = {"oral": "Mouth", "ear": "Ear", "forehead": "Forehead", "armpit": "Armpit", "rectal": "Rectal"}
TEXT = {"notes": 2000, "device": 120}

# Labels. Each has a tone the UI colors it by: ok, warn or err.
BP_CATEGORIES = {
    "low": ("Low", "warn"),
    "normal": ("Normal", "ok"),
    "elevated": ("Elevated", "warn"),
    "stage1": ("Stage 1 high", "warn"),
    "stage2": ("Stage 2 high", "err"),
    "severe": ("Severe", "err"),
}
SPO2_LEVELS = {"normal": ("Normal", "ok"), "low": ("Low", "warn"), "very_low": ("Very low", "err")}
TEMP_LEVELS = {"low": ("Low", "warn"), "normal": ("Normal", "ok"), "raised": ("Slightly raised", "warn"),
               "fever": ("Fever", "err"), "high_fever": ("High fever", "err")}
PULSE_LEVELS = {"low": ("Low", "warn"), "normal": ("Normal", "ok"), "high": ("High", "warn")}

RANGES_TEXT = {
    "bp": "Normal under 120/80 · Elevated 120-129 and under 80 · Stage 1 130-139 or 80-89 · Stage 2 140/90 and up · Severe over 180 or over 120 · Low under 90/60",
    "spo2": "Normal 95-100% · Low 90-94% · Very low under 90%",
    "temp": "Normal 35.0-37.4 °C (95.0-99.3 °F) · Fever from 38.0 °C (100.4 °F)",
    "pulse": "Normal resting 60-100 bpm",
}


def bp_category(sys_: int | None, dia: int | None) -> str | None:
    """2025 AHA/ACC adult categories; the higher of the two numbers decides."""
    if sys_ is None or dia is None:
        return None
    if sys_ > 180 or dia > 120:
        return "severe"
    if sys_ >= 140 or dia >= 90:
        return "stage2"
    if sys_ >= 130 or dia >= 80:
        return "stage1"
    if sys_ < 90 or dia < 60:
        return "low"
    if sys_ >= 120:
        return "elevated"
    return "normal"


def spo2_level(v: int | None) -> str | None:
    if v is None:
        return None
    return "normal" if v >= 95 else "low" if v >= 90 else "very_low"


def temp_level(c: float | None) -> str | None:
    if c is None:
        return None
    if c < 35.0:
        return "low"
    if c >= 39.5:
        return "high_fever"
    if c >= 38.0:
        return "fever"
    if c >= 37.5:
        return "raised"
    return "normal"


def pulse_level(v: int | None) -> str | None:
    if v is None:
        return None
    return "low" if v < 60 else "high" if v > 100 else "normal"


def c_to_f(c: float) -> float:
    return round(c * 9 / 5 + 32, 1)


def f_to_c(f: float) -> float:
    return round((f - 32) * 5 / 9, 2)


# Where a reading came from. Everything but "manual" arrives through
# POST /api/patients/{pid}/vitals/sync or a file import (vitalimport.py).
SOURCES = {
    "manual": "Entered by hand",
    "health_connect": "Health Connect",
    "healthkit": "Apple Health",
    "apple_health_export": "Apple Health export",
    "csv": "CSV file",
    "other": "Other app",
}


def info() -> dict:
    """Choices, labels and ranges for the UI (also built into the preview demo)."""
    return {
        "arms": ARMS, "positions": POSITIONS, "temp_sites": TEMP_SITES,
        "bp_categories": {k: {"label": v[0], "tone": v[1]} for k, v in BP_CATEGORIES.items()},
        "spo2_levels": {k: {"label": v[0], "tone": v[1]} for k, v in SPO2_LEVELS.items()},
        "temp_levels": {k: {"label": v[0], "tone": v[1]} for k, v in TEMP_LEVELS.items()},
        "pulse_levels": {k: {"label": v[0], "tone": v[1]} for k, v in PULSE_LEVELS.items()},
        "ranges": RANGES_TEXT,
        "limits": RANGE,
        "sources": SOURCES,
    }
