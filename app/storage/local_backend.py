"""Local filesystem S3-compatible fallback storage backend for dev & offline testing."""

from __future__ import annotations

import mimetypes
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Iterator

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


class LocalStorageBackend(StorageBackend):
    """Emulates S3 folder/file behavior inside a local directory."""

    def __init__(self, root_dir: Path, bucket_label: str = "local-dev-bucket") -> None:
        self.root_dir = root_dir.resolve()
        self.bucket_label = bucket_label
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, rel_path: str) -> Path:
        target = (self.root_dir / rel_path).resolve() if rel_path else self.root_dir
        if target != self.root_dir and self.root_dir not in target.parents:
            raise InvalidPathError("Path escapes storage root.")
        return target

    def ensure_folder(self, folder_path: str) -> None:
        """Ensure folder_path and all intermediate folders exist."""
        norm = normalize_folder_path(folder_path)
        if not norm:
            return
        target = self._resolve_safe(norm)
        if target.exists() and target.is_file():
            raise FileExistsError(
                f"Cannot create folder '{norm}': a file with that name exists."
            )
        target.mkdir(parents=True, exist_ok=True)

    def status(self) -> StorageStatus:
        total_files = 0
        total_folders = 0
        total_bytes = 0
        for item in self.root_dir.rglob("*"):
            if item.is_dir():
                total_folders += 1
            elif item.is_file():
                total_files += 1
                total_bytes += item.stat().st_size
        return StorageStatus(
            backend="local",
            bucket=self.bucket_label,
            region="local",
            root_prefix="",
            total_files=total_files,
            total_folders=total_folders,
            total_bytes=total_bytes,
            connected=True,
            message="Using local S3 simulator (set S3_BUCKET_NAME in .env for AWS S3)",
        )

    def list_folder(self, folder_path: str = "") -> ListResponse:
        norm = normalize_folder_path(folder_path)
        target = self._resolve_safe(norm)
        if not target.exists() or not target.is_dir():
            raise FileNotFoundError(f"Folder '{norm}' not found.")

        folders: list[DriveItem] = []
        files: list[DriveItem] = []

        for entry in target.iterdir():
            rel = f"{norm}/{entry.name}" if norm else entry.name
            stat = entry.stat()
            modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if entry.is_dir():
                folders.append(
                    DriveItem(
                        name=entry.name,
                        path=rel,
                        parent_path=norm,
                        type="folder",
                        last_modified=modified,
                    )
                )
            elif entry.is_file():
                ctype, _ = mimetypes.guess_type(entry.name)
                files.append(
                    DriveItem(
                        name=entry.name,
                        path=rel,
                        parent_path=norm,
                        type="file",
                        size=stat.st_size,
                        content_type=ctype or "application/octet-stream",
                        last_modified=modified,
                    )
                )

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
        items: list[DriveItem] = []
        for entry in self.root_dir.rglob("*"):
            if entry.is_dir():
                rel = entry.relative_to(self.root_dir).as_posix()
                items.append(
                    DriveItem(
                        name=entry.name,
                        path=rel,
                        parent_path=parent_of(rel),
                        type="folder",
                    )
                )
        items.sort(key=lambda item: item.path.lower())
        return items

    def create_folder(self, parent_path: str, name: str) -> DriveItem:
        norm_parent = normalize_folder_path(parent_path)
        clean_name = validate_item_name(name)
        parent_dir = self._resolve_safe(norm_parent)
        if not parent_dir.exists() or not parent_dir.is_dir():
            raise FileNotFoundError(f"Parent folder '{norm_parent}' not found.")

        target_rel = f"{norm_parent}/{clean_name}" if norm_parent else clean_name
        target_dir = self._resolve_safe(target_rel)
        if target_dir.exists():
            raise FileExistsError(f"An item named '{clean_name}' already exists here.")

        target_dir.mkdir(parents=False, exist_ok=False)
        stat = target_dir.stat()
        return DriveItem(
            name=clean_name,
            path=target_rel,
            parent_path=norm_parent,
            type="folder",
            last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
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
        parent_dir = self._resolve_safe(norm_folder)
        if not parent_dir.exists() or not parent_dir.is_dir():
            raise FileNotFoundError(f"Target folder '{norm_folder}' not found.")

        target_rel = f"{norm_folder}/{clean_name}" if norm_folder else clean_name
        target_file = self._resolve_safe(target_rel)
        if target_file.exists() and target_file.is_dir():
            raise FileExistsError(
                f"Cannot upload '{clean_name}': a folder with that name exists."
            )

        with target_file.open("wb") as out:
            shutil.copyfileobj(file_obj, out)

        stat = target_file.stat()
        resolved_type = (
            content_type
            or mimetypes.guess_type(clean_name)[0]
            or "application/octet-stream"
        )
        return DriveItem(
            name=clean_name,
            path=target_rel,
            parent_path=norm_folder,
            type="file",
            size=stat.st_size,
            content_type=resolved_type,
            last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        )

    def open_file(self, file_path: str) -> FileStream:
        norm = normalize_file_path(file_path)
        target = self._resolve_safe(norm)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File '{norm}' not found.")

        size = target.stat().st_size
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"

        def _chunk_iter() -> Iterator[bytes]:
            with target.open("rb") as fh:
                while chunk := fh.read(64 * 1024):
                    yield chunk

        return FileStream(
            stream=_chunk_iter(),
            filename=target.name,
            content_type=ctype,
            size=size,
        )

    def rename_item(self, item_path: str, new_name: str, item_type: str) -> DriveItem:
        norm = normalize_file_path(item_path)
        clean_new = validate_item_name(new_name)
        if name_of(norm) == clean_new:
            raise InvalidPathError("New name matches the current name.")
        return self._relocate(norm, parent_of(norm), clean_new, item_type)

    def move_item(
        self,
        source_path: str,
        destination_folder: str,
        item_type: str,
    ) -> DriveItem:
        norm_src = normalize_file_path(source_path)
        norm_dst = normalize_folder_path(destination_folder)
        dst_dir = self._resolve_safe(norm_dst)
        if not dst_dir.exists() or not dst_dir.is_dir():
            raise FileNotFoundError(f"Destination folder '{norm_dst}' not found.")
        return self._relocate(norm_src, norm_dst, name_of(norm_src), item_type)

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

        src_fs = self._resolve_safe(source_path)
        dst_fs = self._resolve_safe(dest_path)

        if item_type == "file":
            if not src_fs.exists() or not src_fs.is_file():
                raise FileNotFoundError(f"File '{source_path}' not found.")
        else:
            if not src_fs.exists() or not src_fs.is_dir():
                raise FileNotFoundError(f"Folder '{source_path}' not found.")
            if dest_path == source_path or dest_path.startswith(f"{source_path}/"):
                raise InvalidPathError("Cannot move a folder inside itself.")

        if dst_fs.exists():
            raise FileExistsError(f"An item named '{dest_name}' already exists in destination.")

        src_fs.rename(dst_fs)
        stat = dst_fs.stat()
        if item_type == "folder":
            return DriveItem(
                name=dest_name,
                path=dest_path,
                parent_path=dest_folder,
                type="folder",
                last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
            )
        ctype = mimetypes.guess_type(dest_name)[0] or "application/octet-stream"
        return DriveItem(
            name=dest_name,
            path=dest_path,
            parent_path=dest_folder,
            type="file",
            size=stat.st_size,
            content_type=ctype,
            last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        )

    def delete_item(self, item_path: str, item_type: str) -> None:
        norm = normalize_file_path(item_path)
        target = self._resolve_safe(norm)
        if item_type == "file":
            if not target.exists() or not target.is_file():
                raise FileNotFoundError(f"File '{norm}' not found.")
            target.unlink()
        else:
            if not target.exists() or not target.is_dir():
                raise FileNotFoundError(f"Folder '{norm}' not found.")
            shutil.rmtree(target)

    def search(self, query: str) -> list[DriveItem]:
        needle = query.strip().lower()
        if not needle:
            return []
        folders: list[DriveItem] = []
        files: list[DriveItem] = []
        for entry in self.root_dir.rglob("*"):
            if needle not in entry.name.lower():
                continue
            rel = entry.relative_to(self.root_dir).as_posix()
            stat = entry.stat()
            modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if entry.is_dir():
                folders.append(
                    DriveItem(
                        name=entry.name,
                        path=rel,
                        parent_path=parent_of(rel),
                        type="folder",
                        last_modified=modified,
                    )
                )
            elif entry.is_file():
                ctype = mimetypes.guess_type(entry.name)[0] or "application/octet-stream"
                files.append(
                    DriveItem(
                        name=entry.name,
                        path=rel,
                        parent_path=parent_of(rel),
                        type="file",
                        size=stat.st_size,
                        content_type=ctype,
                        last_modified=modified,
                    )
                )
        folders.sort(key=lambda item: item.name.lower())
        files.sort(key=lambda item: item.name.lower())
        return folders + files
