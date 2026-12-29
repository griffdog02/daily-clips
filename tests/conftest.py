from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import db as dbmod
from app.settings import REPO_ROOT, Config, get_config

FIXTURES = REPO_ROOT / "fixtures"
RUN_DATE = date(2026, 12, 1)


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Config]:
    """Isolated config: example YAML, all runtime paths in tmp_path, fresh migrated SQLite DB."""
    monkeypatch.setenv("DAILYCLIPS_CONFIG_FILE", "config/config.example.yaml")
    monkeypatch.setenv("DAILYCLIPS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DAILYCLIPS_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("DAILYCLIPS_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("DAILYCLIPS_DATABASE_URL", raising=False)
    get_config.cache_clear()
    dbmod.dispose_engines()
    config = get_config()
    config.file.app.browser_profile_dir = tmp_path / "browser-profile"  # never the real signed-in profile
    config.file.collection.browser_fallback = False  # never launch a real browser from tests
    dbmod.run_migrations()
    yield config
    dbmod.dispose_engines()
    get_config.cache_clear()


@pytest.fixture
def session(cfg: Config) -> Iterator[Session]:
    with dbmod.session_factory()() as s:
        yield s


@pytest.fixture
def client(cfg: Config) -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
