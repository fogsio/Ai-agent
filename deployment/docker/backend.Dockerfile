# CPU-only backend + independent neural engine + worker image.
# Build from the repository root:
#   docker build -f deployment/docker/backend.Dockerfile -t self-evolving-ai-backend .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    MODEL_DIR=/data/models \
    EXPORT_DIR=/data/exports \
    WORKSPACE_DIR=/data/workspace \
    SANDBOX_DIR=/data/sandbox

WORKDIR /app

# CPU-only PyTorch wheel keeps the image small. On a GPU training server, install the CUDA wheel instead
# and set the torch device in training configuration.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY pyproject.toml ./
COPY backend ./backend
COPY intelligence ./intelligence
COPY scripts ./scripts
COPY datasets ./datasets
RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/models /data/exports /data/workspace /data/sandbox /backups \
    && chown -R appuser:appuser /data /backups /app
USER appuser

VOLUME ["/data"]
EXPOSE 8000

# Create/upgrade tables from the SQLAlchemy schema, then start the API.
CMD ["sh", "-c", "python -c 'from backend.db import init_db; init_db()' && uvicorn backend.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
