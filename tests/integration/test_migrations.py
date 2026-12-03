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
