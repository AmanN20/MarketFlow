"""Readable, unique identifiers generated for campaigns."""

import re
import unicodedata


def campaign_codes(name: str, campaign_id: int) -> tuple[str, str]:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Z0-9]+", "_", ascii_name.upper()).strip("_")
    slug = (slug or "CAMPAIGN")[:44].rstrip("_")
    suffix = f"{slug}_{campaign_id}"
    return suffix, f"OFR_{suffix}"
