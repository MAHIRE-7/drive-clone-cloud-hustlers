# CloudDrive S3 (Python)

A Google Drive–style web application built with **Python**, **FastAPI**, and **AWS S3** (`boto3`) for storing folders and files directly in an S3 bucket (with a built-in local S3 simulator for instant offline/dev testing).

## Features

- **S3 Bucket Storage**:
  - Folders stored as S3 prefixes with zero-byte folder markers (`folder/`).
  - Files stored as S3 objects with preserved MIME `Content-Type`.
  - Supports **AWS S3** as well as S3-compatible providers (**MinIO**, **LocalStack**, **Cloudflare R2**, **DigitalOcean Spaces**) via `S3_ENDPOINT_URL`.
  - Optional `S3_ROOT_PREFIX` to isolate Drive data inside a bucket subfolder.
- **Drive Operations**:
  - Create nested folders and navigate with breadcrumbs.
  - Drag-and-drop multi-file upload and full **folder upload** (preserving directory structure).
  - In-browser file preview (images, PDFs, audio, video, code/text/JSON/Markdown) and attachment download.
  - Rename, move across folders, search by name, and delete files or folders recursively.
  - Grid and List views with real-time bucket storage summary.
- **Local Dev Mode**:
  - When `S3_BUCKET_NAME` is not set (or `STORAGE_BACKEND=local`), automatically uses `./local_s3_data` so you can test everything immediately without AWS credentials.

## Quick Start

1. **Install dependencies** (already installed if `uv sync` was run):
   ```powershell
   uv sync
   ```

2. **Configure S3 (optional for local dev)**:
   Copy `.env.example` to `.env` and fill in your bucket details:
   ```env
   STORAGE_BACKEND=auto
   S3_BUCKET_NAME=my-drive-bucket
   AWS_REGION=us-east-1
   AWS_ACCESS_KEY_ID=your-access-key
   AWS_SECRET_ACCESS_KEY=your-secret-key
   # Optional for MinIO / LocalStack / R2:
   # S3_ENDPOINT_URL=http://localhost:9000
   # Optional prefix inside bucket:
   # S3_ROOT_PREFIX=drive
   ```

3. **Run the server**:
   ```powershell
   uv run python main.py
   ```
   Open http://127.0.0.1:8000 in your browser.

4. **Run tests**:
   ```powershell
   uv run pytest
   ```
