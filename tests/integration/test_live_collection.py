"""Live collection end to end against an offline fake web (no network)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app import db as dbmod
from app.services.collection import collect_live
from app.services.feeds import parse_feed
from app.services.fetch import Fetcher
from app.settings import REPO_ROOT, get_config
from tests.live_support import SOURCES_YAML, FakeBrowser, FakeWeb, rfc822


@pytest.fixture
def live(tmp_path: Path, monkeypatch):
    sources = tmp_path / "sources.yaml"
    sources.write_text(SOURCES_YAML, encoding="utf-8")
    cfg_text = (REPO_ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8")
    cfg_text = cfg_text.replace("sources_file: config/sources.yaml", f"sources_file: {sources.as_posix()}")
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(cfg_text, encoding="utf-8")
    monkeypatch.setenv("DAILYCLIPS_CONFIG_FILE", str(cfg_file))
    for k in ("DATA", "OUTPUT", "LOG"):
        monkeypatch.setenv(f"DAILYCLIPS_{k}_DIR", str(tmp_path / k.lower()))
    monkeypatch.delenv("DAILYCLIPS_DATABASE_URL", raising=False)
    get_config.cache_clear()
    dbmod.dispose_engines()
    cfg = get_config()
    # Never touch the real signed-in Edge profile from tests: only explicit fake browsers are used.
    cfg.file.app.browser_profile_dir = tmp_path / "browser-profile"
    dbmod.run_migrations()
    web = FakeWeb(datetime.now(UTC).replace(tzinfo=None))
    with dbmod.session_factory()() as session:
        yield cfg, session, web
    dbmod.dispose_engines()
    get_config.cache_clear()


def run(cfg, session, web, browser=None):
    today = datetime.now(cfg.tz).date()
    fetcher = Fetcher(cfg.collection, client=web.client(), min_interval=0)
    return collect_live(session, cfg, today, fetcher=fetcher,
                        browser_factory=(lambda: browser) if browser else None)


def by_url(edition):
    return {a.canonical_url: a for a in edition.articles}


def test_custom_bundle_end_to_end_with_signed_in_browser(live):
    cfg, session, web = live
    browser = FakeBrowser(web)
    result = run(cfg, session, web, browser)
    e = result.edition
    arts = by_url(e)

    # Feed item: cleaned URL, full text, byline, pending review.
    qb = arts["https://news-a.test/seahawks/qb-signing"]
    assert qb.review_status == "pending" and qb.retrieval_status == "succeeded"
    assert qb.word_count > 150 and qb.author == "Alex Writer" and qb.fetch_method == "http"

    # Source title rule -> filtered but kept; older-than-window item never enters the edition.
    assert arts["https://news-a.test/seahawks/mailbag-1"].review_status == "auto"
    assert "https://news-a.test/seahawks/old-story" not in arts

    # League-wide feed: keyword filter keeps only the Seattle story; paywall retried in browser.
    assert "https://league.test/story/1" not in arts
    surging = arts["https://league.test/story/2"]
    assert surging.fetch_method == "browser" and surging.word_count > 300

    # Section page: link found, date + headline resolved from the article page.
    inj = arts["https://station.test/sports/seahawks/injury-report-wednesday"]
    assert inj.title == "Seahawks injury report: center limited" and inj.published_at is not None

    # robots.txt-disallowed link is never fetched; the failure is explained.
    private = arts.get("https://station.test/sports/seahawks/private-preview")
    assert private is not None and private.retrieval_status == "failed" and "robots.txt" in private.retrieval_error

    # Blocked publisher: feed and article both recovered through the signed-in browser.
    notes = arts["https://blocked.test/a/1"]
    assert notes.fetch_method == "browser" and notes.retrieval_status == "succeeded"
    assert "https://blocked.test/feed" in browser.fetched

    checks = {c.source.key: c for c in e.source_checks}
    assert checks["news_a"].status == "ok" and checks["news_a"].items_in_window == 2
    assert checks["league"].items_seen == 2 and checks["league"].items_matched == 1
    assert checks["blocked"].status == "ok" and "signed-in browser" in checks["blocked"].detail

    # The custom bundle is a real RSS file and is what the edition was built from.
    bundle = cfg.data_dir / "bundle.xml"
    links = {i.link for i in parse_feed(bundle)}
    assert "https://news-a.test/seahawks/qb-signing?utm_source=rss" in links or \
           "https://news-a.test/seahawks/qb-signing" in {l.split("?")[0] for l in links}
    assert e.collection_mode == "live" and e.status != "collecting"


def test_blocked_without_sign_in_is_visible(live):
    cfg, session, web = live
    e = run(cfg, session, web).edition
    checks = {c.source.key: c for c in e.source_checks}
    assert checks["blocked"].status == "blocked" and "403" in checks["blocked"].detail
    surging = by_url(e)["https://league.test/story/2"]
    assert any("Sign in to this publisher" in w for w in surging.warnings)


def test_rerun_is_idempotent(live):
    cfg, session, web = live
    first = run(cfg, session, web).edition.discovered_count
    again = run(cfg, session, web)
    assert again.new_articles == 0 and again.edition.discovered_count == first


def test_rss_app_mode_uses_same_ingest(live):
    cfg, session, web = live
    now = web.now
    web.add("https://rss.app.test/feeds/bundle.xml", 200, f"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>RSS.app bundle</title>
<item><title>Seahawks sign veteran quarterback</title><link>https://news-a.test/seahawks/qb-signing</link>
<description><![CDATA[<img src="x.jpg"/> Seattle adds depth.]]></description><pubDate>{rfc822(now)}</pubDate></item>
<item><title>Random blog take</title><link>https://unapproved.test/post</link><pubDate>{rfc822(now)}</pubDate></item>
</channel></rss>""", "application/rss+xml")
    cfg.file.rss.mode = "rss_app"
    cfg.file.rss.bundle_url = "https://rss.app.test/feeds/bundle.xml"
    e = run(cfg, session, web).edition
    arts = by_url(e)
    assert arts["https://news-a.test/seahawks/qb-signing"].retrieval_status == "succeeded"
    assert arts["https://unapproved.test/post"].review_status == "auto"
    assert "Unapproved outlet" in arts["https://unapproved.test/post"].exclusion_reason
    assert (cfg.data_dir / "rss_app_bundle.xml").exists()


def test_rss_app_mode_failure_is_explicit(live):
    cfg, session, web = live
    cfg.file.rss.mode = "rss_app"
    cfg.file.rss.bundle_url = "https://rss.app.test/missing.xml"
    result = run(cfg, session, web)
    assert result.edition.status == "failed" and "RSS.app bundle failed" in result.errors[0]


def test_browser_retry_that_finds_nothing_stays_blocked(live):
    """A signed-in browser that loads a block page must not turn 'blocked' into 'OK - nothing new'."""
    from tests.live_support import EmptyBrowser

    cfg, session, web = live
    browser = EmptyBrowser(web)
    e = run(cfg, session, web, browser).edition
    check = {c.source.key: c for c in e.source_checks}["blocked"]
    assert check.status == "blocked"
    assert "found no articles" in check.detail or "wasn't a readable feed" in check.detail
    assert "https://blocked.test/feed" in browser.fetched


def test_previously_excluded_article_is_not_offered_again(live):
    """PR excluded it yesterday; the outlet bumps its timestamp; it must not come back for review."""
    from datetime import date, timedelta

    cfg, session, web = live
    first = run(cfg, session, web).edition
    qb = by_url(first)["https://news-a.test/seahawks/qb-signing"]
    from app.services.editions import decide_article

    decide_article(session, qb, include=False, reason="Not about the Seahawks")
    first.run_date = first.run_date - timedelta(days=1)  # pretend that was yesterday's edition...
    first.coverage_end = first.coverage_end - timedelta(hours=6)  # ...and the outlet later bumped the timestamp
    session.commit()
    today = run(cfg, session, web).edition
    again = by_url(today)["https://news-a.test/seahawks/qb-signing"]
    assert again.review_status == "auto" and "Previously processed" in again.exclusion_reason
    assert date.today() >= today.run_date


def test_section_page_item_dated_before_window_is_filtered(live):
    """Undated section-page links only learn their date from the article: stale ones get filtered."""
    from datetime import UTC, datetime, timedelta

    from tests.live_support import article_html

    cfg, session, web = live
    old = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=4)
    web.add("https://station.test/sports/seahawks/injury-report-wednesday", 200,
            article_html("Seahawks injury report: center limited", "Station Staff", old))
    # Plain HTTP can't read the page during discovery, so the date is only learned at retrieval.
    web.add("https://station.test/sports/seahawks", 200,
            '<a href="/sports/seahawks/injury-report-wednesday">Seahawks injury report: center limited</a>')
    original_get = None
    import app.services.collection as coll

    original_get = coll._resolve_listing_dates
    coll._resolve_listing_dates = lambda *a, **k: None
    try:
        e = run(cfg, session, web).edition
    finally:
        coll._resolve_listing_dates = original_get
    inj = by_url(e)["https://station.test/sports/seahawks/injury-report-wednesday"]
    assert inj.review_status == "auto" and "before this edition's coverage window" in inj.exclusion_reason


def test_glued_section_title_is_replaced_by_page_headline():
    from app.services.collection import _is_glued_title

    glued = ("49ers top two QBs limited at Wednesday's practiceBrock Purdy missed Week 12 with an ankle "
             "injury, but he returned to practice Wednesday.USA TODAY")
    assert _is_glued_title(glued, "49ers top two QBs limited at Wednesday's practice")
    assert not _is_glued_title("Seahawks sign veteran quarterback", "Seahawks sign veteran quarterback")
    assert not _is_glued_title("Seahawks sign veteran quarterback Nick Mullens today", "Totally different page title")
