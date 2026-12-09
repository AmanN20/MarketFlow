"""Deterministic suppression lookups for the future pipeline station."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import DeceasedRecord, DoNotMailRecord, InactiveBankCustomer, Policyholder, PriorResponder


def build_match_key(record: dict) -> str:
    def normalise(value: object) -> str:
        return " ".join(str(value or "").upper().strip().split())

    return "|".join(normalise(record.get(field)) for field in ("first_name", "last_name", "address_std", "zip5"))


def find_suppression_reasons(db: Session, record: dict, *, partner_id: int | None = None) -> list[str]:
    """Return every matching exclusion reason without deleting the input record."""
    match_key = build_match_key(record)
    reasons: list[str] = []
    if db.query(DeceasedRecord.id).filter(DeceasedRecord.match_key == match_key, DeceasedRecord.is_active.is_(True)).first():
        reasons.append("SUPP_DECEASED")
    if db.query(DoNotMailRecord.id).filter(DoNotMailRecord.match_key == match_key, DoNotMailRecord.is_active.is_(True)).first():
        reasons.append("SUPP_DO_NOT_MAIL")
    policyholder_query = db.query(Policyholder.id).filter(Policyholder.match_key == match_key, Policyholder.is_active.is_(True))
    if partner_id is not None:
        policyholder_query = policyholder_query.filter((Policyholder.partner_id == partner_id) | (Policyholder.partner_id.is_(None)))
    if policyholder_query.first():
        reasons.append("SUPP_EXISTING_POLICYHOLDER")
    inactive_query = db.query(InactiveBankCustomer.id).filter(InactiveBankCustomer.match_key == match_key, InactiveBankCustomer.is_active.is_(True))
    if partner_id is not None:
        inactive_query = inactive_query.filter((InactiveBankCustomer.partner_id == partner_id) | (InactiveBankCustomer.partner_id.is_(None)))
    if inactive_query.first():
        reasons.append("SUPP_INACTIVE_BANK_CUSTOMER")
    if db.query(PriorResponder.id).filter(PriorResponder.match_key == match_key, PriorResponder.is_active.is_(True)).first():
        reasons.append("SUPP_PRIOR_RESPONDER")
    return reasons
