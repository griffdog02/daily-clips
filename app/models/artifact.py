from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow

if TYPE_CHECKING:
    from app.models.edition import Edition


class ArtifactType(StrEnum):
    DOCX = "docx"
    HTML = "html"
    TXT = "txt"
    REPORT = "report"
    AI_PROMPT = "ai_prompt"
    AI_RESPONSE = "ai_response"
    HANDOFF = "handoff"


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("editions.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(300))
    path: Mapped[str] = mapped_column(String(1000))
    checksum: Mapped[str] = mapped_column(String(64))
    generator_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    edition: Mapped[Edition] = relationship(back_populates="artifacts")
