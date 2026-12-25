"""Pydantic schemas for Drive items, requests, and status responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DriveItem(BaseModel):
    """Represents a file or folder in the Drive."""

    name: str
    path: str
    parent_path: str
    type: Literal["folder", "file"]
    size: int = 0
    content_type: str | None = None
    last_modified: datetime | None = None


class BreadcrumbPart(BaseModel):
    """Single segment in folder breadcrumb navigation."""

    name: str
    path: str


class ListResponse(BaseModel):
    """Response for listing a folder's contents."""

    path: str
    breadcrumbs: list[BreadcrumbPart]
    folders: list[DriveItem]
    files: list[DriveItem]
    total_folders: int
    total_files: int


class SearchResponse(BaseModel):
    """Response for searching across Drive items."""

    query: str
    items: list[DriveItem]


class CreateFolderRequest(BaseModel):
    """Request body to create a new folder."""

    parent_path: str = ""
    name: str = Field(..., min_length=1, max_length=255)


class RenameRequest(BaseModel):
    """Request body to rename an existing file or folder."""

    path: str = Field(..., min_length=1)
    new_name: str = Field(..., min_length=1, max_length=255)
    item_type: Literal["folder", "file"]


class MoveRequest(BaseModel):
    """Request body to move a file or folder into another folder."""

    source_path: str = Field(..., min_length=1)
    destination_folder: str = ""
    item_type: Literal["folder", "file"]


class StorageStatus(BaseModel):
    """Active storage backend metadata and usage stats."""

    backend: Literal["s3", "local"]
    bucket: str
    region: str | None = None
    endpoint_url: str | None = None
    root_prefix: str = ""
    total_files: int = 0
    total_folders: int = 0
    total_bytes: int = 0
    connected: bool = True
    message: str = ""
