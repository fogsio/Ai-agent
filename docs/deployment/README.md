# Deployment overview

The application runs as a modular monolith:

- **frontend**: static React build served by Nginx (or Caddy). Same-origin `/api` is proxied to the backend.
- **backend**: FastAPI + Uvicorn; CPU inference by default, CUDA optional if a CUDA PyTorch build is installed.
- **worker**: `scripts/run_worker.py`; runs dataset preparation, candidate training, evaluation, cleanup and analysis jobs.
- **database**: PostgreSQL 16 in production; SQLite only for local development.
- **persistent storage**: database volume plus `/data` (models, exports, workspace, sandbox). Back it up.

## Supported environments

| Environment | How |
|---|---|
| Local development (Linux/macOS/Windows) | venv + uvicorn + `npm run dev` (see README) |
| Windows with Docker Desktop | Docker Compose (paths are relative; run from repo root; line endings are Unix for shell scripts) |
| Linux VPS / dedicated server | Docker Compose or bare-metal systemd + Caddy/Nginx |
| Cloud VM (any provider) | Same as VPS; optional managed PostgreSQL; optional object storage for backups |
| GPU training host | Install CUDA PyTorch on the worker host; API can stay CPU-only |

## Single-server Docker Compose (recommended)

```bash
cp .env.example .env
# edit .env: production values, strong APP_SECRET_KEY, DATA_ENCRYPTION_KEY (scripts/generate_key.py),
# POSTGRES_PASSWORD, FRONTEND_URL/BACKEND_URL=https://your-domain, COOKIE_SECURE=true after TLS is active
docker compose up -d --build
docker compose exec backend python scripts/bootstrap.py --admin-email admin@example.com --steps 120
docker compose logs -f backend worker
```

Then put Caddy/Nginx/Traefik in front of port 8080 for HTTPS. Set `COOKIE_SECURE=true` and restart backend after HTTPS works. Backups: `docker compose exec -e BACKUP_PASSPHRASE=... backend python scripts/backup.py --output /backups/backup.enc.json`; the `backups` volume is mounted at `/backups`.

## Bare-metal server (summary)

See [deployment/server/README.md](../../deployment/server/README.md) for systemd units and a Caddyfile. Short version: install Python 3.12 + Node 24 + PostgreSQL, create a `seai` user, clone into `/opt/self-evolving-ai`, create venv and `.env` with production values, run `scripts/bootstrap.py`, build the frontend, copy `frontend/dist` to `/var/www/self-evolving-ai`, install the two systemd units and Caddyfile, then `systemctl enable --now self-evolving-ai-api self-evolving-ai-worker`.

## Health checks and monitoring

- `GET /api/health` returns database status, active model, queued jobs, uptime and `unlimited_usage: true`.
- Admin → Overview shows CPU/RAM/disk usage, queue depth, active sessions, model and training status; `/api/admin/system` exposes the same resources.
- Logs go to stdout/journald. Never log secrets or private content.
- Graceful shutdown: systemd sends SIGTERM; Uvicorn and the worker stop cleanly. The worker finishes the current job or leaves it to stale-job recovery on restart.

## Scaling path

- Keep API and worker on separate hosts pointing at the same PostgreSQL; persistent DB jobs allow multiple workers, but SQLite is not suitable for multi-host use.
- Training is CPU-bound and isolated in the worker; move `worker` to a GPU host with CUDA PyTorch for larger models. The admin API sets model sizes; keep checkpoint paths on shared storage or only run training workers where checkpoints are readable by the API host.
- Static frontend can move to a CDN; place a load balancer in front of multiple API replicas. Sessions are stored in the database, so any API replica can serve any request.
- Replace local `/data/exports` with encrypted object storage only after adding the corresponding storage code; it is not implemented today.

## Rollback

- Application: redeploy the previous Git tag or container image; keep the database. Schema changes are additive in this release; if a rollback involves schema changes, restore the pre-deployment backup.
- Model: Admin → Model Lab → “Roll back to this version” re-activates a previously approved model; its checkpoint is retained in `data/models/versions/`. Or restore the checkpoint directory from backup.
- Never place model weights, datasets or private exports in the Git repository.

## Verification status

Docker files, Compose, systemd units and Caddyfile are provided, but the build/deploy steps were **not executed** in this environment (Docker is unavailable; no public server credentials). Treat deployment as implemented-but-unverified until you run it once on the target host.
