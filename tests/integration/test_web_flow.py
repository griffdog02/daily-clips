"""The PR morning workflow end to end through the HTTP UI (fixture data, no JavaScript)."""

import re

import pytest

from app.models import Edition
from app.services.ai.manual import build_fixture_response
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
    page = client.get("/")
    assert "Collect today" in page.text


def test_collect_button_starts_background_run(client, monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.runner.start_collection", lambda d: calls.append(d) or True)
    r = client.post("/collect", follow_redirects=False)
    assert r.status_code == 303 and len(calls) == 1
    monkeypatch.setattr("app.services.runner.start_collection", lambda d: False)
    r = client.post("/collect", follow_redirects=False)
    assert "already running" in r.headers["location"].replace("%20", " ")


def test_full_morning_flow(client, session, eid):
    # Entry point routes to the current step.
    assert client.get(f"/e/{eid}", follow_redirects=False).headers["location"] == f"/e/{eid}/review"

    review = client.get(f"/e/{eid}/review")
    assert review.status_code == 200
    assert "To review" in review.text and "state-pending" in review.text
    assert review.text.count('class="art-card') == 2  # two qualifying fixture articles

    filtered = client.get(f"/e/{eid}/review?tab=filtered")
    assert "Unapproved outlet" in filtered.text and "state-filtered" in filtered.text

    e = fresh(session, eid)
    st = next(a for a in e.articles if a.outlet == "Seattle Times")
    espn = next(a for a in e.articles if a.outlet == "ESPN")

    page = client.get(f"/e/{eid}/article/{st.id}?tab=todo")
    assert "Malik Ostrander" in page.text and "✓ Include" in page.text and "Exclude this article" in page.text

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

    # Summaries: bad answer is rejected with friendly per-article errors; nothing changes.
    bad = client.post(f"/e/{eid}/summaries/import", data={"response_text": "not json"})
    assert bad.status_code == 422 and "nothing was changed" in bad.text and "the expected format" in bad.text
    e = fresh(session, eid)
    ok = client.post(f"/e/{eid}/summaries/import",
                     data={"response_text": build_fixture_response(e, FIXTURES / "sample_ai_response.yaml")},
                     follow_redirects=False)
    assert ok.status_code == 303
    summaries = client.get(f"/e/{eid}/summaries")
    assert "Defense getting healthier" in summaries.text and "Next: create Daily Clips" in summaries.text

    # Edit one summary from the summaries page.
    r = client.post(f"/e/{eid}/article/{st.id}/summary",
                    data={"bullets": "Edited bullet one.\nEdited bullet two.", "back": "summaries"},
                    follow_redirects=False)
    assert "/summaries" in r.headers["location"]

    # Themes over the limit are rejected.
    assert client.post(f"/e/{eid}/themes", data={"theme_0": "X", "bullets_0": "a\nb\nc"}).status_code == 422

    # Create, preview, download, done.
    assert client.post(f"/e/{eid}/finish/generate", follow_redirects=False).status_code == 303
    fin = client.get(f"/e/{eid}/finish")
    assert "Copy email" in fin.text and "Edited bullet one." in fin.text and "Word document" in fin.text
    docx_id = re.search(rf'/e/{eid}/files/(\d+)"[^>]*>\s*<span class="tile-icon t-docx', fin.text).group(1)
    dl = client.get(f"/e/{eid}/files/{docx_id}")
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    assert client.post(f"/e/{eid}/finish/complete", data={"reviewed_by": "PR"}, follow_redirects=False).status_code == 303
    assert fresh(session, eid).status == "complete"
    assert "done" in client.get("/").text.lower()


def test_generate_blocked_while_articles_pending(client, eid):
    r = client.post(f"/e/{eid}/finish/generate")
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
    assert client.get(f"/e/{eid}/files/99999").status_code == 404


def test_html_is_escaped(client, session, eid):
    e = fresh(session, eid)
    a = next(a for a in e.articles if a.included)
    client.post(f"/e/{eid}/article/{a.id}/summary", data={"bullets": "<script>x</script>\nb"})
    assert "<script>x</script>" not in client.get(f"/e/{eid}/article/{a.id}").text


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
