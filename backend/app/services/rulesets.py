"""Choose the latest published ruleset that applies when a run begins."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models import RulesetVersion


def published_ruleset_for(db: Session, at: datetime | None = None, partner_id: int | None = None) -> RulesetVersion | None:
    """Use the latest published, active combined ruleset for the partner."""
    query = (
        db.query(RulesetVersion)
        .filter(
            RulesetVersion.status == "PUBLISHED",
            RulesetVersion.is_active.is_(True),
            RulesetVersion.section_key == "ALL",
        )
        .order_by(RulesetVersion.version_number.desc())
    )
    if partner_id is None:
        return query.filter(RulesetVersion.partner_id.is_(None)).first()
    partner_rule = query.filter(RulesetVersion.partner_id == partner_id).first()
    return partner_rule or query.filter(RulesetVersion.partner_id.is_(None)).first()
