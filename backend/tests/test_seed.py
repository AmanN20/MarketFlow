from app.db.models import Campaign, Partner, PartnerLayout, ReferenceVersion, User
from app.db.seed import seed_initial_data, seed_named_exclusion_data
from app.db.session import SessionLocal


def _counts(db) -> dict[str, int]:
    return {
        "partners": db.query(Partner).count(),
        "campaigns": db.query(Campaign).count(),
        "layouts": db.query(PartnerLayout).count(),
        "users": db.query(User).count(),
        "references": db.query(ReferenceVersion).count(),
    }


def test_startup_seeding_is_idempotent() -> None:
    db = SessionLocal()
    try:
        seed_initial_data(db)
        seed_named_exclusion_data(db)
        before = _counts(db)
        seed_initial_data(db)
        seed_named_exclusion_data(db)
        after = _counts(db)
        assert after == before
    finally:
        db.close()
