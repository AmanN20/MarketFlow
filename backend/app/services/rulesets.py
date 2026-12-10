"""Choose the published ruleset that applies when a run begins."""

from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import RulesetVersion


def published_ruleset_for(db: Session, at: datetime | None = None) -> RulesetVersion | None:
    """Use an inclusive start and exclusive end; newest applicable start wins."""
    instant = at or datetime.now(timezone.utc)
    return (
        db.query(RulesetVersion)
        .filter(
            RulesetVersion.status == "PUBLISHED",
            RulesetVersion.is_active.is_(True),
            RulesetVersion.effective_from <= instant,
            or_(RulesetVersion.effective_to.is_(None), RulesetVersion.effective_to > instant),
        )
        .order_by(RulesetVersion.effective_from.desc(), RulesetVersion.version_number.desc())
        .first()
    )
