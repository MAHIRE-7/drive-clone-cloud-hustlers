"""In-memory ring buffer and botocore log bridge for AWS/S3 dashboard logs."""

from __future__ import annotations

import logging
import re
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Literal

from app.models import AwsLogEntry

_MAX_LOGS = 500
_lock = threading.Lock()
_entries: deque[AwsLogEntry] = deque(maxlen=_MAX_LOGS)
_seq = 0
_handler_installed = False

_SECRET_PATTERNS = [
    re.compile(r"(AWS_SECRET_ACCESS_KEY\s*=\s*)(\S+)", re.IGNORECASE),
    re.compile(r"(Signature=)([A-Za-z0-9+/=%]+)", re.IGNORECASE),
    re.compile(r"(X-Amz-Security-Token=)([^&\s]+)", re.IGNORECASE),
]


def _redact(text: str) -> str:
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def log_aws_event(
    *,
    level: Literal["INFO", "WARNING", "ERROR"] = "INFO",
    source: str,
    operation: str,
    message: str,
    bucket: str | None = None,
    key: str | None = None,
    duration_ms: float | None = None,
    request_id: str | None = None,
    error_code: str | None = None,
) -> AwsLogEntry:
    """Append an AWS/S3 event to the dashboard log buffer."""
    global _seq
    with _lock:
        _seq += 1
        entry = AwsLogEntry(
            id=_seq,
            timestamp=datetime.now(timezone.utc),
            level=level,
            source=source,
            operation=operation,
            message=_redact(message),
            bucket=bucket,
            key=key,
            duration_ms=duration_ms,
            request_id=request_id,
            error_code=error_code,
        )
        _entries.append(entry)
        return entry


def get_aws_logs(
    *,
    limit: int = 200,
    level: str | None = None,
    since_id: int = 0,
) -> list[AwsLogEntry]:
    """Return recent AWS/S3 log entries filtered optionally by level or since_id."""
    with _lock:
        items = list(_entries)
    if since_id > 0:
        items = [item for item in items if item.id > since_id]
    if level:
        target = level.strip().upper()
        items = [item for item in items if item.level == target]
    if limit > 0:
        items = items[-limit:]
    return items


def clear_aws_logs() -> None:
    """Clear all buffered AWS/S3 logs."""
    with _lock:
        _entries.clear()


class _BotocoreDashboardHandler(logging.Handler):
    """Forwards botocore credential and warning/error logs to the dashboard buffer."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            if record.levelno >= logging.ERROR:
                lvl: Literal["INFO", "WARNING", "ERROR"] = "ERROR"
            elif record.levelno >= logging.WARNING:
                lvl = "WARNING"
            else:
                lvl = "INFO"
            log_aws_event(
                level=lvl,
                source=record.name,
                operation="AWS_SDK",
                message=msg,
            )
        except Exception:
            pass


def install_aws_sdk_log_bridge() -> None:
    """Attach a handler to botocore loggers once to surface IAM/credential/SDK logs."""
    global _handler_installed
    with _lock:
        if _handler_installed:
            return
        handler = _BotocoreDashboardHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))

        cred_logger = logging.getLogger("botocore.credentials")
        if cred_logger.level == logging.NOTSET or cred_logger.level > logging.INFO:
            cred_logger.setLevel(logging.INFO)
        cred_logger.addHandler(handler)

        botocore_logger = logging.getLogger("botocore")
        if botocore_logger.level == logging.NOTSET or botocore_logger.level > logging.WARNING:
            botocore_logger.setLevel(logging.WARNING)
        botocore_logger.addHandler(handler)

        _handler_installed = True
