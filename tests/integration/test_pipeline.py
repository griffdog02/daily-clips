"""Service-level fixture flow: RSS -> edition -> AI import -> outputs, plus idempotency."""

import json

from app.models import Edition
from app.services.ai.manual import build_fixture_response, build_package, import_response
from app.services.documents import generate_outputs
from app.services.editions import collect_from_fixture, ordered_included, update_article_review
from tests.conftest import FIXTURES, RUN_DATE


def _collect(session, cfg):
    return collect_from_fixture(session, cfg, RUN_DATE)


def test_rss_fixture_to_persisted_edition(session, cfg):
    result = _collect(session, cfg)
    e = result.edition
    assert result.new_articles == 5
    assert (e.discovered_count, e.included_count, e.excluded_count) == (5, 2, 3)
    assert e.status == "ready_for_ai"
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
    update_article_review(session, a, included=True, exclusion_reason="", bullets_text="Mine.\nAlso mine.")
    again = _collect(session, cfg)
    assert again.new_articles == 0 and again.already_present == 5
    assert session.query(Edition).count() == 1
    session.refresh(a)
    assert a.summary_bullets == ["Mine.", "Also mine."]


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
    _collect(session, cfg)
    e2 = collect_from_fixture(session, cfg, date(2026, 12, 2)).edition
    assert e2.included_count == 0
    assert sum("Previously processed" in (a.exclusion_reason or "") for a in e2.articles) == 2
    # Coverage window chains from the previous successful edition.
    e1 = session.query(Edition).filter_by(run_date=RUN_DATE).one()
    assert e2.coverage_start == e1.coverage_end


def test_package_contains_ids_schema_and_body(session, cfg):
    e = _collect(session, cfg).edition
    pkg = build_package(e, cfg)
    for a in ordered_included(e):
        assert f'"articleId": {a.id}' in pkg
    assert "exactly 2" in pkg and '"articleSummaries"' in pkg and "Malik Ostrander" in pkg
    assert "Mailbag" not in pkg  # excluded articles never go to AI


def test_prompt_is_split_into_parts_and_imported_part_by_part(session, cfg):
    from app.services.ai.manual import build_parts, build_themes_prompt

    e = _collect(session, cfg).edition
    cfg.file.ai.max_prompt_chars = 4000  # force one article per part
    parts = build_parts(e, cfg)
    assert [len(p.articles) for p in parts] == [1, 1] and "part 1 of 2" in parts[0].text
    full = json.loads(build_fixture_response(e, FIXTURES / "sample_ai_response.yaml"))
    first_id = parts[0].articles[0].id
    part1 = {"articleSummaries": [s for s in full["articleSummaries"] if s["articleId"] == first_id]}
    res = import_response(session, cfg, e, json.dumps(part1))
    assert res.ok and len(res.missing) == 1
    parts = build_parts(e, cfg)
    assert [p.done for p in parts] == [True, False]
    # Stage B is built from approved bullets only, never the article bodies.
    themes = build_themes_prompt(e, cfg)
    assert '"primaryThemes"' in themes and "Malik Ostrander" in themes and "RENTON" not in themes


def test_overlong_article_is_trimmed_in_prompt_only(session, cfg):
    from app.services.ai.manual import TRIM_NOTE, build_parts

    e = _collect(session, cfg).edition
    st = ordered_included(e)[0]
    st.body_text = "\n\n".join(f"Paragraph {i} " + "word " * 80 for i in range(400))
    session.commit()
    cfg.file.ai.max_prompt_chars = 20000
    parts = build_parts(e, cfg)
    assert all(len(p.text) <= 20000 for p in parts), [len(p.text) for p in parts]
    assert TRIM_NOTE in parts[0].text and len(st.body_text) > 100000


def test_invalid_import_changes_nothing_and_is_recorded(session, cfg):
    e = _collect(session, cfg).edition
    a = ordered_included(e)[0]
    bad = json.dumps({"articleSummaries": [{"articleId": a.id, "relevant": True, "reason": "x",
                                            "bullets": ["only one"]}]})
    res = import_response(session, cfg, e, bad)
    assert not res.ok
    session.refresh(a)
    assert a.summary_bullets == [] and a.ai_status == "pending"
    assert e.ai_errors and e.status == "ready_for_ai"


def test_not_relevant_ai_decision_is_flagged_not_applied(session, cfg):
    """AI proposes; PR decides. A 'not relevant' verdict is flagged, never silently excluded."""
    e = _collect(session, cfg).edition
    st, espn = ordered_included(e)
    raw = json.loads(build_fixture_response(e, FIXTURES / "sample_ai_response.yaml"))
    for s in raw["articleSummaries"]:
        if s["articleId"] == espn.id:
            s.update(relevant=False, reason="Passing mention only", bullets=[], excerptCandidates=[])
    assert import_response(session, cfg, e, json.dumps(raw)).ok
    session.refresh(espn)
    assert espn.included and espn.ai_status == "not_relevant"
    assert espn.relevance_reason == "Passing mention only"


def test_full_flow_generates_valid_outputs(session, cfg):
    e = _collect(session, cfg).edition
    assert import_response(session, cfg, e, build_fixture_response(e, FIXTURES / "sample_ai_response.yaml")).ok
    assert e.status == "ready_for_review" and len(e.themes) == 2
    gen = generate_outputs(session, cfg, e)
    assert gen.ok, gen.errors
    assert e.status == "generated"
    assert {p.name for p in gen.paths.values()} == {
        "Daily Clips - 2026-12-01.docx", "Daily Clips - 2026-12-01.html",
        "Daily Clips - 2026-12-01.txt", "Processing Report - 2026-12-01.txt"}
    assert all(p.exists() for p in gen.paths.values())
    types = sorted(a.type for a in e.artifacts)
    assert types == ["ai_response", "docx", "html", "report", "txt"]

    html = next(p for p in gen.paths.values() if p.suffix == ".html").read_text(encoding="utf-8")
    assert "Primary Themes" in html and "Notable Excerpts" in html
    assert 'href="https://seattletimes.com/sports/seahawks/fixture-rookie-pass-rusher-december-push"' in html
    assert "Mailbag" not in html
    txt = next(p for p in gen.paths.values() if p.name.startswith("Daily Clips") and p.suffix == ".txt")
    lines = txt.read_text(encoding="utf-8").splitlines()
    i = lines.index("Seahawks lean on rookie pass rusher as December push begins")
    assert lines[i + 1].startswith("https://seattletimes.com/")  # URL on its own line after title
    report = next(p for p in gen.paths.values() if p.name.startswith("Processing")).read_text(encoding="utf-8")
    for needle in ("COVERAGE", "EXCLUSIONS", "Unapproved outlet", "Short article", "PASS", "sha256="):
        assert needle in report


def test_review_edit_after_generation_marks_outputs_stale(session, cfg):
    e = _collect(session, cfg).edition
    import_response(session, cfg, e, build_fixture_response(e, FIXTURES / "sample_ai_response.yaml"))
    assert generate_outputs(session, cfg, e).ok
    a = ordered_included(e)[0]
    update_article_review(session, a, included=True, exclusion_reason="", bullets_text="Edited one.\nEdited two.")
    assert e.outputs_stale and e.status == "ready_for_review"
    gen = generate_outputs(session, cfg, e)
    assert gen.ok and not e.outputs_stale
    assert "Edited one." in next(p for p in gen.paths.values() if p.suffix == ".html").read_text(encoding="utf-8")


def test_generation_blocked_without_bullets(session, cfg):
    e = _collect(session, cfg).edition
    gen = generate_outputs(session, cfg, e)
    assert not gen.ok and any("0 summary bullets" in err for err in gen.errors)
