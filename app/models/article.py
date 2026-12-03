from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow

if TYPE_CHECKING:
    from app.models.edition import Edition
    from app.models.source import Source


class Article(Base):
    """A feed item within an edition. Excluded items are kept (with a reason) so nothing is lost silently."""

    __tablename__ = "articles"
    __table_args__ = (UniqueConstraint("edition_id", "canonical_url", name="uq_article_edition_url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("editions.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)

    feed_url: Mapped[str] = mapped_column(String(1000))
    resolved_url: Mapped[str | None] = mapped_column(String(1000))
    canonical_url: Mapped[str] = mapped_column(String(1000), index=True)

    title: Mapped[str] = mapped_column(String(500))
    subtitle: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(300))
    outlet: Mapped[str] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    body_text: Mapped[str | None] = mapped_column(Text)
    body_hash: Mapped[str | None] = mapped_column(String(64))
    word_count: Mapped[int] = mapped_column(Integer, default=0)

    retrieval_status: Mapped[str] = mapped_column(String(20), default="pending")
    retrieval_error: Mapped[str | None] = mapped_column(Text)
    extraction_status: Mapped[str] = mapped_column(String(20), default="pending")
    ai_status: Mapped[str] = mapped_column(String(20), default="pending")

    included: Mapped[bool] = mapped_column(Boolean, default=True)
    # pending = PR hasn't decided yet; reviewed = PR decided; auto = filtered out by a rule
    review_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    fetch_method: Mapped[str | None] = mapped_column(String(20))
    exclusion_reason: Mapped[str | None] = mapped_column(Text)
    include_overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)

    summary_bullets: Mapped[list[str]] = mapped_column(JSON, default=list)
    relevance_reason: Mapped[str | None] = mapped_column(Text)
    excerpt_candidates: Mapped[list[str]] = mapped_column(JSON, default=list)
    summary_edited_at: Mapped[datetime | None] = mapped_column(DateTime)
    # What the AI originally drafted, kept so we can measure how often PR rewrites it.
    ai_draft_bullets: Mapped[list[str]] = mapped_column(JSON, default=list)
    ai_model: Mapped[str | None] = mapped_column(String(100))
    ai_duration_ms: Mapped[int | None] = mapped_column(Integer)
    # Every model's draft for side-by-side comparison: {model: {bullets, ms, relevant, reason, at}}
    ai_drafts: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    edition: Mapped[Edition] = relationship(back_populates="articles")
    source: Mapped[Source | None] = relationship()

    @property
    def card_state(self) -> str:
        """Colour state for the review UI."""
        if self.review_status == "pending":
            return "pending"
        if self.review_status == "auto":
            return "filtered"
        return "included" if self.included else "excluded"

    @property
    def has_body(self) -> bool:
        return bool(self.body_text) and self.retrieval_status == "succeeded"
