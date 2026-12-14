"""Choose the published ruleset that applies when a run begins."""

from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import RulesetVersion


def published_ruleset_for(db: Session, at: datetime | None = None, partner_id: int | None = None) -> RulesetVersion | None:
    """Use the partner's applicable ruleset, falling back to a legacy global one."""
    instant = at or datetime.now(timezone.utc)
    query = (
        db.query(RulesetVersion)
        .filter(
            RulesetVersion.status == "PUBLISHED",
            RulesetVersion.is_active.is_(True),
            RulesetVersion.section_key == "ALL",
            RulesetVersion.effective_from <= instant,
            or_(RulesetVersion.effective_to.is_(None), RulesetVersion.effective_to > instant),
        )
        .order_by(RulesetVersion.effective_from.desc(), RulesetVersion.version_number.desc())
    )
    if partner_id is None:
        return query.filter(RulesetVersion.partner_id.is_(None)).first()
    partner_rule = query.filter(RulesetVersion.partner_id == partner_id).first()
    return partner_rule or query.filter(RulesetVersion.partner_id.is_(None)).first()
