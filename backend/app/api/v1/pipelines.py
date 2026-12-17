from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, require_roles
from app.core.logging import logger
from app.db.models import ClientInstructions, CustomWidgetDefinition, SeedAddressFile, MemberPopulation, Campaign, PartnerLayout, PipelineConfiguration, ToleranceRule, Partner, PipelineVersion, PipelineWidget, ReferenceVersion, RulesetVersion, User, WidgetRelease
from app.db.session import get_db
from app.services.widget_library import TEMPLATES, bound_widgets, catalog, resolve_widgets, serialize_widget, validate_settings
from app.services.file_intake import policy_for
from app.services import hygiene
from app.services.pipeline_execution import MAIL_OUTPUT_FIELDS, REJECT_OUTPUT_FIELDS
from app.services.audit import log_audit
from app.services.rulesets import published_ruleset_for
from app.services.pipeline_stages import DEFAULT_STEPS, REQUIRED_STEPS, PIPELINE_STAGES, validate_plan
from app.services.pipelines import AGE_SOURCE_KEY, latest, skipped_steps, stage_settings
from app.services.storage import storage_client
from app.services.reference_scope import client_suppression_owner, client_suppression_storage_key, suppression_owner_partner_id
from app.services.state_codes import STATE_NAME_TO_CODE
from app.services.custom_widgets import validate_settings as validate_custom_settings, validate_source as validate_custom_source

router = APIRouter(prefix="/api/v1/pipelines", tags=["Pipelines"])


def editor_settings(db, version):
    """Hide retired standalone stages while preserving their active settings."""
    settings = stage_settings(db, version)
    legacy = settings.pop("MATCH_KEY", None)
    if legacy and legacy.get("ruleset_id") and not settings.get("MEMBER_MATCH", {}).get("ruleset_id"):
        settings.setdefault("MEMBER_MATCH", {})["ruleset_id"] = legacy["ruleset_id"]
    settings.pop("POST_AUDIT", None)
    settings.pop("TOLERANCE", None)
    fulfilment = settings.get("FULFILMENT_QC")
    if fulfilment:
        fulfilment.pop("expected_quantity", None)
        fulfilment.pop("count_tolerance", None)
    return settings


def editor_steps(steps):
    return [step for step in steps if step not in {"MATCH_KEY", "POST_AUDIT", "TOLERANCE"}]


def designer_steps(steps):
    """Restore the member universe flow in existing editable pipelines."""
    result = editor_steps(steps)
    if "UNIVERSE" not in result:
        anchor = "MEMBER_MATCH" if "MEMBER_MATCH" in result else "PROSPECT_SPLIT" if "PROSPECT_SPLIT" in result else "SELECTION"
        result.insert(result.index(anchor) if anchor in result else len(result) - 1, "UNIVERSE")
    if "PROSPECT_SPLIT" not in result:
        anchor = "MEMBER_MATCH" if "MEMBER_MATCH" in result else "UNIVERSE"
        result.insert(result.index(anchor) + 1, "PROSPECT_SPLIT")
    return result


class Plan(BaseModel):
    base_id: int | None = None
    steps: list[str] = Field(min_length=2, max_length=32)
    member_action: str = "classify"
    skipped_steps: list[str] = Field(default_factory=list)
    stage_settings: dict[str, dict] | None = None
    widgets: dict[str, int] = Field(default_factory=dict)


def s3_postal_objects(ref_type):
    if storage_client.backend != "s3":
        return []
    try:
        prefix = f"reference/{ref_type.lower()}"
        return sorted(key for key in storage_client.list_keys(prefix) if key.lower().endswith((".csv", ".parquet")))
    except Exception:
        return []


def s3_member_objects(partner):
    if storage_client.backend != "s3":
        return []
    prefix = f"reference/{partner.code}/member-holdings"
    try:
        return sorted(key for key in storage_client.list_keys(prefix)
                      if key.startswith(prefix + "/") and key.lower().endswith(".csv"))
    except Exception:
        return []


def migrate_client_suppression_objects(db, partner):
    """Move legacy client-list objects under the partner-code reference prefix."""
    if storage_client.backend != "s3":
        return
    changed = False
    versions = db.query(ReferenceVersion).filter_by(
        ref_type="CLIENT_SUPPRESSION", partner_id=partner.id, status="PUBLISHED", is_active=True
    ).all()
    for reference in versions:
        key = client_suppression_storage_key(
            partner.code, reference.dataset_name, reference.version_number, reference.original_file_name
        )
        target_uri = f"s3://{storage_client.bucket}/{key}"
        if reference.storage_uri == target_uri:
            continue
        try:
            content = storage_client.get_bytes(reference.storage_uri)
            reference.storage_uri = storage_client.put_bytes(key, content)
            changed = True
        except Exception as exc:
            logger.warning("client_suppression_storage_migration_failed", reference_id=reference.id,
                           partner_id=partner.id, error_type=type(exc).__name__)
    if changed:
        db.commit()


def state(db, partner_id):
    current = latest(db, partner_id)
    published = latest(db, partner_id, "PUBLISHED")
    rules = published_ruleset_for(db, partner_id=partner_id)
    refs = db.query(ReferenceVersion).filter_by(is_active=True, status="PUBLISHED").order_by(ReferenceVersion.id).all()
    partner = db.get(Partner, partner_id)
    if partner:
        migrate_client_suppression_objects(db, partner)
    campaigns = db.query(Campaign).filter_by(partner_id=partner_id).order_by(Campaign.id).all()
    products = {c.product_code for c in campaigns}
    suppression_types = {"DECEASED", "DO_NOT_MAIL", "PRIOR_RESPONDERS", "POLICYHOLDERS"}
    visible_references = [r for r in refs if (
        (r.ref_type == "CLIENT_SUPPRESSION" and client_suppression_owner(db, r) == partner_id)
        or (r.ref_type in suppression_types and suppression_owner_partner_id(db, r) in {None, partner_id} and (r.product_code is None or r.product_code in products))
        or (r.ref_type in {"CASS", "NCOA"} and r.partner_id in {None, partner_id})
        or r.ref_type not in suppression_types | {"CLIENT_SUPPRESSION", "CASS", "NCOA"}
    )]
    csi = db.query(ClientInstructions).filter_by(partner_id=partner_id,status="PUBLISHED").order_by(ClientInstructions.id.desc()).first()
    current_steps = designer_steps(current.steps) if current else DEFAULT_STEPS
    needs_migration = bool(current and current_steps != editor_steps(current.steps))
    custom_rows = db.query(WidgetRelease, CustomWidgetDefinition).join(
        CustomWidgetDefinition, CustomWidgetDefinition.widget_release_id == WidgetRelease.id
    ).filter((WidgetRelease.partner_id == partner_id) | WidgetRelease.partner_id.is_(None)).order_by(WidgetRelease.id.desc()).all()
    custom_release_ids = {release.id for release, _ in custom_rows}
    custom_library = [{"id": release.id, "step": release.step, "name": release.name, "category": release.category,
        "stage_key": definition.stage_key, "widget_key": definition.widget_key, "execution_mode": definition.execution_mode,
        "source_code": definition.source_code, "description": definition.description,
        "input_description": definition.input_description, "output_description": definition.output_description,
        "data_owner": definition.data_owner, "settings_schema": definition.settings_schema_json or [],
        "settings": release.settings or {}, "version": release.version, "status": release.status,
        "partner_id": release.partner_id, "custom": True} for release, definition in custom_rows]
    stage_operations = {name: list(ops) for name, ops in PIPELINE_STAGES.items()}
    shown_custom_steps = set(current_steps)
    shown_custom_steps.update(release.step for release, _ in custom_rows if release.status == "PUBLISHED")
    for release, definition in custom_rows:
        if release.step in shown_custom_steps and release.step not in stage_operations[definition.stage_key]:
            stage_operations[definition.stage_key].append(release.step)
    standard_widgets = [serialize_widget(w) for w in catalog(db, partner_id)
                        if w.id not in custom_release_ids and w.step not in {"MATCH_KEY", "POST_AUDIT", "TOLERANCE"}]
    return {"stages": [{"name": name, "operations": ops} for name, ops in stage_operations.items()],
            "required_steps": REQUIRED_STEPS, "stage_settings": editor_settings(db, current), "skipped_steps": [s for s in skipped_steps(db, current) if s not in {"MATCH_KEY", "POST_AUDIT", "TOLERANCE"}], "library": standard_widgets + custom_library,
            "widgets": {step: w.id for step, w in bound_widgets(db, current.id).items() if step not in {"MATCH_KEY", "POST_AUDIT", "TOLERANCE"}} if current else {},
            "configuration": {
                "client_instructions": {"version": csi.id, **csi.flags} if csi else {},
                "seed_files": [{"id": x.id, "filename": x.filename, "rows": x.record_count} for x in db.query(SeedAddressFile.id, SeedAddressFile.filename, SeedAddressFile.record_count).filter_by(partner_id=partner_id, status="PUBLISHED").order_by(SeedAddressFile.id.desc())],
                "member_populations": [{"id": x.id, "filename": x.filename, "rows": x.record_count} for x in db.query(MemberPopulation.id, MemberPopulation.filename, MemberPopulation.record_count).filter_by(partner_id=partner_id, status="PUBLISHED").order_by(MemberPopulation.id.desc())],
                "member_s3_files": [{"key": key, "filename": key.rsplit("/", 1)[-1]} for key in s3_member_objects(partner)],
                "hygiene_defaults": {"prefixes": hygiene.DEFAULT_PREFIXES, "suffixes": hygiene.DEFAULT_SUFFIXES,
                    "directionals": hygiene.DEFAULT_DIRECTIONALS, "street_abbreviations": hygiene.DEFAULT_STREET_ABBREVIATIONS,
                    "unit_abbreviations": hygiene.DEFAULT_UNIT_ABBREVIATIONS, "unit_designators": hygiene.DEFAULT_UNIT_DESIGNATORS,
                    "combined_address_fields": hygiene.DEFAULT_COMBINED_ADDRESS_FIELDS},
                "outputs": {"Mail CSV": MAIL_OUTPUT_FIELDS + ("spoken_key",), "Rejects CSV": REJECT_OUTPUT_FIELDS + ("spoken_key",)},
                "valid_states": [{"name": name.title(), "code": code} for name, code in STATE_NAME_TO_CODE.items()],
                "landing": partner.landing_prefix, "delivery_schedule": partner.delivery_schedule_cron,
                "layouts": [{"id": x.id, "display_name": x.display_name, "version": x.version, "format": x.file_format, "mapping": x.column_map_json, "intake": policy_for(db,x), "active": x.is_active}
                            for x in db.query(PartnerLayout).filter_by(partner_id=partner_id).order_by(PartnerLayout.version.desc())],
                "campaigns": [{"id": c.id, "name": c.name, "campaign_code": c.campaign_code, "offer_code": c.offer_code, "product": c.product_code, "states": c.target_states_json,
                               "cap": c.max_mail_quantity, "control_pct": c.control_group_pct, "drop_date": c.drop_date,
                               "schedule": c.run_schedule_cron} for c in campaigns],
                "tolerances": [{"step": t.step_name, "metric": t.metric_name, "warn": t.warn_threshold_pct,
                                "stop": t.stop_threshold_pct, "scope": "Partner" if t.partner_id else "Global"}
                               for t in db.query(ToleranceRule).filter_by(ruleset_version_id=rules.id).filter(
                                   (ToleranceRule.partner_id == partner_id) | ToleranceRule.partner_id.is_(None))
                               .order_by(ToleranceRule.id.desc())] if rules else [],
                "rulesets": [{"id": r.id, "version": r.version_number, "partner_id": r.partner_id, "section_key": r.section_key or "ALL", "display_name": f"{r.partner.name} v{r.version_number}" if r.partner else f"Global v{r.version_number}", "tolerance_rules": [{"partner_id": t.partner_id, "step_name": t.step_name, "metric_name": t.metric_name, "warn_threshold_pct": t.warn_threshold_pct, "stop_threshold_pct": t.stop_threshold_pct} for t in db.query(ToleranceRule).filter_by(ruleset_version_id=r.id).all()], "VALIDATION": r.validation_rules_json, "POST_AUDIT": r.validation_rules_json,
                             "HYGIENE": r.hygiene_rules_json, "MATCH_KEY": r.match_key_config_json,
                             "DEDUPLICATION": r.match_key_config_json, "SELECTION": r.scoring_config_json} for r in db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED", (RulesetVersion.partner_id == partner_id) | RulesetVersion.partner_id.is_(None)).order_by(RulesetVersion.version_number.desc())],
                "ruleset": rules.version_number if rules else None,
                "references": [{"id": r.id, "type": r.ref_type, "product": r.product_code, "partner_id": client_suppression_owner(db, r) if r.ref_type == "CLIENT_SUPPRESSION" else suppression_owner_partner_id(db, r) if r.ref_type in suppression_types else r.partner_id, "rows": r.record_count, "file": r.original_file_name, "name": r.dataset_name,
                                "version": r.version_number} for r in visible_references],
                "s3_references": {"CASS": s3_postal_objects("CASS"), "NCOA": s3_postal_objects("NCOA")},
            }, "id": current.id if current else None, "published_id": published.id if published else None,
            "status": current.status if current else "DEFAULT", "steps": current_steps, "needs_migration": needs_migration,
            "member_action": current.member_action if current else "classify"}


@router.get("/{partner_id}")
def read_pipeline(partner_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.get(Partner, partner_id):
        raise HTTPException(404, "Partner not found")
    return state(db, partner_id)


@router.get("/{partner_id}/versions")
def pipeline_history(partner_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.get(Partner, partner_id):
        raise HTTPException(404, "Partner not found")
    partner = db.get(Partner, partner_id)
    versions = db.query(PipelineVersion).filter_by(partner_id=partner_id).order_by(PipelineVersion.id.asc()).all()
    return [{"id": v.id, "version_number": index, "name": f"{partner.name} v{index}", "status": v.status, "steps": editor_steps(v.steps), "member_action": v.member_action,
             "stage_settings": editor_settings(db, v), "skipped_steps": [s for s in skipped_steps(db, v) if s not in {"MATCH_KEY", "POST_AUDIT", "TOLERANCE"}]} for index, v in enumerate(versions, start=1)]


def validate_stage(db, partner_id, step, settings, *, draft=False):
    for key in ("ruleset_id", "threshold_ruleset_id"):
        if key in settings:
            ruleset = db.get(RulesetVersion, settings[key]) if type(settings[key]) is int else None
            if ruleset and ruleset.partner_id not in (None, partner_id):
                raise ValueError("Select a ruleset published for this partner or a global ruleset.")
            if key == "threshold_ruleset_id" and (
                not ruleset or ruleset.status != "PUBLISHED"
                or (ruleset.section_key or "ALL") not in {"ALL", "TOLERANCE"}
            ):
                raise ValueError("Select a published Tolerance ruleset for this pipeline stage.")
            if key == "ruleset_id" and step in {"MEMBER_MATCH", "DEDUPLICATION"} and ruleset and (ruleset.status != "PUBLISHED" or ruleset.section_key not in {"MATCHING", "ALL"}):
                raise ValueError("Select a published matching ruleset for the match key.")
    if step in {"CASS", "NCOA"}:
        s3_key = settings.get("reference_s3_key")
        reference_id = settings.get("reference_id")
        if s3_key and reference_id is not None:
            raise ValueError("Choose either a registered reference or an S3 object, not both.")
        if s3_key:
            prefix = f"reference/{step.lower()}/"
            if not isinstance(s3_key, str) or not s3_key.startswith(prefix) or not s3_key.lower().endswith((".csv", ".parquet")):
                raise ValueError(f"Choose a CSV or Parquet S3 object under {prefix}.")
            if storage_client.backend != "s3" or s3_key not in s3_postal_objects(step):
                raise ValueError("The selected postal reference is not available in S3.")
        elif reference_id is not None:
            reference = db.get(ReferenceVersion, reference_id) if type(reference_id) is int else None
            if not reference or reference.ref_type != step or reference.status != "PUBLISHED" or not reference.is_active or reference.partner_id not in (None, partner_id):
                raise ValueError("Select an active postal reference published globally or for this partner.")
    if step == "UNIVERSE":
        s3_key = settings.get("member_s3_key")
        population_id = settings.get("population_id")
        if s3_key and population_id is not None:
            raise ValueError("Choose either a database member file or an S3 object, not both.")
        if s3_key:
            partner = db.get(Partner, partner_id)
            prefix = f"reference/{partner.code}/member-holdings/"
            if (not isinstance(s3_key, str) or not s3_key.startswith(prefix)
                    or not s3_key.lower().endswith(".csv") or s3_key not in s3_member_objects(partner)):
                raise ValueError(f"Choose a CSV object under {prefix}.")
            if set(settings) - {"member_s3_key", "max_member_records"}:
                raise ValueError("Unexpected file configuration.")
            if "max_member_records" in settings and (type(settings["max_member_records"]) is not int or settings["max_member_records"] < 0):
                raise ValueError("Maximum existing-customer records must be a non-negative whole number.")
            return
    files = {"UNIVERSE": (MemberPopulation, "population_id"), "SEED_BUILD": (SeedAddressFile, "seed_id")}
    if step in files:
        if step == "SEED_BUILD" and not settings:
            return
        if draft and not settings:
            return
        if draft and step == "UNIVERSE" and settings.get("population_id") is None:
            return
        model, field = files[step]
        source_id = settings.get(field)
        source = db.query(model.id, model.record_count).filter_by(id=source_id, partner_id=partner_id,
            status="PUBLISHED").first() if type(source_id) is int else None
        if not source:
            raise ValueError("Select a published file for this partner.")
        expected = {field}
        if step == "UNIVERSE":
            if "max_member_records" in settings:
                expected.add("max_member_records")
                if type(settings["max_member_records"]) is not int or settings["max_member_records"] < 0:
                    raise ValueError("Maximum existing-customer records must be a non-negative whole number.")
        if step == "SEED_BUILD":
            expected.update(("quantity", "interval", "cap_mode"))
            if type(settings.get("quantity")) is not int or not 1 <= settings["quantity"] <= source.record_count:
                raise ValueError("Choose a test-copy count within the published file size.")
            if type(settings.get("interval")) is not int or settings["interval"] < 1 or settings.get("cap_mode") not in ("inside", "additional"):
                raise ValueError("Choose positive spacing and a valid quantity rule.")
        if set(settings) != expected:
            raise ValueError("Unexpected file configuration.")
    elif step == "MEDIA_LINK":
        if not settings:
            if draft:
                return
            raise ValueError("Choose one campaign for the Media link stage.")
        if set(settings) - {"media_id", "campaign_id", "campaign_ids"}:
            raise ValueError("Unexpected Media link setting.")
        campaign_id = settings.get("campaign_id")
        legacy_ids = settings.get("campaign_ids")
        if legacy_ids is not None:
            if (not isinstance(legacy_ids, list) or len(legacy_ids) != 1 or
                    any(type(value) is not int or value <= 0 for value in legacy_ids)):
                raise ValueError("Select exactly one campaign for this pipeline.")
            if campaign_id is not None:
                raise ValueError("Select one campaign using the campaign selector.")
            campaign_id = legacy_ids[0]
        if type(campaign_id) is not int or campaign_id <= 0:
            raise ValueError("Choose one campaign for the Media link stage.")
        if not db.query(Campaign.id).filter_by(id=campaign_id, partner_id=partner_id).first():
            raise ValueError("Select a campaign that belongs to this partner.")
    elif step == "INTAKE" and settings:
        lid = settings.get("layout_id")
        if set(settings) != {"layout_id"} or type(lid) is not int or not db.query(PartnerLayout.id).filter_by(
            id=lid, partner_id=partner_id).first():
            raise ValueError("Select an approved layout for this partner.")
    elif step == "STATE_FILTER":
        validate_settings(db, step, settings)
        campaign_id = settings.get("campaign_id")
        if campaign_id is not None and (type(campaign_id) is not int or not db.query(Campaign.id).filter_by(id=campaign_id, partner_id=partner_id).first()):
            raise ValueError("Select a campaign that belongs to this partner.")
    elif step == "SUPPRESSION":
        validate_settings(db, step, settings)
        selected_ids = settings.get("list_ids", [])
        products = {code for (code,) in db.query(Campaign.product_code).filter_by(partner_id=partner_id).all()}
        selected = db.query(ReferenceVersion).filter(ReferenceVersion.id.in_(selected_ids)).all() if selected_ids else []
        if any((ref.product_code is not None and ref.product_code not in products)
               or suppression_owner_partner_id(db, ref) not in {None, partner_id} for ref in selected):
            raise ValueError("Select suppression lists available to this partner's campaigns.")
    elif step == "CLIENT_SUPPRESSION":
        validate_settings(db, step, settings)
        selected_ids = settings.get("list_ids", [])
        if selected_ids:
            selected_refs = db.query(ReferenceVersion).filter(
                ReferenceVersion.id.in_(selected_ids),
                ReferenceVersion.ref_type == "CLIENT_SUPPRESSION",
                ReferenceVersion.status == "PUBLISHED",
                ReferenceVersion.is_active.is_(True),
            ).all()
            if len(selected_refs) != len(set(selected_ids)) or any(client_suppression_owner(db, ref) != partner_id for ref in selected_refs):
                raise ValueError("Select only published client suppression lists for this partner.")
    elif step == "FILE_STANDARDISATION":
        validate_settings(db, step, settings)
        ruleset_id = settings.get("ruleset_id")
        if ruleset_id is not None:
            ruleset = db.get(RulesetVersion, ruleset_id) if type(ruleset_id) is int else None
            if (not ruleset or ruleset.status != "PUBLISHED"
                    or (ruleset.section_key or "ALL") not in {"VALIDATION", "ALL"}
                    or ruleset.partner_id not in (None, partner_id)):
                raise ValueError("Select a published Validation ruleset for file standardisation.")
    else:
        validate_settings(db, step, settings)


@router.post("/{partner_id}/{action}")
def write_pipeline(partner_id: int, action: Literal["draft", "validate", "publish"], plan: Plan,
                   user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.query(Partner).filter_by(id=partner_id).with_for_update().first():
        raise HTTPException(404, "Partner not found")
    current = latest(db, partner_id)
    if (current.id if current else None) != plan.base_id:
        raise HTTPException(409, "Another admin saved this pipeline. Reload before editing.")
    if "MATCH_KEY" in plan.steps or (plan.stage_settings and "MATCH_KEY" in plan.stage_settings):
        raise HTTPException(422, "Match-key generation is part of Member Match and cannot be added as a separate stage.")
    custom_releases: dict[str, tuple[WidgetRelease, CustomWidgetDefinition]] = {}
    for step in plan.steps:
        if step in TEMPLATES:
            continue
        release_id = plan.widgets.get(step)
        release = db.get(WidgetRelease, release_id) if type(release_id) is int else None
        definition = db.get(CustomWidgetDefinition, release_id) if type(release_id) is int else None
        if (not release or not definition or release.step != step or release.status != "PUBLISHED"
                or release.partner_id not in (None, partner_id)):
            raise HTTPException(422, f"Choose a published custom widget version for {step}.")
        custom_releases[step] = (release, definition)
    # A custom widget belongs to the stage selected in the registry. Keep it
    # within that stage's place in the pipeline even if a plan is submitted
    # directly through the API instead of the designer.
    ordered_stage_names = list(PIPELINE_STAGES)
    stage_rank = {operation: rank for rank, operations in enumerate(PIPELINE_STAGES.values()) for operation in operations}
    custom_rank = {step: ordered_stage_names.index(definition.stage_key)
                   for step, (_, definition) in custom_releases.items()}
    ranks = [custom_rank.get(step, stage_rank.get(step, -1)) for step in plan.steps]
    if any(rank < 0 for rank in ranks) or any(left > right for left, right in zip(ranks, ranks[1:])):
        raise HTTPException(422, "Custom widgets must stay in their configured pipeline stage order.")
    if action != "draft":
        try:
            validate_plan(plan.steps, plan.member_action, plan.skipped_steps, custom_releases)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    try:
        if plan.stage_settings is not None:
            if set(plan.stage_settings) - set(plan.steps):
                raise ValueError("Configuration refers to an absent stage.")
            for step in plan.steps:
                if step not in plan.skipped_steps:
                    if step in custom_releases:
                        release, definition = custom_releases[step]
                        settings = plan.stage_settings.get(step, release.settings or {})
                        validate_custom_settings(definition.settings_schema_json or [], settings)
                        validate_custom_source(definition.execution_mode, definition.source_code,
                                               definition.settings_schema_json or [], release.settings or {})
                    else:
                        validate_stage(db, partner_id, step, plan.stage_settings.get(step, {}), draft=action == "draft")
            if set(plan.steps) - set(TEMPLATES) - set(custom_releases) or len(set(plan.steps)) != len(plan.steps):
                raise ValueError("Use each supported execution stage at most once.")
            widgets = {}
            for step, widget_id in plan.widgets.items():
                release = db.get(WidgetRelease, widget_id)
                if not release or release.partner_id not in (None, partner_id) or release.status != "PUBLISHED" or release.step != step or step not in plan.steps:
                    raise ValueError("Choose a published stage version for this partner.")
                release_settings = dict(release.settings)
                if step == "FULFILMENT_QC":
                    release_settings.pop("expected_quantity", None)
                    release_settings.pop("count_tolerance", None)
                if release.partner_id and step not in custom_releases and release_settings != plan.stage_settings.get(step, {}):
                    raise ValueError("The selected stage version differs from its published settings.")
                widgets[step] = release
        else:
            standard_steps = [step for step in plan.steps if step not in custom_releases]
            standard_choices = {step: widget_id for step, widget_id in plan.widgets.items() if step in standard_steps}
            widgets = resolve_widgets(db, partner_id, standard_steps, standard_choices, validate=False)
            widgets.update({step: release for step, (release, _) in custom_releases.items()})
            for step, release in widgets.items():
                if step not in plan.skipped_steps:
                    if step in custom_releases:
                        _, definition = custom_releases[step]
                        validate_custom_settings(definition.settings_schema_json or [], release.settings or {})
                    else:
                        validate_stage(db, partner_id, step, release.settings, draft=action == "draft")
        if action != "draft" and "STATE_FILTER" in plan.steps and ("MEDIA_LINK" not in plan.steps or "MEDIA_LINK" in plan.skipped_steps):
            state_filter_settings = (plan.stage_settings or {}).get("STATE_FILTER", {}) or getattr(widgets.get("STATE_FILTER"), "settings", {})
            if not state_filter_settings.get("campaign_id"):
                raise ValueError("Choose a campaign in the State filter when Media link is not in the pipeline.")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if action == "validate":
        return {"valid": True}
    status = "PUBLISHED" if action == "publish" else "DRAFT"
    version = PipelineVersion(partner_id=partner_id, steps=plan.steps, member_action=plan.member_action, status=status)
    db.add(version)
    db.flush()
    saved_settings = (dict(plan.stage_settings) if plan.stage_settings is not None
                      else {step: w.settings or {} for step, w in widgets.items()})
    saved_settings[AGE_SOURCE_KEY] = "VALIDATION"
    saved_settings["__skipped_steps__"] = plan.skipped_steps
    db.add(PipelineConfiguration(pipeline_id=version.id, stages=saved_settings))
    db.add_all([PipelineWidget(pipeline_id=version.id, step=step, widget_id=w.id) for step, w in widgets.items()])
    db.flush()
    log_audit(db, user_id=user.id, action=f"PIPELINE_{status}", entity_type="PIPELINE_VERSION",
              entity_id=version.id, new_value={"partner_id": partner_id, **plan.model_dump()})
    result = state(db, partner_id)
    db.commit()
    return result

class WidgetInput(BaseModel):
    step: str
    name: str = Field(min_length=1, max_length=100)
    settings: dict = Field(default_factory=dict)


@router.post("/{partner_id}/widgets/{action}")
def save_widget(partner_id: int, action: Literal["draft", "publish"], data: WidgetInput,
                user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.query(Partner).filter_by(id=partner_id).with_for_update().first():
        raise HTTPException(404, "Partner not found")
    if data.step not in TEMPLATES or data.step in {"MATCH_KEY", "TOLERANCE"} or not data.name.strip():
        raise HTTPException(422, "Choose a supported implementation and a widget name.")
    if action == "publish":
        try:
            validate_stage(db, partner_id, data.step, data.settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    name = data.name.strip()
    previous = db.query(WidgetRelease).filter_by(partner_id=partner_id, step=data.step, name=name).order_by(WidgetRelease.version.desc()).first()
    w = WidgetRelease(partner_id=partner_id, step=data.step, name=name, category=TEMPLATES[data.step][1],
                      status="PUBLISHED" if action == "publish" else "DRAFT",
                      version=previous.version + 1 if previous else 1, settings=data.settings)
    db.add(w)
    db.flush()
    log_audit(db, user_id=user.id, action="WIDGET_" + w.status, entity_type="WIDGET_RELEASE",
              entity_id=w.id, new_value=serialize_widget(w))
    result = serialize_widget(w)
    db.commit()
    return result
