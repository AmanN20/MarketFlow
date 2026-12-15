"""Automated partner landing discovery and idempotent run creation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import PurePosixPath
import re

from sqlalchemy.orm import Session
from croniter import croniter

from app.api.v1.runs import SUPPORTED_EXTENSIONS, intake_context, check_file, _inspect_file, _intake_reason, _matching_layouts
from app.db.models import (
    Campaign,
    LandingFile,
    Partner,
    PartnerLayout,
    RulesetVersion,
    Run,
)
from app.services.rulesets import published_ruleset_for
from app.services.pipelines import latest, pin_pipeline, stage_settings
from app.services.audit import log_audit
from app.services.notifications import notify_run_event
from app.services.storage import storage_client
from app.services.reference_scope import GLOBAL_SAFEGUARD_TYPES, pinned_reference_versions, selected_reference_versions
from app.services.file_intake import prospect_filename_error


def partner_landing_prefix(partner: Partner, campaign: Campaign) -> str:
    base = (partner.landing_prefix or f"landing/{partner.code}").strip("/")
    return f"{base}/{campaign.id}"


def schedule_is_due(expression: str | None, when: datetime) -> bool:
    """Legacy helper retained for callers; landing scans no longer use it as a gate."""
    if not expression:
        return False
    try:
        return croniter.match(expression, when)
    except (TypeError, ValueError):
        return False


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", value)


def _received_date(when: datetime) -> str:
    return when.astimezone(timezone.utc).date().isoformat()


def _create_run(
    db: Session,
    *,
    partner: Partner,
    campaign: Campaign,
    object_key: str,
    data: bytes,
    when: datetime,
    initial_rejection_reason: str | None = None,
    received_date: str | None = None,
) -> tuple[Run, str | None]:
    file_name = PurePosixPath(object_key).name
    extension = PurePosixPath(file_name).suffix.lower()
    received_date = received_date or _received_date(when)
    rejection_reason = initial_rejection_reason or prospect_filename_error(file_name, partner, received_date)
    ruleset = published_ruleset_for(db, partner_id=partner.id)
    if not ruleset:
        raise ValueError("No published ruleset is available for automated intake")
    pipeline, layout, policy, fixed = intake_context(db, partner.id)
    if not rejection_reason:
        try:
            if extension not in SUPPORTED_EXTENSIONS:
                raise ValueError("Only CSV and XLSX files are supported.")
            if policy:
                check_file(file_name, len(data), layout, policy, validate_filename=False)
            columns, row_count = _inspect_file(data, extension, policy)
            matches = _matching_layouts(db, partner.id, extension, columns, ruleset, fixed_layout=fixed)
            layout = next((candidate for candidate in matches if candidate.partner_id == partner.id), layout)
            if fixed and not matches:
                raise ValueError("File headers do not match the published Widget 1 layout.")
            rejection_reason = _intake_reason(data, extension, layout, ruleset, (columns, row_count))
        except Exception as exc:
            rejection_reason = str(exc) if isinstance(exc, ValueError) else "File is corrupt or unreadable"
    checksum = storage_client.sha256_bytes(data)
    storage_uri = storage_client.put_bytes(
        f"raw/{partner.id}/{campaign.id}/automated_{checksum[:16]}_{_safe_name(file_name)}", data
    )
    available = pinned_reference_versions(db, campaign.product_code, partner.id)
    if not rejection_reason and {key.split(":", 1)[0] for key in available} & GLOBAL_SAFEGUARD_TYPES != GLOBAL_SAFEGUARD_TYPES:
        raise ValueError("Approved global deceased and do-not-mail datasets are required for automated intake")
    reference_version_ids = selected_reference_versions(db, campaign.product_code, set(), partner.id)
    run = Run(
        partner_id=partner.id,
        campaign_id=campaign.id,
        product_code=campaign.product_code.strip().upper(),
        campaign_target_states_json=campaign.target_states_json or [],
        ruleset_version_id=ruleset.id,
        layout_version_id=layout.id if layout else None,
        reference_version_ids=reference_version_ids,
        status="REJECTED_INTAKE" if rejection_reason else "QUEUED",
        current_step="INTAKE",
        raw_file_name=file_name,
        raw_file_uri=storage_uri,
        raw_checksum_sha256=checksum,
        received_date=received_date,
        intake_rejection_reason=rejection_reason,
    )
    db.add(run)
    db.flush()
    pin_pipeline(db, run, pipeline)
    log_audit(
        db,
        user_id=None,
        action="AUTOMATED_FILE_REJECTED" if rejection_reason else "AUTOMATED_FILE_QUEUED",
        entity_type="RUN",
        entity_id=run.id,
        new_value={
            "partner_id": partner.id,
            "campaign_id": campaign.id,
            "file_name": file_name,
            "checksum_sha256": checksum,
            "status": run.status,
            "rejection_reason": rejection_reason,
        },
    )
    if rejection_reason:
        notify_run_event(db, run, "RUN_REJECTED")
    return run, rejection_reason


def scan_landings(db: Session, *, when: datetime | None = None) -> dict:
    """Discover due landing files, create immutable runs, and enqueue processing."""
    when = when or datetime.now(timezone.utc)
    discovered = queued = rejected = duplicates = skipped = 0
    queued_run_ids: list[str] = []
    partners = db.query(Partner).filter(Partner.is_active.is_(True)).order_by(Partner.id).all()
    for partner in partners:
        campaigns = db.query(Campaign).filter(Campaign.partner_id == partner.id).all()
        for campaign in campaigns:
            prefix = partner_landing_prefix(partner, campaign)
            for object_key in storage_client.list_keys(prefix):
                extension = PurePosixPath(object_key).suffix.lower()
                if extension not in SUPPORTED_EXTENSIONS:
                    skipped += 1
                    continue
                discovered += 1
                file_name = PurePosixPath(object_key).name
                source_received_at = storage_client.last_modified(object_key) or when
                received_date = _received_date(source_received_at)
                filename_error = prospect_filename_error(file_name, partner, received_date)
                data = storage_client.get_bytes(object_key)
                checksum = storage_client.sha256_bytes(data)
                seen = (
                    db.query(LandingFile)
                    .filter(
                        LandingFile.partner_id == partner.id,
                        LandingFile.campaign_id == campaign.id,
                        LandingFile.checksum_sha256 == checksum,
                    )
                    .first()
                )
                existing_run = (
                    db.query(Run)
                    .filter(
                        Run.partner_id == partner.id,
                        Run.campaign_id == campaign.id,
                        Run.raw_checksum_sha256 == checksum,
                    )
                    .first()
                )
                if seen or existing_run:
                    if not seen:
                        db.add(
                            LandingFile(
                                partner_id=partner.id,
                                campaign_id=campaign.id,
                                object_key=object_key,
                                file_name=PurePosixPath(object_key).name,
                                checksum_sha256=checksum,
                                status="DUPLICATE",
                                run_id=existing_run.id if existing_run else None,
                                processed_at=when,
                            )
                        )
                    duplicates += 1
                    continue
                landing_file = LandingFile(
                    partner_id=partner.id,
                    campaign_id=campaign.id,
                    object_key=object_key,
                    file_name=PurePosixPath(object_key).name,
                    checksum_sha256=checksum,
                    status="DISCOVERED",
                )
                db.add(landing_file)
                db.flush()
                try:
                    run, rejection_reason = _create_run(
                        db,
                        partner=partner,
                        campaign=campaign,
                        object_key=object_key,
                        data=data,
                        when=when,
                        initial_rejection_reason=filename_error,
                        received_date=received_date,
                    )
                    landing_file.run_id = run.id
                    landing_file.status = "REJECTED_INTAKE" if rejection_reason else "QUEUED"
                    landing_file.processed_at = when
                    if rejection_reason:
                        rejected += 1
                    else:
                        queued += 1
                        queued_run_ids.append(run.id)
                except Exception:
                    landing_file.status = "FAILED"
                    landing_file.processed_at = when
                    raise
    db.commit()
    if queued_run_ids:
        from app.worker.celery_app import process_pipeline

        for run_id in queued_run_ids:
            process_pipeline.delay(run_id)
    return {
        "discovered": discovered,
        "queued": queued,
        "rejected": rejected,
        "duplicates": duplicates,
        "skipped": skipped,
        "run_ids": queued_run_ids,
    }
