"""Archive-and-reset of the app's data, for running fresh demos (or starting over).

Nothing is destroyed: the database is first copied to ``<data_dir>/archive/`` with a timestamp.
Configuration, the publisher sign-in (Edge profile), and generated files in the output folder are
not touched. The next collection looks back a chosen number of hours, so a fresh demo has a full
list of articles to review.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Article, Artifact, Edition, EditionTheme, FeedItem, Source, SourceCheck
from app.services import runner
from app.services.editions import set_lookback_override
from app.settings import Config

log = logging.getLogger(__name__)
LOOKBACK_CHOICES = (24, 48, 72, 168)


class ResetRefused(RuntimeError):
    pass


@dataclass
class ResetResult:
    archive_path: Path
    editions: int
    articles: int
    lookback_hours: int


def data_counts(session: Session) -> tuple[int, int]:
    return (session.scalar(select(func.count()).select_from(Edition)) or 0,
            session.scalar(select(func.count()).select_from(Article)) or 0)


def _sqlite_path(cfg: Config) -> Path:
    url = cfg.database_url
    if not url.startswith("sqlite:///") or ":memory:" in url:
        raise ResetRefused("Reset only supports the local SQLite database")
    return Path(url.removeprefix("sqlite:///"))


def archive_and_reset(session: Session, cfg: Config, lookback_hours: int = 48) -> ResetResult:
    if runner.is_running():
        raise ResetRefused("A collection or drafting job is running. Try again when it finishes.")
    if lookback_hours not in LOOKBACK_CHOICES:
        raise ResetRefused(f"Look-back must be one of {', '.join(map(str, LOOKBACK_CHOICES))} hours")

    db_path = _sqlite_path(cfg)
    editions, articles = data_counts(session)
    archive_dir = cfg.data_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive = archive_dir / f"dailyclips-{datetime.now():%Y%m%d-%H%M%S}.db"
    session.commit()  # release locks before copying
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(archive)
    try:
        src.backup(dst)  # consistent copy even in WAL mode
    finally:
        dst.close()
        src.close()

    # Empty every table (children first). Schema and migrations stay as they are.
    for model in (Artifact, EditionTheme, SourceCheck, Article, FeedItem, Edition, Source):
        session.execute(delete(model))
    session.commit()
    (cfg.data_dir / "bundle.xml").unlink(missing_ok=True)
    set_lookback_override(cfg, lookback_hours)
    log.info("data_reset archive=%s editions=%s articles=%s lookback=%sh", archive, editions, articles, lookback_hours)
    return ResetResult(archive, editions, articles, lookback_hours)
