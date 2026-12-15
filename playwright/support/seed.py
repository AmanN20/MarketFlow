"""Seed fictional domain rows only in the isolated Playwright database."""

import sys

sys.path.insert(0, "/app")

from app.db.models import Partner, User, UserPartnerAccess
from app.db.seed import init_db, seed_initial_data
from app.db.session import SessionLocal

init_db()
db = SessionLocal()
try:
    seed_initial_data(db)
    partner = db.query(Partner).filter_by(code="FIRST_MIDWEST_BANK").one()
    operations = db.query(User).filter_by(email="ops@marketflow.local").one()
    operations.partner_id = partner.id
    if not db.query(UserPartnerAccess).filter_by(user_id=operations.id, partner_id=partner.id).first():
        db.add(UserPartnerAccess(user_id=operations.id, partner_id=partner.id))
    db.commit()
    print(f"Seeded isolated browser-test partner FIRST_MIDWEST_BANK (id={partner.id}) and scoped Operations user.")
finally:
    db.close()
