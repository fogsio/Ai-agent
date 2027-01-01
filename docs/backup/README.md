# Backup and restore

## What is backed up

`scripts/backup.py` exports:

1. The application database: SQLite file copy (consistent via SQLite backup API) or PostgreSQL dump (via `pg_dump` / SQLAlchemy-independent binary dump of all tables — see `scripts/backup_lib.py`).
2. Approved model checkpoints from `data/models/versions/` that belong to approved/active models.
3. Metadata (app version, timestamp, model versions, database dialect).

The archive is encrypted with **AES-256-GCM**, key derived from `BACKUP_PASSPHRASE` via scrypt (or `--use-app-key` on restore if the archive was made with `--use-app-key`; by default a passphrase is required). Write to `backups/` which is gitignored. Keep the passphrase separate from the archive.

```bash
mkdir -p backups
BACKUP_PASSPHRASE='use-a-long-random-passphrase' python scripts/backup.py --output backups/backup-$(date +%F).enc.json
# --no-models skips checkpoints (smaller archive; not recommended for production)
```

## Restore

Stop the API and worker first for an in-place restore.

```bash
BACKUP_PASSPHRASE='use-a-long-random-passphrase' python scripts/restore_backup.py backups/backup-2026-12-31.enc.json --force
```

- Use `--skip-models` for database-only restore.
- Restoring over an existing database requires `--force`; the script replaces the database (SQLite path from `DATABASE_URL`) and restores checkpoint directories. Back up the current state first.
- A wrong passphrase or a modified archive fails authenticated decryption and makes no changes (covered by `tests/unit/test_backup_restore.py`).
- After restore, restart API and worker. Confirm `GET /api/health` and sign in.

## Encryption keys and rotation

- Backups contain ciphertext fields plus the index data needed to restore them. Without the matching `DATA_ENCRYPTION_KEY`, private content remains unreadable. Keep `DATA_ENCRYPTION_KEY` in a secret manager, **not** inside `backups/`.
- Key rotation: generate a new key (`python scripts/generate_key.py`), set `DATA_ENCRYPTION_KEY_PREVIOUS` to the old key and `DATA_ENCRYPTION_KEY` to the new key, stop traffic, run `python scripts/rotate_keys.py`, verify it re-encrypted all registered encrypted fields, remove the previous key from `.env`, restart API and worker. Take a backup before rotation and test restoring it with the matching keys.
- Exports and backups made with a user passphrase do not depend on the application key. Exports made with the server key require the key that was current at creation time.

## Disaster recovery checklist

1. Reinstall the same application version on the server.
2. Set production environment variables, including the original `DATA_ENCRYPTION_KEY` for the restored data.
3. Restore the latest verified backup with the server stopped.
4. Start API and worker, check `/api/health`, login, verify conversations, memories, model version and jobs.
5. If keys were rotated after the backup, restore with the key current at backup time, then rotate again.

These procedures are implemented and covered partly by automated tests (`tests/unit/test_backup_restore.py`); a full server disk-loss restore was not rehearsed in this environment.
