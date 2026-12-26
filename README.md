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
- **S3 Diagnostics & AWS Logs Dashboard**:
  - Live **AWS S3 Logs** panel on the dashboard showing credential resolution, S3 API operations, latencies, request IDs, and error codes.
  - Built-in **Test S3 Connection** modal and `--test-s3` CLI check.
- **Local Dev Mode**:
  - When `S3_BUCKET_NAME` is not set (or `STORAGE_BACKEND=local`), automatically uses `./local_s3_data` so you can test everything immediately without AWS credentials.

## Quick Start

1. **Install dependencies** (already installed if `uv sync` was run):
   ```powershell
   uv sync
   ```

2. **Configure S3 (optional for local dev)**:
   Copy `.env.example` to `.env`:
   - **On EC2 with an IAM Instance Role** (or OS AWS env / `~/.aws`): only pass `S3_BUCKET_NAME`:
     ```env
     S3_BUCKET_NAME=my-drive-bucket
     ```
   - **With explicit AWS keys**:
     ```env
     S3_BUCKET_NAME=my-drive-bucket
     AWS_REGION=us-east-1
     AWS_ACCESS_KEY_ID=your-access-key
     AWS_SECRET_ACCESS_KEY=your-secret-key
     # Optional for MinIO / LocalStack / R2:
     # S3_ENDPOINT_URL=http://localhost:9000
     # Optional prefix inside bucket:
     # S3_ROOT_PREFIX=drive
     ```

3. **Test S3 Connection (optional)**:
   - Via CLI (works with `.env` keys, OS env vars, or EC2 IAM Instance Role):
     ```powershell
     uv run python main.py --test-s3
     ```
   - Or click **Test S3 Connection** in the sidebar inside the web UI.

4. **Run the server**:
   ```powershell
   uv run python main.py
   ```
   Open http://127.0.0.1:8000 in your browser.

5. **Run tests**:
   ```powershell
   uv run pytest
   ```

---

## EC2 Setup & Installation Guide (IAM Instance Role)

Follow these steps to deploy **CloudDrive S3** on an AWS EC2 instance using an **IAM Instance Role** (no static AWS access keys needed in `.env`).

### 1. Attach an IAM Role to Your EC2 Instance

Create an IAM Role for **EC2** and attach an inline or managed policy granting access to your S3 bucket (replace `my-drive-bucket` with your bucket name):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": "arn:aws:s3:::my-drive-bucket"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::my-drive-bucket/*"
    }
  ]
}
```

Attach this IAM Role to your EC2 instance (**Actions -> Security -> Modify IAM role**), and allow inbound TCP port `8000` (or `80`/`443` behind a reverse proxy) in the EC2 Security Group.

### 2. Install Prerequisites on EC2

**Ubuntu (22.04 / 24.04):**
```bash
sudo apt update && sudo apt install -y git curl python3 python3-venv
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
```

**Amazon Linux 2023:**
```bash
sudo dnf update -y && sudo dnf install -y git curl python3
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
```

### 3. Clone & Install the Application

```bash
git clone https://github.com/MAHIRE-7/drive-clone-cloud-hustlers.git
cd drive-clone-cloud-hustlers
uv sync
```

*(Alternative without `uv`: `python3 -m venv .venv && source .venv/bin/activate && pip install boto3 fastapi jinja2 pydantic-settings python-dotenv python-multipart "uvicorn[standard]"`)*

### 4. Configure `.env` (Bucket Name Only)

Create `.env` from `.env.example` and set your bucket name plus `APP_HOST=0.0.0.0` so the server listens on the EC2 network interface:

```bash
cp .env.example .env
cat << 'EOF' > .env
STORAGE_BACKEND=auto
S3_BUCKET_NAME=my-drive-bucket
APP_HOST=0.0.0.0
APP_PORT=8000
MAX_UPLOAD_MB=100
EOF
```

> **Note:** Leave `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` unset — `boto3` automatically detects the EC2 IAM Instance Role via IMDS.

### 5. Test the S3 Connection & IAM Role

```bash
uv run python main.py --test-s3
```

You should see `Credentials: EC2 IAM Instance Role` and `PASS` across `HeadBucket`, `ListObjectsV2`, `PutObject`, `GetObject`, and `DeleteObjects`.

### 6. Run the Server

**Foreground test:**
```bash
uv run python main.py
```
Then visit `http://<EC2-PUBLIC-IP>:8000` (and check the **AWS S3 Logs** panel at the bottom of the dashboard).

**Run persistently with `systemd`:**
```bash
sudo tee /etc/systemd/system/clouddrive.service > /dev/null << EOF
[Unit]
Description=CloudDrive S3
After=network.target

[Service]
User=$USER
WorkingDirectory=$PWD
Environment="PATH=$PWD/.venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=$PWD/.venv/bin/python main.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now clouddrive
sudo systemctl status clouddrive
```
