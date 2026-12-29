"""PR feedback, Dec 29 2026: pick a timeframe, and collect free outlets without asking for a sign-in."""

from datetime import date, datetime, timedelta

import pytest

from app.services.browser import BrowserPage
from app.services.editions import decide_article, default_lookback, lookback_start, set_lookback_override
from app.services.sources import load_source_entries, signin_urls
from app.settings import REPO_ROOT
from tests.integration.test_live_collection import by_url, live, run  # noqa: F401 - fixture
from tests.live_support import FakeBrowser, article_html, rfc822

TUESDAY, MONDAY = date(2026, 12, 29), date(2026, 12, 28)


@pytest.mark.parametrize("hours, expected", [
    (24, datetime(2026, 12, 28, 14)), (48, datetime(2026, 12, 27, 14)), (168, datetime(2026, 12, 22, 14))])
def test_timeframe_starts_at_6am_pacific(cfg, hours, expected):
    assert lookback_start(cfg, TUESDAY, hours) == expected  # 6 AM PST = 14:00 UTC


def test_timeframe_stays_at_6am_across_daylight_saving(cfg):
    assert lookback_start(cfg, date(2026, 11, 2), 48) == datetime(2026, 10, 31, 13)  # still PDT


def test_default_timeframe(cfg):
    assert default_lookback(cfg, TUESDAY) == 24
    assert default_lookback(cfg, MONDAY) == 72
    set_lookback_override(cfg, 48)  # picked on the Start fresh page
    assert default_lookback(cfg, MONDAY) == 48


def test_today_page_offers_the_timeframes(client, monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.runner.start_collection", lambda d, h: calls.append(h) or True)
    page = client.get("/").text
    assert 'name="lookback_hours"' in page and "6:00 AM" in page and "1 week" in page
    client.post("/collect", data={"lookback_hours": "72"}, follow_redirects=False)
    assert calls == [72]
    bad = client.post("/collect", data={"lookback_hours": "5"}, follow_redirects=False)
    assert "error=" in bad.headers["location"] and calls == [72]


def test_wider_timeframe_adds_older_stories_and_keeps_decisions(live):  # noqa: F811
    cfg, session, web = live
    old = "https://news-a.test/seahawks/old-story"
    web.add(old, 200, article_html("Old Seahawks story from last week", "A. Writer", web.now - timedelta(days=5)))
    e = run(cfg, session, web, lookback=24).edition
    assert old not in by_url(e)
    qb = by_url(e)["https://news-a.test/seahawks/qb-signing"]
    decide_article(session, qb, include=False, reason="Only a passing mention")

    e = run(cfg, session, web, lookback=168).edition
    assert by_url(e)[old].retrieval_status == "succeeded"
    assert not by_url(e)["https://news-a.test/seahawks/qb-signing"].included
    assert e.coverage_start == lookback_start(cfg, e.run_date, 168)
    e = run(cfg, session, web, lookback=24).edition  # narrower again: nothing is lost
    assert old in by_url(e) and e.coverage_start == lookback_start(cfg, e.run_date, 168)


class FreeOutletBrowser(FakeBrowser):
    """'Blocked Daily' is free: it refuses plain HTTP but opens in Edge with no account."""

    def fetch(self, url):
        page = super().fetch(url)
        extra = {
            "https://blocked.test/hub": '<a href="/a/new-one">Seahawks add a cornerback to the squad</a>'
                                        '<a href="/a/old-one">Seahawks season preview from the summer</a>',
            "https://blocked.test/a/new-one": article_html("Seahawks add a cornerback", "AP", self.web.now),
            "https://blocked.test/a/old-one": article_html("Seahawks season preview", "AP",
                                                           self.web.now - timedelta(days=90)),
        }
        return BrowserPage(url, html=extra[url], status=200, final_url=url) if url in extra else page


def _use_hub(cfg, pattern="^https://blocked\\.test/a/", keywords=""):
    p = cfg.sources_path
    p.write_text(p.read_text(encoding="utf-8").replace(
        "    feeds: [https://blocked.test/feed]\n",
        f"    listing_pages:\n      - url: https://blocked.test/hub\n        link_pattern: '{pattern}'\n{keywords}"),
        encoding="utf-8")


def test_free_blocked_outlet_is_read_in_edge_without_sign_in(live):  # noqa: F811
    cfg, session, web = live
    _use_hub(cfg)
    for path in ("hub", "a/new-one", "a/old-one"):
        web.add(f"https://blocked.test/{path}", 403, "Forbidden")
    browser = FreeOutletBrowser(web)
    arts = by_url(run(cfg, session, web, browser).edition)
    new = arts["https://blocked.test/a/new-one"]
    assert new.retrieval_status == "succeeded" and new.fetch_method == "browser"
    assert "https://blocked.test/a/old-one" not in arts  # dated by opening it in Edge
    assert browser.fetched.count("https://blocked.test/a/new-one") == 1  # read once, then cached


def test_refusal_page_in_edge_is_blocked_not_nothing_new(live, client):  # noqa: F811
    cfg, session, web = live
    _use_hub(cfg)
    web.add("https://blocked.test/hub", 403, "Forbidden")

    class Refused(FakeBrowser):
        def fetch(self, url):
            return BrowserPage(url, html="<html><body>Access denied</body></html>", status=403, final_url=url)

    e = run(cfg, session, web, Refused(web)).edition
    check = next(c for c in e.source_checks if c.source.key == "blocked")
    assert check.status == "blocked"
    from app.web import check_message
    assert "Signing in won't help" in check_message(check)


def test_page_without_article_links_is_a_failure(live):  # noqa: F811
    cfg, session, web = live
    _use_hub(cfg)
    web.add("https://blocked.test/hub", 200, "<html><body><div id='app'></div></body></html>")
    e = run(cfg, session, web).edition
    check = next(c for c in e.source_checks if c.source.key == "blocked")
    assert check.status == "failed" and "no article links" in check.detail


def test_headline_without_keyword_is_kept_when_the_article_is_about_us(live):  # noqa: F811
    cfg, session, web = live
    _use_hub(cfg, keywords="    require_keywords: [seahawks, seattle]\n")
    web.add("https://blocked.test/hub", 200, '<a href="/a/mvp">Why Smith-Njigba deserves the MVP award</a>'
                                             '<a href="/a/bears">Bears clinch the division in overtime</a>')
    web.add("https://blocked.test/a/mvp", 200, article_html("Why Smith-Njigba deserves the MVP", "W", web.now))
    bears = article_html("Bears clinch the division", "W", web.now)
    web.add("https://blocked.test/a/bears", 200, bears.replace("Seahawks", "Bears").replace("Seattle", "Chicago"))
    arts = by_url(run(cfg, session, web).edition)
    assert "https://blocked.test/a/mvp" in arts and "https://blocked.test/a/bears" not in arts


def test_undecided_articles_return_next_day_but_decided_ones_do_not(live):  # noqa: F811
    cfg, session, web = live
    e = run(cfg, session, web, lookback=48).edition
    qb = by_url(e)["https://news-a.test/seahawks/qb-signing"]
    decide_article(session, qb, include=False)
    e.run_date = e.run_date - timedelta(days=1)  # pretend it was yesterday's edition
    session.commit()
    arts = by_url(run(cfg, session, web, lookback=48).edition)
    assert "Previously processed" in arts["https://news-a.test/seahawks/qb-signing"].exclusion_reason
    assert arts["https://league.test/story/2"].review_status == "pending"


def test_sign_in_window_only_opens_subscription_outlets():
    entries = load_source_entries(REPO_ROOT / "config" / "sources.example.yaml")
    urls = " ".join(signin_urls(entries))
    assert "seattletimes.com" in urls and "nytimes.com" in urls
    for free in ("mynorthwest", "seattlesports", "apnews", "usatoday", "king5"):
        assert free not in urls


def test_refused_page_uses_the_full_story_from_the_feed(live):  # noqa: F811
    cfg, session, web = live
    story = "".join(f"<p>Paragraph {i} about the Seahawks defense and what coaches said this week.</p>" for i in range(15))
    web.add("https://blocked.test/feed", 200, f"""<?xml version="1.0"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>B</title>
<item><title>Seahawks defense surges</title><link>https://blocked.test/a/1</link><pubDate>{rfc822(web.now)}</pubDate>
<content:encoded><![CDATA[{story}]]></content:encoded></item></channel></rss>""", "application/rss+xml")
    a = by_url(run(cfg, session, web).edition)["https://blocked.test/a/1"]
    assert a.retrieval_status == "succeeded" and a.fetch_method == "feed" and a.word_count > 100
