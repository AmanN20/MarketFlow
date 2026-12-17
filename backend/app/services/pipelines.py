from sqlalchemy.orm import Session

from app.services.reference_scope import client_suppression_owner, reference_key
from app.services.widget_library import bound_widgets
from app.db.models import ClientInstructions, ClientSuppressionRecord, RunInstructions, PipelineConfiguration, PipelineVersion, ReferenceVersion, RulesetVersion, RunPipeline
from app.services.rulesets import published_ruleset_section_for

AGE_SOURCE_KEY = "__age_source__"


def validation_age_rules(db, version, widgets, intake_ruleset, rules):
    """Override only age bounds for new versions. Older versions retain Widget 3 settings."""
    config = db.get(PipelineConfiguration, version.id) if version else None
    if not config or (config.stages or {}).get(AGE_SOURCE_KEY) != "VALIDATION":
        return rules
    validation_id = (widgets.get("FILE_STANDARDISATION", {}).get("ruleset_id")
                     or widgets.get("VALIDATION", {}).get("ruleset_id"))
    source = db.get(RulesetVersion, validation_id) if validation_id else intake_ruleset
    if not source or (source.section_key or "ALL") not in {"VALIDATION", "ALL"}:
        raise ValueError("The pipeline's Validation ruleset is unavailable.")
    limits = source.validation_rules_json or {}
    result = dict(rules)
    for field in ("min_age", "max_age"):
        result.pop(field, None)
        if field in limits:
            result[field] = limits[field]
    return result

def latest(db, partner_id, status=None):
    query = db.query(PipelineVersion).filter_by(partner_id=partner_id)
    if status:
        query = query.filter_by(status=status)
    return query.order_by(PipelineVersion.id.desc()).first()


def stage_settings(db, version):
    if not version:
        return {}
    configuration = db.get(PipelineConfiguration, version.id)
    if configuration:
        return {step: settings for step, settings in (configuration.stages or {}).items()
                if step not in {"__skipped_steps__", AGE_SOURCE_KEY}}
    return {step: w.settings for step, w in bound_widgets(db, version.id).items()}


def skipped_steps(db: Session, version):
    if not version:
        return []
    configuration = db.get(PipelineConfiguration, version.id)
    if not configuration or not isinstance(configuration.stages, dict):
        return []
    return [step for step in configuration.stages.get("__skipped_steps__", []) if step in version.steps]


def pin_pipeline(db: Session, run, version):
    instructions = db.query(ClientInstructions.id).filter_by(partner_id=run.partner_id, status="PUBLISHED").order_by(ClientInstructions.id.desc()).first()
    if instructions:
        db.add(RunInstructions(run_id=run.id, instructions_id=instructions.id))
    widgets = stage_settings(db, version) if version else {}
    skipped = set(skipped_steps(db, version)) if version else set()
    validation_active = version is None or (
        "VALIDATION" in version.steps and "VALIDATION" not in skipped
    )
    selected_tolerance_id = None
    if validation_active:
        selected_tolerance_id = (
            widgets.get("VALIDATION", {}).get("threshold_ruleset_id")
            or widgets.get("TOLERANCE", {}).get("ruleset_id")
        )
    tolerance_ruleset = (
        db.get(RulesetVersion, selected_tolerance_id)
        if selected_tolerance_id
        else published_ruleset_section_for(db, "TOLERANCE", run.partner_id)
    )
    run.tolerance_ruleset_version_id = tolerance_ruleset.id if tolerance_ruleset else run.ruleset_version_id
    if version:
        pinned = dict(run.reference_version_ids or {})
        for step in ("CASS", "NCOA"):
            if step not in skipped and step in version.steps and step in widgets:
                if widgets[step].get("reference_id"):
                    pinned[step] = widgets[step]["reference_id"]
                    pinned.pop(f"{step}_S3_KEY", None)
                elif widgets[step].get("reference_s3_key"):
                    pinned.pop(step, None)
                    pinned[f"{step}_S3_KEY"] = widgets[step]["reference_s3_key"]
        suppression = widgets.get("SUPPRESSION")
        if "SUPPRESSION" not in skipped and suppression and suppression.get("list_ids"):
            for ref in db.query(ReferenceVersion).filter(ReferenceVersion.id.in_(suppression["list_ids"])):
                if ref.product_code is None or ref.product_code == run.product_code:
                    pinned[reference_key(ref.ref_type, ref.product_code, ref.dataset_name)] = ref.id
        client_suppression = widgets.get("CLIENT_SUPPRESSION")
        if "CLIENT_SUPPRESSION" not in skipped and client_suppression and client_suppression.get("list_ids"):
            for ref in db.query(ReferenceVersion).filter(
                ReferenceVersion.id.in_(client_suppression["list_ids"]),
                ReferenceVersion.ref_type == "CLIENT_SUPPRESSION",
                ReferenceVersion.status == "PUBLISHED",
                ReferenceVersion.is_active.is_(True),
            ).all():
                if client_suppression_owner(db, ref) != run.partner_id:
                    continue
                ref.partner_id = run.partner_id
                db.query(ClientSuppressionRecord).filter(
                    ClientSuppressionRecord.reference_version_id == ref.id,
                    ClientSuppressionRecord.partner_id.is_(None),
                ).update({"partner_id": run.partner_id}, synchronize_session=False)
                pinned[reference_key(ref.ref_type, None, ref.dataset_name)] = ref.id
        run.reference_version_ids = pinned
        sources = {}
        if "MEMBER_MATCH" in version.steps and "MEMBER_MATCH" not in skipped:
            refs = db.query(ReferenceVersion).filter_by(ref_type="POLICYHOLDERS", is_active=True, status="PUBLISHED")
            selected = widgets.get("MEMBER_MATCH")
            if selected and selected.get("reference_id"):
                ref = db.get(ReferenceVersion, selected["reference_id"])
                sources = {str(ref.id): ref.product_code}
            else:
                sources = {str(ref.id): ref.product_code for ref in refs}
        db.add(RunPipeline(run_id=run.id, version_id=version.id, member_sources=sources))
