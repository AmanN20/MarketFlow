import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Campaign, Partner, ProspectRecord, RulesetVersion, Run
from app.db.session import Base
from app.services.pipeline_execution import _run_selection, _write_outputs
from app.services.storage import storage_client


def _session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _setup(db, *, scoring: dict, max_mail_quantity: int, control_group_pct: float):
    partner = Partner(code="SELECT_BANK", name="Selection Bank")
    db.add(partner)
    db.flush()
    campaign = Campaign(
        partner_id=partner.id,
        name="Selection Campaign",
        product_code="TEST",
        max_mail_quantity=max_mail_quantity,
        control_group_pct=control_group_pct,
        drop_date="2026-12-15",
    )
    ruleset = RulesetVersion(
        version_number=uuid.uuid4().int % 100000,
        validation_rules_json={},
        hygiene_rules_json={},
        match_key_config_json={},
        scoring_config_json=scoring,
    )
    db.add_all([campaign, ruleset])
    db.flush()
    run = Run(
        id=str(uuid.uuid4()),
        partner_id=partner.id,
        campaign_id=campaign.id,
        ruleset_version_id=ruleset.id,
        raw_file_name="selection.csv",
        raw_file_uri="raw/selection.csv",
        raw_checksum_sha256="a" * 64,
    )
    db.add(run)
    db.flush()
    return partner, campaign, ruleset, run


def test_selection_uses_configured_state_and_age_segments_for_scoring() -> None:
    db = _session()
    try:
        _, campaign, ruleset, run = _setup(
            db,
            scoring={
                "base_score": 10,
                "preferred_states": ["IL"],
                "state_boost": 20,
                "age_bands": [{"name": "TARGET_AGE", "min_age": 30, "max_age": 40, "score": 50}],
            },
            max_mail_quantity=1,
            control_group_pct=0,
        )
        records = [
            ProspectRecord(
                id=str(uuid.uuid4()), run_id=run.id, partner_id=run.partner_id, raw_row_num=1,
                status="PASSED", final_step="SUPPRESSION", match_key="segment-a", state="IL", dob="1991-01-01",
            ),
            ProspectRecord(
                id=str(uuid.uuid4()), run_id=run.id, partner_id=run.partner_id, raw_row_num=2,
                status="PASSED", final_step="SUPPRESSION", match_key="segment-b", state="OH", dob="1955-01-01",
            ),
        ]
        db.add_all(records)
        db.flush()

        counts = _run_selection(db, run, campaign, ruleset)

        assert counts == {"in_count": 2, "passed_count": 1, "changed_count": 2, "rejected_count": 1, "control_group_count": 0}
        assert records[0].status == "MAILED"
        assert records[0].propensity_score == 70
        assert records[0].decile == 1
        assert records[0].key_code == "TEST_SELECT_BANK_1"
        assert records[1].status == "OVER_CAP"
        assert records[1].reason_code == "SELECTION_OVER_CAP"
        assert records[1].key_code is None
    finally:
        db.close()


def test_selection_holds_out_configured_control_group_deterministically() -> None:
    db = _session()
    try:
        _, campaign, ruleset, run = _setup(
            db, scoring={"base_score": 1}, max_mail_quantity=1, control_group_pct=100
        )
        record = ProspectRecord(
            id=str(uuid.uuid4()), run_id=run.id, partner_id=run.partner_id, raw_row_num=1,
            status="PASSED", final_step="SUPPRESSION", match_key="control-record",
        )
        db.add(record)
        db.flush()

        counts = _run_selection(db, run, campaign, ruleset)

        assert counts["control_group_count"] == 1
        assert counts["passed_count"] == 0
        assert counts["rejected_count"] == 0
        assert record.status == "CONTROL_GROUP"
        assert record.reason_code == "SELECTION_CONTROL_GROUP"
        assert record.reason_codes_json == ["SELECTION_CONTROL_GROUP"]
        assert record.propensity_score == 0
    finally:
        db.close()


def test_final_mail_output_includes_key_code() -> None:
    db = _session()
    try:
        _, _, _, run = _setup(db, scoring={}, max_mail_quantity=1, control_group_pct=0)
        record = ProspectRecord(
            id=str(uuid.uuid4()), run_id=run.id, partner_id=run.partner_id, raw_row_num=1,
            status="MAILED", final_step="SELECTION", key_code="TEST_SELECT_BANK_1",
            first_name="Ada", last_name="Lovelace",
        )
        db.add(record)
        db.flush()

        _write_outputs(db, run)

        output = storage_client.get_bytes(run.mail_file_uri).decode()
        assert "key_code" in output.splitlines()[0].split(",")
        assert "TEST_SELECT_BANK_1" in output
    finally:
        db.close()
