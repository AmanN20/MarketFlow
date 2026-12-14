"""Published file acceptance and CSV parsing rules for Widget 1."""
import csv
import fnmatch
import io
import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.db.models import LayoutIntakePolicy, PartnerLayout


class IntakeSettings(BaseModel):
    filename_pattern: str = Field(min_length=1, max_length=240)
    delimiter: Literal[",", ";", "|", "\t"] = ","
    encoding: Literal["utf-8-sig", "utf-16", "cp1252", "ascii"] = "utf-8-sig"
    expected_columns: int = Field(ge=1, le=16384)
    max_size_mb: int = Field(ge=1, le=1024)


def resolve_layout(db, partner_id, pinned_id):
    if pinned_id:
        return db.query(PartnerLayout).filter_by(partner_id=partner_id, id=pinned_id).first()
    return db.query(PartnerLayout).filter_by(partner_id=partner_id, is_active=True).order_by(PartnerLayout.version.desc()).first()


def policy_for(db, layout):
    policy = db.get(LayoutIntakePolicy, layout.id) if layout else None
    return policy.settings if policy else None


def partner_filename_token(partner: PartnerLayout | object) -> str:
    """Convert the configured partner name into the filename token."""
    name = str(getattr(partner, "name", "") or getattr(partner, "code", ""))
    return re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")


def expected_prospect_filename(partner, received_date: date | str) -> str:
    received = date.fromisoformat(received_date) if isinstance(received_date, str) else received_date
    return f"{partner_filename_token(partner)}_PROSPECTS_{received:%Y%m%d}.{{csv,xlsx}}"


def prospect_filename_error(name: str, partner, received_date: date | str) -> str | None:
    """Require the partner's prospect filename and its actual received date."""
    expected = expected_prospect_filename(partner, received_date)
    token = partner_filename_token(partner)
    match = re.fullmatch(rf"{re.escape(token)}_PROSPECTS_(\d{{8}})\.(csv|xlsx)", name, re.IGNORECASE)
    if not match:
        return f"Filename must match {expected}. The date in the filename must be the received date."
    try:
        filename_date = datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return f"Filename must match {expected} with a valid calendar date."
    received = date.fromisoformat(received_date) if isinstance(received_date, str) else received_date
    if filename_date != received:
        return f"The filename date must match the received date ({received:%Y%m%d}). Expected {expected}."
    return None


def check_file(name, size, layout, settings, *, validate_filename: bool = True):
    if not size:
        raise ValueError("Uploaded file is empty.")
    if size > settings["max_size_mb"] * 1024 * 1024:
        raise ValueError(f'File exceeds the published maximum of {settings["max_size_mb"]} MB.')
    if validate_filename:
        pattern = settings["filename_pattern"]
        parts = pattern.split("YYYYMMDD")
        expression = r"(\d{8})".join(fnmatch.translate(part).removesuffix(r"\Z").removesuffix(r"\z") for part in parts)
        match = re.fullmatch(expression, name)
        try:
            if not match:
                raise ValueError
            for token in match.groups():
                datetime.strptime(token, "%Y%m%d")
        except ValueError:
            raise ValueError(f"Expected a filename matching {pattern}.") from None
    if not name.lower().endswith("." + layout.file_format.lower()):
        raise ValueError(f"The published layout expects a {layout.file_format} file.")


def check_width(actual, expected, row):
    if actual != expected:
        raise ValueError(f"Row {row} contains {actual} columns. The published layout expects {expected}.")


def read_csv(data, settings):
    try:
        stream = io.StringIO(data.decode(settings["encoding"]), newline="")
    except UnicodeError:
        raise ValueError(f'File cannot be decoded using {settings["encoding"]}.') from None
    reader = csv.reader(stream, delimiter=settings["delimiter"], strict=True)
    try:
        headers = next(reader, [])
        if any(not h.strip() or "\x00" in h for h in headers) or len(set(h.casefold() for h in headers)) != len(headers):
            raise ValueError("File headers must be readable, nonempty and unique.")
        rows = []
        for row in reader:
            if not row:
                continue
            check_width(len(row), len(headers), reader.line_num)
            rows.append(dict(zip(headers, row)))
    except csv.Error as exc:
        raise ValueError(f"Invalid delimited file at row {reader.line_num}: {exc}") from exc
    return headers, rows
