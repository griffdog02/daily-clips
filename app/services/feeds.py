"""RSS parsing. Milestone 1 reads a local fixture file; Milestone 2 fetches the RSS.app bundle."""

from __future__ import annotations

import calendar
import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import feedparser


class FeedError(RuntimeError):
    """The feed could not be read. Must surface as a failure, never as 'no articles'."""


@dataclass
class FeedItem:
    title: str
    link: str
    author: str | None
    summary: str | None
    published_at: datetime | None  # naive UTC
    feed_source: str | None


def _strip_html(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text or None


def parse_feed(path: Path) -> list[FeedItem]:
    if not path.exists():
        raise FeedError(f"Feed file not found: {path}")
    parsed = feedparser.parse(path.read_bytes())
    if parsed.bozo and not parsed.entries:
        raise FeedError(f"Feed could not be parsed: {parsed.get('bozo_exception')}")

    items: list[FeedItem] = []
    for entry in parsed.entries:
        link = entry.get("link")
        title = _strip_html(entry.get("title"))
        if not link or not title:
            continue
        published = None
        if entry.get("published_parsed"):
            ts = calendar.timegm(entry.published_parsed)  # feedparser normalizes to UTC
            published = datetime.fromtimestamp(ts, UTC).replace(tzinfo=None)
        source = entry.get("source", {}).get("title") if entry.get("source") else None
        items.append(
            FeedItem(
                title=title,
                link=link,
                author=_strip_html(entry.get("author")),
                summary=_strip_html(entry.get("summary")),
                published_at=published,
                feed_source=source,
            )
        )
    return items
