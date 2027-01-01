"""Create an authenticated-encryption backup of the database and approved model checkpoints.

Usage:
  BACKUP_PASSPHRASE='long passphrase' python scripts/backup.py --output backups/backup.enc.json
  python scripts/backup.py --no-models
Environment: uses DATABASE_URL, DATA_DIR and DATA_ENCRYPTION_KEY from .env/environment.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.backup_lib import create_backup


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=None)
    parser.add_argument("--passphrase-env", default="BACKUP_PASSPHRASE")
    parser.add_argument("--no-models", action="store_true")
    args = parser.parse_args()
    passphrase = os.getenv(args.passphrase_env)
    result = create_backup(args.output, passphrase, include_models=not args.no_models)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
