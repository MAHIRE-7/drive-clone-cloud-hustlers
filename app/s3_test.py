"""S3 connection & permission diagnostic runner (usable via API and CLI)."""

from __future__ import annotations

import sys
import time
import uuid
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.aws_logs import log_aws_event
from app.config import Settings, get_settings
from app.models import S3TestRequest, S3TestResponse, S3TestStep
from app.storage.base import normalize_folder_path
from app.storage.s3_backend import build_s3_client


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def run_s3_test(
    request: S3TestRequest,
    settings: Settings | None = None,
    client: Any | None = None,
    credential_source_override: str | None = None,
) -> S3TestResponse:
    """Verify AWS credentials (env, .env, or EC2 IAM role) and S3 bucket operations."""
    cfg = settings or get_settings()
    use_saved = request.use_saved_config

    bucket = request.bucket.strip() or (cfg.s3_bucket_name.strip() if use_saved else "")
    if not bucket or bucket == "your-drive-bucket-name":
        return S3TestResponse(
            ok=False,
            bucket=bucket or "(not set)",
            region=None,
            credential_source="Not checked",
            summary="No S3 bucket name provided. Set S3_BUCKET_NAME in .env or enter a bucket name.",
            steps=[
                S3TestStep(
                    name="Configuration",
                    ok=False,
                    detail="S3_BUCKET_NAME is empty.",
                )
            ],
        )

    region = request.region.strip() or (cfg.aws_region.strip() if use_saved else "")
    endpoint_url = request.endpoint_url.strip() or (cfg.s3_endpoint_url.strip() if use_saved else "")
    raw_prefix = request.root_prefix.strip() or (cfg.s3_root_prefix.strip() if use_saved else "")
    try:
        root_prefix = normalize_folder_path(raw_prefix)
    except ValueError as exc:
        return S3TestResponse(
            ok=False,
            bucket=bucket,
            region=region or None,
            credential_source="Not checked",
            summary=f"Invalid root prefix: {exc}",
            steps=[S3TestStep(name="Configuration", ok=False, detail=str(exc))],
        )

    key_id = request.aws_access_key_id.strip()
    secret = request.aws_secret_access_key.strip()
    token = request.aws_session_token.strip()
    if use_saved and not (key_id and secret):
        key_id = cfg.aws_access_key_id.strip()
        secret = cfg.aws_secret_access_key.strip()
        token = token or cfg.aws_session_token.strip()

    steps: list[S3TestStep] = []

    if client is not None:
        s3_client = client
        resolved_region = region or None
        cred_source = credential_source_override or "Injected client"
    else:
        s3_client, resolved_region, cred_source = build_s3_client(
            region=region,
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
            aws_session_token=token,
            endpoint_url=endpoint_url,
        )

    # 1. Credential resolution
    if cred_source == "None found":
        _record_step(
            steps,
            name="Resolve AWS Credentials",
            ok=False,
            detail=(
                "No AWS credentials found in .env, environment variables, ~/.aws, "
                "or EC2 IAM Instance Role."
            ),
            bucket=bucket,
        )
        return S3TestResponse(
            ok=False,
            bucket=bucket,
            region=resolved_region,
            credential_source=cred_source,
            summary="No AWS credentials found.",
            steps=steps,
        )

    _record_step(
        steps,
        name="Resolve AWS Credentials",
        ok=True,
        detail=f"Using {cred_source}",
        bucket=bucket,
    )

    # 2. HeadBucket
    t0 = time.perf_counter()
    try:
        head_resp = s3_client.head_bucket(Bucket=bucket)
        detected_region = (
            head_resp.get("ResponseMetadata", {})
            .get("HTTPHeaders", {})
            .get("x-amz-bucket-region")
        )
        resolved_region = detected_region or resolved_region
        _record_step(
            steps,
            name="Bucket Reachable (HeadBucket)",
            ok=True,
            detail=f"Bucket '{bucket}' accessible"
            + (f" (region: {resolved_region})" if resolved_region else ""),
            bucket=bucket,
            duration_ms=_elapsed_ms(t0),
        )
    except (ClientError, BotoCoreError) as exc:
        _record_step(
            steps,
            name="Bucket Reachable (HeadBucket)",
            ok=False,
            detail=str(exc),
            bucket=bucket,
            duration_ms=_elapsed_ms(t0),
        )
        return S3TestResponse(
            ok=False,
            bucket=bucket,
            region=resolved_region,
            credential_source=cred_source,
            summary=f"Failed to access bucket '{bucket}': {exc}",
            steps=steps,
        )

    # 3. ListObjectsV2
    prefix_slash = f"{root_prefix}/" if root_prefix else ""
    t0 = time.perf_counter()
    try:
        list_resp = s3_client.list_objects_v2(
            Bucket=bucket,
            Prefix=prefix_slash,
            Delimiter="/",
            MaxKeys=5,
        )
        folder_count = len(list_resp.get("CommonPrefixes", []))
        object_count = len(list_resp.get("Contents", []))
        _record_step(
            steps,
            name="List Prefix (ListObjectsV2)",
            ok=True,
            detail=f"Listed '{prefix_slash or '/'}' ({folder_count} folder prefix(es), {object_count} object(s) sampled)",
            bucket=bucket,
            duration_ms=_elapsed_ms(t0),
        )
    except (ClientError, BotoCoreError) as exc:
        _record_step(
            steps,
            name="List Prefix (ListObjectsV2)",
            ok=False,
            detail=str(exc),
            bucket=bucket,
            duration_ms=_elapsed_ms(t0),
        )
        return S3TestResponse(
            ok=False,
            bucket=bucket,
            region=resolved_region,
            credential_source=cred_source,
            summary=f"Bucket reachable, but listing failed: {exc}",
            steps=steps,
        )

    # 4. Write / Read / Delete roundtrip
    if request.run_write_test:
        probe_dir = f"{prefix_slash}_clouddrive_s3_test_{uuid.uuid4().hex[:8]}/"
        probe_file = f"{probe_dir}probe.txt"
        payload = b"clouddrive-s3-connectivity-ok"
        created_keys: list[str] = []

        t0 = time.perf_counter()
        try:
            s3_client.put_object(Bucket=bucket, Key=probe_dir, Body=b"")
            created_keys.append(probe_dir)
            s3_client.put_object(
                Bucket=bucket,
                Key=probe_file,
                Body=payload,
                ContentType="text/plain",
            )
            created_keys.append(probe_file)
            _record_step(
                steps,
                name="Create Folder & Upload File (PutObject)",
                ok=True,
                detail=f"Created temporary test folder & object under '{probe_dir}'",
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
        except (ClientError, BotoCoreError) as exc:
            _record_step(
                steps,
                name="Create Folder & Upload File (PutObject)",
                ok=False,
                detail=str(exc),
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
            _cleanup_probe_keys(s3_client, bucket, created_keys)
            return S3TestResponse(
                ok=False,
                bucket=bucket,
                region=resolved_region,
                credential_source=cred_source,
                summary=f"Read-only access works, but PutObject failed: {exc}",
                steps=steps,
            )

        t0 = time.perf_counter()
        try:
            got = s3_client.get_object(Bucket=bucket, Key=probe_file)
            body = got["Body"]
            try:
                content = b"".join(body.iter_chunks(chunk_size=1024))
            finally:
                body.close()
            if content != payload:
                raise ValueError("Downloaded probe payload did not match uploaded bytes.")
            _record_step(
                steps,
                name="Read File Back (GetObject)",
                ok=True,
                detail="Downloaded and verified probe file contents",
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
        except (ClientError, BotoCoreError, ValueError) as exc:
            _record_step(
                steps,
                name="Read File Back (GetObject)",
                ok=False,
                detail=str(exc),
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
            _cleanup_probe_keys(s3_client, bucket, created_keys)
            return S3TestResponse(
                ok=False,
                bucket=bucket,
                region=resolved_region,
                credential_source=cred_source,
                summary=f"Upload worked, but GetObject failed: {exc}",
                steps=steps,
            )

        t0 = time.perf_counter()
        try:
            s3_client.delete_objects(
                Bucket=bucket,
                Delete={"Objects": [{"Key": k} for k in created_keys], "Quiet": True},
            )
            _record_step(
                steps,
                name="Cleanup Test Objects (DeleteObjects)",
                ok=True,
                detail="Removed temporary test folder and probe file",
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
        except (ClientError, BotoCoreError) as exc:
            _record_step(
                steps,
                name="Cleanup Test Objects (DeleteObjects)",
                ok=False,
                detail=str(exc),
                bucket=bucket,
                duration_ms=_elapsed_ms(t0),
            )
            return S3TestResponse(
                ok=False,
                bucket=bucket,
                region=resolved_region,
                credential_source=cred_source,
                summary=f"DeleteObjects cleanup failed: {exc}",
                steps=steps,
            )

    return S3TestResponse(
        ok=True,
        bucket=bucket,
        region=resolved_region,
        credential_source=cred_source,
        summary=f"All S3 checks passed for '{bucket}' via {cred_source}.",
        steps=steps,
    )


def _record_step(
    steps: list[S3TestStep],
    *,
    name: str,
    ok: bool,
    detail: str,
    bucket: str,
    duration_ms: float = 0.0,
) -> None:
    steps.append(S3TestStep(name=name, ok=ok, detail=detail, duration_ms=duration_ms))
    log_aws_event(
        level="INFO" if ok else "ERROR",
        source="s3.test",
        operation=name,
        bucket=bucket,
        duration_ms=duration_ms or None,
        message=detail,
    )


def _cleanup_probe_keys(s3_client: Any, bucket: str, keys: list[str]) -> None:
    if not keys:
        return
    try:
        s3_client.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": k} for k in keys], "Quiet": True},
        )
    except Exception:
        pass


def cli_main() -> int:
    """Run S3 connectivity diagnostics from the command line."""
    result = run_s3_test(S3TestRequest(use_saved_config=True, run_write_test=True))
    print(f"Bucket:      {result.bucket}")
    print(f"Region:      {result.region or '(auto)'}")
    print(f"Credentials: {result.credential_source}")
    print(f"Status:      {'PASS' if result.ok else 'FAIL'} - {result.summary}")
    for step in result.steps:
        mark = "[PASS]" if step.ok else "[FAIL]"
        timing = f" ({step.duration_ms} ms)" if step.duration_ms else ""
        print(f"  {mark} {step.name}{timing}: {step.detail}")
    if result.ok:
        print("\nIt was a pleasure! Champ, you did it - S3 is verified and you passed Level 1!")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(cli_main())
