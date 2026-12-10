"""Application-level encryption for customer PII and stored file objects."""

from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.types import Text, TypeDecorator

from app.core.config import settings

_PREFIX = "enc:v1:"


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.pii_encryption_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_text(value: str) -> str:
    return _PREFIX + _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(value: str) -> str:
    if not value.startswith(_PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored PII; check PII_ENCRYPTION_KEY") from exc


def encrypt_bytes(value: bytes) -> bytes:
    return _PREFIX.encode("ascii") + _fernet().encrypt(value)


def decrypt_bytes(value: bytes) -> bytes:
    if not value.startswith(_PREFIX.encode("ascii")):
        return value
    try:
        return _fernet().decrypt(value[len(_PREFIX):])
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored object; check PII_ENCRYPTION_KEY") from exc


class PIIString(TypeDecorator[str]):
    """Encrypt string values before SQLAlchemy writes them to the database."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, _dialect) -> str | None:
        return encrypt_text(value) if value is not None else None

    def process_result_value(self, value: str | None, _dialect) -> str | None:
        return decrypt_text(value) if value is not None else None


class EncryptedJSON(TypeDecorator[dict]):
    """Encrypt lineage snapshots while exposing normal dictionaries to Python."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: dict | None, _dialect) -> str | None:
        return encrypt_text(json.dumps(value or {}, separators=(",", ":"))) if value is not None else None

    def process_result_value(self, value: str | dict | None, _dialect) -> dict | None:
        if value is None:
            return None
        if isinstance(value, dict):
            return value
        return json.loads(decrypt_text(value))
