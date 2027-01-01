# Bare-metal Linux server deployment

Target: Ubuntu 24.04 LTS (adjust package names for other distributions). Commands assume the app is at `/opt/self-evolving-ai` and runs as user `seai`.

> These files are templates. They were not executed on a VPS in this environment.

## 1. Packages

```bash
sudo apt update
sudo apt install -y python3.12 python3.12-venv python3-pip nodejs npm postgresql postgresql-contrib nginx caddy git curl
sudo useradd --system --create-home --shell /usr/sbin/nologin seai
```

(If your distribution does not ship Node 24 packages, install Node via NodeSource or use the Docker deployment instead.)

## 2. Database

```bash
sudo -u postgres psql <<'SQL'
CREATE USER self_evolving_ai WITH PASSWORD 'replace-with-a-strong-password';
CREATE DATABASE self_evolving_ai OWNER self_evolving_ai;
SQL
```

Restrict access in `pg_hba.conf` to localhost/private network. The app user needs only privileges on this database.

## 3. Application

```bash
sudo mkdir -p /opt/self-evolving-ai /var/lib/self-evolving-ai /var/backups/self-evolving-ai
sudo chown -R seai:seai /opt/self-evolving-ai /var/lib/self-evolving-ai /var/backups/self-evolving-ai
sudo -u seai git clone <your-repository-url> /opt/self-evolving-ai
sudo -u seai bash -lc '
  cd /opt/self-evolving-ai
  python3.12 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
  .venv/bin/pip install .
'
```

Create `/opt/self-evolving-ai/.env` (mode 600, owned by `seai`):

```ini
APP_ENV=production
APP_NAME=Self-Evolving AI
APP_SECRET_KEY=<python scripts/generate_secrets.py --print>
DATA_ENCRYPTION_KEY=<python scripts/generate_key.py>
DATABASE_URL=postgresql+psycopg://self_evolving_ai:replace-with-a-strong-password@127.0.0.1:5432/self_evolving_ai
FRONTEND_URL=https://ai.example.com
BACKEND_URL=https://ai.example.com
COOKIE_SECURE=true
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=https://ai.example.com/api/auth/google/callback
DATA_DIR=/var/lib/self-evolving-ai/data
MODEL_DIR=/var/lib/self-evolving-ai/models
EXPORT_DIR=/var/lib/self-evolving-ai/exports
WORKSPACE_DIR=/var/lib/self-evolving-ai/workspace
SANDBOX_DIR=/var/lib/self-evolving-ai/sandbox
TRAINING_MAX_STEPS=400
ENABLE_WORKER_IN_APP=false
DOCS_ENABLED=false
```

Initialize and bootstrap:

```bash
cd /opt/self-evolving-ai
sudo -u seai .venv/bin/python scripts/bootstrap.py --admin-email admin@example.com --steps 120
```

## 4. Frontend build

```bash
cd /opt/self-evolving-ai/frontend
sudo -u seai npm ci --no-audit --no-fund
sudo -u seai npm run build
```

The API and SPA are same-origin through Caddy: `/api/*` → `127.0.0.1:8000`, everything else served from `frontend/dist`.

## 5. systemd units

Copy the unit files:

```bash
sudo cp deployment/server/self-evolving-ai-api.service /etc/systemd/system/
sudo cp deployment/server/self-evolving-ai-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now self-evolving-ai-api self-evolving-ai-worker
sudo systemctl status self-evolving-ai-api self-evolving-ai-worker
curl -fsS http://127.0.0.1:8000/api/health
```

After a schema-changing update, stop the API and worker, back up the database, run `.venv/bin/alembic upgrade head` (review new revisions first), then start the services again. Alembic migrations have been tested on SQLite only; test on a PostgreSQL copy before production.

## 6. HTTPS reverse proxy (Caddy)

```bash
sudo cp deployment/server/Caddyfile /etc/caddy/Caddyfile
sudo sed -i 's/ai.example.com/your-real-domain/g' /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Caddy obtains and renews TLS certificates automatically. Make sure DNS for the domain points to the server and ports 80/443 are open. Do not expose port 8000 publicly; keep it bound to localhost.

## 7. Backups

Schedule a daily encrypted backup (use a root-owned or root-scheduled timer; the passphrase must come from a protected environment file, not the repository):

```bash
sudo -u seai env BACKUP_PASSPHRASE_FILE=/etc/self-evolving-ai/backup.pass \
  /opt/self-evolving-ai/.venv/bin/python /opt/self-evolving-ai/scripts/backup.py \
  --output /var/backups/self-evolving-ai/backup-$(date +%F).enc.json
```

Copy backups off the server. Test a restore on a staging instance: see `docs/backup/README.md`.

## 8. Updating and rolling back

Update:

```bash
cd /opt/self-evolving-ai
sudo -u seai git fetch --all --tags
sudo -u seai git checkout <new-tag>
sudo -u seai .venv/bin/pip install .
sudo -u seai bash -lc 'cd frontend && npm ci --no-audit --no-fund && npm run build'
sudo systemctl restart self-evolving-ai-api self-evolving-ai-worker
```

Rollback: `git checkout <previous-tag>`, reinstall, rebuild frontend, run any required schema step, restart. Model rollback is in Admin → Model Lab. For data-corrupting incidents, stop services, restore the last backup, restart.
