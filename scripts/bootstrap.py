"""One-command local bootstrap: schema, admin, seed corpus, dataset and initial baseline model.

Usage:
  python scripts/bootstrap.py --admin-email admin@example.com
  python scripts/bootstrap.py --admin-email admin@example.com --steps 120 --skip-model
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.activity.service import log_auth_event
from backend.core.config import get_settings
from backend.db import SessionLocal
from backend.learning.model_service import bootstrap_initial_model, get_active_model, model_out
from backend.learning.service import dataset_out, prepare_dataset
from backend.main import bootstrap_database, seed_knowledge
from backend.models import AuditLog, Dataset
from scripts.create_admin import ensure_admin


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--admin-email", default=os.getenv("BOOTSTRAP_ADMIN_EMAIL", ""))
    parser.add_argument("--admin-password-env", default="BOOTSTRAP_ADMIN_PASSWORD")
    parser.add_argument("--admin-name", default="Administrator")
    parser.add_argument("--steps", type=int, default=min(120, get_settings().training_max_steps))
    parser.add_argument("--skip-model", action="store_true")
    parser.add_argument("--skip-dataset", action="store_true")
    args = parser.parse_args()
    if not args.admin_email:
        raise SystemExit("Pass --admin-email for the first administrator. No default administrator exists.")
    settings = get_settings()
    bootstrap_database()
    _, generated = ensure_admin(args.admin_email, os.getenv(args.admin_password_env), args.admin_name)
    db = SessionLocal()
    try:
        admin = db.query(__import__("backend.models", fromlist=["User"]).User).filter_by(email=args.admin_email.strip().lower()).first()
        dataset = None
        if not args.skip_dataset:
            dataset = db.query(Dataset).filter(Dataset.status == "ready").order_by(Dataset.created_at.desc()).first()
            if not dataset:
                dataset = prepare_dataset(db, name="central-learning", created_by=admin.id, include_seed=True)
                db.add(AuditLog(actor_id=admin.id, action="bootstrap.dataset_created", target_type="dataset", target_id=dataset.id, details={"version": dataset.version}))
                db.commit()
            print("Dataset:", dataset_out(dataset)["version"], "examples:", dataset.size, "train/val/test:", dataset.train_count, dataset.validation_count, dataset.test_count)
        if args.skip_model:
            print("Model training skipped (--skip-model).")
        else:
            active = get_active_model(db)
            if active:
                print("Active model already exists:", active.version)
            else:
                model = bootstrap_initial_model(db, admin.id, {"steps": args.steps})
                print("Trained and activated baseline:", model.version, "parameters:", model.param_count)
                print("Evaluation:", model.evaluation_results)
        if generated:
            creds_dir = settings.data_dir
            creds_file = creds_dir / "admin_credentials.txt"
            creds_file.write_text(f"email={admin.email}\npassword={generated}\n", encoding="utf-8")
            try:
                creds_file.chmod(0o600)
            except OSError:
                pass
            print(f"Generated administrator password saved to {creds_file} (gitignored, chmod 600).")
            print("Read that file to sign in. It will not be printed here.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
