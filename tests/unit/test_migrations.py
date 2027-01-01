"""Alembic baseline migration tests."""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[2]


def test_alembic_upgrade_downgrade_and_reupgrade(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrations.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"alembic_version", "users", "conversations", "messages", "memories", "model_versions", "jobs"} <= tables
        with engine.connect() as conn:
            assert conn.execute(text("select version_num from alembic_version")).scalar_one() == "0001_initial"

        command.downgrade(config, "base")
        tables_after_down = set(inspect(engine).get_table_names())
        assert "users" not in tables_after_down
        assert tables_after_down <= {"alembic_version"}
        with engine.connect() as conn:
            assert conn.execute(text("select version_num from alembic_version")).first() is None

        command.upgrade(config, "head")
        assert "users" in set(inspect(engine).get_table_names())
        with engine.connect() as conn:
            assert conn.execute(text("select version_num from alembic_version")).scalar_one() == "0001_initial"
    finally:
        engine.dispose()
