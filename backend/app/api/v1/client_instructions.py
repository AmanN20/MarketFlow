from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, require_roles
from app.db.models import ClientInstructions, Partner, User
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.state_codes import STATE_NAME_TO_CODE

router = APIRouter(prefix="/api/v1/client-instructions", tags=["Client instructions"])


class Instructions(BaseModel):
    base_id: int | None = None
    state_mode: Literal["pipeline", "disabled", "include", "exclude"] = "pipeline"
    states: list[str] = Field(default_factory=list)
    ncoa_months: int | None = Field(default=None, gt=0, le=120)


def settings(db, partner_id):
    rows = db.query(ClientInstructions).filter_by(partner_id=partner_id).order_by(ClientInstructions.id.desc())
    current = rows.first()
    published = rows.filter_by(status="PUBLISHED").first()
    return {"id": current.id if current else None, "published_id": published.id if published else None,
            "flags": current.flags if current else {}, "status": current.status if current else "DEFAULT"}


@router.get("/{partner_id}")
def read(partner_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    return settings(db, partner_id)


@router.post("/{partner_id}/{action}")
def save(partner_id: int, action: Literal["draft", "publish"], data: Instructions,
         user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.query(Partner.id).filter_by(id=partner_id).with_for_update().first():
        raise HTTPException(404, "Partner not found")
    if settings(db, partner_id)["id"] != data.base_id:
        raise HTTPException(409, "These instructions changed. Reload before saving.")
    if set(data.states) - set(STATE_NAME_TO_CODE.values()) or (data.state_mode in ("include", "exclude") and not data.states):
        raise HTTPException(422, "Choose valid two-letter state codes.")
    flags = data.model_dump(exclude={"base_id"})
    version = ClientInstructions(partner_id=partner_id, flags=flags, status="DRAFT" if action == "draft" else "PUBLISHED")
    db.add(version)
    db.flush()
    log_audit(db, user_id=user.id, action="CSI_"+version.status, entity_type="CLIENT_INSTRUCTIONS",
              entity_id=version.id, new_value=flags)
    result = settings(db, partner_id)
    db.commit()
    return result
