# Cloud deployment notes

The application is a standard containerized web service. Any provider that runs Docker Compose on a Linux VM (or containers + a managed PostgreSQL) can host it. No provider is hardcoded and no infrastructure is purchased automatically.

## Recommended shape (small deployment)

- 1 Linux VM, 2 vCPU / 4 GB RAM minimum for the API + frontend + worker on CPU. Training candidate runs with defaults take seconds to a few minutes at this size. Increase CPU/RAM (or add a GPU VM for the worker) for larger models.
- Managed PostgreSQL 16 (private network only) **or** the `db` container from `docker-compose.yml`. If you use managed PostgreSQL, remove the `db` and `worker` dependencies on it as needed and set `DATABASE_URL` to the managed connection string (`postgresql+psycopg://...`).
- Persistent disk for `/data` (models, exports, workspaces). Put it on a scheduled snapshot if the provider supports it, **in addition to** encrypted application backups.
- Reverse proxy with TLS at the edge (Caddy/Nginx/Traefik or the provider's HTTPS load balancer). Set `FRONTEND_URL`/`BACKEND_URL` and `GOOGLE_REDIRECT_URI` to the public HTTPS domain and `COOKIE_SECURE=true`.

## Steps (generic VM)

1. Create a Linux VM with a public IP and a DNS record for your domain. Open ports 80/443 only.
2. Install Docker Engine and the Compose plugin.
3. `git clone` the repository, `cp .env.example .env`, set production values, run `docker compose up -d --build`.
4. `docker compose exec backend python scripts/bootstrap.py --admin-email admin@example.com --steps 120`.
5. Terminate TLS in front of port 8080, enable `COOKIE_SECURE=true`, restart backend.
6. Configure off-host encrypted backups and test a restore on a separate machine.
7. Configure Google OAuth and SMTP if required (see README).

## Notes per environment type

- **VPS / dedicated server:** either Docker Compose or the bare-metal systemd path in `deployment/server/`. Ensure the PostgreSQL port is not public.
- **Kubernetes / container platforms:** run `backend` and `worker` as separate Deployments using the same image and env; worker command is `python scripts/run_worker.py`; mount a shared ReadWriteMany volume for `/data` if API and worker run on different nodes, or schedule both on one node. `frontend` is stateless. Use a managed PostgreSQL and a secret manager for `APP_SECRET_KEY`, `DATA_ENCRYPTION_KEY`, SMTP and Google secrets.
- **Serverless / ephemeral filesystems:** not a fit for this release because models, exports and workspaces are on local persistent disk. Use a VM/container with a persistent volume.
- **GPU training host:** install a CUDA-enabled PyTorch build in the worker image and run the worker on a GPU machine with the shared `/data` volume. The API can remain CPU-only. Keep `TRAINING_MAX_STEPS` and model sizes within the GPU memory budget.

## Security checklist

- Separate secrets in the platform's secret manager or a root-owned `.env` (mode 600); never bake them into images.
- Database accessible only on a private network; restrict the database user's privileges.
- TLS everywhere; `COOKIE_SECURE=true`; expose only 80/443.
- Off-host encrypted backups, tested restores, retention policy.
- Monitor `/api/health`, disk usage on `/data`, worker logs, and the Admin → Overview resource panel.
- Keep the app updated; model promotions stay approval-gated.

Deployment to a cloud provider was **not performed** here because no cloud credentials were provided and the rules prohibit buying infrastructure without authorization.
