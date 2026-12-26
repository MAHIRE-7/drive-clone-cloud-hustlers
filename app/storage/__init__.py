"""Storage backend factory."""

from functools import lru_cache

from app.aws_logs import install_aws_sdk_log_bridge, log_aws_event
from app.config import Settings, get_settings
from app.storage.base import StorageBackend
from app.storage.local_backend import LocalStorageBackend
from app.storage.s3_backend import S3Backend


def create_storage_backend(settings: Settings) -> StorageBackend:
    """Create the configured S3 or local storage backend."""
    install_aws_sdk_log_bridge()
    if settings.effective_backend == "s3":
        backend = S3Backend(
            bucket=settings.s3_bucket_name,
            region=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            aws_session_token=settings.aws_session_token,
            endpoint_url=settings.s3_endpoint_url,
            root_prefix=settings.s3_root_prefix,
        )
        log_aws_event(
            level="INFO",
            source="s3.init",
            operation="InitializeS3Backend",
            bucket=backend.bucket,
            message=f"Initialized S3 backend (region={backend.region or 'auto'}, creds={backend.credential_source})",
        )
        return backend
    log_aws_event(
        level="WARNING",
        source="storage.local",
        operation="InitializeLocalFallback",
        message="S3_BUCKET_NAME not configured; using local S3 simulator (set S3_BUCKET_NAME for AWS S3).",
    )
    return LocalStorageBackend(root_dir=settings.local_storage_dir)


@lru_cache
def get_storage_backend() -> StorageBackend:
    """Return a cached storage backend instance for FastAPI dependencies."""
    return create_storage_backend(get_settings())
