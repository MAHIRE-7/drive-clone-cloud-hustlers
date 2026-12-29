# CloudDrive S3

A clean, beginner-friendly **Google Drive clone built around AWS S3** using **Python**, **FastAPI**, **boto3**, and **Docker**.

This project demonstrates how to use an **S3 bucket** as real cloud storage for a web application—uploading files, simulating folders, listing contents with pagination, streaming downloads/previews, renaming/moving/deleting objects, and authenticating securely with an **EC2 IAM Instance Role** (no hardcoded AWS access keys in `.env`).

---

## How AWS S3 Is Used in This Project

S3 is a flat **object store** (not a traditional filesystem). Here is how every Drive action maps to an AWS S3 API call in [`app/storage/s3_backend.py`](app/storage/s3_backend.py):

| Drive Feature | S3 API (`boto3`) | How We Handle It |
| --- | --- | --- |
| **List files & folders** | `list_objects_v2` | Uses `Prefix` + `Delimiter="/"` so S3 returns subfolders in `CommonPrefixes` and files in `Contents`. Handles pagination automatically via `ContinuationToken` (max 1,000 objects per page). |
| **Push / upload files** | `upload_fileobj` + `head_object` | Streams the uploaded file straight into S3 (automatic multipart upload for larger files), preserves its MIME `ContentType` for browser previews, then fetches final metadata with `head_object`. |
| **Create folders** | `put_object` | S3 has no real folders, so we push a **zero-byte marker object** whose key ends in `/` (e.g., `Projects/2026/`). |
| **Download / preview** | `get_object` | Streams object bytes in `64 KB` chunks so large files do not fill server RAM. |
| **Rename / move** | `copy` + `delete_object` | S3 has no native rename, so files/folders are copied to the new key and then the old key is deleted. |
| **Delete file / folder** | `delete_object` / `delete_objects` | Deletes single files directly or recursively deletes folders in batches of up to 1,000 keys (S3's per-request limit). |
| **Bucket status & health** | `head_bucket` | Checks connectivity and auto-detects the bucket region from `x-amz-bucket-region`. |

### Where to Read the S3 Code

- [`app/storage/s3_backend.py`](app/storage/s3_backend.py) — All S3 calls (`list_folder`, `upload_file`, `create_folder`, `open_file`, `_relocate`, `delete_item`, `search`), clearly commented.
- [`app/main.py`](app/main.py) — FastAPI routes (`/api/items`, `/api/files/upload`, `/api/files/download`, `/api/files/preview`, etc.) and startup deployment banner.
- [`app/s3_test.py`](app/s3_test.py) — End-to-end S3 diagnostic runner (`--test-s3` CLI and web modal).
- [`app/aws_logs.py`](app/aws_logs.py) — Live dashboard log buffer that records S3 operations, latency, request IDs, and errors (with automatic secret redaction).
- [`app/config.py`](app/config.py) — Environment settings loaded cleanly via `pydantic-settings`.

---

## How AWS Authentication Works (IAM Role — No Keys in `.env`)

Static AWS credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`) are **intentionally omitted** from `.env.example` and `docker-compose.yml`.

When `boto3.Session()` is created without explicit keys, it automatically uses the standard AWS credential chain:

1. **EC2 IAM Instance Role** via IMDS (recommended for deployment on AWS EC2)
2. Shared AWS config/credentials (`~/.aws/credentials`)
3. OS-level environment variables (if set outside `.env`)

If `S3_BUCKET_NAME` is not set (or `STORAGE_BACKEND=local`), the app automatically falls back to `./local_s3_data` so you can test the UI offline without an AWS account.

### Minimal IAM Policy for Your EC2 Role

Create an IAM Role for **EC2**, attach this least-privilege policy (replace `your-drive-bucket-name`), and attach the role to your EC2 instance (**Actions → Security → Modify IAM role**):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": "arn:aws:s3:::your-drive-bucket-name"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::your-drive-bucket-name/*"
    }
  ]
}
```

Allow inbound TCP port **`8000`** in your EC2 Security Group.

---

## Environment Variables

Copy `.env.example` to `.env` — **no AWS keys required**:

| Variable | Default | Description |
| --- | --- | --- |
| `STORAGE_BACKEND` | `auto` | `auto` (uses S3 if `S3_BUCKET_NAME` is set, else local), `s3`, or `local`. |
| `S3_BUCKET_NAME` | *(empty)* | Your AWS S3 bucket name. |
| `AWS_REGION` | *(auto)* | Optional. Leave blank to auto-detect from EC2 / bucket. |
| `S3_ROOT_PREFIX` | *(empty)* | Optional prefix inside the bucket (e.g. `drive`). |
| `S3_ENDPOINT_URL` | *(empty)* | Optional custom endpoint for MinIO, LocalStack, R2, etc. |
| `APP_HOST` | `0.0.0.0` | Interface to bind (`0.0.0.0` for Docker / EC2). |
| `APP_PORT` | `8000` | Port exposed by the app. |
| `MAX_UPLOAD_MB` | `100` | Max upload size per file in MB. |

---

## Deploy with Docker & Docker Compose (Recommended)

### 1. Clone the repository

```bash
git clone https://github.com/MAHIRE-7/drive-clone-cloud-hustlers.git
cd drive-clone-cloud-hustlers
```

### 2. Create `.env` (bucket name only)

```bash
cp .env.example .env
```

Edit `.env` and set your bucket name:

```env
STORAGE_BACKEND=auto
S3_BUCKET_NAME=your-drive-bucket-name
APP_HOST=0.0.0.0
APP_PORT=8000
MAX_UPLOAD_MB=100
```

> **EC2 IMDSv2 + Docker note:** On EC2 instances enforcing IMDSv2 (default), allow Docker containers to reach the instance metadata endpoint (`169.254.169.254`) by setting the hop limit to `2`:
>
> ```bash
> aws ec2 modify-instance-metadata-options \
>   --instance-id <YOUR_INSTANCE_ID> \
>   --http-put-response-hop-limit 2
> ```

### 3. Build and start the container

```bash
docker compose up -d --build
```

### 4. View startup logs & verify S3

```bash
docker compose logs -f
```

When startup succeeds, you'll see the **CloudDrive S3 is LIVE!** banner confirming your S3 bucket and **Level 1 passed!** message.

To run the full S3 read/write/delete diagnostic test inside the container:

```bash
docker compose exec clouddrive python main.py --test-s3
```

Open **`http://<EC2-PUBLIC-IP>:8000`** (or `http://localhost:8000` locally) in your browser!

### Useful Docker Commands

```bash
docker compose ps          # Check container status & health
docker compose restart     # Restart the app
docker compose down        # Stop and remove container
```

---

## Run Locally Without Docker (`uv`)

```bash
# Install dependencies
uv sync

# Run S3 diagnostics (optional)
uv run python main.py --test-s3

# Start the server
uv run python main.py

# Run automated tests
uv run pytest
```

Open **`http://127.0.0.1:8000`** in your browser.

---

## Project Structure

```text
.
├── app/
│   ├── main.py              # FastAPI endpoints & deployment startup banner
│   ├── config.py            # Settings (no static AWS keys in .env)
│   ├── models.py            # Pydantic request/response schemas
│   ├── s3_test.py           # S3 connection & permission diagnostic tool
│   ├── aws_logs.py          # In-memory AWS/S3 dashboard log buffer
│   ├── storage/
│   │   ├── base.py          # Abstract storage interface & path validation
│   │   ├── s3_backend.py    # AWS S3 implementation (list, upload, copy, delete)
│   │   └── local_backend.py # Local disk simulator for offline dev
│   ├── templates/index.html # Web UI template
│   └── static/              # Frontend JS & CSS
├── tests/                   # Unit & API tests (pytest)
├── Dockerfile               # Slim non-root Python 3.12 + uv image
├── docker-compose.yml       # Single-command deployment (EC2 IAM Role ready)
├── .dockerignore            # Keeps secrets & caches out of the Docker image
├── .env.example             # Clean env template (bucket name only)
└── main.py                  # App entrypoint & --test-s3 CLI
```

---

## Features at a Glance

- Upload multiple files or entire folders (preserving nested paths) straight to S3
- Create folders, rename, move across folders, search, preview in-browser, download, and recursively delete
- Grid and List views with live bucket storage totals
- Built-in **Test S3 Connection** modal & live **AWS S3 Logs** panel in the dashboard
- Zero static AWS keys needed when running on EC2 with an IAM Instance Role

---

> **It was a pleasure building this with you!**
> Once you see that `CloudDrive S3 is LIVE!` banner and upload your first file to S3 — **champ, you did it! You passed Level 1.** Keep shipping!
