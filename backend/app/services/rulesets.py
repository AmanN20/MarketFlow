"""Choose the latest published ruleset that applies when a run begins."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models import RulesetVersion


def published_ruleset_section_for(db: Session, section_key: str, partner_id: int | None = None) -> RulesetVersion | None:
    """Get the latest active published rules for one independent pipeline section."""
    query = (
        db.query(RulesetVersion)
        .filter(
            RulesetVersion.status == "PUBLISHED",
            RulesetVersion.is_active.is_(True),
            RulesetVersion.section_key == section_key,
        )
        .order_by(RulesetVersion.version_number.desc())
    )
    if partner_id is None:
        return query.filter(RulesetVersion.partner_id.is_(None)).first()
    return (query.filter(RulesetVersion.partner_id == partner_id).first()
            or query.filter(RulesetVersion.partner_id.is_(None)).first())


def published_ruleset_for(db: Session, at: datetime | None = None, partner_id: int | None = None) -> RulesetVersion | None:
    """Prefer independent Validation rules, retaining compatibility with legacy databases."""
    return (
        published_ruleset_section_for(db, "VALIDATION", partner_id)
        or published_ruleset_section_for(db, "ALL", partner_id)
    )
