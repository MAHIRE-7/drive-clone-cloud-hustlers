"""Entrypoint to launch the CloudDrive S3 server or run S3 diagnostics."""

import argparse
import sys

import uvicorn

from app.config import get_settings
from app.s3_test import cli_main as s3_test_cli


def main() -> None:
    parser = argparse.ArgumentParser(description="CloudDrive S3")
    parser.add_argument(
        "--test-s3",
        action="store_true",
        help="Run S3 connectivity and permission diagnostics and exit.",
    )
    args = parser.parse_args()

    if args.test_s3:
        sys.exit(s3_test_cli())

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=False,
    )


if __name__ == "__main__":
    main()
