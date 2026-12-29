"""Article retrieval.

* ``FixtureRetriever``: local files (tests/demo, no network).
* ``LiveRetriever``: plain HTTP + trafilatura extraction. When a publisher blocks us or serves a
  login/paywall/JS wall, the result is flagged ``needs_browser`` so the collector can retry it in
  the signed-in Edge profile (one thread), or explain exactly why it failed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

import yaml

from app.services import cleanup
from app.services.browser import BrowserPage
from app.services.extract import Extracted, extract_article, feed_article_body
from app.services.fetch import Fetcher
from app.services.normalize import canonicalize_url



@dataclass
class RetrievalResult:
    status: Literal["succeeded", "failed"]
    body: str | None = None
    raw_text: str | None = None  # pre-cleanup text, used for login/paywall detection
    resolved_url: str | None = None
    page_title: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    method: str = "http"
    error: str | None = None
    needs_browser: bool = False


class Retriever(Protocol):
    def fetch(self, url: str, retrieval: str = "http") -> RetrievalResult: ...


class FixtureRetriever:
    """Maps article URLs to local fixture text files via an index YAML: {url: filename}."""

    def __init__(self, index_path: Path):
        self.base_dir = index_path.parent
        raw = yaml.safe_load(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
        self.index = {canonicalize_url(u): f for u, f in (raw or {}).get("articles", {}).items()}

    def fetch(self, url: str, retrieval: str = "http") -> RetrievalResult:
        filename = self.index.get(canonicalize_url(url))
        if not filename:
            return RetrievalResult("failed", error="No fixture page for this URL", method="fixture")
        path = self.base_dir / filename
        if not path.exists():
            return RetrievalResult("failed", error=f"Fixture file missing: {filename}", method="fixture")
        raw = path.read_text(encoding="utf-8")
        page_title = None
        first, _, rest = raw.partition("\n")
        if first.startswith("Title: "):
            page_title, raw = first[7:].strip(), rest
        return RetrievalResult("succeeded", body=cleanup.clean_body(raw), raw_text=raw, resolved_url=url,
                               page_title=page_title, method="fixture")


def result_from_extracted(ex: Extracted, raw_html: str, url: str, method: str) -> RetrievalResult:
    words = cleanup.word_count(ex.body)
    gated = any(m in raw_html.lower() for m in cleanup.LOGIN_MARKERS) and words < 400
    res = RetrievalResult("succeeded" if words else "failed", body=ex.body, raw_text=ex.body, resolved_url=url,
                          page_title=ex.title, author=ex.author, published_at=ex.published_at, method=method)
    if not words:
        res.error = "No article text found on the page (it may be a video, photo, or audio page)"
        res.needs_browser = method == "http"  # the text may only appear once the page's scripts run
    if gated:
        res.needs_browser = True
        res.raw_text = (ex.body or "") + "\nalready a subscriber"  # surfaces the login warning
    return res


MIN_FEED_WORDS = 100  # anything shorter is a teaser, not the article


class LiveRetriever:
    def __init__(self, fetcher: Fetcher, cache: dict[str, tuple[Extracted, str, str, str]] | None = None):
        self.fetcher = fetcher
        self.cache = cache if cache is not None else {}
        self.feed_html: dict[str, str] = {}  # canonical URL -> article text the outlet put in its feed
        self._lock = threading.Lock()

    def fetch(self, url: str, retrieval: str = "http") -> RetrievalResult:
        key = canonicalize_url(url)
        with self._lock:
            cached = self.cache.get(key)
        if cached:
            return result_from_extracted(*cached)
        if retrieval == "browser":
            return RetrievalResult("failed", needs_browser=True,
                                   error="Publisher requires a signed-in browser")
        r = self.fetcher.get(url)
        if not r.ok:
            body = feed_article_body(self.feed_html.get(key, ""))
            if cleanup.word_count(body) >= MIN_FEED_WORDS:  # page refused, but the feed carries the story
                return RetrievalResult("succeeded", body=body, raw_text=body, resolved_url=url, method="feed")
            return RetrievalResult("failed", error=r.error, needs_browser=r.blocked)
        return self.remember(url, r.text, r.final_url or url, "http")

    def remember(self, url: str, html: str, final_url: str, method: str) -> RetrievalResult:
        """Extract a page once and keep it for the rest of the run."""
        entry = (extract_article(html, final_url), html, final_url, method)
        with self._lock:
            self.cache[canonicalize_url(url)] = entry
        return result_from_extracted(*entry)


def browser_result(page: BrowserPage, url: str) -> RetrievalResult:
    """An article page opened in Edge. A refusal page is a failure, never article text."""
    if page.error or not page.html:
        return RetrievalResult("failed", error=page.error or "The page was empty", method="browser")
    final = page.final_url or url
    res = result_from_extracted(extract_article(page.html, final), page.html, final, "browser")
    if (page.status or 200) >= 400 and cleanup.word_count(res.body or "") < 150:
        return RetrievalResult("failed", error=f"HTTP {page.status} in Edge", method="browser")
    return res
