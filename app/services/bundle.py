"""The custom RSS bundle: our own stand-in for RSS.app.

Discovery upserts items into ``feed_items``; ``write_bundle`` renders them as a standard RSS 2.0
file. Editions are then built by *parsing that RSS file* with the same ingest code an RSS.app
bundle would use, so switching to RSS.app later changes only where the feed comes from.
"""

from __future__ import annotations

from datetime import UTC, timedelta
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import FeedItem, Source, utcnow
from app.services.discovery import DiscoveredItem


def upsert_items(session: Session, source: Source, items: list[DiscoveredItem]) -> int:
    """Returns how many were new to the bundle store."""
    now = utcnow()
    new = 0
    for it in items:
        row = session.scalar(select(FeedItem).where(FeedItem.canonical_url == it.canonical_url))
        if row is None:
            row = FeedItem(canonical_url=it.canonical_url, source=source, link=it.link, title=it.title,
                           discovered_via=it.via, first_seen_at=now)
            session.add(row)
            new += 1
        else:
            if it.via == "rss" or row.discovered_via == "listing":
                row.title = it.title or row.title
        row.last_seen_at = now
        row.summary = it.summary or row.summary
        row.author = it.author or row.author
        row.published_at = it.published_at or row.published_at
    session.flush()
    return new


def known_dates(session: Session, canonical_urls: list[str]) -> dict[str, FeedItem]:
    if not canonical_urls:
        return {}
    rows = session.scalars(select(FeedItem).where(FeedItem.canonical_url.in_(canonical_urls)))
    return {r.canonical_url: r for r in rows}


def _rfc822(dt) -> str:
    return format_datetime(dt.replace(tzinfo=UTC), usegmt=True)


def render_bundle(session: Session, window_days: int, title: str = "Daily Clips custom bundle") -> str:
    cutoff = utcnow() - timedelta(days=window_days)
    rows = session.scalars(
        select(FeedItem)
        .where(or_(FeedItem.published_at >= cutoff, FeedItem.published_at.is_(None) & (FeedItem.last_seen_at >= cutoff)))
        .order_by(FeedItem.published_at.desc().nulls_last())
    ).all()
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">',
        "<channel>",
        f"<title>{escape(title)}</title>",
        "<link>http://127.0.0.1/feeds/bundle.xml</link>",
        "<description>Seahawks coverage discovered from the approved source list.</description>",
        f"<lastBuildDate>{_rfc822(utcnow())}</lastBuildDate>",
    ]
    for r in rows:
        out.append("<item>")
        out.append(f"<title>{escape(r.title)}</title>")
        out.append(f"<link>{escape(r.link)}</link>")
        out.append(f'<guid isPermaLink="false">{escape(r.canonical_url)}</guid>')
        if r.published_at:
            out.append(f"<pubDate>{_rfc822(r.published_at)}</pubDate>")
        if r.author:
            out.append(f"<dc:creator>{escape(r.author)}</dc:creator>")
        if r.summary:
            out.append(f"<description>{escape(r.summary[:1000])}</description>")
        if r.source:
            out.append(f"<source url={quoteattr(r.source.homepage_url or '')}>{escape(r.source.name)}</source>")
        out.append("</item>")
    out += ["</channel>", "</rss>"]
    return "\n".join(out) + "\n"


def write_bundle(session: Session, path: Path, window_days: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_bundle(session, window_days), encoding="utf-8")
    return path
