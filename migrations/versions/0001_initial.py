"""initial schema (all baseline tables)

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-31
"""
from __future__ import annotations

from alembic import op

from backend.db import Base
import backend.models  # noqa: F401  (register mappers)

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # This is the baseline revision for the original schema. It creates every table
    # from the ORM metadata; existing databases that were created before Alembic
    # was added get an alembic_version row without losing data.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
