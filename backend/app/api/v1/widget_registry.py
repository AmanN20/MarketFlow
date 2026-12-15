"""Partner-scoped custom widget registry and safe draft/publish lifecycle."""
import hashlib
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, require_roles
from app.db.models import CustomWidgetDefinition, Partner, User, WidgetRelease
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.custom_widgets import CustomWidgetValidationError, validate_settings_schema, validate_source
from app.services.pipeline_stages import PIPELINE_STAGES

router = APIRouter(prefix="/api/v1/widget-registry", tags=["Widget registry"])
STAGE_CATEGORIES = {
    "Intake": "Intake", "File standardisation": "Intake", "Validation": "Rules & hygiene",
    "Address hygiene": "Address hygiene", "NCOA move update": "Post-hygiene audit", "Media link": "Matching",
    "Universe assembly": "Matching", "Member matching": "Matching", "Prospect/member split": "Matching",
    "Global drops": "Suppression", "State filter": "Suppression", "Deduplication": "Matching",
    "Client suppression": "Suppression", "SD file build": "SD file build", "Selection": "Selection & build",
    "Spoken key": "Selection & build", "Fulfilment QC": "Output", "Output and reporting": "Output",
}


class CustomWidgetPayload(BaseModel):
    widget_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str = Field(min_length=2, max_length=100)
    partner_id: int | None = None
    stage_key: str = Field(min_length=1, max_length=40)
    execution_mode: Literal["PYTHON", "SQL", "JSON"]
    source_code: str = Field(min_length=1, max_length=20000)
    description: str = Field(default="", max_length=500)
    input_description: str = Field(default="Candidate records", max_length=240)
    output_description: str = Field(default="Updated records", max_length=240)
    data_owner: str = Field(default="MarketFlow", max_length=120)
    settings_schema: list[dict] = Field(default_factory=list, max_length=30)
    default_settings: dict = Field(default_factory=dict)

    @field_validator("widget_key", "name", "stage_key")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value


class ValidatePayload(BaseModel):
    execution_mode: Literal["PYTHON", "SQL", "JSON"]
    source_code: str = Field(min_length=1, max_length=20000)
    settings_schema: list[dict] = Field(default_factory=list, max_length=30)
    default_settings: dict = Field(default_factory=dict)


def _scope_query(db: Session, user: User):
    query = db.query(WidgetRelease, CustomWidgetDefinition).join(
        CustomWidgetDefinition, CustomWidgetDefinition.widget_release_id == WidgetRelease.id
    )
    if user.role == "DATA_OPS":
        ids = user.partner_ids
        query = query.filter((WidgetRelease.partner_id.is_(None)) | WidgetRelease.partner_id.in_(ids)) if ids else query.filter(WidgetRelease.partner_id.is_(None))
    return query


def serialize(release: WidgetRelease, definition: CustomWidgetDefinition, db: Session) -> dict:
    partner = db.get(Partner, release.partner_id) if release.partner_id else None
    return {
        "id": release.id, "step": release.step, "widget_key": definition.widget_key,
        "name": release.name, "category": release.category, "stage_key": definition.stage_key,
        "execution_mode": definition.execution_mode, "source_code": definition.source_code,
        "description": definition.description, "input_description": definition.input_description,
        "output_description": definition.output_description, "data_owner": definition.data_owner,
        "settings_schema": definition.settings_schema_json or [], "settings": release.settings or {},
        "version": release.version, "status": release.status, "partner_id": release.partner_id,
        "partner_name": partner.name if partner else "Global", "custom": True,
    }


@router.get("")
def list_custom_widgets(user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    return [serialize(release, definition, db) for release, definition in _scope_query(db, user).order_by(WidgetRelease.id.desc()).all()]


@router.post("/validate")
def validate_custom_widget(data: ValidatePayload, user: User = Depends(require_roles("ADMIN", "DATA_OPS"))):
    try:
        schema, defaults = validate_settings_schema(data.settings_schema, data.default_settings)
        validate_source(data.execution_mode, data.source_code, schema, defaults)
    except CustomWidgetValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"valid": True, "message": "Widget code passed safe validation against a sample record."}


@router.post("")
def create_draft(data: CustomWidgetPayload, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    partner_id = data.partner_id
    if user.role == "DATA_OPS":
        if partner_id is None:
            raise HTTPException(422, "Choose a partner for this custom widget.")
        enforce_partner_scope(user, partner_id)
    elif partner_id is not None:
        enforce_partner_scope(user, partner_id)
    if partner_id is not None and not db.query(Partner.id).filter_by(id=partner_id, is_active=True).first():
        raise HTTPException(404, "Partner not found.")
    if data.stage_key not in PIPELINE_STAGES or data.stage_key in {"Intake", "Output and reporting"}:
        raise HTTPException(422, "Choose a configurable pipeline stage other than Intake or Output.")
    try:
        schema, defaults = validate_settings_schema(data.settings_schema, data.default_settings)
        validate_source(data.execution_mode, data.source_code, schema, defaults)
    except CustomWidgetValidationError as exc:
        raise HTTPException(422, str(exc)) from exc

    previous_query = db.query(WidgetRelease, CustomWidgetDefinition).join(
        CustomWidgetDefinition, CustomWidgetDefinition.widget_release_id == WidgetRelease.id
    ).filter(WidgetRelease.partner_id == partner_id, CustomWidgetDefinition.widget_key == data.widget_key)
    previous = previous_query.order_by(WidgetRelease.version.desc()).first()
    if previous and previous[1].stage_key != data.stage_key:
        raise HTTPException(422, "A widget keeps the same pipeline stage across versions.")
    if previous:
        step = previous[0].step
        version = previous[0].version + 1
    else:
        scope = f"{partner_id or 'global'}:{data.widget_key}"
        step = "CW_" + hashlib.sha256(scope.encode()).hexdigest()[:20].upper()
        version = 1
    release = WidgetRelease(partner_id=partner_id, step=step, name=data.name.strip(),
                            category=STAGE_CATEGORIES[data.stage_key], version=version,
                            status="DRAFT", settings=defaults)
    db.add(release)
    db.flush()
    definition = CustomWidgetDefinition(widget_release_id=release.id, widget_key=data.widget_key,
        stage_key=data.stage_key, execution_mode=data.execution_mode, source_code=data.source_code,
        description=data.description.strip(), input_description=data.input_description.strip(),
        output_description=data.output_description.strip(), data_owner=data.data_owner.strip(),
        settings_schema_json=schema, created_by=user.id)
    db.add(definition)
    log_audit(db, user_id=user.id, action="CUSTOM_WIDGET_DRAFT_CREATED", entity_type="WIDGET_RELEASE",
              entity_id=release.id, new_value={"widget_key": data.widget_key, "step": step, "version": version, "mode": data.execution_mode})
    result = serialize(release, definition, db)
    db.commit()
    return result


@router.post("/{release_id}/publish")
def publish_custom_widget(release_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    row = _scope_query(db, user).filter(WidgetRelease.id == release_id).first()
    if not row:
        raise HTTPException(404, "Custom widget draft was not found.")
    release, definition = row
    if release.status != "DRAFT":
        raise HTTPException(409, "Only draft custom widgets can be published.")
    if release.partner_id is not None:
        enforce_partner_scope(user, release.partner_id)
    try:
        schema, defaults = validate_settings_schema(definition.settings_schema_json or [], release.settings or {})
        validate_source(definition.execution_mode, definition.source_code, schema, defaults)
    except CustomWidgetValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    release.status = "PUBLISHED"
    log_audit(db, user_id=user.id, action="CUSTOM_WIDGET_PUBLISHED", entity_type="WIDGET_RELEASE",
              entity_id=release.id, new_value={"widget_key": definition.widget_key, "version": release.version})
    result = serialize(release, definition, db)
    db.commit()
    return result
