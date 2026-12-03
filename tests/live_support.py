"""Offline stand-ins for the internet: an httpx MockTransport 'web' and a fake signed-in browser."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx

from app.services.browser import BrowserPage


def rfc822(dt: datetime) -> str:
    return format_datetime(dt.replace(tzinfo=UTC), usegmt=True)


def article_html(title: str, author: str, published: datetime, paragraphs: int = 8, extra: str = "") -> str:
    body = "".join(
        f"<p>Paragraph {i} about the Seattle Seahawks and their preparation this week. Coaches discussed the "
        f"game plan, injuries, and the quarterback situation in detail with reporters on Wednesday.</p>"
        for i in range(paragraphs)
    )
    return f"""<html><head><title>{title}</title>
<meta property="og:title" content="{title}"><meta name="author" content="{author}">
<meta property="article:published_time" content="{published.strftime('%Y-%m-%dT%H:%M:%S')}+00:00"></head>
<body><nav>Home | Sports | Seahawks</nav><article><h1>{title}</h1>{extra}{body}
<h2>What's next</h2><p>Seattle hosts Dallas on Monday night in a game with major playoff implications.</p>
</article><footer>Copyright 2026</footer></body></html>"""


class FakeWeb:
    """Routes: two feed sources, one section-page source, one blocked source, robots.txt rules."""

    def __init__(self, now: datetime):
        self.now = now
        recent = now - timedelta(hours=3)
        old = now - timedelta(days=5)
        self.pages: dict[str, tuple[int, str, str]] = {}
        feed = f"""<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>T</title>
<item><title>Seahawks sign veteran quarterback</title><link>https://news-a.test/seahawks/qb-signing?utm_source=rss</link>
<dc:creator>Alex Writer</dc:creator><pubDate>{rfc822(recent)}</pubDate><description>Seattle adds depth.</description></item>
<item><title>Seahawks Mailbag: your questions</title><link>https://news-a.test/seahawks/mailbag-1</link><pubDate>{rfc822(recent)}</pubDate></item>
<item><title>Old Seahawks story from last week</title><link>https://news-a.test/seahawks/old-story</link><pubDate>{rfc822(old)}</pubDate></item>
</channel></rss>"""
        league = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>NFL</title>
<item><title>Chiefs beat Raiders in overtime</title><link>https://league.test/story/1</link><pubDate>{rfc822(recent)}</pubDate></item>
<item><title>Why Seattle's defense is surging</title><link>https://league.test/story/2</link><pubDate>{rfc822(recent)}</pubDate></item>
</channel></rss>"""
        listing = """<html><body><a href="/sports/seahawks/injury-report-wednesday">2 hours ago Seahawks injury report: center limited</a>
<a href="/sports/seahawks/injury-report-wednesday"><img src="x.jpg"></a><a href="/weather">Weather today in Seattle area</a>
<a href="https://station.test/sports/seahawks/private-preview">Seahawks preview behind robots rule</a></body></html>"""
        self.add("https://news-a.test/feed", 200, feed, "application/rss+xml")
        self.add("https://league.test/rss", 200, league, "application/rss+xml")
        self.add("https://station.test/sports/seahawks", 200, listing)
        self.add("https://station.test/robots.txt", 200, "User-agent: *\nDisallow: /sports/seahawks/private-", "text/plain")
        self.add("https://blocked.test/feed", 403, "Forbidden")
        self.add("https://blocked.test/a/1", 403, "Forbidden")
        self.add("https://news-a.test/seahawks/qb-signing", 200,
                 article_html("Seahawks sign veteran quarterback", "Alex Writer", recent))
        self.add("https://league.test/story/2", 200,
                 article_html("Why Seattle's defense is surging", "Pat Analyst", recent,
                              extra="<p>Already a subscriber? Log in to continue reading.</p>", paragraphs=2))
        self.add("https://station.test/sports/seahawks/injury-report-wednesday", 200,
                 article_html("Seahawks injury report: center limited", "Station Staff", recent))

    def add(self, url: str, status: int, body: str, ctype: str = "text/html") -> None:
        self.pages[url] = (status, body, ctype)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        status, body, ctype = self.pages.get(url, (404, "not found", "text/html"))
        return httpx.Response(status, text=body, headers={"content-type": ctype})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), follow_redirects=True)


class FakeBrowser:
    """Pretends PR is signed in: serves the full paywalled article and the blocked feed."""

    def __init__(self, web: FakeWeb):
        self.web = web
        self.fetched: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def fetch(self, url: str) -> BrowserPage:
        self.fetched.append(url)
        if url == "https://league.test/story/2":
            html = article_html("Why Seattle's defense is surging", "Pat Analyst", self.web.now, paragraphs=12)
            return BrowserPage(url, html=html, status=200, final_url=url)
        if url == "https://blocked.test/feed":
            xml = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>B</title>
<item><title>Seahawks practice notes from the paywalled outlet</title><link>https://blocked.test/a/1</link>
<pubDate>{rfc822(self.web.now - timedelta(hours=1))}</pubDate></item></channel></rss>"""
            return BrowserPage(url, html=xml, status=200, final_url=url)
        if url == "https://blocked.test/a/1":
            return BrowserPage(url, html=article_html("Seahawks practice notes from the paywalled outlet",
                                                      "Sub Scriber", self.web.now), status=200, final_url=url)
        return BrowserPage(url, error="not found")

    def fetch_raw(self, url: str) -> BrowserPage:
        page = self.fetch(url)
        if page.html:
            page.content = page.html.encode("utf-8")
        return page


class EmptyBrowser(FakeBrowser):
    """Signed in, but the publisher still serves a page with no articles (e.g. a block page)."""

    def fetch(self, url: str) -> BrowserPage:
        self.fetched.append(url)
        return BrowserPage(url, html="<html><body>Access denied</body></html>", status=200, final_url=url)


SOURCES_YAML = """sources:
  - key: news_a
    name: News A
    homepage_url: https://news-a.test/
    canonical_domains: [news-a.test]
    priority: 1
    excluded_title_patterns: ["mailbag"]
    feeds: [https://news-a.test/feed]
  - key: league
    name: League Wire
    homepage_url: https://league.test/
    canonical_domains: [league.test]
    priority: 2
    requires_auth: true
    feeds: [https://league.test/rss]
    require_keywords: [seahawks, seattle]
  - key: station
    name: Station 5
    homepage_url: https://station.test/sports/seahawks
    canonical_domains: [station.test]
    priority: 3
    listing_pages:
      - url: https://station.test/sports/seahawks
        link_pattern: '^https://station\\.test/sports/seahawks/[a-z-]+$'
  - key: blocked
    name: Blocked Daily
    homepage_url: https://blocked.test/
    canonical_domains: [blocked.test]
    priority: 4
    feeds: [https://blocked.test/feed]
"""
