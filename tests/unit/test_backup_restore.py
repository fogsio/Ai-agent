"""Encrypted backup and verified restore test, run in an isolated subprocess and SQLite directory."""
from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CHILD = r'''
import json, os, sys
from pathlib import Path
from backend.main import bootstrap_database
from backend.db import SessionLocal
from backend.auth.service import create_user
from backend.models import User, AuditLog
from scripts.backup_lib import create_backup, restore_backup

bootstrap_database()
db = SessionLocal()
u = create_user(db, "backup@example.org", "BackupPass123!", "Backup One", verified=True)
db.add(AuditLog(actor_id=u.id, action="backup.marker", target_type="test", details={"n": 1}))
db.commit(); db.close()

out = Path(os.environ["BACKUP_OUT"])
created = create_backup(out, "backup-passphrase-123", include_models=False)

db = SessionLocal()
create_user(db, "second@example.org", "SecondPass123!", "Second User", verified=True)
db.commit()
before = db.query(User).count()
db.close()

wrong_rejected = False
try:
    restore_backup(out, "definitely-wrong", restore_models=False, force=True)
except Exception:
    wrong_rejected = True

restored = restore_backup(out, "backup-passphrase-123", restore_models=False, force=True)
db = SessionLocal()
emails = [u.email for u in db.query(User).order_by(User.email.asc()).all()]
markers = db.query(AuditLog).filter_by(action="backup.marker").count()
db.close()

tampered_path = out.with_name("tampered.enc.json")
raw = bytearray(out.read_bytes()); raw[-2] ^= 1
tampered_path.write_bytes(bytes(raw))
tamper_rejected = False
try:
    restore_backup(tampered_path, "backup-passphrase-123", restore_models=False, force=True)
except Exception:
    tamper_rejected = True
print(json.dumps({"created": created, "before_restore_users": before, "emails_after": emails, "markers": markers, "wrong_rejected": wrong_rejected, "restored": restored, "tamper_rejected": tamper_rejected}))
'''


def test_encrypted_backup_restore_rejects_wrong_passphrase_and_tampering(tmp_path):
    env = os.environ.copy()
    env.update({
        "APP_ENV": "test",
        "DATA_DIR": str(tmp_path / "data"),
        "MODEL_DIR": str(tmp_path / "data" / "models"),
        "EXPORT_DIR": str(tmp_path / "data" / "exports"),
        "WORKSPACE_DIR": str(tmp_path / "data" / "workspace"),
        "SANDBOX_DIR": str(tmp_path / "sandbox"),
        "DATABASE_URL": f"sqlite:///{(tmp_path / 'data' / 'backup.db').as_posix()}",
        "APP_SECRET_KEY": secrets.token_urlsafe(48),
        "DATA_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "BACKUP_OUT": str(tmp_path / "backups" / "backup.enc.json"),
        "SEED_CORPUS_PATH": str(ROOT / "datasets" / "seed_corpus.jsonl"),
    })
    proc = subprocess.run([sys.executable, "-c", CHILD], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["created"]["encryption_mode"] == "passphrase"
    assert result["before_restore_users"] == 2
    assert result["restored"]["restored"] is True and result["restored"]["files_verified"] >= 1
    assert result["emails_after"] == ["backup@example.org"]
    assert result["markers"] == 1
    assert result["wrong_rejected"] is True
    assert result["tamper_rejected"] is True
    archive_text = Path(env["BACKUP_OUT"]).read_text(encoding="utf-8")
    assert "backup@example.org" not in archive_text
    assert "BackupPass123!" not in archive_text
    assert "secret" not in archive_text.lower()
