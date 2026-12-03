"""Collection: build an edition from a feed.

All modes end in the same place: an RSS document parsed by ``feeds.parse_feed`` and handed to
``ingest_items``. That is the RSS.app contract, so the custom bundle and RSS.app are interchangeable.

    custom   sources.yaml -> discovery (feeds + section pages) -> feed_items -> bundle.xml -> ingest
    rss_app  RSS.app bundle_url -> rss_app_bundle.xml -> ingest
    fixture  fixtures/sample_feed.xml -> ingest (tests/demo, no network)
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Article, Edition, EditionStatus, Source, SourceCheck, utcnow
from app.services import cleanup
from app.services.browser import BrowserFetcher, browser_available
from app.services.bundle import known_dates, upsert_items, write_bundle
from app.services.discovery import (
    DiscoveredItem,
    SourceResult,
    discover_source,
    finish,
    parse_feed_bytes,
    parse_listing,
)
from app.services.editions import (
    CollectionResult,
    _previously_processed,
    get_or_create_edition,
    mark_edited,
    refresh_status,
)
from app.services.extract import extract_article
from app.services.feeds import FeedError, FeedItem, parse_feed
from app.services.fetch import Fetcher
from app.services.normalize import canonicalize_url, host_of, normalize_title
from app.services.relevance import deterministic_exclusion
from app.services.retrieval import (
    FixtureRetriever,
    LiveRetriever,
    RetrievalResult,
    Retriever,
    result_from_extracted,
)
from app.services.sources import SourceEntry, load_source_entries, match_source, sync_sources
from app.settings import Config

log = logging.getLogger(__name__)
Progress = Callable[[str, int, int], None]
BrowserFactory = Callable[[], BrowserFetcher]


# ---------------------------------------------------------------- helpers

def _now_local(cfg: Config) -> datetime:
    return datetime.now(cfg.tz)


def _progress_writer(session: Session, edition: Edition) -> Progress:
    def update(text: str, done: int, total: int) -> None:
        edition.status_detail = text
        edition.progress_done, edition.progress_total = done, total
        session.commit()

    return update


def apply_retrieval(article: Article, res: RetrievalResult, cfg: Config) -> None:
    article.fetch_method = res.method
    if res.status != "succeeded" or not res.body:
        article.retrieval_status = "failed"
        article.extraction_status = "skipped"
        article.retrieval_error = res.error or "Unknown retrieval failure"
        article.warnings = [f"Couldn't load the article: {article.retrieval_error}"]
        return
    article.retrieval_status = "succeeded"
    article.retrieval_error = None
    article.resolved_url = res.resolved_url or article.feed_url
    article.body_text = res.body
    article.body_hash = cleanup.body_hash(res.body)
    article.word_count = cleanup.word_count(res.body)
    article.extraction_status = "succeeded"
    if not article.author and res.author:
        article.author = res.author
    if not article.published_at and res.published_at:
        article.published_at = res.published_at
    if _is_glued_title(article.title, res.page_title):
        # Section-page link text often glues headline + teaser + outlet name; the page has the real headline.
        article.title = res.page_title.strip()
    warnings = cleanup.extraction_warnings(
        raw=res.raw_text or res.body,
        body=res.body,
        feed_title=article.title,
        page_title=res.page_title if res.method == "fixture" else None,
        author=article.author,
        published_present=article.published_at is not None,
        short_threshold=cfg.processing.suspicious_short_body_words,
    )
    if res.needs_browser:
        warnings.insert(0, "Possibly incomplete - the publisher limited access. Sign in to this "
                           "publisher (Sources page) to retrieve the full article.")
    article.warnings = warnings


def _is_glued_title(title: str, page_title: str | None) -> bool:
    if not page_title or len(page_title.strip()) < 15:
        return False
    t, p = normalize_title(title), normalize_title(page_title)
    return t != p and len(t) > len(p) + 20 and t.startswith(p[:25])


def _sign_in_hint(article: Article, res: RetrievalResult, browser_ok: bool) -> RetrievalResult:
    auth_source = article.source is not None and (article.source.requires_auth or article.source.retrieval == "browser")
    if res.status == "failed" and (res.needs_browser or auth_source) and res.error:
        name = article.source.name if article.source else "this publisher"
        if browser_ok:
            res.error = (f"{res.error}. The signed-in browser also couldn't load it - check that you're "
                         f"signed in to {name} (Sources page > Publisher sign-in).")
        else:
            res.error = f"{res.error}. Sign in to {name} on the Sources page so the app can retrieve it."
    return res


# ---------------------------------------------------------------- shared ingest

def ingest_items(
    session: Session,
    cfg: Config,
    edition: Edition,
    items: list[FeedItem],
    retriever: Retriever,
    *,
    window: bool,
    progress: Progress | None = None,
    browser_factory: BrowserFactory | None = None,
) -> tuple[CollectionResult, Counter]:
    """Turn parsed feed items into Articles: map source, apply rules, retrieve text.
    Returns per-source counts of new in-window items. Idempotent per (edition, URL)."""
    result = CollectionResult(edition=edition)
    in_window: Counter = Counter()
    sources = [s for s in session.query(Source).all()]
    existing = {a.canonical_url: a for a in edition.articles}
    next_pos = max((a.position for a in edition.articles), default=-1) + 1
    now = utcnow()
    to_fetch: list[Article] = []

    for item in items[: cfg.processing.max_articles_per_run * 4]:
        canonical = canonicalize_url(item.link)
        if canonical in existing:
            result.already_present += 1
            continue
        if window and item.published_at and edition.coverage_start and item.published_at < edition.coverage_start:
            continue  # older than this edition's coverage window: not new coverage
        host = host_of(canonical)
        source = match_source(host, sources)
        reason = deterministic_exclusion(
            title=item.title, canonical_url=canonical, host=host, source=source,
            processing=cfg.processing,
            previously_processed_on=_previously_processed(session, canonical, edition.run_date),
        )
        article = Article(
            edition=edition, source=source, position=next_pos, feed_url=item.link, canonical_url=canonical,
            title=item.title, subtitle=item.summary, author=item.author,
            outlet=source.name if source else (item.feed_source or host),
            published_at=item.published_at, discovered_at=now,
            included=reason is None, exclusion_reason=reason,
            review_status="auto" if reason else "pending",
            warnings=[], summary_bullets=[], excerpt_candidates=[],
        )
        if reason:
            article.retrieval_status = article.extraction_status = article.ai_status = "skipped"
        else:
            to_fetch.append(article)
        if source:
            in_window[source.key] += 1
        next_pos += 1
        session.add(article)
        existing[canonical] = article
        result.new_articles += 1
        if result.new_articles >= cfg.processing.max_articles_per_run:
            result.errors.append(f"Stopped at max_articles_per_run={cfg.processing.max_articles_per_run}")
            break
    session.flush()

    # Plain-HTTP retrieval in parallel; browser retries afterwards on one thread.
    total = len(to_fetch)
    results: dict[int, RetrievalResult] = {}
    if total:
        with ThreadPoolExecutor(max_workers=cfg.collection.max_workers) as pool:
            futs = {pool.submit(retriever.fetch, a.feed_url, a.source.retrieval if a.source else "http"): a
                    for a in to_fetch}
            for done, fut in enumerate(as_completed(futs), 1):
                a = futs[fut]
                try:
                    results[a.id] = fut.result()
                except Exception as exc:  # noqa: BLE001 - one bad page must not sink the run
                    log.exception("retrieval_crashed url=%s", a.feed_url)
                    results[a.id] = RetrievalResult("failed", error=f"Unexpected error: {type(exc).__name__}")
                if progress:
                    progress(f"Reading articles ({done} of {total})", done, total)

    needs_browser = [a for a in to_fetch if results[a.id].needs_browser]
    browser_ok = bool(needs_browser) and browser_factory is not None
    if browser_ok:
        with browser_factory() as browser:
            for i, a in enumerate(needs_browser, 1):
                if progress:
                    progress(f"Opening paywalled articles in the signed-in browser ({i} of {len(needs_browser)})",
                             i, len(needs_browser))
                page = browser.fetch(a.feed_url)
                if page.error or not page.html:
                    continue
                ex = extract_article(page.html, page.final_url or a.feed_url)
                second = result_from_extracted(ex, page.html, page.final_url or a.feed_url, "browser")
                if cleanup.word_count(second.body or "") > cleanup.word_count(results[a.id].body or ""):
                    results[a.id] = second

    for a in to_fetch:
        apply_retrieval(a, _sign_in_hint(a, results[a.id], browser_ok), cfg)
        # Undated items (section pages) only learn their date from the article itself: re-check the window.
        if window and a.published_at and edition.coverage_start and a.published_at < edition.coverage_start:
            a.included = False
            a.review_status = "auto"
            a.exclusion_reason = (f"Published before this edition's coverage window "
                                  f"({a.published_at:%Y-%m-%d %H:%M} UTC)")
            if a.source and in_window[a.source.key]:
                in_window[a.source.key] -= 1

    for src in {a.source for a in existing.values() if a.source}:
        src.last_checked_at = now
    edition.collected_at = now
    refresh_status(edition)
    session.commit()
    return result, in_window


# ---------------------------------------------------------------- fixture mode

def collect_from_fixture(
    session: Session,
    cfg: Config,
    run_date: date,
    feed_path: Path | None = None,
    retriever: Retriever | None = None,
) -> CollectionResult:
    """Import a fixture RSS file (no network). Safe to re-run."""
    feed_path = feed_path or cfg.resolve(cfg.rss.fixture_path)
    retriever = retriever or FixtureRetriever(cfg.resolve(cfg.rss.fixture_articles_index))
    sync_sources(session, load_source_entries(cfg.sources_path))
    edition = get_or_create_edition(session, cfg, run_date, mode="fixture")
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE):
        r = CollectionResult(edition=edition)
        r.errors.append("Edition already generated; collection skipped to protect reviewed work")
        return r
    edition.status = EditionStatus.COLLECTING
    session.flush()
    try:
        items = parse_feed(feed_path)
    except FeedError as exc:
        return _fail(session, edition, f"Feed failed: {exc}")
    result, _ = ingest_items(session, cfg, edition, items, retriever, window=False)
    return result


def _fail(session: Session, edition: Edition, message: str) -> CollectionResult:
    edition.status = EditionStatus.FAILED
    edition.status_detail = message
    session.commit()
    log.error("collection_failed edition=%s error=%s", edition.id, message)
    r = CollectionResult(edition=edition)
    r.errors.append(message)
    return r


# ---------------------------------------------------------------- live modes

def _browser_retry_discovery(res: SourceResult, entry: SourceEntry, browser: BrowserFetcher, max_items: int) -> None:
    collected: list[DiscoveredItem] = []
    for kind, url in res.blocked_urls:
        # Feeds: raw bytes through the signed-in session (a rendered page of a feed is Edge's XML viewer).
        page = browser.fetch_raw(url) if kind == "feed" and hasattr(browser, "fetch_raw") else browser.fetch(url)
        if page.error or not (page.html or getattr(page, "content", b"")):
            res.errors.append(f"{url}: signed-in browser also failed ({page.error or 'empty page'})")
            continue
        try:
            if kind == "feed":
                items = parse_feed_bytes(getattr(page, "content", b"") or page.html.encode("utf-8"))
            else:
                lp = next(p for p in entry.listing_pages if p.url == url)
                items = parse_listing(page.html, page.final_url or url, lp)
        except (ValueError, StopIteration):
            res.errors.append(f"{url}: signed-in browser loaded it, but it wasn't a readable feed/page")
            continue
        if not items:
            # Loading *something* isn't success: a block page or changed layout yields zero articles.
            res.errors.append(f"{url}: signed-in browser loaded the page but found no articles "
                              "(still blocked, or the page layout changed)")
            continue
        collected += items
        res.successes += 1
        res.errors.append(f"{url}: retrieved via signed-in browser")
    finish(res, entry, collected, max_items)


def _resolve_listing_dates(session: Session, cfg: Config, results: dict[str, SourceResult],
                           retriever: LiveRetriever, progress: Progress | None) -> None:
    """Section pages have no dates. Read each *new* listing item once (cached for retrieval)."""
    pending: list[DiscoveredItem] = []
    for res in results.values():
        undated = [i for i in res.items if i.via == "listing" and i.published_at is None]
        known = known_dates(session, [i.canonical_url for i in undated])
        for it in undated:
            row = known.get(it.canonical_url)
            if row and row.published_at:
                it.published_at, it.author = row.published_at, it.author or row.author
                it.title = row.title or it.title
            else:
                pending.append(it)
    if not pending:
        return
    with ThreadPoolExecutor(max_workers=cfg.collection.max_workers) as pool:
        futs = {pool.submit(retriever.fetch, it.link): it for it in pending}
        for done, fut in enumerate(as_completed(futs), 1):
            it = futs[fut]
            try:
                r = fut.result()
            except Exception:  # noqa: BLE001
                continue
            if r.page_title:
                it.title = r.page_title
            it.author = it.author or r.author
            it.published_at = r.published_at
            if progress:
                progress(f"Checking dates on section-page links ({done} of {len(pending)})", done, len(pending))


def collect_live(
    session: Session,
    cfg: Config,
    run_date: date,
    *,
    fetcher: Fetcher | None = None,
    browser_factory: BrowserFactory | None = None,
) -> CollectionResult:
    entries = [e for e in load_source_entries(cfg.sources_path) if e.active]
    sources = {s.key: s for s in sync_sources(session, load_source_entries(cfg.sources_path))}
    edition = get_or_create_edition(session, cfg, run_date, mode="live")
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE):
        r = CollectionResult(edition=edition)
        r.errors.append("Edition already generated; collection skipped to protect reviewed work")
        return r
    edition.collection_mode = "live"
    now = utcnow()
    if run_date == _now_local(cfg).date():
        edition.coverage_end = now  # a manual run covers everything up to this moment
    edition.status = EditionStatus.COLLECTING
    edition.started_at = now
    progress = _progress_writer(session, edition)
    progress("Starting collection", 0, len(entries))

    own_fetcher = fetcher is None
    fetcher = fetcher or Fetcher(cfg.collection)
    if browser_factory is None and browser_available(cfg):
        browser_factory = lambda: BrowserFetcher(cfg)  # noqa: E731
    retriever = LiveRetriever(fetcher)
    max_items = cfg.collection.max_items_per_source
    try:
        if cfg.rss.mode == "rss_app":
            if not cfg.rss.bundle_url:
                return _fail(session, edition, "rss.mode is rss_app but rss.bundle_url is empty")
            progress("Downloading the RSS.app bundle", 0, 1)
            r = fetcher.get(cfg.rss.bundle_url)
            if not r.ok:
                return _fail(session, edition, f"RSS.app bundle failed: {r.error}")
            bundle_path = cfg.data_dir / "rss_app_bundle.xml"
            bundle_path.parent.mkdir(parents=True, exist_ok=True)
            bundle_path.write_bytes(r.content)
            results: dict[str, SourceResult] = {}
        else:
            results = {}
            with ThreadPoolExecutor(max_workers=cfg.collection.max_workers) as pool:
                futs = {pool.submit(discover_source, e, fetcher, max_items): e for e in entries}
                for done, fut in enumerate(as_completed(futs), 1):
                    e = futs[fut]
                    try:
                        results[e.key] = fut.result()
                    except Exception as exc:  # noqa: BLE001
                        log.exception("discovery_crashed source=%s", e.key)
                        results[e.key] = SourceResult(key=e.key, errors=[f"Unexpected error: {type(exc).__name__}"])
                    progress(f"Checking sources ({done} of {len(entries)}): {e.name}", done, len(entries))

            blocked = [e for e in entries if results[e.key].blocked_urls and results[e.key].successes == 0]
            if blocked and browser_factory:
                with browser_factory() as browser:
                    for i, e in enumerate(blocked, 1):
                        progress(f"Trying {e.name} in the signed-in browser", i, len(blocked))
                        _browser_retry_discovery(results[e.key], e, browser, max_items)

            _resolve_listing_dates(session, cfg, results, retriever, progress)
            for e in entries:
                upsert_items(session, sources[e.key], results[e.key].items)
            bundle_path = write_bundle(session, cfg.data_dir / "bundle.xml", cfg.rss.bundle_window_days)

        # Same ingest path as RSS.app from here on.
        try:
            items = parse_feed(bundle_path)
        except FeedError as exc:
            return _fail(session, edition, f"Bundle could not be parsed: {exc}")
        progress(f"Found {len(items)} items in the bundle; filtering to this edition", 0, 0)
        result, in_window = ingest_items(session, cfg, edition, items, retriever, window=True,
                                         progress=progress, browser_factory=browser_factory)
    finally:
        if own_fetcher:
            fetcher.close()

    # Source health for this run.
    for check in list(edition.source_checks):
        session.delete(check)
    for e in entries:
        res = results.get(e.key)
        src = sources[e.key]
        if res is None:
            continue
        status = res.status
        if status == "ok" and in_window[e.key] == 0:
            status = "no_new"
        detail = "; ".join(res.errors) or None
        session.add(SourceCheck(edition_id=edition.id, source_id=src.id, status=status, items_seen=res.seen,
                                items_matched=len(res.items), items_in_window=in_window[e.key],
                                detail=detail, duration_ms=res.duration_ms))
        src.last_status = status
        src.last_checked_at = utcnow()
        if status in ("ok", "no_new"):
            src.last_success_at = utcnow()
            src.last_error = None
        else:
            src.last_error = detail
    edition.status_detail = None
    edition.progress_done = edition.progress_total = 0
    refresh_status(edition)
    session.commit()
    session.refresh(edition)
    log.info("live_collection_done edition=%s new=%s", edition.id, result.new_articles)
    return result


def retry_article(session: Session, cfg: Config, article: Article) -> None:
    if article.edition.collection_mode == "fixture":
        res = FixtureRetriever(cfg.resolve(cfg.rss.fixture_articles_index)).fetch(article.feed_url)
    else:
        fetcher = Fetcher(cfg.collection)
        try:
            res = LiveRetriever(fetcher).fetch(article.feed_url, article.source.retrieval if article.source else "http")
        finally:
            fetcher.close()
        if res.needs_browser and browser_available(cfg):
            with BrowserFetcher(cfg) as b:
                page = b.fetch(article.feed_url)
            if page.html:
                ex = extract_article(page.html, page.final_url or article.feed_url)
                second = result_from_extracted(ex, page.html, page.final_url or article.feed_url, "browser")
                if cleanup.word_count(second.body or "") > cleanup.word_count(res.body or ""):
                    res = second
        res = _sign_in_hint(article, res, browser_available(cfg))
    apply_retrieval(article, res, cfg)
    mark_edited(article.edition)
    refresh_status(article.edition)
    session.commit()


__all__ = ["collect_from_fixture", "collect_live", "ingest_items", "retry_article"]
