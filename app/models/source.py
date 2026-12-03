from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Source(Base):
    """An approved outlet. Rows are synced from the sources YAML on every collection run."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    homepage_url: Mapped[str | None] = mapped_column(String(500))
    canonical_domains: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    requires_auth: Mapped[bool] = mapped_column(Boolean, default=False)
    republisher_hint: Mapped[bool] = mapped_column(Boolean, default=False)
    excluded_title_patterns: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    retrieval: Mapped[str] = mapped_column(String(20), default="http")
    last_status: Mapped[str | None] = mapped_column(String(20))
