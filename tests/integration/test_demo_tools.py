"""Start-fresh (archive & reset) and bulk include/exclude on the review grid."""

import re
import sqlite3
from datetime import datetime, timedelta

import pytest

from app.models import Article, Edition, Source
from app.services.collection import collect_from_fixture
from app.services.editions import consume_lookback_override, decide_many
from app.services.reset import ResetRefused, archive_and_reset
from tests.conftest import RUN_DATE


def test_archive_and_reset_keeps_a_copy_and_empties_tables(session, cfg):
    collect_from_fixture(session, cfg, RUN_DATE)
    assert session.query(Article).count() == 5
    r = archive_and_reset(session, cfg, lookback_hours=72)
    assert (r.editions, r.articles, r.lookback_hours) == (1, 5, 72)
    assert session.query(Edition).count() == 0 and session.query(Article).count() == 0
    assert session.query(Source).count() == 0
    # The archive is a complete, readable copy of the old data.
    arch = sqlite3.connect(r.archive_path)
    assert arch.execute("select count(*) from articles").fetchone()[0] == 5
    arch.close()
    # One-time look-back for the next first collection, then back to normal.
    assert consume_lookback_override(cfg) == 72 and consume_lookback_override(cfg) is None


def test_lookback_override_sets_the_next_coverage_window(session, cfg, monkeypatch):
    # After 2 PM Pacific the window is measured from "now" back 48 hours to a fixed 6 AM
    # end time, so the span shrinks below 40 hours. Freeze the clock at 10 AM Pacific.
    frozen_local = datetime(2026, 12, 24, 10, 0, 0, tzinfo=cfg.tz)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return frozen_local.replace(tzinfo=None)
            return frozen_local.astimezone(tz)

    monkeypatch.setattr("app.services.editions.datetime", FrozenDateTime)
    archive_and_reset(session, cfg, lookback_hours=48)
    today = FrozenDateTime.now(cfg.tz).date()
    e = collect_from_fixture(session, cfg, today).edition
    span = e.coverage_end - e.coverage_start
    assert timedelta(hours=40) < span < timedelta(hours=56)  # ~48h back (collection end ~ now or run time)


def test_reset_refused_while_a_job_runs(session, cfg, monkeypatch):
    monkeypatch.setattr("app.services.runner.is_running", lambda: True)
    with pytest.raises(ResetRefused):
        archive_and_reset(session, cfg)


def test_reset_page_requires_typing_reset(client, session, cfg):
    collect_from_fixture(session, cfg, RUN_DATE)
    page = client.get("/reset")
    assert page.status_code == 200 and "archived first" in page.text and "1 edition" in page.text
    r = client.post("/reset", data={"lookback_hours": "48", "confirm": "nope"}, follow_redirects=False)
    assert "Type%20RESET" in r.headers["location"]
    session.expire_all()
    assert session.query(Edition).count() == 1
    r = client.post("/reset", data={"lookback_hours": "48", "confirm": "reset"}, follow_redirects=False)
    assert r.status_code == 303 and "Started%20fresh" in r.headers["location"]
    session.expire_all()
    assert session.query(Edition).count() == 0
    assert "Start fresh" in client.get("/editions").text


def test_decide_many_applies_the_same_rules(session, cfg):
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    pending = [a for a in e.articles if a.review_status == "pending"]
    changed = decide_many(session, e, [a.id for a in pending], include=False, reason="Only a passing mention")
    assert len(changed) == 2
    assert all(not a.included and a.review_status == "reviewed" and a.exclusion_reason == "Only a passing mention"
               for a in pending)
    assert decide_many(session, e, [999999], include=True) == []  # ids from elsewhere are ignored


def test_bulk_ui_include_and_exclude(client, session, cfg):
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    grid = client.get(f"/e/{e.id}/review?tab=todo")
    assert 'id="bulk-form"' in grid.text and "Include selected" in grid.text
    ids = [int(x) for x in re.findall(r'name="ids" value="(\d+)" form="bulk-form"', grid.text)]
    assert len(ids) == 2

    r = client.post(f"/e/{e.id}/review/bulk", data={"ids": ids[:1], "action": "exclude",
                                                    "reason": "Not about the Seahawks", "tab": "todo"},
                    follow_redirects=False)
    assert "Excluded%201%20article" in r.headers["location"]
    r = client.post(f"/e/{e.id}/review/bulk", data={"ids": ids[1:], "action": "include", "tab": "todo"},
                    follow_redirects=False)
    assert "Included%201%20article" in r.headers["location"]
    session.expire_all()
    arts = {a.id: a for a in session.get(Edition, e.id).articles}
    assert not arts[ids[0]].included and arts[ids[0]].exclusion_reason == "Not about the Seahawks"
    assert arts[ids[1]].included and arts[ids[1]].review_status == "reviewed"

    none = client.post(f"/e/{e.id}/review/bulk", data={"action": "include"}, follow_redirects=False)
    assert "Select%20one%20or%20more" in none.headers["location"]


def test_bulk_include_of_filtered_items_fetches_them(client, session, cfg):
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    mailbag = next(a for a in e.articles if "Mailbag" in a.title)
    client.post(f"/e/{e.id}/review/bulk", data={"ids": [mailbag.id], "action": "include", "tab": "filtered"})
    session.expire_all()
    m = session.get(Article, mailbag.id)
    assert m.included and m.include_overridden and m.retrieval_status == "failed"  # attempted; no fixture page
