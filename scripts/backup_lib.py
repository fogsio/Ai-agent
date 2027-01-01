"""Encrypted database + model backup and verified restore."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.engine import make_url

from backend.core.config import get_settings
from backend.core.crypto import decrypt_with_passphrase, encrypt_export, get_crypto


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_path(url: str) -> Path:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        raise ValueError("Not a SQLite URL")
    return Path(parsed.database or "").expanduser()


def create_backup(output_path: str | Path | None = None, passphrase: str | None = None, include_models: bool = True) -> dict:
    settings = get_settings()
    output = Path(output_path) if output_path else Path("backups") / f"backup-{_now()}.tar.gz.enc.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="seai-backup-"))
    try:
        backup_dir = work / "bundle"
        backup_dir.mkdir()
        db_url = settings.database_url
        backend = make_url(db_url).get_backend_name()
        manifest: dict = {
            "format": "self-evolving-ai-backup-v1", "created_at": datetime.now(timezone.utc).isoformat(),
            "app_version": settings.app_version, "database_backend": backend, "files": {},
        }
        if backend == "sqlite":
            source_path = _sqlite_path(db_url)
            if not source_path.exists():
                raise FileNotFoundError(f"SQLite database not found: {source_path}")
            db_name = "database.sqlite3"
            src = sqlite3.connect(f"file:{source_path.resolve()}?mode=ro", uri=True)
            dst = sqlite3.connect(str(backup_dir / db_name))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            manifest["database_file"] = db_name
        elif backend == "postgresql":
            if not shutil.which("pg_dump"):
                raise RuntimeError("pg_dump is required for PostgreSQL backups")
            db_name = "database.dump"
            subprocess.run(["pg_dump", "--format=custom", "--file", str(backup_dir / db_name), "--dbname", db_url], check=True, timeout=600)
            manifest["database_file"] = db_name
        else:
            raise RuntimeError(f"Unsupported database backend: {backend}")
        if include_models:
            versions = settings.model_dir / "versions"
            if versions.exists():
                shutil.copytree(versions, backup_dir / "models" / "versions")
        if settings.seed_corpus_path.exists():
            (backup_dir / "datasets").mkdir(exist_ok=True)
            shutil.copy2(settings.seed_corpus_path, backup_dir / "datasets" / "seed_corpus.jsonl")
        for file in sorted(backup_dir.rglob("*")):
            if file.is_file() and file.name != "manifest.json":
                manifest["files"][str(file.relative_to(backup_dir))] = {"sha256": _sha256(file), "bytes": file.stat().st_size}
        (backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        tar_path = work / "bundle.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(backup_dir, arcname="bundle")
        encrypted, mode = encrypt_export(tar_path.read_bytes(), passphrase or None)
        output.write_bytes(encrypted)
        try:
            output.chmod(0o600)
        except OSError:
            pass
        return {
            "output": str(output), "encryption_mode": mode, "bytes": output.stat().st_size,
            "files": len(manifest["files"]), "database_backend": backend, "include_models": include_models,
            "note": "Keep secrets and encryption keys in a separate secret manager, not beside this backup.",
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _decrypt_package(raw: bytes, passphrase: str | None) -> bytes:
    package = json.loads(raw.decode("utf-8"))
    if package.get("kdf") == "scrypt":
        if not passphrase:
            raise ValueError("This backup needs a passphrase")
        return decrypt_with_passphrase(package, passphrase)
    if package.get("kdf") == "app-key":
        body = base64.b64decode(package["ciphertext"])
        return get_crypto().decrypt_bytes(body, context="export")
    raise ValueError("Unknown backup encryption format")


def restore_backup(archive_path: str | Path, passphrase: str | None = None, *, restore_models: bool = True, force: bool = False) -> dict:
    settings = get_settings()
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise FileNotFoundError(archive_path)
    raw = _decrypt_package(archive_path.read_bytes(), passphrase)
    work = Path(tempfile.mkdtemp(prefix="seai-restore-"))
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            tar.extractall(work, filter="data")
        bundle = work / "bundle"
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        for rel, info in manifest.get("files", {}).items():
            path = (bundle / rel).resolve()
            if not path.is_relative_to(bundle.resolve()):
                raise ValueError("Unsafe path in backup archive")
            if not path.exists() or _sha256(path) != info["sha256"]:
                raise ValueError(f"Backup checksum failed for {rel}")
        db_url = settings.database_url
        backend = make_url(db_url).get_backend_name()
        if backend != manifest["database_backend"]:
            raise ValueError(f"Backup database backend {manifest['database_backend']} does not match configured {backend}")
        db_backup = bundle / manifest["database_file"]
        if backend == "sqlite":
            target = _sqlite_path(db_url)
            if target.exists() and not force:
                raise FileExistsError(f"Target database exists: {target}. Pass --force to replace it.")
            target.parent.mkdir(parents=True, exist_ok=True)
            src = sqlite3.connect(str(db_backup))
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        else:
            if not shutil.which("pg_restore"):
                raise RuntimeError("pg_restore is required for PostgreSQL restores")
            if not force:
                raise FileExistsError("PostgreSQL restore replaces objects. Pass --force after testing on a staging database.")
            subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", "--dbname", db_url, str(db_backup)], check=True, timeout=600)
        restored_models = 0
        if restore_models:
            source_models = bundle / "models" / "versions"
            if source_models.exists():
                target_versions = settings.model_dir / "versions"
                target_versions.mkdir(parents=True, exist_ok=True)
                for src_dir in source_models.iterdir():
                    if src_dir.is_dir():
                        dest = target_versions / src_dir.name
                        for file in src_dir.rglob("*"):
                            if file.is_file():
                                rel = file.relative_to(src_dir)
                                target_file = dest / rel
                                target_file.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(file, target_file)
                        restored_models += 1
        return {
            "restored": True, "database_backend": backend, "files_verified": len(manifest.get("files", {})),
            "models_restored": restored_models, "app_version": manifest.get("app_version"),
            "created_at": manifest.get("created_at"),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
