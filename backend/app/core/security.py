"""Authentication, RBAC, partner isolation, and PII masking utilities."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import User
from app.db.session import get_db

ROLES = ("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY", "CAMPAIGN_CREATOR")
PRIVILEGED_PII_ROLES = {"ADMIN", "DATA_OPS"}
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash password with PBKDF2-HMAC-SHA256 (stdlib, zero native dependency issues)."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return hmac.compare_digest(actual, expected)
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "partner_id": user.partner_id,
        "partner_ids": user.partner_ids,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def require_roles(*allowed_roles: str) -> Callable:
    """FastAPI dependency enforcing RBAC roles."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role {current_user.role} lacks permission for this action",
            )
        return current_user

    return _checker


def get_accessible_partner_ids(user: User) -> list[int] | None:
    """Return list of allowed partner IDs, or None for global unrestricted access."""
    ids = user.partner_ids
    if ids:
        return ids
    if user.role in ("ADMIN", "DATA_OPS", "CAMPAIGN_CREATOR"):
        return None
    return []


def enforce_partner_scope(user: User, target_partner_id: int) -> None:
    """Enforce multi-partner data isolation for scoped users."""
    allowed_ids = get_accessible_partner_ids(user)
    if allowed_ids is not None and target_partner_id not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for this partner's resources",
        )


def _mask_token(val: str | None) -> str | None:
    if not val:
        return val
    if len(val) <= 2:
        return "*" * len(val)
    return val[0] + "*" * (len(val) - 2) + val[-1]


def mask_pii_record(record_dict: dict, role: str) -> dict:
    """Mask PII fields in UI/exports for roles without raw PII privileges."""
    if role in PRIVILEGED_PII_ROLES:
        return record_dict
    masked = dict(record_dict)
    for field in ("first_name", "last_name", "address_1", "address_2"):
        if field in masked and masked[field]:
            masked[field] = _mask_token(str(masked[field]))
    if "dob" in masked and masked["dob"]:
        masked["dob"] = "****-**-**"
    return masked
