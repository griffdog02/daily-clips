"""Approved-source configuration: load from YAML, sync to the DB, map URLs to sources."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Source


class ListingPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    link_pattern: str


class SourceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[a-z0-9_]+$")
    name: str
    homepage_url: str | None = None
    canonical_domains: list[str] = Field(min_length=1)
    priority: int = 100
    active: bool = True
    requires_auth: bool = False
    republisher_hint: bool = False
    excluded_title_patterns: list[str] = Field(default_factory=list)
    feeds: list[str] = Field(default_factory=list)
    listing_pages: list[ListingPage] = Field(default_factory=list)
    require_keywords: list[str] = Field(default_factory=list)
    retrieval: Literal["http", "browser"] = "http"


class SourcesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SourceEntry]


def load_source_entries(path: Path) -> list[SourceEntry]:
    data = SourcesFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    keys = [s.key for s in data.sources]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Duplicate source keys in {path}")
    return data.sources


def signin_urls(entries: list[SourceEntry]) -> list[str]:
    """Only outlets that really need an account. Free outlets never ask PR to sign in."""
    return [e.homepage_url for e in entries
            if e.active and e.homepage_url and (e.requires_auth or e.retrieval == "browser")]


def sync_sources(session: Session, entries: list[SourceEntry]) -> list[Source]:
    """Upsert configured sources by key. Sources removed from config are deactivated, not deleted."""
    existing = {s.key: s for s in session.scalars(select(Source))}
    seen: set[str] = set()
    for entry in entries:
        src = existing.get(entry.key) or Source(key=entry.key)
        src.name = entry.name
        src.homepage_url = entry.homepage_url
        src.canonical_domains = [d.lower().removeprefix("www.") for d in entry.canonical_domains]
        src.priority = entry.priority
        src.active = entry.active
        src.requires_auth = entry.requires_auth
        src.republisher_hint = entry.republisher_hint
        src.excluded_title_patterns = list(entry.excluded_title_patterns)
        src.retrieval = entry.retrieval
        session.add(src)
        seen.add(entry.key)
    for key, src in existing.items():
        if key not in seen:
            src.active = False
    session.flush()
    return list(session.scalars(select(Source).order_by(Source.priority)))


def match_source(host: str, sources: list[Source]) -> Source | None:
    """Longest matching canonical domain wins (seahawkswire.usatoday.com beats usatoday.com)."""
    best: tuple[int, Source] | None = None
    for src in sources:
        for domain in src.canonical_domains:
            if host == domain or host.endswith("." + domain):
                if best is None or len(domain) > best[0]:
                    best = (len(domain), src)
    return best[1] if best else None
