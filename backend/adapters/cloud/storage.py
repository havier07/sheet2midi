"""Private S3 bucket. Only the incoming prefix is writable by a browser."""
import hashlib
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from backend.adapters.local.storage import LocalDiskStorage
from backend.core.security import safe_relative_path


@dataclass(frozen=True)
class Upload:
    key: str
    size: int
    sha256: str


class R2Storage:
    prefix = "sheet2midi/"

    def __init__(self, config, client=None):
        self.bucket = config.r2_bucket
        self.limit = config.max_upload_mb * 1024**2
        self.cache = LocalDiskStorage(config.storage_root / "cloud-cache", config.artifact_ttl_hours)
        self.client = client or boto3.client(
            "s3", endpoint_url=config.r2_endpoint_url, region_name=config.r2_region,
            aws_access_key_id=config.r2_access_key_id.get_secret_value(),
            aws_secret_access_key=config.r2_secret_access_key.get_secret_value(),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                          request_checksum_calculation="when_required",
                          connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}))

    def _object(self, key):
        if not safe_relative_path(key) or "\\" in key:
            raise ValueError("Invalid storage key")
        return {"Bucket": self.bucket, "Key": self.prefix + key}

    def put(self, key: str, data: bytes) -> None:
        self.client.put_object(**self._object(key), Body=data)

    def get(self, key: str) -> bytes:
        try:
            obj = self.client.get_object(**self._object(key))
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404", "NotFound"}:
                raise FileNotFoundError(key) from exc
            raise
        with closing(obj["Body"]) as body:
            return body.read()

    def delete(self, key: str) -> None:
        self.client.delete_object(**self._object(key))
        self.cache.delete(key)

    def cleanup_expired(self) -> int:
        self.cache.cleanup_expired()
        cutoff = datetime.now(UTC) - timedelta(seconds=self.cache.ttl_seconds)
        removed = 0
        pages = self.client.get_paginator("list_objects_v2")
        for page in pages.paginate(Bucket=self.bucket, Prefix=self.prefix):
            for item in page.get("Contents", []):
                if item["LastModified"] < cutoff:
                    self.client.delete_object(Bucket=self.bucket, Key=item["Key"])
                    removed += 1
        return removed

    def publish(self, folder, source):
        for path in source.rglob("*"):
            if path.is_file():
                self.put(f"{folder}/{path.relative_to(source).as_posix()}", path.read_bytes())

    def _path(self, key):
        """Materialize immutable objects for FileResponse, HITL and CLI exports."""
        path = self.cache._path(key)
        if not path.is_file():
            try:
                self.cache.put(key, self.get(key))
            except FileNotFoundError:
                pass
        return path

    def presign(self, content_length: int, sha256: str):
        if not 0 < content_length <= self.limit or not re.fullmatch("[0-9a-f]{64}", sha256):
            raise ValueError("E106")
        key = "incoming/" + uuid4().hex
        # SHA256 full-object checksums are not portable between R2 and B2.
        # Bind metadata to SigV4 and verify the actual bytes in the worker.
        params = dict(self._object(key), ContentLength=content_length, Metadata={"sha256": sha256})
        url = self.client.generate_presigned_url("put_object", Params=params, ExpiresIn=900,
                                                HttpMethod="PUT")
        return {"upload_key": key, "url": url, "method": "PUT", "expires_in": 900,
                "headers": {"x-amz-meta-sha256": sha256}, "content_length": content_length}

    def inspect(self, key: str) -> Upload:
        if not re.fullmatch("incoming/[0-9a-f]{32}", key):
            raise ValueError("E106")
        try:
            head = self.client.head_object(**self._object(key))
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"404", "NotFound", "NoSuchKey"}:
                raise ValueError("E106") from exc
            raise
        size, digest = head["ContentLength"], head.get("Metadata", {}).get("sha256", "")
        if not 0 < size <= self.limit or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("E106")
        return Upload(key, size, digest)

    def verified(self, upload: Upload) -> bytes:
        obj = self.client.get_object(**self._object(upload.key))
        with closing(obj["Body"]) as body:
            data = body.read(upload.size + 1)
        if len(data) != upload.size or hashlib.sha256(data).hexdigest() != upload.sha256:
            raise ValueError("E106")
        return data
