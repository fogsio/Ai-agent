"""Verify and restore an encrypted backup.

Stop the backend and worker before an in-place restore.
Usage:
  BACKUP_PASSPHRASE='long passphrase' python scripts/restore_backup.py backups/backup.enc.json --force
  python scripts/restore_backup.py backups/backup.enc.json --use-app-key --force
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.backup_lib import restore_backup


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    parser.add_argument("--passphrase-env", default="BACKUP_PASSPHRASE")
    parser.add_argument("--use-app-key", action="store_true")
    parser.add_argument("--force", action="store_true", help="Allow replacing an existing target database")
    parser.add_argument("--skip-models", action="store_true")
    args = parser.parse_args()
    passphrase = None if args.use_app_key else os.getenv(args.passphrase_env)
    if not args.use_app_key and not passphrase:
        raise SystemExit("Set BACKUP_PASSPHRASE or pass --use-app-key")
    result = restore_backup(args.archive, passphrase, restore_models=not args.skip_models, force=args.force)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
