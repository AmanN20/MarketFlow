"""Campaign configuration management for the campaign-creator workspace."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from croniter import croniter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.security import require_roles
from app.db.models import Campaign, Partner, User
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.campaign_codes import campaign_codes

router = APIRouter(prefix="/api/v1/campaigns", tags=["Campaigns"])

US_STATE_CODES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC"
}

def normalize_target_states(values: list[str]) -> list[str]:
    normalized = list(dict.fromkeys(value.strip().upper() for value in values if value.strip()))
    invalid = sorted(set(normalized) - US_STATE_CODES)
    if invalid:
        raise ValueError(f"target_states must contain valid two-letter state codes: {', '.join(invalid)}")
    return normalized


class CampaignCreate(BaseModel):
    partner_id: int = Field(gt=0)
    name: str = Field(min_length=2, max_length=200)
    product_code: str = Field(min_length=2, max_length=64)
    max_mail_quantity: int = Field(gt=0)
    control_group_pct: float = Field(ge=0, le=100)
    drop_date: str = Field(min_length=8, max_length=32)
    target_states: list[str] = Field(default_factory=list)
    run_schedule_cron: str | None = Field(default=None, max_length=64)

    @field_validator("name", "product_code", "drop_date")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("drop_date")
    @classmethod
    def require_future_drop_date(cls, value: str) -> str:
        try:
            selected = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("drop_date must use YYYY-MM-DD format") from exc
        if selected <= date.today():
            raise ValueError("drop_date must be a future date")
        return value

    @field_validator("target_states")
    @classmethod
    def validate_target_states(cls, value: list[str]) -> list[str]:
        return normalize_target_states(value)

    @field_validator("run_schedule_cron")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if value and not croniter.is_valid(value):
            raise ValueError("run_schedule_cron must be a valid cron expression")
        return value or None


class CampaignUpdate(BaseModel):
    partner_id: int | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    product_code: str | None = Field(default=None, min_length=2, max_length=64)
    max_mail_quantity: int | None = Field(default=None, gt=0)
    control_group_pct: float | None = Field(default=None, ge=0, le=100)
    drop_date: str | None = Field(default=None, min_length=8, max_length=32)
    target_states: list[str] | None = None
    run_schedule_cron: str | None = Field(default=None, max_length=64)

    @field_validator("name", "product_code", "drop_date")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("drop_date")
    @classmethod
    def require_future_drop_date(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            selected = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("drop_date must use YYYY-MM-DD format") from exc
        if selected <= date.today():
            raise ValueError("drop_date must be a future date")
        return value

    @field_validator("target_states")
    @classmethod
    def validate_target_states(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_target_states(value)

    @field_validator("run_schedule_cron")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if value and not croniter.is_valid(value):
            raise ValueError("run_schedule_cron must be a valid cron expression")
        return value or None


def _serialize(campaign: Campaign, partner: Partner) -> dict:
    return {
        "id": campaign.id,
        "partner_id": partner.id,
        "partner_code": partner.code,
        "partner_name": partner.name,
        "name": campaign.name,
        "campaign_code": campaign.campaign_code,
        "offer_code": campaign.offer_code,
        "product_code": campaign.product_code,
        "max_mail_quantity": campaign.max_mail_quantity,
        "control_group_pct": campaign.control_group_pct,
        "drop_date": campaign.drop_date,
        "target_states": campaign.target_states_json or [],
        "run_schedule_cron": campaign.run_schedule_cron,
        "created_at": campaign.created_at.isoformat() if campaign.created_at else None,
    }


def _get_partner(db: Session, partner_id: int) -> Partner:
    partner = db.query(Partner).filter(Partner.id == partner_id, Partner.is_active.is_(True)).first()
    if not partner:
        raise HTTPException(status_code=400, detail="Active partner not found")
    return partner


@router.get("")
def list_campaigns(
    current_user: User = Depends(require_roles("ADMIN", "CAMPAIGN_CREATOR")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.query(Campaign, Partner).join(Partner, Partner.id == Campaign.partner_id).order_by(Campaign.id.desc()).all()
    return [_serialize(campaign, partner) for campaign, partner in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_campaign(
    payload: CampaignCreate,
    current_user: User = Depends(require_roles("CAMPAIGN_CREATOR")),
    db: Session = Depends(get_db),
) -> dict:
    partner = _get_partner(db, payload.partner_id)
    campaign_data = payload.model_dump(exclude={"target_states"})
    campaign_data["target_states_json"] = payload.target_states
    campaign = Campaign(**campaign_data)
    db.add(campaign)
    db.flush()
    # Include the assigned ID to keep codes unique while retaining a readable
    # name-derived prefix, even when a partner reuses a campaign name.
    campaign.campaign_code, campaign.offer_code = campaign_codes(campaign.name, campaign.id)
    log_audit(
        db,
        user_id=current_user.id,
        action="CAMPAIGN_CREATED",
        entity_type="CAMPAIGN",
        entity_id=campaign.id,
        new_value={"partner_id": partner.id, "name": campaign.name, "campaign_code": campaign.campaign_code,
                   "offer_code": campaign.offer_code, "product_code": campaign.product_code,
                   "target_states": campaign.target_states_json},
    )
    db.commit()
    return _serialize(campaign, partner)


@router.put("/{campaign_id}")
def update_campaign(
    campaign_id: int,
    payload: CampaignUpdate,
    current_user: User = Depends(require_roles("CAMPAIGN_CREATOR")),
    db: Session = Depends(get_db),
) -> dict:
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    old_value = {
        "partner_id": campaign.partner_id,
        "name": campaign.name,
        "product_code": campaign.product_code,
        "max_mail_quantity": campaign.max_mail_quantity,
        "control_group_pct": campaign.control_group_pct,
        "drop_date": campaign.drop_date,
        "target_states": campaign.target_states_json or [],
        "run_schedule_cron": campaign.run_schedule_cron,
    }
    changes = payload.model_dump(exclude_unset=True)
    if "target_states" in changes:
        changes["target_states_json"] = changes.pop("target_states")
    if "partner_id" in changes:
        _get_partner(db, changes["partner_id"])
    for field, value in changes.items():
        setattr(campaign, field, value)
    db.flush()
    partner = _get_partner(db, campaign.partner_id)
    new_value = {
        "partner_id": campaign.partner_id,
        "name": campaign.name,
        "product_code": campaign.product_code,
        "max_mail_quantity": campaign.max_mail_quantity,
        "control_group_pct": campaign.control_group_pct,
        "drop_date": campaign.drop_date,
        "target_states": campaign.target_states_json or [],
        "run_schedule_cron": campaign.run_schedule_cron,
    }
    log_audit(db, user_id=current_user.id, action="CAMPAIGN_UPDATED", entity_type="CAMPAIGN", entity_id=campaign.id, old_value=old_value, new_value=new_value)
    db.commit()
    return _serialize(campaign, partner)
