"""Unit tests for S3Backend using an in-memory S3 client stub."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any

import pytest
from botocore.exceptions import ClientError

from app.storage.base import InvalidPathError
from app.storage.s3_backend import S3Backend


class FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 1024):
        for i in range(0, len(self._data), chunk_size):
            yield self._data[i : i + chunk_size]

    def close(self) -> None:
        self.closed = True


class InMemoryS3Client:
    """Minimal in-memory boto3 S3 client simulator for testing S3Backend."""

    def __init__(self, bucket: str = "test-bucket") -> None:
        self.bucket = bucket
        self.objects: dict[str, dict[str, Any]] = {}

    def _not_found(self, op: str, key: str = "") -> ClientError:
        return ClientError(
            {
                "Error": {"Code": "NoSuchKey", "Message": f"Not found: {key}"},
                "ResponseMetadata": {"HTTPStatusCode": 404},
            },
            op,
        )

    def head_bucket(self, Bucket: str) -> dict[str, Any]:
        if Bucket != self.bucket:
            raise self._not_found("HeadBucket")
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def put_object(self, Bucket: str, Key: str, Body: bytes = b"", ContentType: str = "application/octet-stream") -> dict[str, Any]:
        self.objects[Key] = {
            "data": Body,
            "content_type": ContentType,
            "last_modified": datetime.now(timezone.utc),
        }
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def upload_fileobj(self, Fileobj: io.BytesIO, Bucket: str, Key: str, ExtraArgs: dict[str, Any] | None = None) -> None:
        data = Fileobj.read()
        ctype = (ExtraArgs or {}).get("ContentType", "application/octet-stream")
        self.put_object(Bucket=Bucket, Key=Key, Body=data, ContentType=ctype)

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise self._not_found("HeadObject", Key)
        obj = self.objects[Key]
        return {
            "ContentLength": len(obj["data"]),
            "ContentType": obj["content_type"],
            "LastModified": obj["last_modified"],
        }

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise self._not_found("GetObject", Key)
        obj = self.objects[Key]
        return {
            "Body": FakeBody(obj["data"]),
            "ContentLength": len(obj["data"]),
            "ContentType": obj["content_type"],
            "LastModified": obj["last_modified"],
        }

    def copy(self, CopySource: dict[str, str], Bucket: str, Key: str) -> None:
        src_key = CopySource["Key"]
        if src_key not in self.objects:
            raise self._not_found("CopyObject", src_key)
        src = self.objects[src_key]
        self.objects[Key] = {
            "data": src["data"],
            "content_type": src["content_type"],
            "last_modified": datetime.now(timezone.utc),
        }

    def delete_object(self, Bucket: str, Key: str) -> None:
        self.objects.pop(Key, None)

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        for item in Delete.get("Objects", []):
            self.objects.pop(item["Key"], None)
        return {"Deleted": Delete.get("Objects", [])}

    def list_objects_v2(
        self,
        Bucket: str,
        Prefix: str = "",
        Delimiter: str | None = None,
        MaxKeys: int = 1000,
        ContinuationToken: str | None = None,
    ) -> dict[str, Any]:
        matching = sorted(k for k in self.objects if k.startswith(Prefix))
        contents: list[dict[str, Any]] = []
        common_prefixes: set[str] = set()

        for key in matching:
            rest = key[len(Prefix) :]
            if Delimiter and Delimiter in rest:
                sub = rest.split(Delimiter, 1)[0]
                common_prefixes.add(f"{Prefix}{sub}{Delimiter}")
            else:
                obj = self.objects[key]
                contents.append(
                    {
                        "Key": key,
                        "Size": len(obj["data"]),
                        "LastModified": obj["last_modified"],
                    }
                )

        if MaxKeys == 1:
            contents = contents[:1]
            cp_list = [{"Prefix": p} for p in sorted(common_prefixes)][:1]
        else:
            cp_list = [{"Prefix": p} for p in sorted(common_prefixes)]

        return {
            "Contents": contents,
            "CommonPrefixes": cp_list,
            "KeyCount": len(contents) + len(cp_list),
            "IsTruncated": False,
        }


def make_backend(root_prefix: str = "") -> tuple[S3Backend, InMemoryS3Client]:
    client = InMemoryS3Client("test-bucket")
    backend = S3Backend(bucket="test-bucket", root_prefix=root_prefix, client=client)
    return backend, client


def test_create_list_folders_and_upload_files():
    backend, client = make_backend(root_prefix="drive")

    folder = backend.create_folder("", "Projects")
    assert folder.path == "Projects"
    assert "drive/Projects/" in client.objects

    sub = backend.create_folder("Projects", "2026")
    assert sub.path == "Projects/2026"
    assert "drive/Projects/2026/" in client.objects

    uploaded = backend.upload_file(
        "Projects/2026",
        "notes.txt",
        io.BytesIO(b"hello s3 drive"),
        "text/plain",
    )
    assert uploaded.path == "Projects/2026/notes.txt"
    assert uploaded.size == 14
    assert "drive/Projects/2026/notes.txt" in client.objects

    root_listing = backend.list_folder("")
    assert [f.name for f in root_listing.folders] == ["Projects"]
    assert root_listing.files == []

    sub_listing = backend.list_folder("Projects/2026")
    assert sub_listing.folders == []
    assert [f.name for f in sub_listing.files] == ["notes.txt"]
    assert [b.path for b in sub_listing.breadcrumbs] == ["", "Projects", "Projects/2026"]


def test_download_preview_stream():
    backend, _ = make_backend()
    backend.upload_file("", "hello.txt", io.BytesIO(b"stream-content"), "text/plain")

    stream = backend.open_file("hello.txt")
    data = b"".join(stream.stream)
    assert data == b"stream-content"
    assert stream.filename == "hello.txt"
    assert stream.content_type == "text/plain"


def test_rename_move_search_and_recursive_delete():
    backend, client = make_backend()
    backend.create_folder("", "Work")
    backend.create_folder("Work", "Drafts")
    backend.create_folder("", "Archive")
    backend.upload_file("Work/Drafts", "spec.md", io.BytesIO(b"# Spec"), "text/markdown")

    # Rename file
    renamed = backend.rename_item("Work/Drafts/spec.md", "architecture.md", "file")
    assert renamed.path == "Work/Drafts/architecture.md"
    assert "Work/Drafts/spec.md" not in client.objects

    # Move folder recursively
    moved = backend.move_item("Work/Drafts", "Archive", "folder")
    assert moved.path == "Archive/Drafts"
    assert "Archive/Drafts/architecture.md" in client.objects
    assert "Work/Drafts/architecture.md" not in client.objects

    # Prevent moving folder into itself
    with pytest.raises(InvalidPathError):
        backend.move_item("Archive", "Archive/Drafts", "folder")

    # Search
    results = backend.search("arch")
    assert [r.path for r in results] == ["Archive", "Archive/Drafts/architecture.md"]
    assert [r.path for r in backend.search("architect")] == ["Archive/Drafts/architecture.md"]

    # Status
    st = backend.status()
    assert st.connected is True
    assert st.total_files == 1
    assert st.total_folders == 3
    assert st.total_bytes == 6

    # Recursive delete
    backend.delete_item("Archive", "folder")
    assert "Archive/" not in client.objects
    assert "Archive/Drafts/architecture.md" not in client.objects


def test_duplicate_and_invalid_names():
    backend, _ = make_backend()
    backend.create_folder("", "Docs")
    with pytest.raises(FileExistsError):
        backend.create_folder("", "Docs")
    with pytest.raises(InvalidPathError):
        backend.create_folder("", "../escape")
    with pytest.raises(InvalidPathError):
        backend.create_folder("", "bad/name")
