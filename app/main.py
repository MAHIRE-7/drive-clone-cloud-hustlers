"""FastAPI application and REST API for the S3 Drive Clone."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.aws_logs import clear_aws_logs, get_aws_logs, log_aws_event
from app.config import Settings, get_settings
from app.models import (
    AwsLogsResponse,
    CreateFolderRequest,
    DriveItem,
    ListResponse,
    MoveRequest,
    RenameRequest,
    S3TestRequest,
    S3TestResponse,
    SearchResponse,
    StorageStatus,
)
from app.s3_test import run_s3_test
from app.storage import get_storage_backend
from app.storage.base import (
    InvalidPathError,
    StorageBackend,
    normalize_folder_path,
    validate_item_name,
)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

def _print_deploy_banner() -> None:
    """Display a friendly startup message once the app is deployed and ready."""
    settings_fn = app.dependency_overrides.get(get_settings, get_settings)
    cfg = settings_fn()

    if cfg.effective_backend == "s3":
        backend_label = f"AWS S3 (bucket: {cfg.s3_bucket_name.strip()})"
        auth_label = "EC2 IAM Instance Role / default AWS credential chain"
    else:
        backend_label = f"Local S3 Simulator ({cfg.local_storage_dir})"
        auth_label = "Local dev mode (no AWS credentials required)"

    banner = (
        "\n"
        "================================================================\n"
        "  CloudDrive S3 is LIVE!\n"
        "----------------------------------------------------------------\n"
        f"  Backend     : {backend_label}\n"
        f"  Auth Mode   : {auth_label}\n"
        f"  Listening   : http://{cfg.app_host}:{cfg.app_port}\n"
        "----------------------------------------------------------------\n"
        "  It was a pleasure building this with you!\n"
        "  Champ, you did it - you deployed CloudDrive S3 and passed\n"
        "  Level 1! Go push some files to S3 and enjoy the ride.\n"
        "================================================================\n"
    )
    print(banner, flush=True)
    log_aws_event(
        level="INFO",
        source="app.startup",
        operation="DeployReady",
        bucket=cfg.s3_bucket_name.strip() or None,
        message="Champ, you did it! CloudDrive S3 is live - you passed Level 1!",
    )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Run startup banner once the FastAPI application is ready to serve."""
    _print_deploy_banner()
    yield


app = FastAPI(title="CloudDrive S3", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def _handle_storage_error(exc: Exception) -> HTTPException:
    if isinstance(exc, InvalidPathError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, FileExistsError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (ClientError, BotoCoreError)):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"S3 storage error: {exc}",
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unexpected storage error.",
    )


def _content_disposition(disposition: Literal["inline", "attachment"], filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").replace('"', "") or "file"
    encoded = quote(filename)
    return f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    """Serve the Drive web UI."""
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/status", response_model=StorageStatus)
def api_status(backend: StorageBackend = Depends(get_storage_backend)) -> StorageStatus:
    """Return active storage backend details and usage totals."""
    return backend.status()


@app.get("/api/items", response_model=ListResponse)
def api_list_items(
    path: str = Query(default=""),
    backend: StorageBackend = Depends(get_storage_backend),
) -> ListResponse:
    """List folders and files inside the requested S3 prefix / folder path."""
    try:
        # Calls S3 ListObjectsV2 with Prefix + Delimiter="/" inside S3Backend.list_folder()
        return backend.list_folder(path)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.get("/api/folders", response_model=list[DriveItem])
def api_list_all_folders(
    backend: StorageBackend = Depends(get_storage_backend),
) -> list[DriveItem]:
    """List all folders in the Drive for the Move destination picker."""
    try:
        return backend.list_all_folders()
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.post("/api/folders", response_model=DriveItem, status_code=status.HTTP_201_CREATED)
def api_create_folder(
    payload: CreateFolderRequest,
    backend: StorageBackend = Depends(get_storage_backend),
) -> DriveItem:
    """Create a new folder inside parent_path."""
    try:
        return backend.create_folder(payload.parent_path, payload.name)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.post("/api/files/upload", status_code=status.HTTP_201_CREATED)
def api_upload_files(
    folder_path: str = Form(default=""),
    relative_paths: list[str] | None = Form(default=None),
    files: list[UploadFile] = File(...),
    backend: StorageBackend = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> dict[str, list[DriveItem]]:
    """Upload one or more files (including nested folder uploads) into the bucket."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No files were provided.",
        )

    max_bytes = settings.max_upload_mb * 1024 * 1024
    uploaded: list[DriveItem] = []

    try:
        base_folder = normalize_folder_path(folder_path)
        for idx, upload in enumerate(files):
            # Enforce size limit using underlying SpooledTemporaryFile seek
            upload.file.seek(0, 2)
            file_size = upload.file.tell()
            upload.file.seek(0)
            if file_size > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"File '{upload.filename}' exceeds {settings.max_upload_mb} MB limit.",
                )

            rel_raw = (
                relative_paths[idx]
                if relative_paths and idx < len(relative_paths) and relative_paths[idx]
                else (upload.filename or "untitled")
            )
            rel_clean = rel_raw.replace("\\", "/").strip("/")
            parts = [p for p in rel_clean.split("/") if p]
            if not parts:
                raise InvalidPathError("Uploaded file has an invalid filename.")

            filename = validate_item_name(parts[-1])
            sub_parts = [validate_item_name(p) for p in parts[:-1]]
            target_folder = "/".join([p for p in [base_folder, *sub_parts] if p])

            if sub_parts and hasattr(backend, "ensure_folder"):
                # Create zero-byte "folder/" markers in S3 before pushing nested files
                backend.ensure_folder(target_folder)

            # Push the uploaded file stream directly to S3 via boto3 upload_fileobj()
            item = backend.upload_file(
                folder_path=target_folder,
                filename=filename,
                file_obj=upload.file,
                content_type=upload.content_type or "",
            )
            uploaded.append(item)
            upload.file.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise _handle_storage_error(exc) from exc

    return {"uploaded": uploaded}


@app.get("/api/files/download")
def api_download_file(
    path: str = Query(..., min_length=1),
    backend: StorageBackend = Depends(get_storage_backend),
) -> StreamingResponse:
    """Download a file as an attachment."""
    try:
        file_stream = backend.open_file(path)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc

    headers = {
        "Content-Disposition": _content_disposition("attachment", file_stream.filename),
        "Content-Length": str(file_stream.size),
    }
    return StreamingResponse(
        file_stream.stream,
        media_type=file_stream.content_type,
        headers=headers,
    )


@app.get("/api/files/preview")
def api_preview_file(
    path: str = Query(..., min_length=1),
    backend: StorageBackend = Depends(get_storage_backend),
) -> StreamingResponse:
    """Stream a file inline for browser preview."""
    try:
        file_stream = backend.open_file(path)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc

    headers = {
        "Content-Disposition": _content_disposition("inline", file_stream.filename),
        "Content-Length": str(file_stream.size),
    }
    return StreamingResponse(
        file_stream.stream,
        media_type=file_stream.content_type,
        headers=headers,
    )


@app.patch("/api/items/rename", response_model=DriveItem)
def api_rename_item(
    payload: RenameRequest,
    backend: StorageBackend = Depends(get_storage_backend),
) -> DriveItem:
    """Rename a file or folder."""
    try:
        return backend.rename_item(payload.path, payload.new_name, payload.item_type)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.post("/api/items/move", response_model=DriveItem)
def api_move_item(
    payload: MoveRequest,
    backend: StorageBackend = Depends(get_storage_backend),
) -> DriveItem:
    """Move a file or folder into destination_folder."""
    try:
        return backend.move_item(
            payload.source_path,
            payload.destination_folder,
            payload.item_type,
        )
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.delete("/api/items", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_item(
    path: str = Query(..., min_length=1),
    item_type: Literal["folder", "file"] = Query(...),
    backend: StorageBackend = Depends(get_storage_backend),
) -> None:
    """Delete a file or recursively delete a folder."""
    try:
        backend.delete_item(path, item_type)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.get("/api/search", response_model=SearchResponse)
def api_search(
    q: str = Query(..., min_length=1),
    backend: StorageBackend = Depends(get_storage_backend),
) -> SearchResponse:
    """Search for files and folders matching q."""
    try:
        items = backend.search(q)
        return SearchResponse(query=q, items=items)
    except Exception as exc:
        raise _handle_storage_error(exc) from exc


@app.get("/api/s3/config")
def api_s3_config(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """Return non-secret S3 configuration hints for the S3 Test modal."""
    bucket = settings.s3_bucket_name.strip()
    if bucket == "your-drive-bucket-name":
        bucket = ""
    return {
        "bucket": bucket,
        "region": settings.aws_region.strip(),
        "endpoint_url": settings.s3_endpoint_url.strip(),
        "root_prefix": settings.s3_root_prefix.strip(),
        "has_explicit_keys": bool(
            settings.aws_access_key_id.strip() and settings.aws_secret_access_key.strip()
        ),
    }


@app.post("/api/s3/test", response_model=S3TestResponse)
def api_s3_test(
    payload: S3TestRequest,
    settings: Settings = Depends(get_settings),
) -> S3TestResponse:
    """Run S3 connectivity and permission diagnostics."""
    return run_s3_test(payload, settings=settings)


@app.get("/api/logs", response_model=AwsLogsResponse)
def api_get_logs(
    limit: int = Query(default=200, ge=1, le=500),
    level: str | None = Query(default=None),
    since_id: int = Query(default=0, ge=0),
) -> AwsLogsResponse:
    """Return buffered AWS/S3 logs for the dashboard log viewer."""
    logs = get_aws_logs(limit=limit, level=level, since_id=since_id)
    return AwsLogsResponse(logs=logs, total=len(logs))


@app.delete("/api/logs", status_code=status.HTTP_204_NO_CONTENT)
def api_clear_logs() -> None:
    """Clear the in-memory AWS/S3 dashboard log buffer."""
    clear_aws_logs()
