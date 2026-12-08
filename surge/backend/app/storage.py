"""Save, load and delete photo files on local disk or Cloudflare R2."""

from pathlib import Path

from .db import (
    R2_ACCESS_KEY_ID,
    R2_ACCOUNT_ID,
    R2_BUCKET,
    R2_SECRET_ACCESS_KEY,
    STORAGE_BACKEND,
    UPLOAD_DIR,
)


class LocalStorage:
    def __init__(self, folder: Path):
        self.folder = folder

    def save(self, name: str, data: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / name).write_bytes(data)

    def load(self, name: str) -> bytes | None:
        path = self.folder / name
        return path.read_bytes() if path.is_file() else None

    def delete(self, name: str) -> None:
        (self.folder / name).unlink(missing_ok=True)


class R2Storage:
    def __init__(self, bucket: str, client):
        self.bucket = bucket
        self.client = client

    def save(self, name: str, data: bytes) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=name,
            Body=data,
            ContentType="image/jpeg",
        )

    def load(self, name: str) -> bytes | None:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=name)["Body"]
        except Exception as exc:
            if _is_missing(exc):
                return None
            raise
        return body.read()

    def delete(self, name: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=name)


def _is_missing(exc: Exception) -> bool:
    """Recognise the S3 errors that mean the object is simply not there."""
    response = getattr(exc, "response", {})
    code = str(response.get("Error", {}).get("Code", ""))
    return code in ("NoSuchKey", "404", "NotFound")


def _r2_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        region_name="auto",
    )


def _build():
    if STORAGE_BACKEND == "r2":
        return R2Storage(R2_BUCKET, _r2_client())
    return LocalStorage(UPLOAD_DIR)


_storage = None


def get_storage():
    """Return the configured photo store, building it once."""
    global _storage
    if _storage is None:
        _storage = _build()
    return _storage


def reset_storage() -> None:
    """Forget the cached store so the next call rebuilds it."""
    global _storage
    _storage = None
