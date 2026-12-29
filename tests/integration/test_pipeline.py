"""Service-level fixture flow: RSS -> edition, plus idempotency."""

from app.models import Edition
from app.services.editions import (
    collect_from_fixture,
    decide_article,
    include_remaining,
    lookback_start,
    ordered_included,
)
from tests.conftest import FIXTURES, RUN_DATE


def _collect(session, cfg):
    return collect_from_fixture(session, cfg, RUN_DATE)


def test_rss_fixture_to_persisted_edition(session, cfg):
    result = _collect(session, cfg)
    e = result.edition
    assert result.new_articles == 5
    assert (e.discovered_count, e.included_count, e.excluded_count) == (5, 2, 3)
    assert e.status == "ready_for_review"
    included = ordered_included(e)
    assert [a.outlet for a in included] == ["Seattle Times", "ESPN"]  # source priority order
    st = included[0]
    assert st.retrieval_status == "succeeded" and st.word_count > 250
    assert "Advertisement" not in st.body_text and "newsletter" not in st.body_text.lower()
    assert "utm_" not in st.canonical_url
    espn = included[1]
    assert any("Short article" in w for w in espn.warnings)
    reasons = sorted(a.exclusion_reason for a in e.articles if not a.included)
    assert any("Mailbag" in r or "mailbag" in r for r in reasons)
    assert any("Media item" in r for r in reasons)
    assert any("Unapproved outlet" in r for r in reasons)


def test_rerun_is_idempotent_and_keeps_edits(session, cfg):
    e = _collect(session, cfg).edition
    a = ordered_included(e)[0]
    decide_article(session, a, True)
    again = _collect(session, cfg)
    assert again.new_articles == 0 and again.already_present == 5
    assert session.query(Edition).count() == 1
    session.refresh(a)
    assert a.included and a.review_status == "reviewed"


def test_missing_fixture_page_is_visible_failure(session, cfg, tmp_path):
    feed = (FIXTURES / "sample_feed.xml").read_text(encoding="utf-8").replace(
        "fixture-seahawks-injury-report", "fixture-page-that-does-not-exist")
    p = tmp_path / "feed.xml"
    p.write_text(feed, encoding="utf-8")
    e = collect_from_fixture(session, cfg, RUN_DATE, feed_path=p).edition
    failed = [a for a in e.articles if a.retrieval_status == "failed"]
    assert len(failed) == 1 and failed[0].included
    assert e.status == "needs_attention" and "failed retrieval" in e.status_detail


def test_unreadable_feed_fails_loudly(session, cfg, tmp_path):
    result = collect_from_fixture(session, cfg, RUN_DATE, feed_path=tmp_path / "missing.xml")
    assert result.errors and result.edition.status == "failed"


def test_previously_processed_excluded_next_day(session, cfg):
    from datetime import date
    e1 = _collect(session, cfg).edition
    include_remaining(session, e1)
    e2 = collect_from_fixture(session, cfg, date(2026, 12, 2)).edition
    assert e2.included_count == 0
    assert sum("Previously processed" in (a.exclusion_reason or "") for a in e2.articles) == 2
    # The timeframe is fixed: 6 AM the day before, whatever the previous edition covered.
    e1 = session.query(Edition).filter_by(run_date=RUN_DATE).one()
    assert e2.coverage_start == lookback_start(cfg, e2.run_date, 24)
