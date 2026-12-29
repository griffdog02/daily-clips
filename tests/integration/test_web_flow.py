"""The PR morning workflow end to end through the HTTP UI (fixture data, no JavaScript)."""

import pytest

from app.models import Edition
from app.services.collection import collect_from_fixture
from tests.conftest import FIXTURES, RUN_DATE


@pytest.fixture
def eid(client, session, cfg):
    return collect_from_fixture(session, cfg, RUN_DATE).edition.id


def fresh(session, eid):
    session.expire_all()
    return session.get(Edition, eid)


def test_health_and_today_page(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["feed_mode"] == "custom"
    assert "ai_mode" not in h
    page = client.get("/")
    assert "Collect today" in page.text


def test_collect_button_starts_background_run(client, monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.runner.start_collection", lambda d, h: calls.append((d, h)) or True)
    r = client.post("/collect", follow_redirects=False)
    assert r.status_code == 303 and len(calls) == 1
    monkeypatch.setattr("app.services.runner.start_collection", lambda d, h: False)
    r = client.post("/collect", follow_redirects=False)
    assert "already running" in r.headers["location"].replace("%20", " ")


def test_full_morning_flow(client, session, eid):
    # Entry point routes to the current step.
    assert client.get(f"/e/{eid}", follow_redirects=False).headers["location"] == f"/e/{eid}/review"

    review = client.get(f"/e/{eid}/review")
    assert review.status_code == 200
    assert "To review" in review.text and "state-pending" in review.text
    assert review.text.count('class="art-card') == 2  # two qualifying fixture articles
    assert "Export" in review.text and "Summaries" not in review.text

    filtered = client.get(f"/e/{eid}/review?tab=filtered")
    assert "Unapproved outlet" in filtered.text and "state-filtered" in filtered.text

    e = fresh(session, eid)
    st = next(a for a in e.articles if a.outlet == "Seattle Times")
    espn = next(a for a in e.articles if a.outlet == "ESPN")

    page = client.get(f"/e/{eid}/article/{st.id}?tab=todo")
    assert "Malik Ostrander" in page.text and "✓ Include" in page.text and "Exclude this article" in page.text
    assert "Summary bullets" not in page.text

    # Decide on the article page -> jumps to the next pending article.
    r = client.post(f"/e/{eid}/article/{st.id}/decide", data={"decision": "include", "tab": "todo"},
                    follow_redirects=False)
    assert f"/article/{espn.id}" in r.headers["location"]

    # Exclude with a quick reason -> nothing left -> back to the grid.
    r = client.post(f"/e/{eid}/article/{espn.id}/decide",
                    data={"decision": "exclude", "reason": "Only a passing mention"}, follow_redirects=False)
    assert "review" in r.headers["location"]
    e = fresh(session, eid)
    espn = next(a for a in e.articles if a.outlet == "ESPN")
    assert not espn.included and espn.exclusion_reason == "Only a passing mention"
    assert "state-excluded" in client.get(f"/e/{eid}/review?tab=excluded").text

    # Change of mind from the grid: include ESPN after all.
    client.post(f"/e/{eid}/article/{espn.id}/decide", data={"decision": "include", "back": "grid"})

    assert client.get(f"/e/{eid}", follow_redirects=False).headers["location"] == f"/e/{eid}/export"
    export_page = client.get(f"/e/{eid}/export")
    assert export_page.status_code == 200
    assert "Export for summaries" in export_page.text
    exported = client.post(f"/e/{eid}/export", follow_redirects=False)
    assert exported.status_code == 303
    done = client.get(f"/e/{eid}/export")
    assert "Last exported" in done.text and "Download" in done.text
    dl = client.get(f"/e/{eid}/export/download")
    assert dl.status_code == 200 and b"daily-clips-handoff" in dl.content
    assert fresh(session, eid).status == "exported"


def test_export_blocked_while_articles_pending(client, eid):
    r = client.post(f"/e/{eid}/export")
    assert r.status_code == 422 and "still need a decision" in r.text


def test_include_all_remaining(client, session, eid):
    client.post(f"/e/{eid}/review/include-rest")
    e = fresh(session, eid)
    assert all(a.review_status != "pending" for a in e.articles)
    assert "All caught up" in client.get(f"/e/{eid}/review?tab=todo").text


def test_override_filtered_item_fetches_it(client, session, eid):
    e = fresh(session, eid)
    mailbag = next(a for a in e.articles if "Mailbag" in a.title)
    client.post(f"/e/{eid}/article/{mailbag.id}/decide", data={"decision": "include", "back": "grid"})
    m = fresh(session, eid)
    mailbag = next(a for a in m.articles if "Mailbag" in a.title)
    assert mailbag.included and mailbag.include_overridden
    assert mailbag.retrieval_status == "failed"  # no fixture page exists, and that is shown, not hidden


def test_article_from_other_edition_is_404(client, eid):
    assert client.get(f"/e/{eid}/article/99999").status_code == 404
    assert client.get(f"/e/{eid}/export/download").status_code == 404


def test_html_is_escaped(client, session, eid):
    e = fresh(session, eid)
    a = next(a for a in e.articles if a.included)
    client.post(f"/e/{eid}/article/{a.id}/decide",
                data={"decision": "exclude", "reason": "<script>x</script>", "back": "grid"})
    assert "<script>x</script>" not in client.get(f"/e/{eid}/article/{a.id}").text


def test_retired_summary_and_finish_pages_are_gone(client, eid):
    assert client.get(f"/e/{eid}/summaries").status_code == 404
    assert client.get(f"/e/{eid}/finish").status_code == 404


def test_completed_edition_still_opens(client, session, eid):
    client.post(f"/e/{eid}/review/include-rest")
    e = fresh(session, eid)
    e.status = "complete"
    session.commit()
    entry = client.get(f"/e/{eid}", follow_redirects=False)
    assert entry.status_code == 303
    assert client.get(f"/e/{eid}/review").status_code == 200
    assert client.get(f"/e/{eid}/export").status_code == 200
    editions = client.get("/editions")
    assert editions.status_code == 200 and "Done" in editions.text


def test_sources_page_and_feed_tester(client, monkeypatch):
    import httpx

    from app.services.fetch import Fetcher

    page = client.get("/sources")
    assert page.status_code == 200 and "Publisher sign-in" in page.text and "Seattle Times" in page.text
    feed = (FIXTURES / "sample_feed.xml").read_bytes()

    def fake_fetcher(cfg):
        transport = httpx.MockTransport(lambda req: httpx.Response(200, content=feed))
        return Fetcher(cfg, client=httpx.Client(transport=transport), min_interval=0)

    monkeypatch.setattr("app.routes.sources.Fetcher", fake_fetcher)
    r = client.post("/sources/test-feed", data={"feed_url": "https://rss.app/feeds/test.xml"})
    assert r.status_code == 200 and "Would be imported" in r.text and "Unapproved outlet" in r.text
    assert client.get("/feeds/bundle.xml").status_code == 404  # not built yet in a fresh install
