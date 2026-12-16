from sqlalchemy import or_, text

from app.db.models import PipelineWidget, ReferenceVersion, RulesetVersion, WidgetRelease
from app.services.state_codes import STATE_NAME_TO_CODE

TOLERANCE_CONFIGURABLE_STEPS = {
    "FILE_STANDARDISATION", "VALIDATION", "HYGIENE", "CASS", "NCOA", "MEDIA_LINK",
    "UNIVERSE", "MEMBER_MATCH", "PROSPECT_SPLIT", "SUPPRESSION", "STATE_FILTER",
    "DEDUPLICATION", "CLIENT_SUPPRESSION", "SEED_BUILD", "SELECTION", "POST_AUDIT",
    "SPOKEN_KEY", "FULFILMENT_QC", "OUTPUT",
}

# The implementation key identifies an existing worker handler. A release stores
# the business-facing name and the configuration the handler will actually use.
TEMPLATES = {
    "INTAKE": ("Widget 1 - File upload", "Intake"),
    "FILE_STANDARDISATION": ("Widget 2 - File standardisation", "Intake"),
    "VALIDATION": ("Widget 3 - Client rules", "Rules & hygiene"),
    "HYGIENE": ("Widget 4 - Address hygiene", "Address hygiene"),
    "CASS": ("CASS verification and ZIP+4", "Address hygiene"),
    "NCOA": ("NCOA move update", "Post-hygiene audit"),
    "POST_AUDIT": ("Post-hygiene audit", "Rules & hygiene"),
    "MATCH_KEY": ("Generate match key", "Matching"),
    "MEDIA_LINK": ("Media link", "Matching"),
    "UNIVERSE": ("Universe assembly", "Matching"),
    "MEMBER_MATCH": ("Member match", "Matching"),
    "PROSPECT_SPLIT": ("Widget 9 - Prospect/member split", "Matching"),
    "STATE_FILTER": ("Widget 11 - State filter", "Suppression"),
    "DEDUPLICATION": ("Widget 12 - Deduplication", "Matching"),
    "CLIENT_SUPPRESSION": ("Widget 13 - Client suppression", "Suppression"),
    "SUPPRESSION": ("Widget 10 - Global drops", "Suppression"),
    "TOLERANCE": ("Error-rate tolerance checks", "Rules & hygiene"),
    "SELECTION": ("Widget 15 - Selection", "Selection & build"),
    "SEED_BUILD": ("Widget 14 - SD file build", "SD file build"),
    "SPOKEN_KEY": ("Widget 16 - Spoken key", "Selection & build"),
    "FULFILMENT_QC": ("Widget 17 - Fulfilment QC", "Output"),
    "OUTPUT": ("Mail & rejects", "Output"),
}


def seed_widgets(db):
    db.execute(text("SELECT pg_advisory_xact_lock(718403191)"))
    existing = {row.step for row in db.query(WidgetRelease.step).filter_by(partner_id=None)}
    for step, (name, category) in TEMPLATES.items():
        if step not in existing:
            db.add(WidgetRelease(partner_id=None, step=step, name=name, category=category,
                                 version=1, status="PUBLISHED", settings={}))
    db.commit()


def catalog(db, partner_id):
    return db.query(WidgetRelease).filter(
        or_(WidgetRelease.partner_id.is_(None), WidgetRelease.partner_id == partner_id)
    ).order_by(WidgetRelease.id).all()


def serialize_widget(w):
    renamed_default_steps = {"INTAKE", "FILE_STANDARDISATION", "VALIDATION", "HYGIENE", "CASS", "NCOA", "SUPPRESSION", "STATE_FILTER", "DEDUPLICATION", "SEED_BUILD", "SELECTION", "SPOKEN_KEY"}
    return {"id": w.id, "step": w.step, "name": TEMPLATES[w.step][0] if w.step in renamed_default_steps and w.partner_id is None else w.name, "category": TEMPLATES[w.step][1] if w.step in {"HYGIENE", "CASS", "NCOA"} and w.partner_id is None else w.category,
            "version": w.version, "status": w.status, "settings": w.settings, "partner_id": w.partner_id}


def validate_settings(db, step, settings):
    allowed = {"STATE_FILTER": {"states", "mode", "campaign_id"}, "MEMBER_MATCH": {"action", "reference_id"},
               "CASS": {"reference_id", "reference_s3_key"}, "NCOA": {"reference_id", "reference_s3_key"}}
    if step == "MEDIA_LINK":
        allowed[step] = {"media_id", "campaign_id", "campaign_ids"}
    if step == "UNIVERSE":
        allowed[step] = {"population_id", "member_s3_key", "max_member_records"}
    if step == "SEED_BUILD":
        allowed[step] = {"seed_id", "quantity", "interval", "cap_mode"}
    if step == "CLIENT_SUPPRESSION":
        allowed[step] = {"list_ids"}
    if step == "MEMBER_MATCH":
        allowed[step] = {"action", "reference_id", "ruleset_id"}
    if step in {"FILE_STANDARDISATION", "HYGIENE", "VALIDATION", "POST_AUDIT", "MATCH_KEY", "DEDUPLICATION", "SELECTION", "TOLERANCE"}:
        allowed[step] = {"ruleset_id"}
    if step == "VALIDATION":
        allowed[step] = {"ruleset_id", "threshold_ruleset_id"}
    if step == "SPOKEN_KEY":
        allowed[step] = {"prefix", "suffix"}
        for value in settings.values():
            if not isinstance(value, str) or len(value) > 16 or not all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-" for c in value):
                raise ValueError("Tracking key affixes accept up to 16 uppercase letters, digits or hyphens.")
    if step == "FULFILMENT_QC":
        qc_fields = {"first_name", "last_name", "address_1", "city", "state", "zip", "dob",
                     "last_mailed_date", "key_code", "spoken_key"}
        allowed[step] = {"required_fields"}
        required = settings.get("required_fields", ["first_name", "last_name", "address_1", "city", "state", "zip", "key_code", "spoken_key"])
        if not isinstance(required, list) or any(not isinstance(field, str) or field not in qc_fields for field in required) or len(required) != len(set(required)):
            raise ValueError("Choose valid, non-duplicate mandatory output fields.")
        if not {"key_code", "spoken_key"}.issubset(required):
            raise ValueError("Key code and spoken key must remain mandatory QC fields.")
    if "ruleset_id" in settings:
        rid = settings["ruleset_id"]
        rule = db.get(RulesetVersion, rid) if type(rid) is int else None
        if not rule or rule.status != "PUBLISHED":
            raise ValueError("Select a published ruleset.")
        required_section = {
            "FILE_STANDARDISATION": "VALIDATION", "VALIDATION": "VALIDATION", "POST_AUDIT": "VALIDATION",
            "HYGIENE": "HYGIENE", "MATCH_KEY": "MATCHING", "MEMBER_MATCH": "MATCHING",
            "DEDUPLICATION": "MATCHING", "SELECTION": "SCORING",
            "TOLERANCE": "TOLERANCE",
        }[step]
        if (rule.section_key or "ALL") not in {"ALL", required_section}:
            raise ValueError(f"Select a published {required_section.lower()} ruleset for this pipeline stage.")
    if "threshold_ruleset_id" in settings:
        threshold_id = settings["threshold_ruleset_id"]
        threshold = db.get(RulesetVersion, threshold_id) if type(threshold_id) is int else None
        if not threshold or threshold.status != "PUBLISHED" or (threshold.section_key or "ALL") not in {"ALL", "TOLERANCE"}:
            raise ValueError("Select a published threshold ruleset.")
    if step == "SUPPRESSION":
        allowed[step] = {"list_ids"}
        ids = settings.get("list_ids", [])
        if not isinstance(ids, list) or any(type(i) is not int for i in ids):
            raise ValueError("Choose published suppression lists.")
        if ids:
            count = db.query(ReferenceVersion).filter(
                ReferenceVersion.id.in_(ids), ReferenceVersion.ref_type.in_(("POLICYHOLDERS", "PRIOR_RESPONDERS")),
                ReferenceVersion.status == "PUBLISHED", ReferenceVersion.is_active.is_(True),
            ).count()
            if count != len(set(ids)):
                raise ValueError("A selected suppression list is unavailable.")
    if step == "CLIENT_SUPPRESSION":
        ids = settings.get("list_ids", [])
        if not isinstance(ids, list) or any(type(value) is not int for value in ids):
            raise ValueError("Choose published client suppression lists.")
    if step in TOLERANCE_CONFIGURABLE_STEPS:
        allowed.setdefault(step, set()).add("threshold_ruleset_id")
    if set(settings) - allowed.get(step, set()):
        raise ValueError("Unsupported widget setting.")
    if step == "STATE_FILTER" and ("states" in settings or "mode" in settings):
        states = settings.get("states")
        if not isinstance(states, list) or not states or any(s not in STATE_NAME_TO_CODE.values() for s in states):
            raise ValueError("Choose at least one valid US state.")
        if settings.get("mode") not in ("include", "exclude"):
            raise ValueError("Choose include or exclude.")
    if step == "MEMBER_MATCH" and settings.get("action", "classify") not in ("classify", "exclude_members", "exclude_product_owners"):
        raise ValueError("Unknown member rule.")
    if "reference_id" in settings:
        rid = settings["reference_id"]
        ref = db.get(ReferenceVersion, rid) if type(rid) is int else None
        expected = "POLICYHOLDERS" if step == "MEMBER_MATCH" else step
        if not ref or ref.ref_type != expected or ref.status != "PUBLISHED" or not ref.is_active:
            raise ValueError("Select an active published dataset for this widget.")


def resolve_widgets(db, partner_id, steps, choices, validate=True):
    available = catalog(db, partner_id)
    by_id = {w.id: w for w in available if w.status == "PUBLISHED"}
    defaults = {w.step: w for w in available if w.partner_id is None}
    if set(choices) - set(steps):
        raise ValueError("A widget was selected outside this pipeline.")
    resolved = {}
    for step in steps:
        widget = by_id.get(choices[step]) if step in choices else defaults.get(step)
        if not widget or widget.step != step:
            raise ValueError("Select a published widget for each stage.")
        if validate and (widget.settings or step == "STATE_FILTER"):
            validate_settings(db, step, widget.settings)
        resolved[step] = widget
    return resolved


def bound_widgets(db, version_id):
    return {w.step: w for w in db.query(WidgetRelease).join(PipelineWidget, PipelineWidget.widget_id == WidgetRelease.id)
            .filter(PipelineWidget.pipeline_id == version_id)}
