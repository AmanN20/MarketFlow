"""Database table creation and idempotent initial seed data."""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.db.models import (
    Campaign,
    Partner,
    PartnerLayout,
    ReferenceVersion,
    RulesetVersion,
    SuppressionRule,
    ToleranceRule,
    User,
    UserPartnerAccess,
)
from app.db.session import Base, SessionLocal, engine


def init_db() -> None:
    """Create database tables and seed initial data if empty."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()


def seed_initial_data(db: Session) -> None:
    if db.query(Partner).count() > 0:
        return

    logger.info("seeding_initial_database")

    # 1. Seed 5 Synthetic Partners + Layouts + Default Campaigns
    partner_defs = [
        (
            "FIRST_MIDWEST_BANK",
            "First Midwest Bank",
            "CSV",
            {
                "FNAME": "first_name",
                "LNAME": "last_name",
                "ADDR_LINE1": "address_1",
                "ADDR_LINE2": "address_2",
                "CITY_NAME": "city",
                "ST": "state",
                "POSTAL": "zip",
                "BIRTH_DT": "dob",
                "CUST_ID": "partner_customer_id",
                "LAST_MAILED_DT": "last_mailed_date",
            },
        ),
        (
            "HARBOR_CREDIT_UNION",
            "Harbor Credit Union",
            "CSV",
            {
                "first_name": "first_name",
                "last_name": "last_name",
                "street_address": "address_1",
                "apt_unit": "address_2",
                "city": "city",
                "state_code": "state",
                "zip_code": "zip",
                "dob": "dob",
                "member_no": "partner_customer_id",
                "last_contacted": "last_mailed_date",
            },
        ),
        (
            "PINNACLE_SAVINGS",
            "Pinnacle Savings",
            "CSV",
            {
                "FULL_NAME": "full_name",
                "ADDRESS_1": "address_1",
                "CITY": "city",
                "STATE": "state",
                "ZIP": "zip",
                "DOB": "dob",
                "ACCOUNT_REF": "partner_customer_id",
            },
        ),
        (
            "SUMMIT_COMMUNITY_CU",
            "Summit Community Credit Union",
            "XLSX",
            {
                "First": "first_name",
                "Last": "last_name",
                "Street": "address_1",
                "City": "city",
                "State": "state",
                "Zip": "zip",
                "BirthDate": "dob",
            },
        ),
        (
            "LAKEVIEW_TRUST",
            "Lakeview Trust",
            "CSV",
            {
                "GivenName": "first_name",
                "Surname": "last_name",
                "StreetLine1": "address_1",
                "City": "city",
                "State": "state",
                "ZipCode": "zip",
                "DateOfBirth": "dob",
                "PartnerKey": "partner_customer_id",
            },
        ),
    ]

    partners: list[Partner] = []
    for code, name, fmt, col_map in partner_defs:
        p = Partner(
            code=code,
            name=name,
            contacts_json={"primary_email": f"ops@{code.lower()}.example.com"},
            delivery_schedule_cron="0 6 * * 1",
        )
        db.add(p)
        db.flush()
        partners.append(p)

        db.add(PartnerLayout(partner_id=p.id, version=1, file_format=fmt, column_map_json=col_map, is_active=True))
        db.add(
            Campaign(
                partner_id=p.id,
                name=f"{name} Term Life Q4",
                product_code="TERM_LIFE_2026",
                max_mail_quantity=50000,
                control_group_pct=5.0,
                drop_date="2026-12-15",
            )
        )

    # 2. Seed 4 RBAC Users (Partner-isolated Analyst scoped to Partner 1)
    default_pw = hash_password("MarketFlow!2026")
    users = [
        User(email="admin@marketflow.local", full_name="System Admin", password_hash=default_pw, role="ADMIN", partner_id=None),
        User(email="ops@marketflow.local", full_name="Data Ops Lead", password_hash=default_pw, role="DATA_OPS", partner_id=None),
        User(email="analyst@marketflow.local", full_name="Priya Analyst", password_hash=default_pw, role="ANALYST", partner_id=partners[0].id),
        User(email="viewer@marketflow.local", full_name="Audit ReadOnly", password_hash=default_pw, role="READ_ONLY", partner_id=partners[0].id),
    ]
    db.add_all(users)
    db.flush()
    db.add(UserPartnerAccess(user_id=users[2].id, partner_id=partners[0].id))
    db.add(UserPartnerAccess(user_id=users[3].id, partner_id=partners[0].id))

    # 3. Seed Version 1 Ruleset (Config-driven, never hard-coded)
    ruleset = RulesetVersion(
        version_number=1,
        validation_rules_json={
            "required_fields": ["first_name", "last_name", "address_1", "city", "state", "zip"],
            "min_age": 18,
            "max_age": 95,
            "junk_values": ["TEST", "N/A", "NA", "UNKNOWN", "NONE", "99999"],
        },
        hygiene_rules_json={
            "street_abbreviations": {"STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD", "DRIVE": "DR", "LANE": "LN"},
            "directionals": {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"},
            "unit_designators": {"APARTMENT": "APT", "SUITE": "STE", "UNIT": "UNIT", "#": "APT"},
        },
        match_key_config_json={"fields": ["last_name", "address_1", "zip5"], "level": "INDIVIDUAL"},
        scoring_config_json={"base_score": 50, "preferred_states": ["IL", "OH", "MI", "WI"], "state_boost": 20},
        is_active=True,
        created_by=users[0].id,
        approved_by=users[1].id,
    )
    db.add(ruleset)
    db.flush()

    # 4. Seed Default Tolerance Rules
    tolerances = [
        ToleranceRule(ruleset_version_id=ruleset.id, partner_id=None, step_name="VALIDATION", metric_name="reject_rate", warn_threshold_pct=5.0, stop_threshold_pct=10.0),
        ToleranceRule(ruleset_version_id=ruleset.id, partner_id=None, step_name="CASS", metric_name="reject_rate", warn_threshold_pct=5.0, stop_threshold_pct=8.0),
        ToleranceRule(ruleset_version_id=ruleset.id, partner_id=None, step_name="DEDUPLICATION", metric_name="reject_rate", warn_threshold_pct=5.0, stop_threshold_pct=15.0),
        ToleranceRule(ruleset_version_id=ruleset.id, partner_id=None, step_name="SUPPRESSION", metric_name="reject_rate", warn_threshold_pct=10.0, stop_threshold_pct=25.0),
    ]
    db.add_all(tolerances)

    # 5. Seed Regulatory / Frequency Suppression Rules
    db.add(
        SuppressionRule(
            ruleset_version_id=ruleset.id,
            product_code="TERM_LIFE_2026",
            excluded_states_json=["NY", "CA"],
            contact_frequency_days=30,
        )
    )

    # 6. Register Synthetic Reference Files if present in storage/reference
    ref_dir = Path(settings.local_storage_path) / "reference"
    ref_files = [
        ("CASS", ref_dir / "cass_reference.parquet"),
        ("NCOA", ref_dir / "ncoa_movers.parquet"),
        ("SUPPRESSION", ref_dir / "suppression_lists.parquet"),
    ]
    for ref_type, path in ref_files:
        if path.exists():
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            db.add(
                ReferenceVersion(
                    ref_type=ref_type,
                    version_number=1,
                    storage_uri=str(path),
                    checksum_sha256=checksum,
                    record_count=0,
                    is_active=True,
                )
            )

    db.commit()
    logger.info("initial_database_seeded", partners=len(partners), users=len(users))
