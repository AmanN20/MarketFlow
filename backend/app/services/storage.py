"""Storage abstraction supporting local filesystem (dev) and Amazon S3 (ECS Fargate)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from stat import S_ISREG
from datetime import datetime, timezone
from urllib.parse import urlsplit

import boto3
import paramiko

from app.core.config import settings
from app.services.encryption import decrypt_bytes, encrypt_bytes


class StorageClient:
    """Unified object storage interface for local dev and AWS S3."""

    def __init__(self) -> None:
        self.backend = settings.storage_backend.lower()
        self.local_root = Path(settings.local_storage_path)
        if self.backend == "s3":
            self.s3 = boto3.client("s3", region_name=settings.aws_region)
            self.bucket = settings.s3_bucket_name
        else:
            self.local_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def sha256_bytes(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def put_bytes(self, key: str, data: bytes) -> str:
        clean_key = key.lstrip("/")
        protected_data = encrypt_bytes(data)
        if self.backend == "s3":
            self.s3.put_object(
                Bucket=self.bucket,
                Key=clean_key,
                Body=protected_data,
                ServerSideEncryption="AES256",
            )
            return f"s3://{self.bucket}/{clean_key}"

        dest = self.local_root / clean_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(protected_data)
        return str(dest)

    def get_bytes(self, uri_or_key: str) -> bytes:
        if uri_or_key.startswith("sftp://"):
            parsed = urlsplit(uri_or_key)
            with self._sftp_client(parsed.hostname or "", parsed.port or settings.sftp_port) as sftp:
                with sftp.open(parsed.path, "rb") as source:
                    return source.read()
        if uri_or_key.startswith("s3://"):
            _, _, rest = uri_or_key.partition("s3://")
            bucket, _, key = rest.partition("/")
            resp = self.s3.get_object(Bucket=bucket, Key=key)
            return decrypt_bytes(resp["Body"].read())

        path = Path(uri_or_key)
        if self.backend == "s3" and not path.is_absolute():
            resp = self.s3.get_object(Bucket=self.bucket, Key=uri_or_key.lstrip("/"))
            return decrypt_bytes(resp["Body"].read())
        if not path.is_absolute():
            path = self.local_root / uri_or_key
        return decrypt_bytes(path.read_bytes())

    def delete(self, uri_or_key: str) -> bool:
        """Delete a stored object, returning whether an object was removed."""
        if not uri_or_key or uri_or_key == "PURGED":
            return False
        if uri_or_key.startswith("s3://"):
            _, _, rest = uri_or_key.partition("s3://")
            bucket, _, key = rest.partition("/")
            self.s3.delete_object(Bucket=bucket, Key=key)
            return True
        if uri_or_key.startswith("sftp://"):
            parsed = urlsplit(uri_or_key)
            with self._sftp_client(parsed.hostname or "", parsed.port or settings.sftp_port) as sftp:
                try:
                    sftp.remove(parsed.path)
                except FileNotFoundError:
                    return False
            return True
        path = Path(uri_or_key)
        if not path.is_absolute():
            path = self.local_root / uri_or_key
        if not path.exists():
            return False
        path.unlink()
        return True

    def resolve_local_path(self, uri_or_key: str) -> Path:
        """Return a local Path (downloading from S3 to /tmp if running on ECS)."""
        if uri_or_key.startswith("s3://"):
            data = self.get_bytes(uri_or_key)
            tmp_path = Path("/tmp/marketflow_cache") / uri_or_key.replace("s3://", "")
            tmp_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_bytes(data)
            return tmp_path
        path = Path(uri_or_key)
        return path if path.is_absolute() else (self.local_root / uri_or_key)

    def list_keys(self, prefix: str) -> list[str]:
        """List objects below a landing prefix for local or S3 storage."""
        if prefix.startswith("sftp://"):
            parsed = urlsplit(prefix)
            directory = parsed.path.rstrip("/")
            with self._sftp_client(parsed.hostname or "", parsed.port or settings.sftp_port) as sftp:
                return [
                    f"sftp://{parsed.hostname}:{parsed.port or settings.sftp_port}{directory}/{entry.filename}"
                    for entry in sftp.listdir_attr(directory)
                    if S_ISREG(entry.st_mode)
                ]
        clean_prefix = prefix.strip("/")
        if self.backend == "s3":
            keys: list[str] = []
            paginator = self.s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=clean_prefix + "/"):
                keys.extend(item["Key"] for item in page.get("Contents", []))
            return keys

        root = self.local_root / clean_prefix
        if not root.exists():
            return []
        return [str(path.relative_to(self.local_root)).replace("\\", "/") for path in root.rglob("*") if path.is_file()]

    def last_modified(self, uri_or_key: str) -> datetime | None:
        """Return the source object's receive timestamp in UTC when available."""
        if uri_or_key.startswith("sftp://"):
            parsed = urlsplit(uri_or_key)
            with self._sftp_client(parsed.hostname or "", parsed.port or settings.sftp_port) as sftp:
                modified = sftp.stat(parsed.path).st_mtime
            return datetime.fromtimestamp(modified, tz=timezone.utc)
        if uri_or_key.startswith("s3://"):
            _, _, rest = uri_or_key.partition("s3://")
            bucket, _, key = rest.partition("/")
            return self.s3.head_object(Bucket=bucket, Key=key)["LastModified"].astimezone(timezone.utc)
        if self.backend == "s3":
            key = uri_or_key.lstrip("/")
            return self.s3.head_object(Bucket=self.bucket, Key=key)["LastModified"].astimezone(timezone.utc)
        path = Path(uri_or_key)
        if not path.is_absolute():
            path = self.local_root / uri_or_key
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)

    @staticmethod
    def _sftp_client(host: str, port: int) -> paramiko.SFTPClient:
        transport = paramiko.Transport((host, port))
        if settings.sftp_private_key:
            key = paramiko.RSAKey.from_private_key_file(settings.sftp_private_key)
            transport.connect(username=settings.sftp_username, pkey=key)
        else:
            transport.connect(username=settings.sftp_username, password=settings.sftp_password)
        client = paramiko.SFTPClient.from_transport(transport)
        if client is None:
            transport.close()
            raise OSError("Unable to open SFTP client")
        return client


storage_client = StorageClient()
