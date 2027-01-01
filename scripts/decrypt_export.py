"""Decrypt a user data export or an app-key backup.

Usage:
  python scripts/decrypt_export.py --input data/exports/export-....enc.json --output export.json --passphrase-env EXPORT_PASSPHRASE
  python scripts/decrypt_export.py --input backup.enc.json --output backup.tar.gz --use-app-key
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.crypto import decrypt_with_passphrase, get_crypto


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--passphrase-env", default="EXPORT_PASSPHRASE")
    parser.add_argument("--use-app-key", action="store_true")
    args = parser.parse_args()
    package = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.use_app_key or package.get("kdf") == "app-key":
        raw = get_crypto().decrypt_bytes(base64.b64decode(package["ciphertext"]), context="export")
    else:
        passphrase = os.getenv(args.passphrase_env)
        if not passphrase:
            raise SystemExit(f"Set {args.passphrase_env} or use --use-app-key")
        raw = decrypt_with_passphrase(package, passphrase)
    Path(args.output).write_bytes(raw)
    try:
        Path(args.output).chmod(0o600)
    except OSError:
        pass
    print(f"Decrypted {len(raw)} bytes to {args.output}")


if __name__ == "__main__":
    main()
