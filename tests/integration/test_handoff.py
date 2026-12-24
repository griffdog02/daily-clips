"""Handoff export: version 1 JSON, review gates, and source status."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from app.models import ArtifactType
from app.services.collection import collect_from_fixture, collect_live
from app.services.editions import decide_article, include_remaining
from app.services.fetch import Fetcher
from app.services.handoff import (
    TEXT_BYTE_LIMIT,
    HandoffDocument,
    export_blockers,
    export_handoff,
    handoff_filename,
)
from tests.conftest import RUN_DATE
from tests.live_support import FakeWeb


def _review_all(session, edition, *, include=True):
    include_remaining(session, edition)
    session.refresh(edition)
    if not include:
        for a in list(edition.articles):
            if a.review_status == "reviewed" and a.included:
                decide_article(session, a, False, "Not about the Seahawks")
        session.refresh(edition)


def test_export_matches_version_1_and_times_end_in_z(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    _review_all(session, edition)
    result = export_handoff(session, cfg, edition)
    assert result.ok, result.errors
    assert result.path is not None and result.path.name == handoff_filename(RUN_DATE)
    raw = json.loads(result.path.read_text(encoding="utf-8"))
    doc = HandoffDocument.model_validate(raw)
    assert doc.format == "daily-clips-handoff" and doc.version == 1
    assert doc.exportedAt.endswith("Z")
    assert doc.edition.date == "2026-12-01"
    for stamp in (doc.edition.coverageStart, doc.edition.coverageEnd, doc.edition.collectedAt):
        assert stamp is None or stamp.endswith("Z")
    included = [a for a in doc.articles if a.decision == "included"]
    assert [a.position for a in included] == list(range(1, len(included) + 1))
    assert all(a.publishedAt is None or a.publishedAt.endswith("Z") for a in doc.articles)
    assert all(a.canonicalUrl and "utm_" not in a.canonicalUrl for a in doc.articles)
    assert {a.type for a in edition.artifacts} >= {ArtifactType.HANDOFF}
    assert edition.status == "exported" and edition.generated_at is not None


def test_undecided_articles_block_export_and_are_never_included(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    pending = [a for a in edition.articles if a.review_status == "pending"]
    assert pending and all(a.included for a in pending)  # default True before review
    blockers = export_blockers(edition)
    assert any("need a decision" in e for e in blockers)
    result = export_handoff(session, cfg, edition)
    assert not result.ok
    # Decide only one pending article; the other remains undecided and still blocks.
    decide_article(session, pending[0], True)
    session.refresh(edition)
    result = export_handoff(session, cfg, edition)
    assert not result.ok
    assert any("need a decision" in e for e in result.errors)


def test_zero_included_articles_block_export(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    _review_all(session, edition, include=False)
    result = export_handoff(session, cfg, edition)
    assert not result.ok
    assert any("At least one article must be included" in e for e in result.errors)


def test_excluded_and_filtered_articles_carry_reason_and_no_text(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    pending = [a for a in edition.articles if a.review_status == "pending"]
    decide_article(session, pending[0], True)
    decide_article(session, pending[1], False, "Only a passing mention")
    session.refresh(edition)
    result = export_handoff(session, cfg, edition)
    assert result.ok, result.errors
    by_decision = {}
    for article in result.document.articles:
        by_decision.setdefault(article.decision, []).append(article)
    assert by_decision["included"]
    for article in by_decision["excluded"] + by_decision["filtered"]:
        assert article.reason
        assert article.text is None
        assert article.position is None
    excluded = next(a for a in by_decision["excluded"] if a.reason == "Only a passing mention")
    assert excluded.decision == "excluded"
    assert any(a.decision == "filtered" for a in result.document.articles)


def test_included_article_without_text_still_exports_with_error(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    mailbag = next(a for a in edition.articles if "Mailbag" in a.title)
    decide_article(session, mailbag, True)
    from app.services.collection import retry_article

    retry_article(session, cfg, mailbag)
    _review_all(session, edition)
    session.refresh(edition)
    mailbag = next(a for a in edition.articles if "Mailbag" in a.title)
    assert mailbag.included and mailbag.retrieval_status == "failed"
    result = export_handoff(session, cfg, edition)
    assert result.ok, result.errors
    exported = next(a for a in result.document.articles if a.canonicalUrl == mailbag.canonical_url)
    assert exported.decision == "included"
    assert exported.text is None
    assert exported.textError


def test_blocked_source_exports_as_blocked_not_no_new(tmp_path: Path, monkeypatch):
    from app.settings import REPO_ROOT, get_config
    from app import db as dbmod
    from tests.live_support import SOURCES_YAML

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
    live_cfg = get_config()
    live_cfg.file.app.browser_profile_dir = tmp_path / "browser-profile"
    dbmod.run_migrations()
    web = FakeWeb(datetime.now(UTC).replace(tzinfo=None))
    try:
        with dbmod.session_factory()() as live_session:
            today = datetime.now(live_cfg.tz).date()
            fetcher = Fetcher(live_cfg.collection, client=web.client(), min_interval=0)
            edition = collect_live(live_session, live_cfg, today, fetcher=fetcher).edition
            include_remaining(live_session, edition)
            live_session.refresh(edition)
            result = export_handoff(live_session, live_cfg, edition)
            assert result.ok, result.errors
            blocked = next(s for s in result.document.sources if s.key == "blocked")
            assert blocked.status == "blocked"
            assert blocked.status != "no_new"
    finally:
        dbmod.dispose_engines()
        get_config.cache_clear()


def test_oversized_article_text_is_reported(session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    _review_all(session, edition)
    article = next(a for a in edition.articles if a.included and a.review_status == "reviewed")
    article.body_text = "word " * (TEXT_BYTE_LIMIT // 4)
    session.commit()
    result = export_handoff(session, cfg, edition)
    assert result.ok, result.errors
    assert article.title in result.oversized


def test_export_page_shows_counts_and_download(client, session, cfg):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    page = client.get(f"/e/{edition.id}/export")
    assert page.status_code == 200
    assert "still need a decision" in page.text or "need a decision" in page.text
    blocked = client.post(f"/e/{edition.id}/export")
    assert blocked.status_code == 422
    _review_all(session, edition)
    exported = client.post(f"/e/{edition.id}/export", follow_redirects=False)
    assert exported.status_code == 303
    page = client.get(f"/e/{edition.id}/export")
    assert "Last exported" in page.text and "Download" in page.text
    dl = client.get(f"/e/{edition.id}/export/download")
    assert dl.status_code == 200 and dl.content[:1] == b"{"
    home = client.get("/")
    # Fixture edition is dated 2026-12-01, so Today may not show it; the export page is the contract.
    assert "Export" in client.get(f"/e/{edition.id}/review").text


def test_late_story_after_export_marks_handoff_stale(session, cfg, tmp_path):
    edition = collect_from_fixture(session, cfg, RUN_DATE).edition
    _review_all(session, edition)
    first = export_handoff(session, cfg, edition)
    assert first.ok, first.errors
    decided = {a.canonical_url: (a.included, a.review_status, a.exclusion_reason) for a in edition.articles}

    # Same feed again: decisions survive and the export stays current.
    again = collect_from_fixture(session, cfg, RUN_DATE)
    assert again.new_articles == 0 and not again.errors
    session.refresh(edition)
    assert {a.canonical_url: (a.included, a.review_status, a.exclusion_reason) for a in edition.articles} == decided
    assert not edition.outputs_stale

    extra = (cfg.resolve(cfg.rss.fixture_path).read_text(encoding="utf-8")
             .replace("</channel>",
                      "<item><title>Seahawks add veteran safety before kickoff</title>"
                      "<link>https://www.seattletimes.com/sports/seahawks/fixture-late-safety-signing/</link>"
                      "<dc:creator>Late Desk</dc:creator>"
                      "<pubDate>Tue, 01 Dec 2026 20:00:00 GMT</pubDate></item></channel>"))
    feed = tmp_path / "late.xml"
    feed.write_text(extra, encoding="utf-8")
    late = collect_from_fixture(session, cfg, RUN_DATE, feed_path=feed)
    assert late.new_articles == 1 and not late.errors
    session.refresh(edition)
    new = next(a for a in edition.articles if "late-safety" in a.canonical_url)
    assert new.review_status == "pending"
    assert edition.outputs_stale
    for url, state in decided.items():
        art = next(a for a in edition.articles if a.canonical_url == url)
        assert (art.included, art.review_status, art.exclusion_reason) == state

    blocked = export_handoff(session, cfg, edition)
    assert not blocked.ok
    decide_article(session, new, True)
    session.refresh(edition)
    second = export_handoff(session, cfg, edition)
    assert second.ok, second.errors
    assert any(a.canonicalUrl == new.canonical_url and a.decision == "included" for a in second.document.articles)
    assert not edition.outputs_stale


def test_cli_demo_exports_handoff(cfg, tmp_path, monkeypatch):
    from app.jobs.run_edition import main

    monkeypatch.setenv("DAILYCLIPS_CONFIG_FILE", "config/config.example.yaml")
    code = main(["--demo", "--date", "2026-12-01"])
    assert code == 0
    out = cfg.output_dir / "2026-12-01" / handoff_filename(RUN_DATE)
    assert out.exists()
    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["format"] == "daily-clips-handoff" and raw["version"] == 1
    assert any(a["decision"] == "included" for a in raw["articles"])
