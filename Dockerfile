# CloudDrive S3 - Production-ready slim Python container
# Uses uv for fast, reproducible installs from pyproject.toml + uv.lock.
# No AWS credentials are baked into this image; attach an EC2 IAM Instance Role
# so boto3 authenticates automatically at runtime.

FROM python:3.12-slim

# Copy the uv binary from Astral's official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Keep Python output unbuffered (so startup & S3 logs appear immediately)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000

WORKDIR /app

# 1. Install dependencies first for better Docker layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 2. Copy application source code
COPY main.py ./
COPY app ./app

# 3. Create a non-root user and writable local fallback directory
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/local_s3_data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

# Built-in healthcheck using Python stdlib (no extra curl package needed)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('APP_PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/status', timeout=3)" || exit 1

# Launch FastAPI server via main.py
CMD ["python", "main.py"]
