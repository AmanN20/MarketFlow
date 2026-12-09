"""Config-driven name and address standardisation for the hygiene station."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Mapping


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
    match = re.search(rf"(?:^|\s)(?:{pattern})\s*([A-Z0-9][A-Z0-9-]*)\b", address, flags=re.IGNORECASE)
    if not match:
        return address, None
    matched_designator = address[match.start():match.end()].strip().split()[0]
    canonical = next((str(value).strip() for key, value in unit_designators.items() if str(key).lower() == matched_designator.lower()), matched_designator.upper())
    unit = f"{canonical} {match.group(1).upper()}"
    return (address[:match.start()] + address[match.end():]).strip(), unit


def standardize_record(record: Mapping[str, object], rules: Mapping[str, object]) -> HygieneResult:
    """Return standardized fields while preserving the exact input snapshot."""
    original = dict(record)
    result = dict(record)
    prefixes = rules.get("prefixes", {})
    suffixes = rules.get("suffixes", {})
    for field in ("first_name", "last_name"):
        if _text(result.get(field)):
            result[field] = _name_case(_text(result[field]), prefixes, suffixes)
    for field in ("city",):
        if _text(result.get(field)):
            result[field] = _name_case(_text(result[field]), {}, {})
    if _text(result.get("state")):
        result["state"] = _text(result["state"]).upper()

    combined_fields = rules.get("combined_address_fields", ["address"])
    if not _text(result.get("address_1")):
        for field in combined_fields:
            if _text(result.get(field)):
                result["address_1"] = result[field]
                break
    address = _text(result.get("address_1"))
    address = _replace_words(address.upper(), rules.get("directionals", {}))
    address = _replace_words(address, rules.get("street_abbreviations", {}))
    address = _replace_words(address, rules.get("unit_abbreviations", {}))
    address, parsed_unit = _split_unit(address, rules.get("unit_designators", {}))
    if address:
        result["address_1"] = address
    if parsed_unit and not _text(result.get("address_2")):
        result["address_2"] = parsed_unit
    if _text(result.get("address_2")):
        result["address_2"] = _replace_words(_text(result["address_2"]).upper(), rules.get("unit_abbreviations", {}))

    changed = tuple(field for field in result if result.get(field) != original.get(field))
    return HygieneResult(original_record=original, standardized_record=result, changed_fields=changed)


def standardize_records(records: list[Mapping[str, object]], rules: Mapping[str, object]) -> list[HygieneResult]:
    return [standardize_record(record, rules) for record in records]
