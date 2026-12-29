"""AWS S3 (and S3-compatible) storage backend implementation."""

from __future__ import annotations

import mimetypes
import time
from datetime import datetime, timezone
from typing import Any, BinaryIO, Callable, Iterator, TypeVar

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.aws_logs import install_aws_sdk_log_bridge, log_aws_event
from app.models import DriveItem, ListResponse, StorageStatus
from app.storage.base import (
    FileStream,
    InvalidPathError,
    StorageBackend,
    build_breadcrumbs,
    name_of,
    normalize_file_path,
    normalize_folder_path,
    parent_of,
    validate_item_name,
)

_T = TypeVar("_T")


def _is_not_found(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"NoSuchKey", "404", "NotFound"} or status == 404


CREDENTIAL_LABELS = {
    "explicit": "Explicit (.env / config)",
    "env": "Environment variables",
    "shared-credentials-file": "Shared AWS credentials (~/.aws)",
    "config-file": "AWS config file (~/.aws)",
    "iam-role": "EC2 IAM Instance Role",
    "ec2-metadata": "EC2 IAM Instance Role",
    "container-role": "ECS Container IAM Role",
    "assume-role": "IAM AssumeRole",
    "sso": "AWS SSO",
}


def resolve_credential_source(session: boto3.Session) -> str:
    """Inspect the active boto3 credential provider without failing on missing creds."""
    try:
        creds = session.get_credentials()
    except Exception:
        return "Unavailable"
    if creds is None:
        return "None found"
    method = getattr(creds, "method", None) or "unknown"
    return CREDENTIAL_LABELS.get(method, method)


def build_s3_client(
    region: str = "",
    aws_access_key_id: str = "",
    aws_secret_access_key: str = "",
    aws_session_token: str = "",
    endpoint_url: str = "",
) -> tuple[Any, str | None, str]:
    """Build a boto3 S3 client using the EC2 IAM Instance Role (or default AWS chain).

    When access keys are left empty (recommended), boto3 automatically resolves
    credentials in standard order: OS env vars -> ~/.aws -> EC2 IAM Instance Role.
    """
    install_aws_sdk_log_bridge()

    session_kwargs: dict[str, Any] = {}
    clean_region = region.strip()
    if clean_region:
        session_kwargs["region_name"] = clean_region

    # Only pass explicit keys if supplied programmatically (e.g. unit tests / modal override).
    # In production on EC2, these stay empty so the attached IAM Instance Role is used.
    key_id = aws_access_key_id.strip()
    secret = aws_secret_access_key.strip()
    token = aws_session_token.strip()
    if key_id and secret:
        session_kwargs["aws_access_key_id"] = key_id
        session_kwargs["aws_secret_access_key"] = secret
        if token:
            session_kwargs["aws_session_token"] = token

    session = boto3.Session(**session_kwargs)
    resolved_region = clean_region or session.region_name or None
    cred_source = resolve_credential_source(session)

    log_aws_event(
        level="WARNING" if cred_source in {"None found", "Unavailable"} else "INFO",
        source="aws.credentials",
        operation="ResolveCredentials",
        message=f"Credential source: {cred_source} (region: {resolved_region or 'auto'})",
    )

    client_kwargs: dict[str, Any] = {
        "config": Config(signature_version="s3v4"),
    }
    if resolved_region:
        client_kwargs["region_name"] = resolved_region
    clean_endpoint = endpoint_url.strip()
    if clean_endpoint:
        client_kwargs["endpoint_url"] = clean_endpoint

    client = session.client("s3", **client_kwargs)
    return client, resolved_region, cred_source


class S3Backend(StorageBackend):
    """Stores Drive folders as S3 prefixes/0-byte markers and files as S3 objects."""

    def __init__(
        self,
        bucket: str,
        region: str = "",
        aws_access_key_id: str = "",
        aws_secret_access_key: str = "",
        aws_session_token: str = "",
        endpoint_url: str = "",
        root_prefix: str = "",
        client: Any | None = None,
        credential_source: str | None = None,
    ) -> None:
        self.bucket = bucket.strip()
        if not self.bucket:
            raise ValueError("S3_BUCKET_NAME must be configured when using S3Backend.")
        self.endpoint_url = endpoint_url.strip() or None
        self.root_prefix = normalize_folder_path(root_prefix)

        if client is not None:
            self.client = client
            self.region = region.strip() or None
            self.credential_source = credential_source or "Injected client"
        else:
            self.client, self.region, self.credential_source = build_s3_client(
                region=region,
                aws_access_key_id=aws_access_key_id,
                aws_secret_access_key=aws_secret_access_key,
                aws_session_token=aws_session_token,
                endpoint_url=endpoint_url,
            )

    @property
    def _root_key_prefix(self) -> str:
        return f"{self.root_prefix}/" if self.root_prefix else ""

    def _to_folder_key(self, folder_path: str) -> str:
        norm = normalize_folder_path(folder_path)
        if not norm:
            return self._root_key_prefix
        return f"{self._root_key_prefix}{norm}/"

    def _to_file_key(self, file_path: str) -> str:
        norm = normalize_file_path(file_path)
        return f"{self._root_key_prefix}{norm}"

    def _strip_root(self, key: str) -> str:
        if self._root_key_prefix and key.startswith(self._root_key_prefix):
            return key[len(self._root_key_prefix) :]
        return key

    def _exec(
        self,
        operation: str,
        fn: Callable[[], _T],
        key: str | None = None,
        ignore_not_found: bool = False,
    ) -> _T:
        t0 = time.perf_counter()
        try:
            resp = fn()
            dur = round((time.perf_counter() - t0) * 1000, 1)
            req_id = (
                resp.get("ResponseMetadata", {}).get("RequestId")
                if isinstance(resp, dict)
                else None
            )
            log_aws_event(
                level="INFO",
                source="s3.api",
                operation=operation,
                bucket=self.bucket,
                key=key,
                duration_ms=dur,
                request_id=req_id,
                message=f"{operation} OK",
            )
            return resp
        except ClientError as exc:
            dur = round((time.perf_counter() - t0) * 1000, 1)
            err = exc.response.get("Error", {})
            meta = exc.response.get("ResponseMetadata", {})
            if ignore_not_found and _is_not_found(exc):
                log_aws_event(
                    level="INFO",
                    source="s3.api",
                    operation=operation,
                    bucket=self.bucket,
                    key=key,
                    duration_ms=dur,
                    request_id=meta.get("RequestId"),
                    error_code=str(err.get("Code", "")),
                    message=f"{operation} not found (checked)",
                )
            else:
                log_aws_event(
                    level="ERROR",
                    source="s3.api",
                    operation=operation,
                    bucket=self.bucket,
                    key=key,
                    duration_ms=dur,
                    request_id=meta.get("RequestId"),
                    error_code=str(err.get("Code", "")),
                    message=f"{operation} failed: {err.get('Message') or exc}",
                )
            raise
        except BotoCoreError as exc:
            dur = round((time.perf_counter() - t0) * 1000, 1)
            log_aws_event(
                level="ERROR",
                source="s3.api",
                operation=operation,
                bucket=self.bucket,
                key=key,
                duration_ms=dur,
                error_code=type(exc).__name__,
                message=f"{operation} failed: {exc}",
            )
            raise

    def _file_exists(self, file_path: str) -> bool:
        key = self._to_file_key(file_path)
        try:
            self._exec(
                "HeadObject",
                lambda: self.client.head_object(Bucket=self.bucket, Key=key),
                key=key,
                ignore_not_found=True,
            )
            return True
        except ClientError as exc:
            if _is_not_found(exc):
                return False
            raise

    def _folder_exists(self, folder_path: str) -> bool:
        """Check if a folder prefix exists by listing at most 1 matching S3 object."""
        norm = normalize_folder_path(folder_path)
        if not norm:
            return True
        prefix = self._to_folder_key(norm)
        resp = self._exec(
            "ListObjectsV2",
            lambda: self.client.list_objects_v2(
                Bucket=self.bucket,
                Prefix=prefix,
                MaxKeys=1,
            ),
            key=prefix,
        )
        return bool(resp.get("Contents") or resp.get("CommonPrefixes"))

    def _list_all_keys(self, prefix: str) -> list[dict[str, Any]]:
        """List every S3 object under prefix, handling pagination (1,000 keys per page)."""
        objects: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            params: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                # Pass NextContinuationToken from the previous response to fetch the next page.
                params["ContinuationToken"] = token
            resp = self._exec(
                "ListObjectsV2",
                lambda p=params: self.client.list_objects_v2(**p),
                key=prefix or "/",
            )
            objects.extend(resp.get("Contents", []))
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return objects

    def _delete_keys(self, keys: list[str]) -> None:
        """Delete S3 objects in batches of 1,000 (the maximum allowed per DeleteObjects call)."""
        for idx in range(0, len(keys), 1000):
            chunk = keys[idx : idx + 1000]
            self._exec(
                "DeleteObjects",
                lambda c=chunk: self.client.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": key} for key in c], "Quiet": True},
                ),
                key=f"{len(chunk)} key(s)",
            )

    def ensure_folder(self, folder_path: str) -> None:
        """Ensure folder_path and all of its parent folder markers exist in S3.

        S3 is a flat object store with no real directories, so we represent each
        folder with a zero-byte marker object whose key ends in '/'.
        """
        norm = normalize_folder_path(folder_path)
        if not norm:
            return
        parts = norm.split("/")
        current = []
        for part in parts:
            current.append(part)
            partial = "/".join(current)
            if self._file_exists(partial):
                raise FileExistsError(
                    f"Cannot create folder '{partial}': a file with that name exists."
                )
            if not self._folder_exists(partial):
                folder_key = self._to_folder_key(partial)
                self._exec(
                    "PutObject",
                    lambda fk=folder_key: self.client.put_object(
                        Bucket=self.bucket,
                        Key=fk,
                        Body=b"",
                    ),
                    key=folder_key,
                )

    def status(self) -> StorageStatus:
        try:
            head_resp = self._exec(
                "HeadBucket",
                lambda: self.client.head_bucket(Bucket=self.bucket),
            )
            detected_region = (
                head_resp.get("ResponseMetadata", {})
                .get("HTTPHeaders", {})
                .get("x-amz-bucket-region")
            )
            region = detected_region or self.region
            objects = self._list_all_keys(self._root_key_prefix)
            folders: set[str] = set()
            total_files = 0
            total_bytes = 0
            for obj in objects:
                rel = self._strip_root(obj["Key"])
                if not rel:
                    continue
                if rel.endswith("/"):
                    folders.add(rel.rstrip("/"))
                else:
                    total_files += 1
                    total_bytes += int(obj.get("Size", 0))
                    parent = parent_of(rel)
                    while parent:
                        folders.add(parent)
                        parent = parent_of(parent)
            return StorageStatus(
                backend="s3",
                bucket=self.bucket,
                region=region,
                endpoint_url=self.endpoint_url,
                root_prefix=self.root_prefix,
                credential_source=self.credential_source,
                total_files=total_files,
                total_folders=len(folders),
                total_bytes=total_bytes,
                connected=True,
                message=f"Connected to S3 bucket ({self.credential_source})",
            )
        except (ClientError, BotoCoreError) as exc:
            return StorageStatus(
                backend="s3",
                bucket=self.bucket,
                region=self.region,
                endpoint_url=self.endpoint_url,
                root_prefix=self.root_prefix,
                credential_source=self.credential_source,
                connected=False,
                message=f"S3 connection error: {exc}",
            )

    # ------------------------------------------------------------------
    # LIST FILES & FOLDERS IN S3
    # Uses ListObjectsV2 with Prefix + Delimiter="/" so S3 behaves like
    # a hierarchical folder tree (CommonPrefixes = subfolders, Contents = files).
    # ------------------------------------------------------------------
    def list_folder(self, folder_path: str = "") -> ListResponse:
        norm = normalize_folder_path(folder_path)
        prefix = self._to_folder_key(norm)

        folders: list[DriveItem] = []
        files: list[DriveItem] = []
        seen_folders: set[str] = set()
        found_any = False

        # Paginate through S3 results (max 1,000 items per ListObjectsV2 call).
        token: str | None = None
        while True:
            params: dict[str, Any] = {
                "Bucket": self.bucket,
                "Prefix": prefix,
                "Delimiter": "/",
            }
            if token:
                params["ContinuationToken"] = token
            resp = self._exec(
                "ListObjectsV2",
                lambda p=params: self.client.list_objects_v2(**p),
                key=prefix or "/",
            )

            common_prefixes = resp.get("CommonPrefixes", [])
            contents = resp.get("Contents", [])
            if common_prefixes or contents:
                found_any = True

            # Each CommonPrefix represents one immediate subfolder under `prefix`.
            for cp in common_prefixes:
                sub_rel = self._strip_root(cp["Prefix"]).rstrip("/")
                if not sub_rel or sub_rel in seen_folders:
                    continue
                seen_folders.add(sub_rel)
                folders.append(
                    DriveItem(
                        name=name_of(sub_rel),
                        path=sub_rel,
                        parent_path=norm,
                        type="folder",
                    )
                )

            # Each item in Contents is an S3 object; skip zero-byte folder markers ending in "/".
            for obj in contents:
                key = obj["Key"]
                if key == prefix or key.endswith("/"):
                    continue
                rel = self._strip_root(key)
                if not rel:
                    continue
                ctype, _ = mimetypes.guess_type(rel)
                files.append(
                    DriveItem(
                        name=name_of(rel),
                        path=rel,
                        parent_path=norm,
                        type="file",
                        size=int(obj.get("Size", 0)),
                        content_type=ctype or "application/octet-stream",
                        last_modified=obj.get("LastModified"),
                    )
                )

            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")

        if norm and not found_any:
            raise FileNotFoundError(f"Folder '{norm}' not found.")

        folders.sort(key=lambda item: item.name.lower())
        files.sort(key=lambda item: item.name.lower())

        return ListResponse(
            path=norm,
            breadcrumbs=build_breadcrumbs(norm),
            folders=folders,
            files=files,
            total_folders=len(folders),
            total_files=len(files),
        )

    # ------------------------------------------------------------------
    # LIST ALL FOLDERS (used by the Move destination picker)
    # Scans all keys under the root prefix and infers folder paths from
    # both explicit "folder/" markers and parent prefixes of nested files.
    # ------------------------------------------------------------------
    def list_all_folders(self) -> list[DriveItem]:
        objects = self._list_all_keys(self._root_key_prefix)
        folder_paths: set[str] = set()
        for obj in objects:
            rel = self._strip_root(obj["Key"])
            if not rel:
                continue
            if rel.endswith("/"):
                folder_paths.add(rel.rstrip("/"))
            else:
                p = parent_of(rel)
                while p:
                    folder_paths.add(p)
                    p = parent_of(p)
        items = [
            DriveItem(
                name=name_of(fp),
                path=fp,
                parent_path=parent_of(fp),
                type="folder",
            )
            for fp in sorted(folder_paths, key=str.lower)
        ]
        return items

    # ------------------------------------------------------------------
    # CREATE FOLDER IN S3
    # Pushes a zero-byte marker object ending in "/" (e.g. "Docs/").
    # ------------------------------------------------------------------
    def create_folder(self, parent_path: str, name: str) -> DriveItem:
        norm_parent = normalize_folder_path(parent_path)
        clean_name = validate_item_name(name)
        if norm_parent and not self._folder_exists(norm_parent):
            raise FileNotFoundError(f"Parent folder '{norm_parent}' not found.")

        target_path = f"{norm_parent}/{clean_name}" if norm_parent else clean_name
        if self._folder_exists(target_path) or self._file_exists(target_path):
            raise FileExistsError(f"An item named '{clean_name}' already exists here.")

        folder_key = self._to_folder_key(target_path)
        self._exec(
            "PutObject",
            lambda: self.client.put_object(
                Bucket=self.bucket,
                Key=folder_key,
                Body=b"",
            ),
            key=folder_key,
        )
        return DriveItem(
            name=clean_name,
            path=target_path,
            parent_path=norm_parent,
            type="folder",
            last_modified=datetime.now(timezone.utc),
        )

    # ------------------------------------------------------------------
    # PUSH / UPLOAD A FILE TO S3
    # Streams the uploaded file object straight to S3 with upload_fileobj()
    # (which handles automatic multipart upload for large files and keeps
    # memory usage low), preserving its MIME ContentType for browser previews.
    # ------------------------------------------------------------------
    def upload_file(
        self,
        folder_path: str,
        filename: str,
        file_obj: BinaryIO,
        content_type: str,
    ) -> DriveItem:
        norm_folder = normalize_folder_path(folder_path)
        clean_name = validate_item_name(filename)
        if norm_folder and not self._folder_exists(norm_folder):
            raise FileNotFoundError(f"Target folder '{norm_folder}' not found.")

        target_path = f"{norm_folder}/{clean_name}" if norm_folder else clean_name
        if self._folder_exists(target_path):
            raise FileExistsError(
                f"Cannot upload '{clean_name}': a folder with that name exists."
            )

        file_key = self._to_file_key(target_path)
        resolved_type = content_type or mimetypes.guess_type(clean_name)[0] or "application/octet-stream"
        # Push the file stream into the S3 bucket under `file_key`.
        self._exec(
            "UploadFileObj",
            lambda: self.client.upload_fileobj(
                file_obj,
                self.bucket,
                file_key,
                ExtraArgs={"ContentType": resolved_type},
            ),
            key=file_key,
        )
        # Fetch final object metadata (exact size, ContentType, LastModified) from S3.
        head = self._exec(
            "HeadObject",
            lambda: self.client.head_object(Bucket=self.bucket, Key=file_key),
            key=file_key,
        )
        return DriveItem(
            name=clean_name,
            path=target_path,
            parent_path=norm_folder,
            type="file",
            size=int(head.get("ContentLength", 0)),
            content_type=head.get("ContentType") or resolved_type,
            last_modified=head.get("LastModified"),
        )

    # ------------------------------------------------------------------
    # DOWNLOAD / PREVIEW A FILE FROM S3
    # Streams object bytes in 64 KB chunks so large files don't fill RAM.
    # ------------------------------------------------------------------
    def open_file(self, file_path: str) -> FileStream:
        norm = normalize_file_path(file_path)
        file_key = self._to_file_key(norm)
        try:
            resp = self._exec(
                "GetObject",
                lambda: self.client.get_object(Bucket=self.bucket, Key=file_key),
                key=file_key,
                ignore_not_found=True,
            )
        except ClientError as exc:
            if _is_not_found(exc):
                raise FileNotFoundError(f"File '{norm}' not found.") from exc
            raise

        body = resp["Body"]

        def _chunk_iter() -> Iterator[bytes]:
            try:
                for chunk in body.iter_chunks(chunk_size=64 * 1024):
                    yield chunk
            finally:
                body.close()

        filename = name_of(norm)
        ctype = (
            resp.get("ContentType")
            or mimetypes.guess_type(filename)[0]
            or "application/octet-stream"
        )
        return FileStream(
            stream=_chunk_iter(),
            filename=filename,
            content_type=ctype,
            size=int(resp.get("ContentLength", 0)),
        )

    def rename_item(self, item_path: str, new_name: str, item_type: str) -> DriveItem:
        norm_path = normalize_file_path(item_path)
        clean_new_name = validate_item_name(new_name)
        parent = parent_of(norm_path)
        if name_of(norm_path) == clean_new_name:
            raise InvalidPathError("New name matches the current name.")
        return self._relocate(norm_path, parent, clean_new_name, item_type)

    def move_item(
        self,
        source_path: str,
        destination_folder: str,
        item_type: str,
    ) -> DriveItem:
        norm_src = normalize_file_path(source_path)
        norm_dst_folder = normalize_folder_path(destination_folder)
        if norm_dst_folder and not self._folder_exists(norm_dst_folder):
            raise FileNotFoundError(f"Destination folder '{norm_dst_folder}' not found.")
        return self._relocate(norm_src, norm_dst_folder, name_of(norm_src), item_type)

    def _relocate(
        self,
        source_path: str,
        dest_folder: str,
        dest_name: str,
        item_type: str,
    ) -> DriveItem:
        """Rename or move an item in S3 via CopyObject + DeleteObject (no native rename)."""
        dest_path = f"{dest_folder}/{dest_name}" if dest_folder else dest_name
        if dest_path == source_path:
            raise InvalidPathError("Source and destination paths are identical.")

        if item_type == "file":
            if not self._file_exists(source_path):
                raise FileNotFoundError(f"File '{source_path}' not found.")
            if self._file_exists(dest_path) or self._folder_exists(dest_path):
                raise FileExistsError(f"An item named '{dest_name}' already exists in destination.")

            src_key = self._to_file_key(source_path)
            dst_key = self._to_file_key(dest_path)
            self._exec(
                "CopyObject",
                lambda: self.client.copy({"Bucket": self.bucket, "Key": src_key}, self.bucket, dst_key),
                key=f"{src_key} -> {dst_key}",
            )
            self._exec(
                "DeleteObject",
                lambda: self.client.delete_object(Bucket=self.bucket, Key=src_key),
                key=src_key,
            )
            head = self._exec(
                "HeadObject",
                lambda: self.client.head_object(Bucket=self.bucket, Key=dst_key),
                key=dst_key,
            )
            return DriveItem(
                name=dest_name,
                path=dest_path,
                parent_path=dest_folder,
                type="file",
                size=int(head.get("ContentLength", 0)),
                content_type=head.get("ContentType") or "application/octet-stream",
                last_modified=head.get("LastModified"),
            )

        # Folder relocate
        if not self._folder_exists(source_path):
            raise FileNotFoundError(f"Folder '{source_path}' not found.")
        if dest_path == source_path or dest_path.startswith(f"{source_path}/"):
            raise InvalidPathError("Cannot move a folder inside itself.")
        if self._folder_exists(dest_path) or self._file_exists(dest_path):
            raise FileExistsError(f"An item named '{dest_name}' already exists in destination.")

        src_prefix = self._to_folder_key(source_path)
        dst_prefix = self._to_folder_key(dest_path)
        objects = self._list_all_keys(src_prefix)

        if not objects:
            self._exec(
                "PutObject",
                lambda: self.client.put_object(Bucket=self.bucket, Key=dst_prefix, Body=b""),
                key=dst_prefix,
            )
        else:
            for obj in objects:
                old_key = obj["Key"]
                suffix = old_key[len(src_prefix) :]
                new_key = f"{dst_prefix}{suffix}"
                self._exec(
                    "CopyObject",
                    lambda ok=old_key, nk=new_key: self.client.copy(
                        {"Bucket": self.bucket, "Key": ok},
                        self.bucket,
                        nk,
                    ),
                    key=f"{old_key} -> {new_key}",
                )
            self._delete_keys([obj["Key"] for obj in objects])

        return DriveItem(
            name=dest_name,
            path=dest_path,
            parent_path=dest_folder,
            type="folder",
            last_modified=datetime.now(timezone.utc),
        )

    def delete_item(self, item_path: str, item_type: str) -> None:
        norm = normalize_file_path(item_path)
        if item_type == "file":
            if not self._file_exists(norm):
                raise FileNotFoundError(f"File '{norm}' not found.")
            file_key = self._to_file_key(norm)
            self._exec(
                "DeleteObject",
                lambda: self.client.delete_object(Bucket=self.bucket, Key=file_key),
                key=file_key,
            )
            return

        prefix = self._to_folder_key(norm)
        objects = self._list_all_keys(prefix)
        if not objects:
            raise FileNotFoundError(f"Folder '{norm}' not found.")
        self._delete_keys([obj["Key"] for obj in objects])

    def search(self, query: str) -> list[DriveItem]:
        needle = query.strip().lower()
        if not needle:
            return []

        objects = self._list_all_keys(self._root_key_prefix)
        folders: dict[str, DriveItem] = {}
        files: list[DriveItem] = []

        for obj in objects:
            rel = self._strip_root(obj["Key"])
            if not rel:
                continue
            if rel.endswith("/"):
                fp = rel.rstrip("/")
                if fp not in folders:
                    folders[fp] = DriveItem(
                        name=name_of(fp),
                        path=fp,
                        parent_path=parent_of(fp),
                        type="folder",
                        last_modified=obj.get("LastModified"),
                    )
            else:
                fname = name_of(rel)
                if needle in fname.lower():
                    ctype, _ = mimetypes.guess_type(rel)
                    files.append(
                        DriveItem(
                            name=fname,
                            path=rel,
                            parent_path=parent_of(rel),
                            type="file",
                            size=int(obj.get("Size", 0)),
                            content_type=ctype or "application/octet-stream",
                            last_modified=obj.get("LastModified"),
                        )
                    )
                p = parent_of(rel)
                while p:
                    if p not in folders:
                        folders[p] = DriveItem(
                            name=name_of(p),
                            path=p,
                            parent_path=parent_of(p),
                            type="folder",
                        )
                    p = parent_of(p)

        matched_folders = [
            item for item in folders.values() if needle in item.name.lower()
        ]
        matched_folders.sort(key=lambda item: item.name.lower())
        files.sort(key=lambda item: item.name.lower())
        return matched_folders + files
