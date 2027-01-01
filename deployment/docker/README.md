# Docker deployment files

- `backend.Dockerfile` — Python 3.12 slim, CPU PyTorch wheel, project installed, non-root `appuser`, exposes 8000, runs schema creation then Uvicorn. Used for both `backend` and `worker` services (worker overrides the command).
- `frontend.Dockerfile` — multi-stage Node 24 build, output served by Nginx 1.27 with SPA fallback and `/api` proxy.
- `nginx.conf` — reverse proxy config; a copy is at `frontend/nginx.conf` because the frontend build context is `./frontend`.
- Root `docker-compose.yml` — PostgreSQL, backend, worker, frontend, named volumes `pgdata`, `app_data`, `backups`.

Build and run from the repository root:

```bash
cp .env.example .env
# set APP_SECRET_KEY, DATA_ENCRYPTION_KEY, POSTGRES_PASSWORD, FRONTEND_URL, BACKEND_URL
docker compose up -d --build
docker compose exec backend python scripts/bootstrap.py --admin-email admin@example.com --steps 120
docker compose ps
curl http://127.0.0.1:8080/api/health
```

Notes:

- The backend image needs network access at build time for PyPI/PyTorch wheels. No model download happens at runtime.
- `GOOGLE_REDIRECT_URI` must be `https://<your-domain>/api/auth/google/callback` when using Google login.
- Put TLS in front of port `${FRONTEND_PORT:-8080}`, then set `COOKIE_SECURE=true` and restart.
- Backups: `docker compose exec -e BACKUP_PASSPHRASE='...' backend python scripts/backup.py --output /backups/backup.enc.json`. Copy `/backups` off the host regularly.
- The worker shares the `app_data` volume with the backend so it can read dataset/model files.
- For PostgreSQL restore, stop `backend` and `worker` first, then run the restore script inside a one-off backend container with the database reachable.

These files were syntax-reviewed but not built in the development environment (Docker daemon unavailable).
