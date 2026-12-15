from datetime import datetime, timezone
import uuid

import pytest
from pydantic import ValidationError

from app.api.v1.campaigns import CampaignCreate
from app.api.v1.partners import PartnerCreate
from app.db.models import Campaign, LandingFile, Partner, PartnerLayout
from app.db.session import SessionLocal
from app.services.landing_intake import scan_landings, schedule_is_due
from app.services.storage import storage_client
from app.worker.celery_app import process_pipeline


def test_schedule_matching_uses_partner_delivery_cron() -> None:
    monday = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
    tuesday = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)

    assert schedule_is_due("0 6 * * 1", monday)
    assert not schedule_is_due("0 6 * * 1", tuesday)
    assert not schedule_is_due("not-a-cron", monday)


def test_partner_and_campaign_schedule_configuration_rejects_invalid_cron() -> None:
    with pytest.raises(ValidationError):
        PartnerCreate(code="BANK", name="Bank", delivery_schedule_cron="not-a-cron")
    with pytest.raises(ValidationError):
        CampaignCreate(
            partner_id=1,
            name="Campaign",
            product_code="TEST",
            max_mail_quantity=100,
            control_group_pct=5,
            drop_date="2026-12-15",
            run_schedule_cron="not-a-cron",
        )


def test_landing_scan_queues_once_and_marks_same_checksum_duplicate(monkeypatch) -> None:
    db = SessionLocal()
    queued: list[str] = []
    monkeypatch.setattr(process_pipeline, "delay", lambda run_id: queued.append(run_id))
    try:
        code = f"AUTO_TEST_{uuid.uuid4().hex[:8].upper()}"
        partner = Partner(
            code=code,
            name="Automated Intake Test Partner",
            delivery_schedule_cron="0 6 * * 1",
            landing_prefix=f"landing/{code}",
        )
        db.add(partner)
        db.flush()
        db.add(PartnerLayout(
            partner_id=partner.id,
            version=1,
            file_format="CSV",
            column_map_json={
                "FNAME": "first_name",
                "LNAME": "last_name",
                "ADDR": "address_1",
                "CITY": "city",
                "STATE": "state",
                "ZIP": "zip",
            },
            is_active=True,
        ))
        campaign = Campaign(
            partner_id=partner.id,
            name="Automated Intake Test Campaign",
            product_code="TEST",
            run_schedule_cron=None,
        )
        db.add(campaign)
        db.flush()
        filename = "AUTOMATED_INTAKE_TEST_PARTNER_PROSPECTS_20261207.csv"
        object_key = f"{partner.landing_prefix}/{campaign.id}/{filename}"
        monkeypatch.setattr(storage_client, "last_modified", lambda key: datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc))
        layout = (
            db.query(PartnerLayout)
            .filter(PartnerLayout.partner_id == partner.id, PartnerLayout.is_active.is_(True))
            .order_by(PartnerLayout.version.desc())
            .first()
        )
        values = {
            "first_name": "Ava",
            "last_name": f"Stone{uuid.uuid4().hex[:6]}",
            "address_1": "1 Main St",
            "city": "Chicago",
            "state": "IL",
            "zip": "60601",
            "dob": "1985-01-01",
        }
        columns = list(layout.column_map_json)
        content = (
            (",".join(columns) + "\n" + ",".join(values.get(layout.column_map_json[column], "") for column in columns) + "\n")
            .encode()
        )
        storage_client.put_bytes(object_key, content)

        first = scan_landings(db, when=datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc))
        second = scan_landings(db, when=datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc))

        assert first["queued"] == 1
        assert len(queued) == 1
        assert second["queued"] == 0
        assert second["duplicates"] == first["duplicates"] + 1
        assert db.query(LandingFile).filter(LandingFile.object_key == object_key).count() == 1
    finally:
        db.close()
