"""Securely create the first administrator or promote an existing account.

Usage:
  python scripts/create_admin.py --email admin@example.com
  python scripts/create_admin.py --email admin@example.com --password-env ADMIN_PASSWORD
No default password is built in. If no password source is given, a strong random one is generated and printed once.
"""
from __future__ import annotations

import argparse
import os
import secrets
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.activity.service import log_auth_event
from backend.auth.service import AuthError, create_user, find_user_by_email, validate_password
from backend.core.security import hash_password
from backend.db import SessionLocal
from backend.main import bootstrap_database
from backend.models import AuditLog, User


def strong_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#%+-_"
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.islower() for c in value) and any(c.isupper() for c in value) and any(c.isdigit() for c in value):
            return value


def ensure_admin(email: str, password: str | None, name: str, *, promote_existing: bool = False) -> tuple[User, str | None]:
    bootstrap_database()
    db = SessionLocal()
    try:
        user = find_user_by_email(db, email)
        generated = None
        if user:
            if user.role != "admin":
                if not promote_existing:
                    raise SystemExit("An account with this email exists but is not an administrator. Pass --promote-existing to promote it.")
                user.role = "admin"
                user.email_verified = True
                db.add(AuditLog(actor_id=None, action="admin.bootstrap_promote", target_type="user", target_id=user.id, details={"email": user.email}))
                db.commit()
            return user, None
        if not password:
            password = strong_password()
            generated = password
        validate_password(password)
        user = create_user(db, email, password, name or "Administrator", role="admin", verified=True)
        log_auth_event(db, "account_created", user_id=user.id, method="password", details={"role": "admin", "bootstrap": True})
        db.add(AuditLog(actor_id=None, action="admin.bootstrap_created", target_type="user", target_id=user.id, details={"email": user.email}))
        db.commit()
        return user, generated
    except AuthError as exc:
        raise SystemExit(exc.message)
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", default=None, help="Avoid on shared machines; prefer --password-env")
    parser.add_argument("--password-env", default=None, help="Name of an environment variable holding the password")
    parser.add_argument("--name", default="Administrator")
    parser.add_argument("--promote-existing", action="store_true")
    args = parser.parse_args()
    password = args.password or (os.getenv(args.password_env) if args.password_env else None)
    user, generated = ensure_admin(args.email, password, args.name, promote_existing=args.promote_existing)
    print(f"Administrator ready: {user.email} ({user.id})")
    if generated:
        print("Generated initial administrator password (save it now, it will not be shown again):")
        print(generated)


if __name__ == "__main__":
    main()
