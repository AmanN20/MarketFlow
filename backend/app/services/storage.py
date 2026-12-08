"""Storage abstraction supporting local filesystem (dev) and Amazon S3 (ECS Fargate)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import boto3

from app.core.config import settings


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
        if self.backend == "s3":
            self.s3.put_object(
                Bucket=self.bucket,
                Key=clean_key,
                Body=data,
                ServerSideEncryption="AES256",
            )
            return f"s3://{self.bucket}/{clean_key}"

        dest = self.local_root / clean_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return str(dest)

    def get_bytes(self, uri_or_key: str) -> bytes:
        if uri_or_key.startswith("s3://"):
            _, _, rest = uri_or_key.partition("s3://")
            bucket, _, key = rest.partition("/")
            resp = self.s3.get_object(Bucket=bucket, Key=key)
            return resp["Body"].read()

        path = Path(uri_or_key)
        if not path.is_absolute():
            path = self.local_root / uri_or_key
        return path.read_bytes()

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


storage_client = StorageClient()
