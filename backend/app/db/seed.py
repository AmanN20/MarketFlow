"""Database table creation and idempotent initial seed data."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import polars as pl
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text

from app.core.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.services.encryption import encrypt_text
from app.services.storage import storage_client
from app.db.models import (
    Campaign,
    DeceasedRecord,
    InactiveBankCustomer,
    DoNotMailRecord,
    DoNotMailRecord,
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
    """Create database tables and seed only the required system accounts."""
    Base.metadata.create_all(bind=engine)
    ensure_configuration_schema()
    ensure_pii_schema()
    db = SessionLocal()
    try:
        seed_system_users(db)
        seed_backend_reference_data(db)
    finally:
        db.close()


def seed_backend_reference_data(db: Session) -> None:
    """Seed the simulated reference datasets used silently by the pipeline."""
    ref_dir = Path(settings.local_storage_path) / "reference"
    ref_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "cass_reference.csv": "address_std,city_std,state,zip5,zip4,dpv_status\n100 MAIN ST,CHICAGO,IL,60601,1234,DELIVERABLE\n200 OAK AVE,COLUMBUS,OH,43215,5678,DELIVERABLE\n",
        "ncoa_movers.csv": "last_name_std,old_address_std,old_zip5,new_address_std,new_city_std,new_state,new_zip5,new_zip4,move_date\nDOE,100 MAIN ST,60601,500 NEW ST,CHICAGO,IL,60602,1111,2026-01-15\n",
    }
    for name, content in files.items():
        path = ref_dir / name
        if not path.exists():
            path.write_text(content, encoding="utf-8")
        ref_type = "CASS" if name.startswith("cass") else "NCOA"
        if db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == ref_type).first() is None:
            db.add(ReferenceVersion(ref_type=ref_type, version_number=1, storage_uri=str(path), checksum_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), record_count=max(0, len(content.splitlines()) - 1), original_file_name=name, status="PUBLISHED", validation_errors_json=[], is_active=True))
    _publish_expanded_cass_reference(db)
    exclusion_specs = {
        "POLICYHOLDERS": (Policyholder, {"policy_number": "POL-1001", "partner_customer_id": "POLICY-1001", "first_name": "Alex", "last_name": "Policy", "address_std": "10 POLICY ST", "zip5": "60601"}),
        "DECEASED": (DeceasedRecord, {"first_name": "Jordan", "last_name": "Deceased", "address_std": "20 MEMORIAL ST", "zip5": "43215", "date_of_death": "2025-04-01"}),
        "INACTIVE_BANK_CUSTOMERS": (InactiveBankCustomer, {"customer_id": "INACTIVE-1001", "first_name": "Taylor", "last_name": "Inactive", "address_std": "30 CLOSED AVE", "zip5": "60602", "customer_status": "INACTIVE", "inactive_date": "2025-05-01"}),
        "DO_NOT_MAIL": (DoNotMailRecord, {"first_name": "Morgan", "last_name": "Optout", "address_std": "40 OPT OUT RD", "zip5": "43215", "requested_date": "2025-06-01"}),
        "PRIOR_RESPONDERS": (PriorResponder, {"first_name": "Casey", "last_name": "Responder", "address_std": "50 RESPONSE LN", "zip5": "60601", "campaign_id": "PRIOR-2025", "response_date": "2025-07-01"}),
    }
    for ref_type, (model, values) in exclusion_specs.items():
        if db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == ref_type).first() is not None:
            continue
        version = ReferenceVersion(ref_type=ref_type, version_number=1, storage_uri=f"database://{ref_type.lower()}/v1", checksum_sha256=hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest(), record_count=1, original_file_name=f"{ref_type.lower()}-backend-v1", status="PUBLISHED", validation_errors_json=[], is_active=True)
        db.add(version)
        db.flush()
        common = {"reference_version_id": version.id, **values, "match_key": "|".join(str(values.get(key) or "").upper().strip() for key in ("first_name", "last_name", "address_std", "zip5")), "is_active": True}
        db.add(model(**common))
    db.commit()


def _publish_expanded_cass_reference(db: Session) -> None:
    """Publish expanded simulated CASS coverage without mutating old versions."""
    if db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "CASS", ReferenceVersion.version_number >= 2).first():
        return
    current = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "CASS").order_by(ReferenceVersion.version_number.desc()).first()
    if current is None:
        return
    current_frame = pl.read_csv(io.BytesIO(storage_client.get_bytes(current.storage_uri)), infer_schema_length=100).with_columns(
        [pl.col(column).cast(pl.Utf8) for column in ["address_std", "city_std", "state", "zip5", "zip4", "dpv_status"]]
    )
    additions = pl.DataFrame([
        {"address_std": "8861 S DANIEL AVE", "city_std": "NEW JACOBPORT", "state": "OH", "zip5": "79828", "zip4": "1001", "dpv_status": "CONFIRMED"},
        {"address_std": "9085 S KIMBERLY LN", "city_std": "NORTH ANGELA", "state": "MN", "zip5": "73373", "zip4": "1002", "dpv_status": "DELIVERABLE"},
        {"address_std": "8164 N BAKER ST", "city_std": "CHRISTINEFORT", "state": "IN", "zip5": "20459", "zip4": "1003", "dpv_status": "DELIVERABLE"},
        {"address_std": "6215 W RAY AVE", "city_std": "ELIZABETHTOWN", "state": "CO", "zip5": "83580", "zip4": "1004", "dpv_status": "DELIVERABLE"},
        {"address_std": "5032 N STEWART ST", "city_std": "PORT DAVID", "state": "GA", "zip5": "44688", "zip4": "1005", "dpv_status": "DELIVERABLE"},
        {"address_std": "7544 N MARK DR", "city_std": "OWENSLAND", "state": "IN", "zip5": "91352", "zip4": "1006", "dpv_status": "DELIVERABLE"},
        {"address_std": "7249 S HOFFMAN LN", "city_std": "ANDRADESTAD", "state": "FL", "zip5": "47763", "zip4": "1007", "dpv_status": "DELIVERABLE"},
        {"address_std": "245 OAK AVE", "city_std": "COLUMBUS", "state": "OH", "zip5": "43215", "zip4": "1008", "dpv_status": "DELIVERABLE"},
        {"address_std": "910 CEDAR BLVD", "city_std": "DETROIT", "state": "MI", "zip5": "48201", "zip4": "1009", "dpv_status": "DELIVERABLE"},
        {"address_std": "33 BIRCH LN", "city_std": "MILWAUKEE", "state": "WI", "zip5": "53202", "zip4": "1010", "dpv_status": "DELIVERABLE"},
    ])
    expanded = pl.concat([current_frame, additions], how="diagonal").unique(subset=["address_std", "city_std", "state", "zip5"])
    data = expanded.write_csv().encode("utf-8")
    uri = storage_client.put_bytes("reference/cass/v2_cass-expanded.csv", data)
    for item in db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "CASS", ReferenceVersion.status == "PUBLISHED").all():
        item.status = "RETIRED"
        item.is_active = False
    db.add(ReferenceVersion(ref_type="CASS", version_number=2, storage_uri=uri, checksum_sha256=hashlib.sha256(data).hexdigest(), record_count=expanded.height, original_file_name="v2_cass-expanded.csv", status="PUBLISHED", validation_errors_json=[], is_active=True))
    db.flush()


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
        "prospect_records": ("id", "first_name", "last_name", "address_1", "city", "state", "zip_code", "dob", "last_mailed_date"),
        "record_lineage": ("id", "before_snapshot_json", "after_snapshot_json"),
    }
    with engine.begin() as connection:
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


def seed_system_users(db: Session) -> None:
    """Ensure local development login accounts exist without demo domain data.

    Partners, campaigns, layouts, rules, reference datasets, and runs are
    intentionally created through their respective admin/operations flows.
    Keeping those records out of application startup prevents the UI from
    being repopulated with synthetic data after a restart.
    """
    logger.info("ensuring_system_users")
    default_pw = hash_password("MarketFlow!2026")
    user_defs = [
        ("admin@marketflow.local", "System Admin", "ADMIN"),
        ("ops@marketflow.local", "Data Ops Lead", "DATA_OPS"),
        ("analyst@marketflow.local", "Priya Analyst", "ANALYST"),
        ("viewer@marketflow.local", "Audit ReadOnly", "READ_ONLY"),
        ("campaign@marketflow.local", "Campaign Creator", "CAMPAIGN_CREATOR"),
    ]
    for email, full_name, role in user_defs:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            db.add(User(email=email, full_name=full_name, password_hash=default_pw, role=role))
        else:
            # These accounts are global until an administrator assigns partner
            # access through the UI. Never recreate demo partner associations.
            user.partner_id = None
    db.commit()


def seed_initial_data(db: Session) -> None:
    """Create baseline records by natural key without overwriting user data."""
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
        ("analyst@marketflow.local", "Priya Analyst", "ANALYST", partners[0].id),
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
            scoring_config_json={"base_score": 50, "preferred_states": ["IL", "OH", "MI", "WI"], "state_boost": 20},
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
    if db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == ruleset.id, SuppressionRule.product_code == "TERM_LIFE_2026").first() is None:
        db.add(SuppressionRule(ruleset_version_id=ruleset.id, product_code="TERM_LIFE_2026", excluded_states_json=["NY", "CA"], contact_frequency_days=30))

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
