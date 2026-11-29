"""VIN normalization/validation, ported from openpu's src/core/vin.cpp."""

from __future__ import annotations


def normalize_vin(value: str) -> str:
    return "".join(ch.upper() for ch in value if not ch.isspace())


def is_valid_vin(vin: str) -> bool:
    if len(vin) != 17:
        return False
    if vin[0] != "V" or vin[1] not in ("F", "R") or vin[2] != "3":
        return False
    return all(("A" <= c <= "Z") or ("0" <= c <= "9") for c in vin[3:])
