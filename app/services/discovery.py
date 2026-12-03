"""Per-source discovery: native RSS feeds and section ('listing') pages -> candidate items."""

from __future__ import annotations

import html as htmlmod
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urljoin

import feedparser
from lxml import html as lxml_html

from app.services.fetch import Fetcher
from app.services.normalize import canonicalize_url
from app.services.sources import ListingPage, SourceEntry

AGO_PREFIX = re.compile(r"^\s*(\d+\s*(minutes?|mins?|hours?|hrs?|days?|weeks?|months?)\s+ago|just now|yesterday)\s*",
                        re.IGNORECASE)


@dataclass
class DiscoveredItem:
    title: str
    link: str
    canonical_url: str
    via: str  # rss | listing
    summary: str | None = None
    author: str | None = None
    published_at: datetime | None = None


@dataclass
class SourceResult:
    key: str
    items: list[DiscoveredItem] = field(default_factory=list)
    seen: int = 0
    errors: list[str] = field(default_factory=list)
    blocked_urls: list[tuple[str, str]] = field(default_factory=list)  # (kind, url) for browser retry
    successes: int = 0
    duration_ms: int = 0

    @property
    def status(self) -> str:
        if self.successes == 0:
            return "blocked" if self.blocked_urls else "failed"
        return "ok"


def _text(value: str | None) -> str | None:
    if not value:
        return None
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", htmlmod.unescape(value)).strip()
    return value or None


def parse_feed_bytes(content: bytes) -> list[DiscoveredItem]:
    parsed = feedparser.parse(content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"not a valid feed ({type(parsed.get('bozo_exception')).__name__})")
    out = []
    for e in parsed.entries:
        link, title = e.get("link"), _text(e.get("title"))
        if not link or not title:
            continue
        ts = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime(*ts[:6], tzinfo=UTC).replace(tzinfo=None) if ts else None
        out.append(DiscoveredItem(title=title, link=link, canonical_url=canonicalize_url(link), via="rss",
                                  summary=_text(e.get("summary")), author=_text(e.get("author")),
                                  published_at=published))
    return out


def clean_anchor_title(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return AGO_PREFIX.sub("", text).strip()


def parse_listing(html_text: str, base_url: str, page: ListingPage) -> list[DiscoveredItem]:
    doc = lxml_html.fromstring(html_text)
    pattern = re.compile(page.link_pattern)
    found: dict[str, DiscoveredItem] = {}
    for a in doc.iter("a"):
        href = a.get("href")
        if not href:
            continue
        url = urljoin(base_url, href).split("#")[0]
        if not pattern.search(url):
            continue
        title = clean_anchor_title(a.text_content())
        canonical = canonicalize_url(url)
        prev = found.get(canonical)
        if len(title) < 15:  # icon/image links: keep only if nothing better turns up
            if prev is None:
                found[canonical] = DiscoveredItem(title=title, link=url, canonical_url=canonical, via="listing")
            continue
        if prev is None or len(prev.title) < 15:
            found[canonical] = DiscoveredItem(title=title, link=url, canonical_url=canonical, via="listing")
    return [i for i in found.values() if len(i.title) >= 15 or i.title == ""] or list(found.values())


def keyword_match(item: DiscoveredItem, keywords: list[str]) -> bool:
    if not keywords:
        return True
    hay = " ".join(filter(None, [item.title, item.summary, item.canonical_url])).lower()
    return any(k.lower() in hay for k in keywords)


def discover_source(entry: SourceEntry, fetcher: Fetcher, max_items: int) -> SourceResult:
    start = time.monotonic()
    res = SourceResult(key=entry.key)
    collected: list[DiscoveredItem] = []
    if not entry.feeds and not entry.listing_pages:
        res.errors.append("No feeds or section pages configured for this source (check config/sources.yaml)")
    for url in entry.feeds:
        r = fetcher.get(url)
        if not r.ok:
            res.errors.append(f"Feed {url}: {r.error}")
            if r.blocked:
                res.blocked_urls.append(("feed", url))
            continue
        try:
            items = parse_feed_bytes(r.content)
        except ValueError as exc:
            res.errors.append(f"Feed {url}: {exc}")
            continue
        res.successes += 1
        collected += items
    for page in entry.listing_pages:
        r = fetcher.get(page.url)
        if not r.ok:
            res.errors.append(f"Page {page.url}: {r.error}")
            if r.blocked:
                res.blocked_urls.append(("listing", page.url))
            continue
        res.successes += 1
        collected += parse_listing(r.text, r.final_url or page.url, page)
    finish(res, entry, collected, max_items)
    res.duration_ms = int((time.monotonic() - start) * 1000)
    return res


def finish(res: SourceResult, entry: SourceEntry, collected: list[DiscoveredItem], max_items: int) -> None:
    """De-duplicate (feed metadata beats listing), keyword-filter, and cap."""
    res.seen += len(collected)
    merged: dict[str, DiscoveredItem] = {i.canonical_url: i for i in res.items}
    for item in collected:
        prev = merged.get(item.canonical_url)
        if prev is None or (prev.via == "listing" and item.via == "rss"):
            merged[item.canonical_url] = item
    kept = [i for i in merged.values() if keyword_match(i, entry.require_keywords)]
    kept.sort(key=lambda i: i.published_at or datetime.max, reverse=True)
    res.items = kept[:max_items]
