"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the S3 Drive Clone."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    storage_backend: Literal["auto", "s3", "local"] = "auto"

    # AWS S3 configuration.
    # Static AWS keys are intentionally omitted from .env — on EC2, attach an
    # IAM Instance Role and boto3 will authenticate automatically via IMDS.
    s3_bucket_name: str = ""
    aws_region: str = ""
    # Kept optional (empty by default) for programmatic overrides / tests only
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_session_token: str = ""
    s3_endpoint_url: str = ""
    s3_root_prefix: str = ""

    # Local fallback storage directory
    local_storage_dir: Path = Path("./local_s3_data")

    # Server settings
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    max_upload_mb: int = 100

    @property
    def effective_backend(self) -> Literal["s3", "local"]:
        """Resolve whether to use S3 or local storage."""
        if self.storage_backend == "s3":
            return "s3"
        if self.storage_backend == "local":
            return "local"
        bucket = self.s3_bucket_name.strip()
        if bucket and bucket != "your-drive-bucket-name":
            return "s3"
        return "local"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
