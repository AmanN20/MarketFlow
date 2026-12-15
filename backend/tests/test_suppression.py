"""Global list suppression is separate from state targeting and selection."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Campaign, DeceasedRecord, Partner, ProspectRecord, ReferenceVersion, Run, RulesetVersion, RunStepMetric
from app.db.session import Base
from app.services.suppression import find_suppression_reasons, suppress_run


def test_global_list_suppression_is_idempotent_and_leaves_state_filtering_separate() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        partner = Partner(code="SUPP_BANK", name="Suppression Bank")
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Suppression Campaign", product_code="TEST")
        ruleset = RulesetVersion(
            version_number=9101,
            validation_rules_json={},
            hygiene_rules_json={},
            match_key_config_json={},
            scoring_config_json={},
        )
        db.add_all([campaign, ruleset])
        db.flush()
        run = Run(
            id="suppression-run",
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="suppression.csv",
            raw_file_uri="raw/suppression.csv",
            raw_checksum_sha256="c" * 64,
            received_date="2026-12-09",
            reference_version_ids={},
        )
        reference = ReferenceVersion(
            ref_type="DECEASED",
            storage_uri="reference/deceased.csv",
            checksum_sha256="d" * 64,
            status="PUBLISHED",
            is_active=True,
        )
        db.add_all([run, reference])
        db.flush()
        deceased = DeceasedRecord(
            reference_version_id=reference.id,
            first_name="Jane",
            last_name="Doe",
            address_std="123 MAIN ST",
            zip5="60601",
            date_of_death="2024-01-01",
            match_key="JANE|DOE|123 MAIN ST|60601",
            is_active=True,
        )
        db.add(deceased)
        db.flush()
        run.reference_version_ids = {"DECEASED": reference.id}
        suppressed = ProspectRecord(
            id="suppressed-record", run_id=run.id, partner_id=partner.id, raw_row_num=1,
            status="PASSED", final_step="DEDUPLICATION", first_name="Jane", last_name="Doe",
            address_1="123 MAIN ST", zip_code="60601",
        )
        mailable = ProspectRecord(
            id="mailable-record", run_id=run.id, partner_id=partner.id, raw_row_num=2,
            status="PASSED", final_step="DEDUPLICATION", first_name="John", last_name="Smith",
            address_1="9 OAK ST", zip_code="60602",
        )
        state_targeted = ProspectRecord(
            id="state-filter-record", run_id=run.id, partner_id=partner.id, raw_row_num=3,
            status="PASSED", final_step="DEDUPLICATION", first_name="Alex", last_name="West",
            address_1="7 PINE ST", state="NY", zip_code="60603", last_mailed_date="2026-12-01",
        )
        db.add_all([suppressed, mailable, state_targeted])
        db.commit()

        record = {"first_name": "Jane", "last_name": "Doe", "address_1": "123 MAIN ST", "zip": "60601"}
        assert find_suppression_reasons(db, record) == ["SUPP_DECEASED"]
        deceased.is_active = False
        db.flush()
        assert find_suppression_reasons(db, record, reference_version_ids={"DECEASED": reference.id}) == ["SUPP_DECEASED"]

        summary = suppress_run(db, run_id=run.id, partner_id=partner.id)
        db.commit()
        assert (summary.in_count, summary.passed_count, summary.suppressed_count) == (3, 2, 1)
        assert suppressed.status == "SUPPRESSED"
        assert suppressed.reason_code == "SUPP_DECEASED"
        assert mailable.status == "PASSED"
        assert state_targeted.status == "PASSED"
        assert summary.reason_breakdown == {"SUPP_DECEASED": 1}
        assert db.query(RunStepMetric).filter_by(run_id=run.id, step_name="SUPPRESSION").count() == 1

        repeated = suppress_run(db, run_id=run.id, partner_id=partner.id)
        assert repeated.suppressed_count == 1
        assert db.query(RunStepMetric).filter_by(run_id=run.id, step_name="SUPPRESSION").count() == 1
    finally:
        db.close()
        engine.dispose()
