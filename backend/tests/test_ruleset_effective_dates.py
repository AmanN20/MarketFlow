from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import RulesetVersion
from app.db.session import Base
from app.services.rulesets import published_ruleset_for


def test_published_ruleset_selection_ignores_legacy_effective_dates() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        def version(number: int, start: int, end: int | None = None) -> RulesetVersion:
            return RulesetVersion(
                version_number=number,
                status="PUBLISHED",
                is_active=True,
                effective_from=datetime(2030, 1, start, tzinfo=timezone.utc),
                effective_to=datetime(2030, 1, end, tzinfo=timezone.utc) if end else None,
                validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={},
            )

        first = version(1, 1)
        scheduled = version(2, 10, 20)
        db.add_all([first, scheduled])
        db.flush()

        # Effective dates were removed from business-rule configuration; old
        # database values cannot make a published configuration disappear.
        assert published_ruleset_for(db, datetime(2029, 12, 31, tzinfo=timezone.utc)).id == scheduled.id
        assert published_ruleset_for(db, datetime(2030, 1, 9, tzinfo=timezone.utc)).id == scheduled.id
        assert published_ruleset_for(db, datetime(2030, 1, 10, tzinfo=timezone.utc)).id == scheduled.id
        assert published_ruleset_for(db, datetime(2030, 1, 19, tzinfo=timezone.utc)).id == scheduled.id
        assert published_ruleset_for(db, datetime(2030, 1, 20, tzinfo=timezone.utc)).id == scheduled.id
    finally:
        db.close()
        engine.dispose()
