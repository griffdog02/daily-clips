from datetime import datetime

from app.services.discovery import (
    DiscoveredItem,
    SourceResult,
    clean_anchor_title,
    finish,
    keyword_match,
    parse_feed_bytes,
    parse_listing,
)
from app.services.extract import extract_article, markdown_to_blocks
from app.services.sources import ListingPage, SourceEntry
from tests.live_support import article_html

LISTING = """<html><body>
<a href="/sports/seahawks/lock-to-ir">1 day agoSeahawks place QB Drew Lock on injured reserve</a>
<a href="/sports/seahawks/lock-to-ir"><img src="t.jpg"></a>
<a href="/sports/seahawks/">Seahawks</a>
<a href="https://other.test/sports/seahawks/x-story">Other site link should not match</a>
<a href="/sports/seahawks/darnold-starter#comments">Seahawks stick with Darnold as starter</a>
</body></html>"""


def test_parse_listing_matches_pattern_and_cleans_titles():
    page = ListingPage(url="https://station.test/sports/seahawks", link_pattern=r"^https://station\.test/sports/seahawks/[a-z-]+$")
    items = parse_listing(LISTING, page.url, page)
    titles = sorted(i.title for i in items)
    assert titles == ["Seahawks place QB Drew Lock on injured reserve", "Seahawks stick with Darnold as starter"]
    assert all(i.via == "listing" and i.published_at is None for i in items)


def test_clean_anchor_title_strips_relative_times():
    assert clean_anchor_title("2 hours ago  Big news") == "Big news"
    assert clean_anchor_title("Yesterday Story") == "Story"


def test_keyword_match_checks_title_summary_and_url():
    item = DiscoveredItem(title="Defense surging", link="x", canonical_url="https://a.test/seahawks-defense", via="rss")
    assert keyword_match(item, ["seahawks"])
    assert not keyword_match(DiscoveredItem(title="Chiefs win", link="x", canonical_url="https://a.test/1", via="rss"),
                             ["seahawks", "seattle"])
    assert keyword_match(item, [])


def test_parse_feed_bytes_and_errors():
    xml = b"""<rss version="2.0"><channel><item><title>A &amp; B</title><link>https://a.test/1?utm_medium=x</link>
    <pubDate>Wed, 02 Dec 2026 21:08:45 GMT</pubDate></item></channel></rss>"""
    [item] = parse_feed_bytes(xml)
    assert item.title == "A & B" and item.canonical_url == "https://a.test/1"
    assert item.published_at == datetime(2026, 12, 2, 21, 8, 45)
    try:
        parse_feed_bytes(b"<html>not a feed")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_finish_prefers_feed_metadata_filters_and_caps():
    entry = SourceEntry(key="k", name="K", canonical_domains=["a.test"], require_keywords=["seahawks"])
    res = SourceResult(key="k")
    items = [DiscoveredItem(title="Seahawks listing title", link="u1", canonical_url="u1", via="listing"),
             DiscoveredItem(title="Seahawks feed title", link="u1", canonical_url="u1", via="rss",
                            published_at=datetime(2026, 12, 2)),
             DiscoveredItem(title="Unrelated", link="u2", canonical_url="u2", via="rss")]
    finish(res, entry, items, max_items=10)
    assert [i.title for i in res.items] == ["Seahawks feed title"]
    assert res.seen == 3


def test_markdown_to_blocks():
    md = "# Page Title\n\nIntro **bold** [link](http://x).\n\n## Subhead\n\n> A quote\n\n- one\n- two\n\nDownload the FOX 13 app for news"
    body = markdown_to_blocks(md, "Page Title")
    assert body.split("\n\n") == ["Intro bold link.", "## Subhead", "> A quote", "- one\n- two"]


def test_extract_article_from_html():
    html = article_html("Seahawks sign QB", "Alex Writer", datetime(2026, 12, 2, 18, 0))
    ex = extract_article(html, "https://a.test/x")
    assert ex.title == "Seahawks sign QB" and ex.author == "Alex Writer"
    assert ex.published_at == datetime(2026, 12, 2, 18, 0)
    assert "Paragraph 0 about the Seattle Seahawks" in ex.body
    assert "## What's next" in ex.body and "Home | Sports" not in ex.body


def test_precise_published_formats():
    from app.services.extract import precise_published

    def page(head):
        return f"<html><head>{head}</head><body><p>x</p></body></html>"

    assert precise_published(page('<meta property="article:published_time" content="2026-12-03T02:27:05+00:00">')) \
        == datetime(2026, 12, 3, 2, 27, 5)
    assert precise_published(page('<meta property="article:published_time" content="2026-12-02T18:27:05.123-08:00">')) \
        == datetime(2026, 12, 3, 2, 27, 5)
    ld = '<script type="application/ld+json">{"@graph":[{"@type":"NewsArticle","datePublished":"2026-12-02T21:08:45Z"}]}</script>'
    assert precise_published(page(ld)) == datetime(2026, 12, 2, 21, 8, 45)
    assert precise_published("<html><body><time datetime='2026-12-01T10:00:00-0800'>x</time></body></html>") \
        == datetime(2026, 12, 1, 18, 0)
    assert precise_published(page("")) is None
