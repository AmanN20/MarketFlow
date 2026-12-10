from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Campaign, Partner, RulesetVersion, Run, RunStepMetric, ToleranceRule
from app.db.session import Base
from app.services.tolerance import evaluate_run_tolerances


def test_tolerance_evaluation_uses_partner_override_and_persists_status() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        partner = Partner(code="TOL_BANK", name="Tolerance Bank")
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Tolerance Campaign", product_code="TEST")
        ruleset = RulesetVersion(version_number=9201, validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={})
        db.add_all([campaign, ruleset])
        db.flush()
        run = Run(id="tolerance-run", partner_id=partner.id, campaign_id=campaign.id, ruleset_version_id=ruleset.id, raw_file_name="tolerance.csv", raw_file_uri="raw/tolerance.csv", raw_checksum_sha256="e" * 64)
        db.add(run)
        db.flush()
        db.add_all([
            ToleranceRule(ruleset_version_id=ruleset.id, step_name="DEDUPLICATION", metric_name="reject_rate", warn_threshold_pct=5, stop_threshold_pct=10),
            ToleranceRule(ruleset_version_id=ruleset.id, partner_id=partner.id, step_name="DEDUPLICATION", metric_name="reject_rate", warn_threshold_pct=2, stop_threshold_pct=4),
            RunStepMetric(run_id=run.id, step_name="DEDUPLICATION", metric_name="reject_rate", in_count=100, passed_count=94, rejected_count=6),
        ])
        db.commit()

        results = evaluate_run_tolerances(db, run_id=run.id)
        db.commit()

        assert len(results) == 1
        assert results[0].tolerance_status == "STOP"
        assert results[0].rate_pct == 6
        assert results[0].warn_threshold_pct == 2
        assert results[0].stop_threshold_pct == 4
        assert results[0].tolerance_rule_id is not None
        assert db.query(RunStepMetric).filter_by(run_id=run.id).one().tolerance_status == "STOP"
        assert run.status == "NEEDS_REVIEW"
    finally:
        db.close()


def test_tolerance_thresholds_are_configuration_driven_and_strictly_exceeded() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        partner = Partner(code="BOUNDARY_BANK", name="Boundary Bank")
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Boundary Campaign", product_code="TEST")
        ruleset = RulesetVersion(version_number=9202, validation_rules_json={}, hygiene_rules_json={}, match_key_config_json={}, scoring_config_json={})
        db.add_all([campaign, ruleset])
        db.flush()
        run = Run(
            id="boundary-run",
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="boundary.csv",
            raw_file_uri="raw/boundary.csv",
            raw_checksum_sha256="f" * 64,
        )
        db.add(run)
        db.add(ToleranceRule(
            ruleset_version_id=ruleset.id,
            step_name="VALIDATION",
            metric_name="reject_rate",
            warn_threshold_pct=5,
            stop_threshold_pct=10,
        ))
        db.add(RunStepMetric(
            run_id=run.id,
            step_name="VALIDATION",
            metric_name="reject_rate",
            in_count=20,
            passed_count=19,
            rejected_count=1,
        ))
        db.commit()

        result = evaluate_run_tolerances(db, run_id=run.id)[0]

        assert result.rate_pct == 5
        assert result.tolerance_status == "OK"
        assert run.status == "QUEUED"
    finally:
        db.close()
