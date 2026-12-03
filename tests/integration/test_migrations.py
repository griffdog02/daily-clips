from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.db import get_engine
from app.models import Base


def test_migrations_create_all_tables(cfg):
    names = set(inspect(get_engine()).get_table_names())
    assert {"sources", "editions", "articles", "edition_themes", "artifacts", "alembic_version"} <= names
    assert (cfg.data_dir / "dailyclips.db").exists()


def test_models_match_migrations(cfg):
    with get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"Models drifted from migrations; run alembic revision --autogenerate: {diff}"


def test_database_from_a_newer_version_is_left_alone(cfg):
    """Switching git branches: the DB may be at a revision this code doesn't know. Don't crash."""
    from sqlalchemy import text

    from app.db import database_revision, get_engine, run_migrations

    with get_engine().begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    run_migrations()  # must not raise
    assert database_revision() == "9999"
