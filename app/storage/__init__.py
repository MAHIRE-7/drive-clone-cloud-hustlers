"""Storage backend factory."""

from functools import lru_cache

from app.config import Settings, get_settings
from app.storage.base import StorageBackend
from app.storage.local_backend import LocalStorageBackend
from app.storage.s3_backend import S3Backend


def create_storage_backend(settings: Settings) -> StorageBackend:
    """Create the configured S3 or local storage backend."""
    if settings.effective_backend == "s3":
        return S3Backend(
            bucket=settings.s3_bucket_name,
            region=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            endpoint_url=settings.s3_endpoint_url,
            root_prefix=settings.s3_root_prefix,
        )
    return LocalStorageBackend(root_dir=settings.local_storage_dir)


@lru_cache
def get_storage_backend() -> StorageBackend:
    """Return a cached storage backend instance for FastAPI dependencies."""
    return create_storage_backend(get_settings())
