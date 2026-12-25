"""Abstract storage backend interface and shared path validation utilities."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO, Iterator

from app.models import BreadcrumbPart, DriveItem, ListResponse, StorageStatus


class InvalidPathError(ValueError):
    """Raised when a file or folder name/path contains invalid characters."""


@dataclass
class FileStream:
    """Represents a streamable file object returned from storage."""

    stream: Iterator[bytes]
    filename: str
    content_type: str
    size: int


def validate_item_name(name: str) -> str:
    """Validate and clean a single file or folder name."""
    cleaned = name.strip()
    if not cleaned:
        raise InvalidPathError("Name cannot be empty.")
    if cleaned in {".", ".."}:
        raise InvalidPathError("Name cannot be '.' or '..'.")
    if "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise InvalidPathError("Name cannot contain '/', '\\', or null characters.")
    return cleaned


def normalize_folder_path(path: str) -> str:
    """Normalize a relative folder path (e.g., '/Projects/2026/' -> 'Projects/2026')."""
    if not path:
        return ""
    stripped = path.strip().strip("/")
    if not stripped:
        return ""
    if "\\" in stripped or "\x00" in stripped:
        raise InvalidPathError("Path cannot contain '\\' or null characters.")
    parts = [part for part in stripped.split("/") if part != ""]
    validated = [validate_item_name(part) for part in parts]
    return "/".join(validated)


def normalize_file_path(path: str) -> str:
    """Normalize and validate a relative file path (must have at least one segment)."""
    normalized = normalize_folder_path(path)
    if not normalized:
        raise InvalidPathError("File path cannot be empty.")
    return normalized


def build_breadcrumbs(folder_path: str) -> list[BreadcrumbPart]:
    """Build breadcrumb trail starting from My Drive root."""
    crumbs = [BreadcrumbPart(name="My Drive", path="")]
    if not folder_path:
        return crumbs
    current = []
    for part in folder_path.split("/"):
        current.append(part)
        crumbs.append(BreadcrumbPart(name=part, path="/".join(current)))
    return crumbs


def parent_of(path: str) -> str:
    """Return the parent folder path for a normalized item path."""
    if "/" not in path:
        return ""
    return path.rsplit("/", 1)[0]


def name_of(path: str) -> str:
    """Return the basename of a normalized item path."""
    if "/" not in path:
        return path
    return path.rsplit("/", 1)[1]


class StorageBackend(ABC):
    """Contract implemented by both S3Backend and LocalStorageBackend."""

    @abstractmethod
    def status(self) -> StorageStatus:
        """Return backend connection info and usage summary."""

    @abstractmethod
    def list_folder(self, folder_path: str = "") -> ListResponse:
        """List direct child folders and files under folder_path."""

    @abstractmethod
    def list_all_folders(self) -> list[DriveItem]:
        """List all folders recursively (used for Move destination picker)."""

    @abstractmethod
    def create_folder(self, parent_path: str, name: str) -> DriveItem:
        """Create a new folder under parent_path."""

    @abstractmethod
    def upload_file(
        self,
        folder_path: str,
        filename: str,
        file_obj: BinaryIO,
        content_type: str,
    ) -> DriveItem:
        """Upload a file into folder_path."""

    @abstractmethod
    def open_file(self, file_path: str) -> FileStream:
        """Open a file for streaming download or inline preview."""

    @abstractmethod
    def rename_item(self, item_path: str, new_name: str, item_type: str) -> DriveItem:
        """Rename a file or folder in place."""

    @abstractmethod
    def move_item(
        self,
        source_path: str,
        destination_folder: str,
        item_type: str,
    ) -> DriveItem:
        """Move a file or folder into destination_folder."""

    @abstractmethod
    def delete_item(self, item_path: str, item_type: str) -> None:
        """Delete a file or recursively delete a folder."""

    @abstractmethod
    def search(self, query: str) -> list[DriveItem]:
        """Search files and folders matching query."""
