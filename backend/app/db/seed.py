"""Database table creation and idempotent initial seed data."""

from __future__ import annotations

import hashlib
import json
import csv
from datetime import datetime, timezone
from pathlib import Path

import polars as pl
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text

from app.core.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.services.encryption import encrypt_text
from app.services.audit import log_audit
from app.services.campaign_codes import campaign_codes
from app.services.storage import storage_client
from app.db.models import (
    Campaign,
    MemberPopulation,
    DeceasedRecord,
    DoNotMailRecord,
    Policyholder,
    PriorResponder,
    Partner,
    PartnerLayout,
    ReferenceVersion,
    RulesetVersion,
    ToleranceRule,
    User,
    UserPartnerAccess,
)
from app.db.session import Base, SessionLocal, engine


def init_db() -> None:
    """Create the schema and platform defaults; the first Admin signs up separately."""
    Base.metadata.create_all(bind=engine)
    ensure_configuration_schema()
    ensure_pii_schema()
    db = SessionLocal()
    try:
        from app.services.widget_library import seed_widgets
        seed_widgets(db)
        seed_demo_member_population(db)
        consolidate_global_suppression_sources(db)
    finally:
        db.close()


def seed_demo_member_population(db: Session) -> None:
    """Publish an idempotent synthetic member-holdings file for the AXIS demo partner."""
    partners = [partner for partner in db.query(Partner).all()
                if partner.code.upper().startswith("AXIS") or "AXIS" in partner.name.upper()]
    if not partners:
        return
    partner = partners[0]
    filename = "AXIS_MEMBER_POPULATION_DEMO.csv"
    if db.query(MemberPopulation.id).filter_by(partner_id=partner.id, filename=filename).first():
        return
    path = Path(__file__).parent / "demo_data" / "member_population_axis.csv"
    if not path.exists():
        logger.warning("demo_member_population_fixture_missing", path=str(path))
        return
    with path.open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    population = MemberPopulation(partner_id=partner.id, filename=filename, status="PUBLISHED",
                                  record_count=len(rows), rows=rows)
    db.add(population)
    db.flush()
    log_audit(db, user_id=None, action="DEMO_MEMBER_POPULATION_PUBLISHED",
              entity_type="MEMBER_POPULATION", entity_id=population.id,
              new_value={"partner_id": partner.id, "filename": filename, "record_count": len(rows)})
    db.commit()


def consolidate_global_suppression_sources(db: Session) -> None:
    """Create one current global snapshot from legacy active lists, preserving old versions."""
    for ref_type, model in (("DECEASED", DeceasedRecord), ("DO_NOT_MAIL", DoNotMailRecord)):
        active = db.query(ReferenceVersion).filter(
            ReferenceVersion.ref_type == ref_type,
            ReferenceVersion.status == "PUBLISHED",
            ReferenceVersion.is_active.is_(True),
        ).order_by(ReferenceVersion.id).all()
        if not active or (len(active) == 1 and active[0].product_code is None):
            continue
        source_ids = [item.id for item in active]
        latest = db.query(ReferenceVersion.version_number).filter(ReferenceVersion.ref_type == ref_type).order_by(ReferenceVersion.version_number.desc()).first()
        version_number = (latest[0] if latest else 0) + 1
        checksum = hashlib.sha256("|".join(f"{item.id}:{item.checksum_sha256}" for item in active).encode()).hexdigest()
        snapshot = ReferenceVersion(
            ref_type=ref_type, product_code=None, dataset_name="GLOBAL", version_number=version_number,
            storage_uri=f"database://global-suppression/{ref_type.lower()}/v{version_number}",
            checksum_sha256=checksum, record_count=0, original_file_name="consolidated-global-dataset",
            status="PUBLISHED", validation_errors_json=[], is_active=True,
        )
        db.add(snapshot)
        db.flush()
        seen: set[str] = set()
        last_id = 0
        while True:
            rows = db.query(model).filter(model.reference_version_id.in_(source_ids), model.id > last_id).order_by(model.id).limit(1000).all()
            if not rows:
                break
            for row in rows:
                if row.match_key in seen:
                    continue
                seen.add(row.match_key)
                values = {column.name: getattr(row, column.name) for column in model.__table__.columns if column.name not in {"id", "reference_version_id", "is_active"}}
                db.add(model(reference_version_id=snapshot.id, is_active=True, **values))
            last_id = rows[-1].id
            db.flush()
        snapshot.record_count = len(seen)
        for old in active:
            old.status = "RETIRED"
            old.is_active = False
        db.query(model).filter(model.reference_version_id.in_(source_ids)).update({"is_active": False}, synchronize_session=False)
        log_audit(db, user_id=None, action="GLOBAL_SUPPRESSION_CONSOLIDATED", entity_type="REFERENCE_VERSION", entity_id=snapshot.id, new_value={"ref_type": ref_type, "version": version_number, "source_version_ids": source_ids, "record_count": snapshot.record_count})
    db.commit()


def ensure_configuration_schema() -> None:
    """Apply additive configuration columns for existing local databases.

    Production deployments should run the equivalent Alembic migration before
    starting the service. This keeps the existing Docker development database
    compatible while the repository is being built incrementally.
    """
    additions = {
        "partner_layouts": {"name": "VARCHAR(120) NOT NULL DEFAULT 'File layout'"},
        "ruleset_versions": {
            "status": "VARCHAR(32) DEFAULT 'DRAFT'",
            "published_at": "TIMESTAMP WITH TIME ZONE",
            "partner_id": "INTEGER REFERENCES partners(id)",
            "section_key": "VARCHAR(32) NOT NULL DEFAULT 'ALL'",
        },
        "reference_versions": {
            "partner_id": "INTEGER REFERENCES partners(id)",
            "product_code": "VARCHAR(64)",
            "dataset_name": "VARCHAR(120)",
            "original_file_name": "VARCHAR(255)",
            "status": "VARCHAR(32) DEFAULT 'DRAFT'",
            "validation_errors_json": "JSON DEFAULT '[]'::json",
            "uploaded_by": "INTEGER",
            "published_by": "INTEGER",
            "published_at": "TIMESTAMP WITH TIME ZONE",
        },
        "tolerance_rules": {
            "partner_id": "INTEGER REFERENCES partners(id)",
        },
        "runs": {
            "layout_version_id": "INTEGER",
            "tolerance_ruleset_version_id": "INTEGER REFERENCES ruleset_versions(id)",
            "product_code": "VARCHAR(64)",
            "reference_version_ids": "JSON DEFAULT '{}'::json",
            "intake_rejection_reason": "TEXT",
            "failure_reason": "TEXT",
            "data_purged": "BOOLEAN DEFAULT FALSE",
            "purged_at": "TIMESTAMP WITH TIME ZONE",
            "campaign_target_states_json": "JSON DEFAULT '[]'::json",
        },
        "prospect_records": {
            "reason_codes_json": "JSON DEFAULT '[]'::json",
            "last_mailed_date": "VARCHAR(32)",
        },
        "record_lineage": {
            "reason_codes_json": "JSON DEFAULT '[]'::json",
            "match_key": "VARCHAR(64)",
            "suppression_rule_id": "INTEGER",
        },
        "run_step_metrics": {
            "metric_name": "VARCHAR(64) DEFAULT 'reject_rate'",
        },
        "partners": {
            "landing_prefix": "VARCHAR(255) DEFAULT ''",
        },
        "campaigns": {
            "run_schedule_cron": "VARCHAR(64)",
            "target_states_json": "JSON DEFAULT '[]'::json",
            "campaign_code": "VARCHAR(64)",
            "offer_code": "VARCHAR(64)",
        },
    }
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table, columns in additions.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for column, definition in columns.items():
                if column not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}'))
        campaigns_without_codes = connection.execute(text(
            "SELECT id, name FROM campaigns WHERE campaign_code IS NULL OR offer_code IS NULL"
        )).mappings().all()
        for campaign in campaigns_without_codes:
            campaign_code, offer_code = campaign_codes(campaign["name"], campaign["id"])
            connection.execute(text(
                "UPDATE campaigns SET campaign_code = :campaign_code, offer_code = :offer_code WHERE id = :id"
            ), {"campaign_code": campaign_code, "offer_code": offer_code, "id": campaign["id"]})
        # Rows created by the original seed predates lifecycle columns. Their
        # existing active flag identifies them as the published baseline.
        connection.execute(text("UPDATE ruleset_versions SET status = 'PUBLISHED' WHERE is_active = TRUE AND status = 'DRAFT'"))
        connection.execute(text("UPDATE reference_versions SET status = 'PUBLISHED' WHERE is_active = TRUE AND status = 'DRAFT'"))
        # Older client opt-out approvals could carry the partner on the
        # approval request while the reference version itself remained global.
        # Backfill ownership from the approved upload metadata so the pipeline
        # can safely expose that list only to its owning partner.
        connection.execute(text("""
            UPDATE reference_versions AS rv
            SET partner_id = (ar.payload_json->>'partner_id')::INTEGER
            FROM approval_requests AS ar
            WHERE rv.ref_type = 'CLIENT_SUPPRESSION'
              AND rv.partner_id IS NULL
              AND ar.entity_type = 'SUPPRESSION_LIST'
              AND ar.entity_id ~ '^[0-9]+$'
              AND ar.entity_id::INTEGER = rv.id
              AND COALESCE(ar.payload_json->>'ref_type', '') = 'CLIENT_SUPPRESSION'
              AND COALESCE(ar.payload_json->>'partner_id', '') ~ '^[0-9]+$'
        """))
        connection.execute(text("""
            UPDATE client_suppression_records AS csr
            SET partner_id = rv.partner_id
            FROM reference_versions AS rv
            WHERE csr.reference_version_id = rv.id
              AND csr.partner_id IS NULL
              AND rv.partner_id IS NOT NULL
        """))


def ensure_pii_schema() -> None:
    """Widen encrypted PII columns and migrate legacy plaintext rows once."""
    if engine.dialect.name != "postgresql":
        return
    pii_columns = {
        "policyholders": ("id", "policy_number", "partner_customer_id", "first_name", "last_name", "address_std", "zip5"),
        "deceased_records": ("id", "first_name", "last_name", "address_std", "zip5", "date_of_death"),
        "inactive_bank_customers": ("id", "customer_id", "first_name", "last_name", "address_std", "zip5", "inactive_date"),
        "do_not_mail_records": ("id", "first_name", "last_name", "address_std", "zip5", "requested_date"),
        "prior_responders": ("id", "first_name", "last_name", "address_std", "zip5", "response_date"),
        "client_suppression_records": ("id", "first_name", "last_name", "address_std", "zip5", "added_date"),
        "prospect_records": ("id", "first_name", "last_name", "address_1", "city", "state", "zip_code", "dob", "last_mailed_date"),
        "record_lineage": ("id", "before_snapshot_json", "after_snapshot_json"),
    }
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE prospect_records ADD COLUMN IF NOT EXISTS address_2 TEXT"))
        for table, columns in pii_columns.items():
            for column in columns[1:]:
                connection.execute(text(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE TEXT'))
            rows = connection.execute(text(
                f'SELECT {", ".join(f"{column}" for column in columns)} FROM "{table}"'
            )).mappings().all()
            for row in rows:
                updates = {}
                for column in columns[1:]:
                    value = row[column]
                    if value is None or str(value).startswith("enc:v1:"):
                        continue
                    if table == "record_lineage":
                        try:
                            value = json.loads(value) if isinstance(value, str) else value
                        except json.JSONDecodeError:
                            value = {}
                        value = json.dumps(value or {}, separators=(",", ":"))
                    updates[column] = encrypt_text(str(value))
                if updates:
                    assignments = ", ".join(f'"{column}" = :{column}' for column in updates)
                    connection.execute(
                        text(f'UPDATE "{table}" SET {assignments} WHERE "{columns[0]}" = :row_id'),
                        {**updates, "row_id": row[columns[0]]},
                    )


def seed_initial_data(db: Session) -> None:
    """Create isolated test fixtures by natural key without overwriting user data."""
    logger.info("ensuring_initial_database")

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
        p = db.query(Partner).filter(Partner.code == code).first()
        if p is None:
            p = Partner(
                code=code,
                name=name,
                contacts_json={"primary_email": f"ops@{code.lower()}.example.com"},
                delivery_schedule_cron="0 6 * * 1",
                landing_prefix=f"landing/{code}",
            )
            db.add(p)
            db.flush()
        partners.append(p)

        if not p.landing_prefix:
            p.landing_prefix = f"landing/{code}"

        if db.query(PartnerLayout).filter(PartnerLayout.partner_id == p.id).count() == 0:
            db.add(PartnerLayout(partner_id=p.id, version=1, file_format=fmt, column_map_json=col_map, is_active=True))
        if db.query(Campaign).filter(Campaign.partner_id == p.id, Campaign.name == f"{name} Term Life Q4").first() is None:
            db.add(
                Campaign(
                    partner_id=p.id,
                    name=f"{name} Term Life Q4",
                    product_code="TERM_LIFE_2026",
                    max_mail_quantity=50000,
                    control_group_pct=5.0,
                    drop_date="2026-12-15",
                    run_schedule_cron=None,
                )
            )

    # 2. Seed 4 RBAC Users (Partner-isolated Analyst scoped to Partner 1)
    default_pw = hash_password("MarketFlow!2026")
    user_defs = [
        ("admin@marketflow.local", "System Admin", "ADMIN", None),
        ("ops@marketflow.local", "Data Ops Lead", "DATA_OPS", None),
        ("analyst@marketflow.local", "Campaign Analyst", "ANALYST", partners[0].id),
        ("viewer@marketflow.local", "Audit ReadOnly", "READ_ONLY", partners[0].id),
    ]
    users: list[User] = []
    for email, full_name, role, partner_id in user_defs:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(email=email, full_name=full_name, password_hash=default_pw, role=role, partner_id=partner_id)
            db.add(user)
            db.flush()
        users.append(user)
        if partner_id is not None and db.query(UserPartnerAccess).filter(UserPartnerAccess.user_id == user.id, UserPartnerAccess.partner_id == partner_id).first() is None:
            db.add(UserPartnerAccess(user_id=user.id, partner_id=partner_id))

    # 3. Seed Version 1 Ruleset (Config-driven, never hard-coded)
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.version_number == 1).first()
    if ruleset is None:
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
            scoring_config_json={"base_score": 0, "preferred_states": ["IL", "OH", "MI", "WI"], "state_boost": 20},
            is_active=True,
            status="PUBLISHED",
            created_by=users[0].id,
            approved_by=users[1].id,
        )
        db.add(ruleset)
        db.flush()
    match_key_config = dict(ruleset.match_key_config_json or {})
    if "survivorship_rule" not in match_key_config:
        ruleset.match_key_config_json = {**match_key_config, "survivorship_rule": "most_recent_then_complete"}

    # 4. Seed Default Tolerance Rules
    tolerance_defs = [
        ("VALIDATION", 5.0, 10.0),
        ("CASS", 5.0, 8.0),
        ("DEDUPLICATION", 5.0, 15.0),
        ("SUPPRESSION", 10.0, 25.0),
    ]
    for step_name, warn, stop in tolerance_defs:
        if db.query(ToleranceRule).filter(ToleranceRule.ruleset_version_id == ruleset.id, ToleranceRule.partner_id.is_(None), ToleranceRule.step_name == step_name, ToleranceRule.metric_name == "reject_rate").first() is None:
            db.add(ToleranceRule(ruleset_version_id=ruleset.id, partner_id=None, step_name=step_name, metric_name="reject_rate", warn_threshold_pct=warn, stop_threshold_pct=stop))

    # 5. Seed Regulatory / Frequency Suppression Rules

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
            if db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == ref_type, ReferenceVersion.version_number == 1).first() is None:
                db.add(ReferenceVersion(ref_type=ref_type, version_number=1, storage_uri=str(path), checksum_sha256=checksum, record_count=0, original_file_name=path.name, status="PUBLISHED", is_active=True))

    db.commit()
    logger.info("initial_database_verified", partners=len(partners), users=len(users))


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


def seed_synthetic_acxiom_data(db: Session) -> None:
    """Create deterministic synthetic global suppression references for tests.

    This is not called during normal application startup. Existing uploaded
    versions are preserved; legacy database-only versions are retired while
    their records remain available for historical run replay.
    """
    rows_by_type = {
        "DECEASED": [
            ("Jordan", "Deceased", "20 MEMORIAL ST", "43215", "2024-01-10"),
            ("Avery", "Sample", "21 MEMORIAL ST", "43215", "2023-08-14"),
            ("Taylor", "Fixture", "22 MEMORIAL ST", "43215", "2022-12-02"),
            ("Casey", "Example", "23 MEMORIAL ST", "43215", "2021-04-18"),
            ("Riley", "Record", "24 MEMORIAL ST", "43215", "2020-06-30"),
        ],
        "DO_NOT_MAIL": [
            ("Morgan", "Optout", "40 OPT OUT RD", "43215", "2026-12-01"),
            ("Jamie", "Sample", "41 OPT OUT RD", "43215", "2026-11-20"),
            ("Drew", "Fixture", "42 OPT OUT RD", "43215", "2026-10-07"),
            ("Reese", "Example", "43 OPT OUT RD", "43215", "2026-09-12"),
            ("Skyler", "Record", "44 OPT OUT RD", "43215", "2026-08-03"),
        ],
    }
    record_models = {"DECEASED": DeceasedRecord, "DO_NOT_MAIL": DoNotMailRecord}
    for ref_type, rows in rows_by_type.items():
        versions = db.query(ReferenceVersion).filter_by(ref_type=ref_type).order_by(
            ReferenceVersion.version_number.desc(), ReferenceVersion.id.desc()
        ).all()
        fixture_name = f"synthetic-{ref_type.lower()}-fixture.csv"
        if any(item.original_file_name == fixture_name for item in versions):
            continue

        active = [item for item in versions if item.status == "PUBLISHED" and item.is_active]
        preserve_uploaded = any(not (item.storage_uri or "").startswith("database://") for item in active)
        version_number = (versions[0].version_number if versions else 0) + 1
        csv_content = "\n".join([
            "first_name,last_name,address_std,zip5,date",
            *(",".join(row) for row in rows),
            "",
        ]).encode("utf-8")
        key = f"reference/global/{ref_type.lower()}/v{version_number}/records.csv"
        storage_uri = storage_client.put_bytes(key, csv_content)

        if not preserve_uploaded:
            for old in active:
                old.status = "RETIRED"
                old.is_active = False
        version = ReferenceVersion(
            ref_type=ref_type,
            product_code=None,
            dataset_name="GLOBAL",
            version_number=version_number,
            storage_uri=storage_uri,
            checksum_sha256=hashlib.sha256(csv_content).hexdigest(),
            record_count=len(rows),
            original_file_name=fixture_name,
            status="VALIDATED" if preserve_uploaded else "PUBLISHED",
            validation_errors_json=[],
            published_at=None if preserve_uploaded else datetime.now(timezone.utc),
            is_active=not preserve_uploaded,
        )
        db.add(version)
        db.flush()
        if preserve_uploaded:
            continue
        for first, last, address, zip5, event_date in rows:
            match_key = "|".join((first.upper(), last.upper(), address.upper(), zip5))
            record_fields = {
                "reference_version_id": version.id,
                "first_name": first,
                "last_name": last,
                "address_std": address,
                "zip5": zip5,
                "match_key": match_key,
                "is_active": True,
            }
            if ref_type == "DECEASED":
                db.add(record_models[ref_type](**record_fields, date_of_death=event_date))
            else:
                db.add(record_models[ref_type](**record_fields, requested_date=event_date))
    db.commit()
