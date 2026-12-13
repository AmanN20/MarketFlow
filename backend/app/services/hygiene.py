"""Config-driven name and address standardisation for the hygiene station."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import usaddress
from normalizer_usps.normalizer import load_abbreviation_dict, street_type_abbreviations

from app.services.state_codes import normalize_state


# Common US postal forms apply to every ruleset. Ruleset maps remain optional
# overrides for partner-specific spellings, rather than required setup.
DEFAULT_PREFIXES = {"MR": "Mr.", "MRS": "Mrs.", "MS": "Ms.", "DR": "Dr.", "PROF": "Prof."}
DEFAULT_SUFFIXES = {"JR": "Jr.", "SR": "Sr.", "II": "II", "III": "III", "IV": "IV"}
DEFAULT_DIRECTIONALS = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}
DEFAULT_STREET_ABBREVIATIONS = street_type_abbreviations
DEFAULT_UNIT_ABBREVIATIONS = load_abbreviation_dict("secondary_address_abbreviations.json")
DEFAULT_UNIT_DESIGNATORS = {**DEFAULT_UNIT_ABBREVIATIONS, "#": "APT"}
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


def _format_address(line: str, directions: dict, suffixes: dict, units: dict) -> tuple[str, str]:
    street, unit = [], []
    previous_label = None
    for token, label in usaddress.parse(line):
        value = token.strip(",;").upper()
        key = value.rstrip(".")
        if value == "#" and previous_label in {"OccupancyType", "SubaddressType"}:
            continue
        if label in {"OccupancyType", "SubaddressType"} or value == "#":
            unit.append(units.get(key, value))
        elif label in {"OccupancyIdentifier", "SubaddressIdentifier"}:
            unit.append(value)
        elif label in {"StreetNamePreDirectional", "StreetNamePostDirectional"}:
            street.append(directions.get(key, value))
        elif label in {"StreetNamePreType", "StreetNamePostType"}:
            street.append(suffixes.get(key, value))
        else:
            street.append(value)
        previous_label = label
    return " ".join(street), " ".join(unit)


def _formatting_rules(rules):
    prefixes = _replacements(rules, "prefixes", DEFAULT_PREFIXES)
    suffixes = _replacements(rules, "suffixes", DEFAULT_SUFFIXES)
    directions = _replacements(rules, "directionals", DEFAULT_DIRECTIONALS)
    suffixes_map = _replacements(rules, "street_abbreviations", DEFAULT_STREET_ABBREVIATIONS)
    units = _replacements(rules, "unit_abbreviations", DEFAULT_UNIT_DESIGNATORS)
    units = _replacements(rules, "unit_designators", units)
    return prefixes, suffixes, directions, suffixes_map, units


def _standardize_record(record, rules, formatting) -> HygieneResult:
    original = dict(record)
    result = dict(record)
    prefixes, suffixes, directions, suffixes_map, units = formatting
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
    street, parsed_unit = _format_address(address, directions, suffixes_map, units)
    second = _text(result.get("address_2"))
    if second:
        parts = _format_address(second, directions, suffixes_map, units)
        second = " ".join(part for part in parts if part) or second.upper()
    if street:
        # Keep both designations when a partner supplies distinct unit lines.
        result["address_1"] = f"{street} {parsed_unit}" if second and parsed_unit and second != parsed_unit else street
    elif address:
        result["address_1"] = address.upper()
    if second or (street and parsed_unit):
        result["address_2"] = second or parsed_unit

    changed = tuple(field for field in result if result.get(field) != original.get(field))
    return HygieneResult(original_record=original, standardized_record=result, changed_fields=changed)


def standardize_record(record: Mapping[str, object], rules: Mapping[str, object]) -> HygieneResult:
    return _standardize_record(record, rules, _formatting_rules(rules))


def standardize_records(records: list[Mapping[str, object]], rules: Mapping[str, object]) -> list[HygieneResult]:
    formatting = _formatting_rules(rules)
    return [_standardize_record(record, rules, formatting) for record in records]
