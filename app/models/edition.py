from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow

if TYPE_CHECKING:
    from app.models.article import Article
    from app.models.artifact import Artifact
    from app.models.feed import SourceCheck


class EditionStatus(StrEnum):
    CREATED = "created"
    COLLECTING = "collecting"
    NEEDS_ATTENTION = "needs_attention"
    READY_FOR_AI = "ready_for_ai"
    READY_FOR_REVIEW = "ready_for_review"
    GENERATED = "generated"
    EXPORTED = "exported"
    COMPLETE = "complete"
    FAILED = "failed"


class Edition(Base):
    __tablename__ = "editions"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[date] = mapped_column(Date, unique=True, index=True)
    collection_mode: Mapped[str] = mapped_column(String(20), default="fixture")
    coverage_start: Mapped[datetime | None] = mapped_column(DateTime)
    coverage_end: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(30), default=EditionStatus.CREATED)
    status_detail: Mapped[str | None] = mapped_column(Text)
    progress_done: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_edited_at: Mapped[datetime | None] = mapped_column(DateTime)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviewed_by: Mapped[str | None] = mapped_column(String(100))
    discovered_count: Mapped[int] = mapped_column(Integer, default=0)
    included_count: Mapped[int] = mapped_column(Integer, default=0)
    excluded_count: Mapped[int] = mapped_column(Integer, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, default=0)
    ai_errors: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Monotonic counters (not timestamps) so staleness is exact even within one clock tick.
    edit_version: Mapped[int] = mapped_column(Integer, default=0)
    generated_version: Mapped[int | None] = mapped_column(Integer)

    articles: Mapped[list[Article]] = relationship(
        back_populates="edition", cascade="all, delete-orphan", order_by="Article.position"
    )
    themes: Mapped[list[EditionTheme]] = relationship(
        back_populates="edition", cascade="all, delete-orphan", order_by="EditionTheme.position"
    )
    artifacts: Mapped[list[Artifact]] = relationship(
        back_populates="edition", cascade="all, delete-orphan", order_by="Artifact.id"
    )
    source_checks: Mapped[list[SourceCheck]] = relationship(
        cascade="all, delete-orphan", order_by="SourceCheck.id"
    )

    @property
    def outputs_stale(self) -> bool:
        return self.generated_version is not None and (self.edit_version or 0) > self.generated_version


class EditionTheme(Base):
    __tablename__ = "edition_themes"

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("editions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    theme: Mapped[str] = mapped_column(String(200))
    bullets: Mapped[list[str]] = mapped_column(JSON, default=list)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)

    edition: Mapped[Edition] = relationship(back_populates="themes")
