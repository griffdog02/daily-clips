"""Version 1 Daily Clips handoff file: reviewed edition -> validated JSON for the artifact."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app import __version__
from app.models import Article, ArtifactType, Edition, EditionStatus, utcnow
from app.services.artifacts import edition_dir, write_text_artifact
from app.services.editions import mark_edited, ordered_included, refresh_status
from app.settings import Config

log = logging.getLogger(__name__)

FORMAT = "daily-clips-handoff"
VERSION = 1
TEXT_BYTE_LIMIT = 200_000


class _HandoffModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HandoffEdition(_HandoffModel):
    date: str
    coverageStart: str | None
    coverageEnd: str | None
    collectedAt: str | None
    collectionMode: str

    @field_validator("date")
    @classmethod
    def _pacific_date(cls, v: str) -> str:
        date.fromisoformat(v)
        return v

    @field_validator("coverageStart", "coverageEnd", "collectedAt")
    @classmethod
    def _utc_z(cls, v: str | None) -> str | None:
        return _require_z(v)


class HandoffSource(_HandoffModel):
    key: str
    name: str
    priority: int
    status: Literal["ok", "no_new", "failed", "blocked"]
    seen: int
    matched: int
    new: int
    detail: str | None


class HandoffArticle(_HandoffModel):
    canonicalUrl: str
    url: str
    title: str
    outlet: str
    sourceKey: str | None
    author: str | None
    publishedAt: str | None
    decision: Literal["included", "excluded", "filtered"]
    reason: str | None
    overridden: bool
    position: int | None
    text: str | None
    wordCount: int | None
    textError: str | None
    warnings: list[str] = Field(default_factory=list)

    @field_validator("publishedAt")
    @classmethod
    def _utc_z(cls, v: str | None) -> str | None:
        return _require_z(v)

    @model_validator(mode="after")
    def _decision_rules(self) -> HandoffArticle:
        if self.decision == "included":
            if self.position is None or self.position < 1:
                raise ValueError("included articles need a position starting at 1")
            if self.text is None and not self.textError:
                raise ValueError("included articles without text must record textError")
            if self.text is not None and self.textError:
                raise ValueError("included articles with text must not set textError")
        else:
            if self.position is not None:
                raise ValueError("excluded and filtered articles have a null position")
            if self.text is not None:
                raise ValueError("excluded and filtered articles carry no text")
            if not self.reason:
                raise ValueError("excluded and filtered articles need a reason")
        return self


class HandoffDocument(_HandoffModel):
    format: Literal["daily-clips-handoff"]
    version: Literal[1]
    exportedAt: str
    appVersion: str
    edition: HandoffEdition
    sources: list[HandoffSource]
    articles: list[HandoffArticle]

    @field_validator("exportedAt")
    @classmethod
    def _utc_z(cls, v: str) -> str:
        checked = _require_z(v)
        assert checked is not None
        return checked


@dataclass
class ExportResult:
    ok: bool
    path: Path | None = None
    document: HandoffDocument | None = None
    errors: list[str] = field(default_factory=list)
    oversized: list[str] = field(default_factory=list)


def _require_z(value: str | None) -> str | None:
    if value is None:
        return None
    datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    if not value.endswith("Z"):
        raise ValueError("timestamps must end with Z")
    return value


def utc_z(dt: datetime | None) -> str | None:
    """Write a DB timestamp (naive UTC) as an ISO-8601 UTC string ending in Z."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        aware = dt.replace(tzinfo=UTC)
    else:
        aware = dt.astimezone(UTC)
    return aware.strftime("%Y-%m-%dT%H:%M:%SZ")


def handoff_filename(run_date: date) -> str:
    return f"Daily Clips Handoff - {run_date.isoformat()}.json"


def reviewed_included(edition: Edition) -> list[Article]:
    """Included articles PR has actually decided, in the same order as ordered_included."""
    decided = {a.id for a in edition.articles if a.included and a.review_status == "reviewed"}
    return [a for a in ordered_included(edition) if a.id in decided]


def pending_articles(edition: Edition) -> list[Article]:
    return [a for a in edition.articles if a.review_status == "pending"]


def export_blockers(edition: Edition) -> list[str]:
    errors: list[str] = []
    pending = pending_articles(edition)
    if pending:
        errors.append(f"{len(pending)} article(s) still need a decision")
    if not reviewed_included(edition):
        errors.append("At least one article must be included")
    return errors


def oversized_included(edition: Edition) -> list[Article]:
    out = []
    for a in reviewed_included(edition):
        if a.body_text and len(a.body_text.encode("utf-8")) > TEXT_BYTE_LIMIT:
            out.append(a)
    return out


def _decision(article: Article) -> Literal["included", "excluded", "filtered"]:
    if article.review_status == "auto" and not article.included:
        return "filtered"
    if article.included and article.review_status == "reviewed":
        return "included"
    return "excluded"


def _article_payload(article: Article, position: int | None) -> dict:
    decision = _decision(article)
    included = decision == "included"
    text = None
    text_error = None
    word_count = None
    if included:
        if article.has_body:
            text = article.body_text
            word_count = article.word_count
        else:
            text_error = article.retrieval_error or "Article text is missing"
            word_count = article.word_count or 0
    reason = None if included else (article.exclusion_reason or "Excluded by reviewer")
    return {
        "canonicalUrl": article.canonical_url,
        "url": article.resolved_url or article.feed_url,
        "title": article.title,
        "outlet": article.outlet,
        "sourceKey": article.source.key if article.source else None,
        "author": article.author or None,
        "publishedAt": utc_z(article.published_at),
        "decision": decision,
        "reason": reason,
        "overridden": bool(article.include_overridden),
        "position": position,
        "text": text,
        "wordCount": word_count,
        "textError": text_error,
        "warnings": list(article.warnings or []),
    }


def build_document(edition: Edition, *, exported_at: datetime | None = None) -> HandoffDocument:
    included = reviewed_included(edition)
    positions = {a.id: i for i, a in enumerate(included, start=1)}
    included_ids = set(positions)
    rest = [a for a in edition.articles if a.id not in included_ids]
    rest.sort(key=lambda a: (a.position, a.id))
    articles = [_article_payload(a, positions[a.id]) for a in included]
    articles.extend(_article_payload(a, None) for a in rest)

    sources = []
    for check in sorted(edition.source_checks, key=lambda c: (c.source.priority, c.source.key)):
        sources.append({
            "key": check.source.key,
            "name": check.source.name,
            "priority": check.source.priority,
            "status": check.status,
            "seen": check.items_seen,
            "matched": check.items_matched,
            "new": check.items_in_window,
            "detail": check.detail,
        })

    payload = {
        "format": FORMAT,
        "version": VERSION,
        "exportedAt": utc_z(exported_at or utcnow()),
        "appVersion": __version__,
        "edition": {
            "date": edition.run_date.isoformat(),
            "coverageStart": utc_z(edition.coverage_start),
            "coverageEnd": utc_z(edition.coverage_end),
            "collectedAt": utc_z(edition.collected_at),
            "collectionMode": edition.collection_mode,
        },
        "sources": sources,
        "articles": articles,
    }
    return HandoffDocument.model_validate(payload)


def dumps(document: HandoffDocument) -> str:
    return json.dumps(document.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def export_handoff(session: Session, cfg: Config, edition: Edition) -> ExportResult:
    """Validate, write, and record the handoff file. Re-exporting replaces the previous file."""
    blockers = export_blockers(edition)
    if blockers:
        return ExportResult(ok=False, errors=blockers)
    try:
        document = build_document(edition)
    except Exception as exc:  # noqa: BLE001 - surface validation problems to the caller
        log.exception("handoff_validation_failed edition=%s", edition.id)
        return ExportResult(ok=False, errors=[f"Handoff file failed validation: {exc}"])

    path = edition_dir(cfg, edition) / handoff_filename(edition.run_date)
    write_text_artifact(session, edition, ArtifactType.HANDOFF, path, dumps(document))
    edition.generated_at = utcnow()
    edition.generated_version = edition.edit_version or 0
    edition.status = EditionStatus.EXPORTED
    edition.status_detail = None
    session.commit()
    oversized = [a.title for a in oversized_included(edition)]
    log.info("handoff_exported edition=%s path=%s articles=%s", edition.id, path, len(document.articles))
    return ExportResult(ok=True, path=path, document=document, oversized=oversized)


def latest_handoff_artifact(edition: Edition):
    matches = [a for a in edition.artifacts if a.type == ArtifactType.HANDOFF]
    return matches[-1] if matches else None


def mark_export_stale_if_needed(edition: Edition, *, new_articles: int) -> None:
    """A later collection that finds new stories makes the previous export out of date."""
    if new_articles and edition.generated_version is not None:
        mark_edited(edition)
        refresh_status(edition)
