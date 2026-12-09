from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.security import ROLES, hash_password, require_roles
from app.db.models import Partner, User, UserPartnerAccess
from app.db.session import get_db
from app.services.audit import log_audit

router = APIRouter(prefix="/api/v1/users", tags=["Admin User Management"])


class UserCreateRequest(BaseModel):
    email: str
    full_name: str
    password: str
    role: str
    partner_ids: list[int] = []
    is_active: bool = True


class UserUpdateRequest(BaseModel):
    email: str | None = None
    full_name: str | None = None
    password: str | None = None
    role: str | None = None
    partner_ids: list[int] | None = None
    is_active: bool | None = None


class UserStatusRequest(BaseModel):
    is_active: bool


class UserPartnersRequest(BaseModel):
    partner_ids: list[int]


def _validate_partner_ids(db: Session, partner_ids: list[int]) -> list[int]:
    unique_ids = sorted(set(partner_ids))
    if not unique_ids:
        return []
    found = db.query(Partner.id).filter(Partner.id.in_(unique_ids), Partner.is_active.is_(True)).all()
    found_ids = {row[0] for row in found}
    missing = [pid for pid in unique_ids if pid not in found_ids]
    if missing:
        raise HTTPException(status_code=400, detail=f"Invalid partner ID(s): {missing}")
    return unique_ids


def _sync_user_partners(db: Session, user: User, partner_ids: list[int]) -> None:
    db.query(UserPartnerAccess).filter(UserPartnerAccess.user_id == user.id).delete()
    for pid in partner_ids:
        db.add(UserPartnerAccess(user_id=user.id, partner_id=pid))
    user.partner_id = partner_ids[0] if partner_ids else None
    db.flush()


def _serialize_user(db: Session, user: User) -> dict:
    pids = user.partner_ids
    partner_objs = []
    if pids:
        rows = db.query(Partner).filter(Partner.id.in_(pids)).order_by(Partner.id).all()
        partner_objs = [{"id": p.id, "code": p.code, "name": p.name} for p in rows]
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "partner_id": user.partner_id,
        "partner_ids": pids,
        "partners": partner_objs,
        "created_at": user.created_at.isoformat(),
    }


@router.get("")
def list_users(
    _: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List all users with roles, status, and assigned partner access (Admin only)."""
    users = db.query(User).order_by(User.id).all()
    return [_serialize_user(db, u) for u in users]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Create a new user with role and multi-partner access (Admin only)."""
    role = payload.role.upper()
    if role not in ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role: {payload.role}")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=400, detail="Email is already registered")

    partner_ids = _validate_partner_ids(db, payload.partner_ids)
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=role,
        partner_id=partner_ids[0] if partner_ids else None,
        is_active=payload.is_active,
    )
    db.add(user)
    db.flush()
    _sync_user_partners(db, user, partner_ids)
    db.refresh(user)

    serialized = _serialize_user(db, user)
    log_audit(
        db,
        user_id=admin.id,
        action="USER_CREATED",
        entity_type="USER",
        entity_id=user.id,
        new_value={"role": user.role, "partner_ids": partner_ids, "is_active": user.is_active},
    )
    db.commit()
    return serialized


@router.put("/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Edit user details, role, status, and partner access (Admin only)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    old_snapshot = {
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "partner_ids": user.partner_ids,
    }

    if payload.email is not None and payload.email != user.email:
        if db.query(User).filter(User.email == payload.email, User.id != user_id).first():
            raise HTTPException(status_code=400, detail="Email is already in use")
        user.email = payload.email

    if payload.full_name is not None:
        user.full_name = payload.full_name

    if payload.role is not None:
        role = payload.role.upper()
        if role not in ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid role: {payload.role}")
        if user.id == admin.id and role != "ADMIN":
            raise HTTPException(status_code=400, detail="You cannot remove your own Admin role")
        user.role = role

    if payload.is_active is not None:
        if user.id == admin.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
        user.is_active = payload.is_active

    if payload.password:
        if len(payload.password) < 8:
            raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
        user.password_hash = hash_password(payload.password)

    if payload.partner_ids is not None:
        partner_ids = _validate_partner_ids(db, payload.partner_ids)
        _sync_user_partners(db, user, partner_ids)

    db.flush()
    db.refresh(user)
    new_snapshot = {
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "partner_ids": user.partner_ids,
    }
    log_audit(
        db,
        user_id=admin.id,
        action="USER_UPDATED",
        entity_type="USER",
        entity_id=user.id,
        old_value=old_snapshot,
        new_value=new_snapshot,
    )
    if old_snapshot["role"] != new_snapshot["role"]:
        log_audit(
            db,
            user_id=admin.id,
            action="USER_ROLE_CHANGED",
            entity_type="USER",
            entity_id=user.id,
            old_value={"role": old_snapshot["role"]},
            new_value={"role": new_snapshot["role"]},
        )
    if old_snapshot["partner_ids"] != new_snapshot["partner_ids"]:
        log_audit(
            db,
            user_id=admin.id,
            action="USER_PARTNERS_UPDATED",
            entity_type="USER",
            entity_id=user.id,
            old_value={"partner_ids": old_snapshot["partner_ids"]},
            new_value={"partner_ids": new_snapshot["partner_ids"]},
        )
    db.commit()
    return _serialize_user(db, user)


@router.patch("/{user_id}/status")
def set_user_status(
    user_id: int,
    payload: UserStatusRequest,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Activate or deactivate a user account (Admin only)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == admin.id and not payload.is_active:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")

    old_active = user.is_active
    user.is_active = payload.is_active
    log_audit(
        db,
        user_id=admin.id,
        action="USER_ACTIVATED" if payload.is_active else "USER_DEACTIVATED",
        entity_type="USER",
        entity_id=user.id,
        old_value={"is_active": old_active},
        new_value={"is_active": user.is_active},
    )
    db.commit()
    return _serialize_user(db, user)


@router.put("/{user_id}/partners")
def assign_user_partners(
    user_id: int,
    payload: UserPartnersRequest,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Assign one or more authorized partners to a user (Admin only)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    old_pids = user.partner_ids
    partner_ids = _validate_partner_ids(db, payload.partner_ids)
    _sync_user_partners(db, user, partner_ids)
    db.refresh(user)
    log_audit(
        db,
        user_id=admin.id,
        action="USER_PARTNERS_UPDATED",
        entity_type="USER",
        entity_id=user.id,
        old_value={"partner_ids": old_pids},
        new_value={"partner_ids": partner_ids},
    )
    db.commit()
    return _serialize_user(db, user)
