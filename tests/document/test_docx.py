"""DOCX structure tests: one-column summary, then one new-page two-column section per article."""

from datetime import UTC, date, datetime

import pytest
from docx import Document
from docx.enum.section import WD_SECTION

from app.models import Article, Edition, Source
from app.services.documents import (
    STYLE_ARTICLE_QUOTE,
    STYLE_ARTICLE_SUBHEAD,
    build_docx,
    generate_outputs,
    get_columns,
    validate_docx,
)
from app.services.editions import ordered_included
from tests.conftest import set_bullets

BODY = """Opening paragraph about the Seahawks.

## A subhead

> "A quoted line," the coach said.

- Stat one
- Stat two

""" + "\n\n".join(f"Paragraph {i} " + "word " * 60 + "end." for i in range(12))


def make_edition(session, n: int, bullets: int, excluded: int = 1) -> Edition:
    src = Source(key="t", name="Test Outlet", canonical_domains=["example.com"], priority=1)
    e = Edition(run_date=date(2026, 12, 1), status="ready_for_review", ai_errors=[])
    session.add_all([src, e])
    for i in range(n + excluded):
        is_excluded = i >= n
        session.add(Article(
            edition=e, source=src, position=i, feed_url=f"https://example.com/{i}",
            canonical_url=f"https://example.com/{i}", title=f"Article number {i:02d}",
            outlet="Test Outlet", author=f"Writer {i}",
            published_at=datetime(2026, 12, 1, 8, i % 60, tzinfo=UTC).replace(tzinfo=None),
            body_text=BODY, retrieval_status="succeeded", ai_status="imported",
            included=not is_excluded, exclusion_reason="Test exclusion" if is_excluded else None,
            summary_bullets=[f"Bullet {b} for {i}." for b in range(bullets)], warnings=[], excerpt_candidates=[],
        ))
    session.commit()
    session.refresh(e)
    return e


@pytest.mark.parametrize("n", [1, 20, 50])
@pytest.mark.parametrize("bullets", [2, 5])
def test_structure_counts_and_bullets(session, cfg, n, bullets):
    set_bullets(cfg, bullets)
    e = make_edition(session, n, bullets)
    gen = generate_outputs(session, cfg, e)
    assert gen.ok, gen.errors
    path = next(p for p in gen.paths.values() if p.suffix == ".docx")
    articles = ordered_included(e)
    assert validate_docx(path, articles, bullets, ["Article number %02d" % n]) == []

    doc = Document(str(path))
    assert len(doc.sections) == n + 1
    assert get_columns(doc.sections[0]) == 1
    for sec in doc.sections[1:]:
        assert sec.start_type == WD_SECTION.NEW_PAGE and get_columns(sec) == 2
    text = "\n".join(p.text for p in doc.paragraphs)
    assert text.startswith("CLIPS SUMMARY – December 1, 2026")
    assert "Article number %02d" % n not in text  # excluded article absent


def test_subheads_quotes_lists_preserved(session, cfg):
    e = make_edition(session, 1, 2)
    doc = build_docx(e, ordered_included(e), cfg)
    styles = {(p.style.name, p.text) for p in doc.paragraphs}
    assert (STYLE_ARTICLE_SUBHEAD, "A subhead") in styles
    assert (STYLE_ARTICLE_QUOTE, '"A quoted line," the coach said.') in styles
    assert ("List Bullet", "Stat one") in styles


def test_validator_detects_wrong_bullets_and_missing_article(session, cfg, tmp_path):
    e = make_edition(session, 2, 2)
    arts = ordered_included(e)
    path = tmp_path / "x.docx"
    build_docx(e, arts, cfg).save(str(path))
    assert any("expected 5" in p for p in validate_docx(path, arts, 5))
    assert any("Expected 2 sections" in p for p in validate_docx(path, arts[:1], 2))


def test_validator_detects_corrupt_file(tmp_path):
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a zip")
    assert "could not be opened" in validate_docx(bad, [], 2)[0]
