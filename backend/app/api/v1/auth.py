from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.security import (
    ROLES,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.db.models import Partner, User, UserPartnerAccess
from app.db.session import get_db
from app.services.audit import log_audit

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    email: str
    password: str
    expected_role: str | None = None


class RegisterRequest(BaseModel):
    email: str
    full_name: str
    password: str
    role: str
    partner_id: int | None = None


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    partner_id: int | None
    partner_ids: list[int] = []


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


@router.get("/partners")
def list_public_partners(db: Session = Depends(get_db)) -> list[dict]:
    """List active partners for role signup partner assignment."""
    partners = db.query(Partner).filter(Partner.is_active.is_(True)).order_by(Partner.id).all()
    return [{"id": p.id, "code": p.code, "name": p.name} for p in partners]


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Register a user for a specific RBAC role and issue JWT token."""
    role = payload.role.upper()
    if role not in ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid role: {payload.role}")

    if len(payload.password) < 8:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must be at least 8 characters")

    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email is already registered")

    partner_id = payload.partner_id
    if role in ("ANALYST", "READ_ONLY") and partner_id is not None:
        if not db.query(Partner).filter(Partner.id == partner_id, Partner.is_active.is_(True)).first():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected partner not found")
    elif role in ("ADMIN", "DATA_OPS"):
        partner_id = None

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=role,
        partner_id=partner_id,
    )
    db.add(user)
    db.flush()
    if partner_id is not None:
        db.add(UserPartnerAccess(user_id=user.id, partner_id=partner_id))
        db.flush()
    log_audit(
        db,
        user_id=user.id,
        action="USER_REGISTERED",
        entity_type="USER",
        entity_id=user.id,
        new_value={"email": user.email, "role": user.role, "partner_id": user.partner_id},
    )
    db.commit()

    return TokenResponse(
        access_token=create_access_token(user),
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            partner_id=user.partner_id,
            partner_ids=user.partner_ids,
        ),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate user and enforce active status + optional role-portal check."""
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated. Contact an Admin.",
        )

    if payload.expected_role and user.role != payload.expected_role.upper():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This account has role {user.role}. Please sign in via the {user.role} portal.",
        )

    log_audit(db, user_id=user.id, action="USER_LOGIN", entity_type="USER", entity_id=user.id)
    db.commit()
    return TokenResponse(
        access_token=create_access_token(user),
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            partner_id=user.partner_id,
            partner_ids=user.partner_ids,
        ),
    )


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return currently authenticated user profile and scope."""
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        partner_id=current_user.partner_id,
        partner_ids=current_user.partner_ids,
    )
