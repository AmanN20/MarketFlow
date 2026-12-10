import json
import uuid
from datetime import datetime, timedelta, timezone

from app.core.logging import redact_pii
from app.db.models import AuditLog, Campaign, Notification, Partner, ProspectRecord, RecordLineage, RulesetVersion, Run
from app.db.session import SessionLocal
from app.services.observability import monitor_runs, purge_expired_runs


def test_structured_log_redaction_handles_nested_pii() -> None:
    payload = redact_pii(None, None, {"event": "test", "record": {"first_name": "Jane", "address_1": "123 MAIN ST"}, "items": [{"zip_code": "60601"}]})
    assert payload["record"] == {"first_name": "[REDACTED]", "address_1": "[REDACTED]"}
    assert payload["items"] == [{"zip_code": "[REDACTED]"}]


def test_retention_purge_removes_run_pii_and_audits_metadata() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    try:
        partner = db.query(Partner).join(Campaign, Campaign.partner_id == Partner.id).order_by(Partner.id).first()
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert campaign is not None and ruleset is not None
        created_at = datetime.now(timezone.utc) - timedelta(days=10)
        db.add(Run(
            id=run_id,
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="retention-test.csv",
            raw_file_uri="PURGED",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="COMPLETED",
            created_at=created_at,
        ))
        db.flush()
        record_id = str(uuid.uuid4())
        db.add(ProspectRecord(id=record_id, run_id=run_id, partner_id=partner.id, raw_row_num=1, status="MAILED", final_step="OUTPUT", match_key="retention-key", first_name="Jane"))
        db.add(RecordLineage(record_id=record_id, run_id=run_id, step_name="OUTPUT", status="MAILED", before_snapshot_json={"first_name": "Jane"}, after_snapshot_json={"first_name": "Jane"}))
        db.commit()

        result = purge_expired_runs(db, retention_days=5, now=datetime.now(timezone.utc), requested_by=None)

        assert result["purged"] == 1
        refreshed = db.query(Run).filter(Run.id == run_id).one()
        assert refreshed.data_purged is True
        assert refreshed.raw_file_name == "PURGED"
        assert db.query(ProspectRecord).filter(ProspectRecord.run_id == run_id).count() == 0
        assert db.query(RecordLineage).filter(RecordLineage.run_id == run_id).count() == 0
        audit = db.query(AuditLog).filter(AuditLog.action == "DATA_RETENTION_PURGED", AuditLog.entity_id == run_id).one()
        assert audit.new_value_json == {"retention_days": 5, "records_removed": 1, "lineage_removed": 1}
        assert "Jane" not in json.dumps(audit.new_value_json)
    finally:
        db.close()


def test_monitor_runs_creates_idempotent_stalled_alert() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    try:
        partner = db.query(Partner).join(Campaign, Campaign.partner_id == Partner.id).order_by(Partner.id).first()
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert campaign is not None and ruleset is not None
        db.add(Run(
            id=run_id,
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="slow-run.csv",
            raw_file_uri="PURGED",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="QUEUED",
            current_step="INTAKE",
            created_at=datetime.now(timezone.utc) - timedelta(minutes=120),
        ))
        db.commit()

        first = monitor_runs(db, now=datetime.now(timezone.utc))
        second = monitor_runs(db, now=datetime.now(timezone.utc))

        assert first["alerts_created"] >= 1
        assert second["alerts_created"] == 0
        assert db.query(Notification).filter(Notification.run_id == run_id, Notification.event_type == "RUN_STALLED").count() >= 1
    finally:
        db.close()
