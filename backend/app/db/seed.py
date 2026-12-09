"""Database table creation and idempotent initial seed data."""

from __future__ import annotations

import hashlib
from pathlib import Path

import polars as pl
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text

from app.core.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.db.models import (
    Campaign,
    DeceasedRecord,
    DoNotMailRecord,
    InactiveBankCustomer,
    Policyholder,
    PriorResponder,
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
    ensure_configuration_schema()
    db = SessionLocal()
    try:
        seed_initial_data(db)
        seed_named_exclusion_data(db)
    finally:
        db.close()


def ensure_configuration_schema() -> None:
    """Apply additive configuration columns for existing local databases.

    Production deployments should run the equivalent Alembic migration before
    starting the service. This keeps the existing Docker development database
    compatible while the repository is being built incrementally.
    """
    additions = {
        "ruleset_versions": {
            "status": "VARCHAR(32) DEFAULT 'DRAFT'",
            "published_at": "TIMESTAMP WITH TIME ZONE",
        },
        "reference_versions": {
            "original_file_name": "VARCHAR(255)",
            "status": "VARCHAR(32) DEFAULT 'DRAFT'",
            "validation_errors_json": "JSON DEFAULT '[]'::json",
            "uploaded_by": "INTEGER",
            "published_by": "INTEGER",
            "published_at": "TIMESTAMP WITH TIME ZONE",
        },
        "runs": {
            "reference_version_ids": "JSON DEFAULT '{}'::json",
            "intake_rejection_reason": "TEXT",
        },
        "prospect_records": {
            "reason_codes_json": "JSON DEFAULT '[]'::json",
        },
        "record_lineage": {
            "reason_codes_json": "JSON DEFAULT '[]'::json",
        },
    }
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table, columns in additions.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for column, definition in columns.items():
                if column not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}'))
        # Rows created by the original seed predates lifecycle columns. Their
        # existing active flag identifies them as the published baseline.
        connection.execute(text("UPDATE ruleset_versions SET status = 'PUBLISHED' WHERE is_active = TRUE AND status = 'DRAFT'"))
        connection.execute(text("UPDATE reference_versions SET status = 'PUBLISHED' WHERE is_active = TRUE AND status = 'DRAFT'"))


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
        status="PUBLISHED",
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
                    original_file_name=path.name,
                    status="PUBLISHED",
                    is_active=True,
                )
            )

    db.commit()
    logger.info("initial_database_seeded", partners=len(partners), users=len(users))


def seed_named_exclusion_data(db: Session) -> None:
    """Migrate the original synthetic bundle into named exclusion datasets."""
    source = Path(settings.local_storage_path) / "reference" / "suppression_lists.parquet"
    if not source.exists():
        return

    frame = pl.read_parquet(source)
    checksum = hashlib.sha256(source.read_bytes()).hexdigest()
    existing_types = {row[0] for row in db.query(ReferenceVersion.ref_type).all()}
    type_map = {
        "DO_NOT_MAIL": "DO_NOT_MAIL",
        "DECEASED": "DECEASED",
        "EXISTING_CUSTOMER": "POLICYHOLDERS",
        "PRIOR_RESPONDER": "PRIOR_RESPONDERS",
    }
    for source_type, ref_type in type_map.items():
        if ref_type in existing_types:
            continue
        subset = frame.filter(pl.col("list_type") == source_type)
        if subset.height == 0:
            continue
        version = ReferenceVersion(
            ref_type=ref_type,
            version_number=1,
            storage_uri=str(source),
            checksum_sha256=checksum,
            record_count=subset.height,
            original_file_name=source.name,
            status="PUBLISHED",
            validation_errors_json=[],
            is_active=True,
        )
        db.add(version)
        db.flush()
        for index, row in enumerate(subset.to_dicts()):
            first = row.get("first_name_std")
            last = row.get("last_name_std")
            address = row.get("address_std")
            zip5 = str(row.get("zip5") or "")
            match_key = "|".join(str(value or "").upper().strip() for value in (first, last, address, zip5))
            common = {"reference_version_id": version.id, "first_name": first, "last_name": last, "address_std": address, "zip5": zip5, "match_key": match_key, "is_active": True}
            if ref_type == "DO_NOT_MAIL":
                db.add(DoNotMailRecord(**common, requested_date=row.get("added_date")))
            elif ref_type == "DECEASED":
                db.add(DeceasedRecord(**common, date_of_death=row.get("added_date")))
            elif ref_type == "POLICYHOLDERS":
                db.add(Policyholder(**common, policy_number=f"LEGACY-{index + 1:08d}"))
            else:
                db.add(PriorResponder(**common, response_date=row.get("added_date")))
    db.commit()
    logger.info("named_exclusion_data_seeded")
