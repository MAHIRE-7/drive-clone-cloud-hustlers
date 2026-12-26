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

    # AWS S3 / S3-compatible configuration.
    # Leave AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY empty to use OS env vars,
    # ~/.aws/credentials, or an EC2 IAM Instance Role automatically.
    s3_bucket_name: str = ""
    aws_region: str = ""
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
