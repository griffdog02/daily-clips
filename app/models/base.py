from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite does not store offsets; everything in the DB is UTC)."""
    return datetime.now(UTC).replace(tzinfo=None)
