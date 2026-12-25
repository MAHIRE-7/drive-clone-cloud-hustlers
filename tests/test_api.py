"""End-to-end FastAPI endpoint tests for the Drive Clone."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.storage import get_storage_backend
from app.storage.local_backend import LocalStorageBackend


@pytest.fixture()
def client(tmp_path: Path):
    backend = LocalStorageBackend(root_dir=tmp_path, bucket_label="pytest-bucket")
    test_settings = Settings(storage_backend="local", local_storage_dir=tmp_path, max_upload_mb=1)

    app.dependency_overrides[get_storage_backend] = lambda: backend
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_index_and_status(client: TestClient):
    res = client.get("/")
    assert res.status_code == 200
    assert "CloudDrive" in res.text

    status_res = client.get("/api/status")
    assert status_res.status_code == 200
    data = status_res.json()
    assert data["connected"] is True
    assert data["bucket"] == "pytest-bucket"


def test_folder_and_file_lifecycle(client: TestClient):
    # Create folder
    res = client.post("/api/folders", json={"parent_path": "", "name": "Documents"})
    assert res.status_code == 201
    assert res.json()["path"] == "Documents"

    # Duplicate folder -> 409
    dup = client.post("/api/folders", json={"parent_path": "", "name": "Documents"})
    assert dup.status_code == 409

    # Upload file into Documents
    up = client.post(
        "/api/files/upload",
        data={"folder_path": "Documents", "relative_paths": ["notes.txt"]},
        files=[("files", ("notes.txt", b"hello drive", "text/plain"))],
    )
    assert up.status_code == 201
    assert up.json()["uploaded"][0]["path"] == "Documents/notes.txt"

    # Upload folder structure using relative_paths
    folder_up = client.post(
        "/api/files/upload",
        data={"folder_path": "", "relative_paths": ["Photos/2026/pic.png"]},
        files=[("files", ("pic.png", b"\x89PNG\r\n\x1a\n", "image/png"))],
    )
    assert folder_up.status_code == 201
    assert folder_up.json()["uploaded"][0]["path"] == "Photos/2026/pic.png"

    # List root & nested
    listing = client.get("/api/items", params={"path": "Documents"})
    assert listing.status_code == 200
    assert len(listing.json()["files"]) == 1

    # Preview & download
    prev = client.get("/api/files/preview", params={"path": "Documents/notes.txt"})
    assert prev.status_code == 200
    assert prev.content == b"hello drive"
    assert "inline" in prev.headers["content-disposition"]

    dl = client.get("/api/files/download", params={"path": "Documents/notes.txt"})
    assert dl.status_code == 200
    assert "attachment" in dl.headers["content-disposition"]

    # Rename file
    ren = client.patch(
        "/api/items/rename",
        json={"path": "Documents/notes.txt", "new_name": "readme.txt", "item_type": "file"},
    )
    assert ren.status_code == 200
    assert ren.json()["path"] == "Documents/readme.txt"

    # Move file to root
    mv = client.post(
        "/api/items/move",
        json={
            "source_path": "Documents/readme.txt",
            "destination_folder": "",
            "item_type": "file",
        },
    )
    assert mv.status_code == 200
    assert mv.json()["path"] == "readme.txt"

    # Search
    srch = client.get("/api/search", params={"q": "pic"})
    assert srch.status_code == 200
    assert [i["path"] for i in srch.json()["items"]] == ["Photos/2026/pic.png"]

    # Delete recursive folder
    del_res = client.delete("/api/items", params={"path": "Photos", "item_type": "folder"})
    assert del_res.status_code == 204
    missing = client.get("/api/items", params={"path": "Photos"})
    assert missing.status_code == 404


def test_upload_size_limit(client: TestClient):
    oversized = b"x" * (1024 * 1024 + 10)
    res = client.post(
        "/api/files/upload",
        data={"folder_path": ""},
        files=[("files", ("big.bin", oversized, "application/octet-stream"))],
    )
    assert res.status_code == 413
