"""Database engine, sessions, and migrations (SQLite via SQLAlchemy 2.x + Alembic)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.settings import REPO_ROOT, get_config

log = logging.getLogger(__name__)
_engines: dict[str, Engine] = {}


def get_engine(url: str | None = None) -> Engine:
    url = url or get_config().database_url
    engine = _engines.get(url)
    if engine is None:
        connect_args = {}
        if url.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
            if url.startswith("sqlite:///") and ":memory:" not in url:
                Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args=connect_args)
        if url.startswith("sqlite"):

            @event.listens_for(engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")  # background collector writes while pages read
                cur.execute("PRAGMA busy_timeout=10000")
                cur.close()

        _engines[url] = engine
    return engine


def dispose_engines() -> None:
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()


def session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    with session_factory()() as session:
        yield session


def alembic_config(url: str | None = None) -> AlembicConfig:
    cfg = AlembicConfig(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", (url or get_config().database_url).replace("%", "%%"))
    return cfg


def database_revision(url: str | None = None) -> str | None:
    with get_engine(url).connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def run_migrations(url: str | None = None) -> None:
    """Upgrade to this version's latest schema.

    If the database was already upgraded by a *newer* version of the app (a revision this code doesn't
    know - e.g. after switching git branches), leave it alone: our migrations only ever add columns with
    defaults, so older code runs fine on a newer schema."""
    get_engine(url)  # ensures the data directory exists
    cfg = alembic_config(url)
    cfg.attributes["skip_logging_config"] = True  # keep the app's logging handlers intact
    current = database_revision(url)
    if current:
        try:
            ScriptDirectory.from_config(cfg).get_revision(current)
        except Exception:  # noqa: BLE001 - alembic raises a few different "unknown revision" types
            log.warning("Database is at revision %s, newer than this version of the app; "
                        "skipping migrations (newer schema is backward compatible).", current)
            return
    command.upgrade(cfg, "head")
