import json

import pytest

from app.services.ai.validation import ArticleRef, validate_response

BODY_1 = "Paragraph one.\n\n> \"He studies like a veteran,\" Varga said.\n\nMore text here."
BODY_2 = "The center was limited with a knee issue on Wednesday."
REFS = {
    1: ArticleRef(1, "One", BODY_1, required=True),
    2: ArticleRef(2, "Two", BODY_2, required=True),
}
LIMITS = dict(bullets_per_article=2, max_themes=5, max_bullets_per_theme=2)


def summary(aid, bullets=2, excerpts=(), relevant=True):
    return {"articleId": aid, "relevant": relevant, "reason": "Seahawks reporting",
            "bullets": [f"Point {i}." for i in range(bullets)], "excerptCandidates": list(excerpts)}


def resp(*summaries, themes=None):
    body = {"articleSummaries": list(summaries)}
    if themes is not None:
        body["primaryThemes"] = themes
    return json.dumps(body)


def scopes(result):
    return {(i.scope, i.message.split(" ")[0]) for i in result.issues}


def test_valid_response():
    r = validate_response(resp(summary(1, excerpts=["He studies like a veteran,"]), summary(2),
                               themes=[{"theme": "Health", "bullets": ["a", "b"]}]), REFS, **LIMITS)
    assert r.ok, r.issues
    assert r.themes_provided


def test_code_fenced_json_is_accepted():
    raw = "```json\n" + resp(summary(1), summary(2)) + "\n```"
    assert validate_response(raw, REFS, **LIMITS).ok


def test_malformed_json_reports_position():
    r = validate_response('{"articleSummaries": [', REFS, **LIMITS)
    assert not r.ok and "Not valid JSON" in r.issues[0].message


def test_unknown_and_duplicate_ids():
    r = validate_response(resp(summary(1), summary(1), summary(2), summary(99)), REFS, **LIMITS)
    msgs = [(i.scope, i.message) for i in r.issues]
    assert ("article 1", "Duplicate article ID") in msgs
    assert any(s == "article 99" and "Unknown" in m for s, m in msgs)


def test_missing_required_article_when_require_all():
    r = validate_response(resp(summary(1)), REFS, **LIMITS, require_all=True)
    assert any(i.scope == "article 2" and "Missing" in i.message for i in r.issues)


def test_partial_answer_accepted_and_missing_reported():
    r = validate_response(resp(summary(1)), REFS, **LIMITS)
    assert r.ok and r.missing == [2]


def test_themes_only_answer():
    r = validate_response(json.dumps({"primaryThemes": [{"theme": "QB", "bullets": ["a"]}]}), REFS, **LIMITS)
    assert r.ok and r.themes_provided and r.missing == [1, 2]


def test_empty_answer_rejected():
    r = validate_response(json.dumps({"articleSummaries": []}), REFS, **LIMITS)
    assert not r.ok and "didn't contain" in r.issues[0].message


def test_already_summarized_article_is_optional():
    refs = {1: REFS[1], 2: ArticleRef(2, "Two", BODY_2, required=False)}
    assert validate_response(resp(summary(1)), refs, **LIMITS).ok


@pytest.mark.parametrize("n", [1, 3])
def test_exact_bullet_count(n):
    r = validate_response(resp(summary(1, bullets=n), summary(2)), REFS, **LIMITS)
    assert any(i.scope == "article 1" and "exactly 2" in i.message for i in r.issues)


def test_five_bullet_configuration():
    limits = {**LIMITS, "bullets_per_article": 5}
    assert validate_response(resp(summary(1, 5), summary(2, 5)), REFS, **limits).ok


def test_irrelevant_article_may_have_no_bullets():
    assert validate_response(resp(summary(1, bullets=0, relevant=False), summary(2)), REFS, **LIMITS).ok


def test_excerpt_must_be_verbatim():
    r = validate_response(resp(summary(1, excerpts=["He studies like a pro"]), summary(2)), REFS, **LIMITS)
    assert any("verbatim" in i.message for i in r.issues)


def test_excerpt_tolerates_smart_quotes_and_whitespace():
    r = validate_response(resp(summary(1, excerpts=["“He studies  like a veteran,” Varga said."]),
                               summary(2)), REFS, **LIMITS)
    assert r.ok, r.issues


def test_theme_limits():
    themes = [{"theme": f"T{i}", "bullets": ["a"]} for i in range(6)]
    themes[0]["bullets"] = ["a", "b", "c"]
    r = validate_response(resp(summary(1), summary(2), themes=themes), REFS, **LIMITS)
    msgs = " | ".join(i.message for i in r.issues)
    assert "maximum is 5" in msgs and "1-2 bullets" in msgs


def test_types_and_extra_fields_rejected():
    bad = summary(1)
    bad["articleId"] = "1"  # string, not int
    extra = summary(2)
    extra["confidence"] = 0.9
    r = validate_response(resp(bad, extra), REFS, **LIMITS)
    assert len([i for i in r.issues if i.scope.startswith("article")]) >= 2


def test_overlong_bullet_rejected():
    s = summary(1)
    s["bullets"][0] = "x" * 401
    assert not validate_response(resp(s, summary(2)), REFS, **LIMITS).ok


def test_missing_themes_key_means_keep_existing():
    r = validate_response(resp(summary(1), summary(2)), REFS, **LIMITS)
    assert r.ok and not r.themes_provided
