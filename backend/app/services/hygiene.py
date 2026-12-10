"""Config-driven name and address standardisation for the hygiene station."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Mapping

from app.services.state_codes import normalize_state


# Common US postal forms apply to every ruleset. Ruleset maps remain optional
# overrides for partner-specific spellings, rather than required setup.
DEFAULT_PREFIXES = {"MR": "Mr.", "MRS": "Mrs.", "MS": "Ms.", "DR": "Dr.", "PROF": "Prof."}
DEFAULT_SUFFIXES = {"JR": "Jr.", "SR": "Sr.", "II": "II", "III": "III", "IV": "IV"}
DEFAULT_DIRECTIONALS = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}
DEFAULT_STREET_ABBREVIATIONS = {
    "STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD",
    "DRIVE": "DR", "LANE": "LN", "COURT": "CT", "CIRCLE": "CIR",
    "PLACE": "PL", "PARKWAY": "PKWY", "TERRACE": "TER", "HIGHWAY": "HWY",
    "TRAIL": "TRL", "WAY": "WAY",
}
DEFAULT_UNIT_ABBREVIATIONS = {"APARTMENT": "APT", "SUITE": "STE", "BUILDING": "BLDG", "FLOOR": "FL"}
DEFAULT_UNIT_DESIGNATORS = {
    "APARTMENT": "APT", "APT": "APT", "SUITE": "STE", "STE": "STE",
    "UNIT": "UNIT", "BUILDING": "BLDG", "BLDG": "BLDG", "FLOOR": "FL", "FL": "FL", "#": "APT",
}
DEFAULT_COMBINED_ADDRESS_FIELDS = ("address", "full_address", "street_address", "mailing_address")


def _replacements(rules: Mapping[str, object], key: str, defaults: Mapping[str, str]) -> dict[str, str]:
    configured = rules.get(key) or {}
    return {**defaults, **{str(source).upper(): str(target) for source, target in configured.items()}}


@dataclass(frozen=True)
class HygieneResult:
    original_record: dict
    standardized_record: dict
    changed_fields: tuple[str, ...]


def _text(value: object) -> str:
    return " ".join(str(value or "").strip().split())


def _replace_words(value: str, replacements: Mapping[str, str]) -> str:
    result = value
    for source, target in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        result = re.sub(rf"(?<!\w){re.escape(source.strip())}(?!\w)", str(target).strip(), result, flags=re.IGNORECASE)
    return result


def _name_case(value: str, prefixes: Mapping[str, str], suffixes: Mapping[str, str]) -> str:
    words = []
    for word in value.split():
        lowered = word.lower()
        if lowered in {key.lower() for key in prefixes}:
            replacement = next(target for key, target in prefixes.items() if key.lower() == lowered)
            words.append(str(replacement).strip())
        elif lowered in {key.lower() for key in suffixes}:
            replacement = next(target for key, target in suffixes.items() if key.lower() == lowered)
            words.append(str(replacement).strip())
        else:
            words.append(word[:1].upper() + word[1:].lower() if word else word)
    return " ".join(words)


def _split_unit(address: str, unit_designators: Mapping[str, str]) -> tuple[str, str | None]:
    if not unit_designators:
        return address, None
    designators = sorted((str(key).strip() for key in unit_designators), key=len, reverse=True)
    pattern = "|".join(re.escape(item) for item in designators if item)
    match = re.search(rf"(?:^|\s)(?P<designator>{pattern})(?=\s|\d)\s*(?P<unit>[A-Z0-9][A-Z0-9-]*)\b", address, flags=re.IGNORECASE)
    if not match:
        return address, None
    matched_designator = match.group("designator")
    canonical = next((str(value).strip() for key, value in unit_designators.items() if str(key).lower() == matched_designator.lower()), matched_designator.upper())
    unit = f"{canonical} {match.group('unit').upper()}"
    return (address[:match.start()] + address[match.end():]).strip(), unit


def standardize_record(record: Mapping[str, object], rules: Mapping[str, object]) -> HygieneResult:
    """Return standardized fields while preserving the exact input snapshot."""
    original = dict(record)
    result = dict(record)
    prefixes = _replacements(rules, "prefixes", DEFAULT_PREFIXES)
    suffixes = _replacements(rules, "suffixes", DEFAULT_SUFFIXES)
    for field in ("first_name", "last_name"):
        if _text(result.get(field)):
            result[field] = _name_case(_text(result[field]), prefixes, suffixes)
    for field in ("city",):
        if _text(result.get(field)):
            result[field] = _name_case(_text(result[field]), {}, {})
    if _text(result.get("state")):
        result["state"] = normalize_state(result["state"])

    combined_fields = list(dict.fromkeys([*DEFAULT_COMBINED_ADDRESS_FIELDS, *(rules.get("combined_address_fields") or [])]))
    if not _text(result.get("address_1")):
        for field in combined_fields:
            if _text(result.get(field)):
                result["address_1"] = result[field]
                break
    address = _text(result.get("address_1"))
    address = _replace_words(address.upper(), _replacements(rules, "directionals", DEFAULT_DIRECTIONALS))
    address = _replace_words(address, _replacements(rules, "street_abbreviations", DEFAULT_STREET_ABBREVIATIONS))
    unit_abbreviations = _replacements(rules, "unit_abbreviations", DEFAULT_UNIT_ABBREVIATIONS)
    address = _replace_words(address, unit_abbreviations)
    address, parsed_unit = _split_unit(address, _replacements(rules, "unit_designators", DEFAULT_UNIT_DESIGNATORS))
    if address:
        result["address_1"] = address
    if parsed_unit and not _text(result.get("address_2")):
        result["address_2"] = parsed_unit
    if _text(result.get("address_2")):
        result["address_2"] = _replace_words(_text(result["address_2"]).upper(), unit_abbreviations)

    changed = tuple(field for field in result if result.get(field) != original.get(field))
    return HygieneResult(original_record=original, standardized_record=result, changed_fields=changed)


def standardize_records(records: list[Mapping[str, object]], rules: Mapping[str, object]) -> list[HygieneResult]:
    return [standardize_record(record, rules) for record in records]
