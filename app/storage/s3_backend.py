"""AWS S3 (and S3-compatible) storage backend implementation."""

from __future__ import annotations

import mimetypes
from datetime import datetime, timezone
from typing import Any, BinaryIO, Iterator

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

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


def _is_not_found(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"NoSuchKey", "404", "NotFound"} or status == 404


class S3Backend(StorageBackend):
    """Stores Drive folders as S3 prefixes/0-byte markers and files as S3 objects."""

    def __init__(
        self,
        bucket: str,
        region: str = "us-east-1",
        aws_access_key_id: str = "",
        aws_secret_access_key: str = "",
        endpoint_url: str = "",
        root_prefix: str = "",
        client: Any | None = None,
    ) -> None:
        self.bucket = bucket.strip()
        if not self.bucket:
            raise ValueError("S3_BUCKET_NAME must be configured when using S3Backend.")
        self.region = region.strip() or "us-east-1"
        self.endpoint_url = endpoint_url.strip() or None
        self.root_prefix = normalize_folder_path(root_prefix)

        if client is not None:
            self.client = client
        else:
            kwargs: dict[str, Any] = {
                "region_name": self.region,
                "config": Config(signature_version="s3v4"),
            }
            if aws_access_key_id.strip() and aws_secret_access_key.strip():
                kwargs["aws_access_key_id"] = aws_access_key_id.strip()
                kwargs["aws_secret_access_key"] = aws_secret_access_key.strip()
            if self.endpoint_url:
                kwargs["endpoint_url"] = self.endpoint_url
            self.client = boto3.client("s3", **kwargs)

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

    def _file_exists(self, file_path: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._to_file_key(file_path))
            return True
        except ClientError as exc:
            if _is_not_found(exc):
                return False
            raise

    def _folder_exists(self, folder_path: str) -> bool:
        norm = normalize_folder_path(folder_path)
        if not norm:
            return True
        resp = self.client.list_objects_v2(
            Bucket=self.bucket,
            Prefix=self._to_folder_key(norm),
            MaxKeys=1,
        )
        return bool(resp.get("Contents") or resp.get("CommonPrefixes"))

    def _list_all_keys(self, prefix: str) -> list[dict[str, Any]]:
        objects: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            params: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                params["ContinuationToken"] = token
            resp = self.client.list_objects_v2(**params)
            objects.extend(resp.get("Contents", []))
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return objects

    def _delete_keys(self, keys: list[str]) -> None:
        for idx in range(0, len(keys), 1000):
            chunk = keys[idx : idx + 1000]
            self.client.delete_objects(
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": key} for key in chunk], "Quiet": True},
            )

    def ensure_folder(self, folder_path: str) -> None:
        """Ensure folder_path and all of its parent folder markers exist in S3."""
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
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=self._to_folder_key(partial),
                    Body=b"",
                )

    def status(self) -> StorageStatus:
        try:
            self.client.head_bucket(Bucket=self.bucket)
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
                region=self.region,
                endpoint_url=self.endpoint_url,
                root_prefix=self.root_prefix,
                total_files=total_files,
                total_folders=len(folders),
                total_bytes=total_bytes,
                connected=True,
                message="Connected to S3 bucket",
            )
        except (ClientError, BotoCoreError) as exc:
            return StorageStatus(
                backend="s3",
                bucket=self.bucket,
                region=self.region,
                endpoint_url=self.endpoint_url,
                root_prefix=self.root_prefix,
                connected=False,
                message=f"S3 connection error: {exc}",
            )

    def list_folder(self, folder_path: str = "") -> ListResponse:
        norm = normalize_folder_path(folder_path)
        prefix = self._to_folder_key(norm)

        folders: list[DriveItem] = []
        files: list[DriveItem] = []
        seen_folders: set[str] = set()
        found_any = False

        token: str | None = None
        while True:
            params: dict[str, Any] = {
                "Bucket": self.bucket,
                "Prefix": prefix,
                "Delimiter": "/",
            }
            if token:
                params["ContinuationToken"] = token
            resp = self.client.list_objects_v2(**params)

            common_prefixes = resp.get("CommonPrefixes", [])
            contents = resp.get("Contents", [])
            if common_prefixes or contents:
                found_any = True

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

    def create_folder(self, parent_path: str, name: str) -> DriveItem:
        norm_parent = normalize_folder_path(parent_path)
        clean_name = validate_item_name(name)
        if norm_parent and not self._folder_exists(norm_parent):
            raise FileNotFoundError(f"Parent folder '{norm_parent}' not found.")

        target_path = f"{norm_parent}/{clean_name}" if norm_parent else clean_name
        if self._folder_exists(target_path) or self._file_exists(target_path):
            raise FileExistsError(f"An item named '{clean_name}' already exists here.")

        self.client.put_object(
            Bucket=self.bucket,
            Key=self._to_folder_key(target_path),
            Body=b"",
        )
        return DriveItem(
            name=clean_name,
            path=target_path,
            parent_path=norm_parent,
            type="folder",
            last_modified=datetime.now(timezone.utc),
        )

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
        self.client.upload_fileobj(
            file_obj,
            self.bucket,
            file_key,
            ExtraArgs={"ContentType": resolved_type},
        )
        head = self.client.head_object(Bucket=self.bucket, Key=file_key)
        return DriveItem(
            name=clean_name,
            path=target_path,
            parent_path=norm_folder,
            type="file",
            size=int(head.get("ContentLength", 0)),
            content_type=head.get("ContentType") or resolved_type,
            last_modified=head.get("LastModified"),
        )

    def open_file(self, file_path: str) -> FileStream:
        norm = normalize_file_path(file_path)
        file_key = self._to_file_key(norm)
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=file_key)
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
            self.client.copy({"Bucket": self.bucket, "Key": src_key}, self.bucket, dst_key)
            self.client.delete_object(Bucket=self.bucket, Key=src_key)
            head = self.client.head_object(Bucket=self.bucket, Key=dst_key)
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
            self.client.put_object(Bucket=self.bucket, Key=dst_prefix, Body=b"")
        else:
            for obj in objects:
                old_key = obj["Key"]
                suffix = old_key[len(src_prefix) :]
                new_key = f"{dst_prefix}{suffix}"
                self.client.copy({"Bucket": self.bucket, "Key": old_key}, self.bucket, new_key)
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
            self.client.delete_object(Bucket=self.bucket, Key=self._to_file_key(norm))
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
