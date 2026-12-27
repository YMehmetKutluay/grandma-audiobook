"""Storage for the published files. Works with any S3-compatible service (Google Cloud Storage, Amazon S3, MinIO, ...)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..errors import AudiobookError, ConfigError


class StorageError(AudiobookError):
    pass


class Storage(Protocol):
    def exists(self, key: str, size: int | None = None) -> bool:
        """True if the object exists (and, when size is given, has exactly that many bytes)."""
        ...

    def upload_file(self, path: Path, key: str, content_type: str, cache_control: str) -> None: ...

    def put_bytes(self, data: bytes, key: str, content_type: str, cache_control: str) -> None: ...

    def list_keys(self, prefix: str) -> list[str]: ...

    def delete_keys(self, keys: list[str]) -> None: ...


@dataclass(frozen=True)
class S3Config:
    endpoint: str
    access_key_id: str
    secret_access_key: str
    bucket: str
    public_base_url: str
    region: str = "auto"  # Google Cloud Storage uses "auto"; Amazon S3 needs the bucket's region, e.g. eu-central-1

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "S3Config":
        env = os.environ if environ is None else environ
        required = {
            "S3_ENDPOINT": "the storage service address, e.g. https://storage.googleapis.com",
            "S3_ACCESS_KEY_ID": "the access key ID",
            "S3_SECRET_ACCESS_KEY": "the secret access key",
            "S3_BUCKET": "the bucket name",
            "PUBLIC_BASE_URL": "the public address of the bucket, e.g. https://storage.googleapis.com/<bucket>",
        }
        missing = [name for name in required if not env.get(name, "").strip()]
        if missing:
            lines = "\n".join(f"  {name}  ({required[name]})" for name in missing)
            raise ConfigError(f"Missing storage settings in .env:\n{lines}\nSee the README section 'Publishing as a podcast'.")
        base = env["PUBLIC_BASE_URL"].strip().rstrip("/")
        if not base.startswith(("https://", "http://")):
            raise ConfigError("PUBLIC_BASE_URL must start with https:// (for example https://storage.googleapis.com/<bucket>).")
        endpoint = env["S3_ENDPOINT"].strip().rstrip("/")
        if not endpoint.startswith(("https://", "http://")):
            raise ConfigError("S3_ENDPOINT must start with https:// (see .env.example).")
        return cls(
            endpoint=endpoint,
            access_key_id=env["S3_ACCESS_KEY_ID"].strip(),
            secret_access_key=env["S3_SECRET_ACCESS_KEY"].strip(),
            bucket=env["S3_BUCKET"].strip(),
            public_base_url=base,
            region=env.get("S3_REGION", "").strip() or "auto",
        )


class S3Storage:
    def __init__(self, config: S3Config):
        import boto3  # imported here so the rest of the tool works without the optional dependency
        from botocore.config import Config

        self._bucket = config.bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=config.endpoint,
            aws_access_key_id=config.access_key_id,
            aws_secret_access_key=config.secret_access_key,
            region_name=config.region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 5, "mode": "standard"},
                # Newer boto3 adds checksum headers that several S3-compatible services reject.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def _explain(self, action: str, exc: Exception) -> StorageError:
        """Turn a boto error into a message the user can act on."""
        from botocore.exceptions import ClientError

        if isinstance(exc, ClientError):
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied", "403"):
                return StorageError(
                    f"The storage service refused access while trying to {action} ({code}). "
                    "Check S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY and that the token may read and write this bucket."
                )
            if code == "NoSuchBucket":
                return StorageError(f"Bucket '{self._bucket}' was not found. Check S3_BUCKET and S3_ENDPOINT.")
            return StorageError(f"Storage error while trying to {action}: {code or exc}")
        return StorageError(f"Could not reach the storage service while trying to {action}: {exc}")

    def _call(self, action: str, func, **kwargs):
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return func(**kwargs)
        except (ClientError, BotoCoreError) as exc:
            raise self._explain(action, exc) from exc

    def exists(self, key: str, size: int | None = None) -> bool:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            head = self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code", "") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise self._explain(f"check {key}", exc) from exc
        except BotoCoreError as exc:
            raise self._explain(f"check {key}", exc) from exc
        return size is None or head.get("ContentLength") == size

    def upload_file(self, path: Path, key: str, content_type: str, cache_control: str) -> None:
        self._call(
            f"upload {key}",
            self._client.upload_file,
            Filename=str(path),
            Bucket=self._bucket,
            Key=key,
            ExtraArgs={"ContentType": content_type, "CacheControl": cache_control},
        )

    def put_bytes(self, data: bytes, key: str, content_type: str, cache_control: str) -> None:
        self._call(
            f"upload {key}",
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control,
        )

    def list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        while True:
            kwargs = {"Bucket": self._bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            page = self._call("list files", self._client.list_objects_v2, **kwargs)
            keys.extend(item["Key"] for item in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return keys
            token = page["NextContinuationToken"]

    def delete_keys(self, keys: list[str]) -> None:
        for key in keys:  # one request each: simple, and works on every S3-compatible service
            self._call(f"delete {key}", self._client.delete_object, Bucket=self._bucket, Key=key)


class MemoryStorage:
    """In-memory storage for tests and dry runs. Records every write."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.uploads: list[str] = []  # keys written, in order
        self.deleted: list[str] = []

    def exists(self, key: str, size: int | None = None) -> bool:
        return key in self.objects and (size is None or len(self.objects[key]) == size)

    def upload_file(self, path: Path, key: str, content_type: str, cache_control: str) -> None:
        self.put_bytes(path.read_bytes(), key, content_type, cache_control)

    def put_bytes(self, data: bytes, key: str, content_type: str, cache_control: str) -> None:
        self.objects[key] = data
        self.content_types[key] = content_type
        self.uploads.append(key)

    def list_keys(self, prefix: str) -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    def delete_keys(self, keys: list[str]) -> None:
        for key in keys:
            self.objects.pop(key, None)
            self.deleted.append(key)
