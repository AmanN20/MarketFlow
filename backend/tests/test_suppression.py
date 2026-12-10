from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Campaign, DeceasedRecord, Partner, ProspectRecord, ReferenceVersion, Run, RulesetVersion, RunStepMetric, SuppressionRule
from app.db.session import Base
from app.services.suppression import find_configured_exclusions, find_suppression_reasons, suppress_run


def test_suppression_stage_marks_records_and_is_idempotent() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        partner = Partner(code="SUPP_BANK", name="Suppression Bank")
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Suppression Campaign", product_code="TEST")
        db.add(campaign)
        ruleset = RulesetVersion(version_number=9101, validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={})
        db.add(ruleset)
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
        )
        db.add(run)
        db.flush()
        db.add(SuppressionRule(ruleset_version_id=ruleset.id, product_code="TEST", excluded_states_json=["NY"], contact_frequency_days=30))
        reference = ReferenceVersion(ref_type="DECEASED", storage_uri="reference/deceased.csv", checksum_sha256="d" * 64, status="PUBLISHED", is_active=True)
        db.add(reference)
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
            status="PASSED", final_step="DEDUPLICATION", first_name="Jane", last_name="Doe", address_1="123 MAIN ST", zip_code="60601",
        )
        mailable = ProspectRecord(
            id="mailable-record", run_id=run.id, partner_id=partner.id, raw_row_num=2,
            status="PASSED", final_step="DEDUPLICATION", first_name="John", last_name="Smith", address_1="9 OAK ST", zip_code="60602",
        )
        configured = ProspectRecord(
            id="configured-record", run_id=run.id, partner_id=partner.id, raw_row_num=3,
            status="PASSED", final_step="DEDUPLICATION", first_name="Alex", last_name="West", address_1="7 PINE ST", state="NY", zip_code="60603", last_mailed_date="2026-12-01",
        )
        db.add_all([suppressed, mailable, configured])
        db.commit()

        reasons = find_suppression_reasons(db, {"first_name": "Jane", "last_name": "Doe", "address_1": "123 MAIN ST", "zip": "60601"})
        assert reasons == ["SUPP_DECEASED"]
        deceased.is_active = False
        db.flush()
        pinned_reasons = find_suppression_reasons(
            db,
            {"first_name": "Jane", "last_name": "Doe", "address_1": "123 MAIN ST", "zip": "60601"},
            reference_version_ids={"DECEASED": reference.id},
        )
        assert pinned_reasons == ["SUPP_DECEASED"]
        summary = suppress_run(db, run_id=run.id, partner_id=partner.id)
        db.commit()

        assert summary.in_count == 3
        assert summary.passed_count == 1
        assert summary.suppressed_count == 2
        assert suppressed.status == "SUPPRESSED"
        assert suppressed.reason_code == "SUPP_DECEASED"
        assert mailable.status == "PASSED"
        assert configured.status == "SUPPRESSED"
        assert configured.reason_codes_json == ["SUPP_STATE_EXCLUDED", "SUPP_CONTACT_FREQ"]
        assert summary.reason_breakdown["SUPP_STATE_EXCLUDED"] == 1
        assert summary.reason_breakdown["SUPP_CONTACT_FREQ"] == 1
        assert db.query(RunStepMetric).filter_by(run_id=run.id, step_name="SUPPRESSION").count() == 1

        repeated = suppress_run(db, run_id=run.id, partner_id=partner.id)
        assert repeated.suppressed_count == 2
        assert db.query(RunStepMetric).filter_by(run_id=run.id, step_name="SUPPRESSION").count() == 1
    finally:
        db.close()


def test_configured_exclusions_are_scoped_to_product_and_ruleset_version() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        first = RulesetVersion(version_number=9201, validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={})
        second = RulesetVersion(version_number=9202, validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={})
        db.add_all([first, second])
        db.flush()
        first_term = SuppressionRule(ruleset_version_id=first.id, product_code="TERM_LIFE", excluded_states_json=["NY"], contact_frequency_days=30)
        db.add_all([
            first_term,
            SuppressionRule(ruleset_version_id=first.id, product_code="WHOLE_LIFE", excluded_states_json=["CA"], contact_frequency_days=30),
            SuppressionRule(ruleset_version_id=second.id, product_code="TERM_LIFE", excluded_states_json=["TX"], contact_frequency_days=30),
        ])
        db.commit()

        record = {"state": "NY", "last_mailed_date": "2026-01-01"}
        assert find_configured_exclusions(db, record, ruleset_version_id=first.id, product_code="TERM_LIFE", as_of="2026-12-09") == [("SUPP_STATE_EXCLUDED", first_term.id)]
        assert find_configured_exclusions(db, record, ruleset_version_id=first.id, product_code="WHOLE_LIFE", as_of="2026-12-09") == []
        assert find_configured_exclusions(db, record, ruleset_version_id=second.id, product_code="TERM_LIFE", as_of="2026-12-09") == []
    finally:
        db.close()
