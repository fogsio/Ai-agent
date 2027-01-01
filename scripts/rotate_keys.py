"""Re-encrypt all application-encrypted fields with the current DATA_ENCRYPTION_KEY.

Procedure:
  1. Generate a new key: python scripts/generate_key.py
  2. Set DATA_ENCRYPTION_KEY_PREVIOUS=<old key> and DATA_ENCRYPTION_KEY=<new key> in the environment/.env
  3. Stop app traffic, run: python scripts/rotate_keys.py
  4. Remove DATA_ENCRYPTION_KEY_PREVIOUS and restart the backend/worker.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.crypto import get_crypto
from backend.db import SessionLocal, init_db
from backend.models import (
    Conversation,
    DatasetExample,
    Feedback,
    KnowledgeRecord,
    LearningRecord,
    Memory,
    MemoryVersion,
    Message,
    ToolCall,
    Task,
    TaskEvent,
)

FIELDS = [
    (Conversation, ["title_enc"]),
    (Message, ["content_enc"]),
    (Feedback, ["correction_enc"]),
    (LearningRecord, ["input_enc", "original_response_enc", "correction_enc", "expected_output_enc"]),
    (Memory, ["content_enc"]),
    (MemoryVersion, ["content_enc"]),
    (KnowledgeRecord, ["content_enc"]),
    (DatasetExample, ["input_enc", "output_enc"]),
    (Task, ["goal_enc", "result_enc"]),
    (ToolCall, ["arguments_enc", "result_enc"]),
]


def main() -> None:
    crypto = get_crypto()
    if not crypto._keys[1:]:
        raise SystemExit("Set DATA_ENCRYPTION_KEY_PREVIOUS to the old key before rotating.")
    init_db()
    db = SessionLocal()
    total = 0
    try:
        for model, fields in FIELDS:
            for row in db.query(model).yield_per(200):
                for field in fields:
                    value = getattr(row, field)
                    if value is None:
                        continue
                    plaintext = crypto.decrypt(value)
                    setattr(row, field, crypto.encrypt(plaintext))
                    total += 1
            db.flush()
        db.commit()
        print(f"Re-encrypted {total} fields with the current DATA_ENCRYPTION_KEY.")
        print("Remove DATA_ENCRYPTION_KEY_PREVIOUS after verification and restart services.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
