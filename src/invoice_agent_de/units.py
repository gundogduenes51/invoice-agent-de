"""Printed German units -> UN/ECE Recommendation 20 codes.

The model reads "Stk" from the page; turning it into a code is a lookup, so our
code does it. Only words that are really printed on invoices belong here. Codes
and unknown values pass through unchanged, invalid codes are not repaired.
"""

from __future__ import annotations

_WORDS = {
    "H87": ("stk", "stck", "stück", "stücke"),
    "HUR": ("std", "stunde", "stunden"),
    "DAY": ("tag", "tage"),
    "MON": ("monat", "monate"),
    "KGM": ("kg", "kilogramm"),
    "GRM": ("g", "gramm"),
    "MTR": ("m", "meter"),
    "KMT": ("km", "kilometer"),
    "MTK": ("m²", "m2", "qm", "quadratmeter"),
    "LTR": ("l", "liter"),
    "KWH": ("kwh",),
}
UNIT_CODES = {word: code for code, words in _WORDS.items() for word in words}


def to_unit_code(unit: str | None) -> str | None:
    if unit is None:
        return None
    return UNIT_CODES.get(unit.strip().rstrip(".").lower(), unit)
