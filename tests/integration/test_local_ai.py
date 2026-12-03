"""Local AI drafting against a fake Ollama server (no model or install needed)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.models import Edition
from app.services.ai.local import OllamaClient, draft_stats, draft_summaries, extract_quotes
from app.services.cleanup import plain_text
from app.services.collection import collect_from_fixture
from app.services.editions import decide_article, include_remaining, ordered_included, save_summary
from tests.conftest import RUN_DATE


DEFAULT_BULLETS = ["The Seahawks made a roster move on Wednesday.", "The team expects the player to help right away."]


class FakeOllama:
    """Mimics /api/tags and /api/chat. `replies` is a list of bullet lists returned in order."""

    def __init__(self, models=("qwen3:4b",), replies=None, relevant=True, think_unsupported=False, down=False):
        self.models = list(models)
        self.replies = list(replies or [])
        self.relevant = relevant
        self.think_unsupported = think_unsupported
        self.down = down
        self.chat_payloads: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in self.models]})
        payload = json.loads(request.content)
        self.chat_payloads.append(payload)
        if self.think_unsupported and "think" in payload:
            return httpx.Response(400, json={"error": "model does not support think"})
        bullets = self.replies.pop(0) if self.replies else list(DEFAULT_BULLETS)
        content = json.dumps({"relevant": self.relevant, "reason": "Seahawks news", "bullets": bullets})
        return httpx.Response(200, json={"model": payload["model"], "message": {"role": "assistant", "content": content}})

    def client(self, cfg, model: str | None = None) -> OllamaClient:
        return OllamaClient(cfg.ai.local, client=httpx.Client(transport=httpx.MockTransport(self.handler)),
                            model=model)


def reviewed_edition(session, cfg) -> Edition:
    """Fixture edition after PR has reviewed it (drafting only runs once every article has a decision)."""
    cfg.file.ai.mode = "local"
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    include_remaining(session, e)
    return e


@pytest.fixture
def edition(session, cfg) -> Edition:
    return reviewed_edition(session, cfg)


def test_extract_quotes_are_verbatim(edition):
    st = ordered_included(edition)[0]
    quotes = extract_quotes(st.body_text)
    assert quotes and quotes[0].startswith("He doesn't play like a rookie anymore")
    body = plain_text(st.body_text)
    assert all(q in body for q in quotes)


def test_status_messages(cfg):
    cfg.file.ai.mode = "local"
    assert not FakeOllama(down=True).client(cfg).status().reachable
    missing = FakeOllama(models=["llama3:8b"]).client(cfg).status()
    assert missing.reachable and not missing.model_ready and "ollama pull qwen3:4b" in missing.message
    assert FakeOllama().client(cfg).status().ok


def test_drafts_all_articles_and_tracks_rewrites(session, cfg, edition):
    fake = FakeOllama()
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg))
    assert run.drafted == 2 and not run.failed
    for a in ordered_included(edition):
        assert a.summary_bullets == DEFAULT_BULLETS
        assert a.ai_draft_bullets == a.summary_bullets and a.ai_model == "qwen3:4b"
        assert a.ai_status == "imported" and a.ai_duration_ms is not None
    # Quotes came from the article, not the model, and passed verbatim validation.
    assert ordered_included(edition)[0].excerpt_candidates
    # Request shape: schema-constrained JSON with exactly N bullets, thinking off, body included.
    p = fake.chat_payloads[0]
    assert p["format"]["properties"]["bullets"]["minItems"] == 2 and p["think"] is False and not p["stream"]
    assert "Article:" in p["messages"][1]["content"]
    assert any(a.type == "ai_response" for a in edition.artifacts)

    # PR rewrites one draft -> 50% rewrite rate.
    save_summary(session, ordered_included(edition)[0], "My own bullet.\nAnother one.")
    s = draft_stats(edition)
    assert (s.drafted, s.rewritten, s.rewrite_pct) == (2, 1, 50)


def test_bad_reply_is_retried_then_reported(session, cfg, edition):
    # Article 1: bad then good. Article 2: bad twice -> failure recorded, nothing saved.
    fake = FakeOllama(replies=[["only one"], ["The fixed first bullet reads like a sentence.", "The fixed second bullet also reads well."], ["x" * 500, "y"], ["", "z"]])
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg))
    assert run.drafted == 1 and len(run.failed) == 1
    failed_id = run.failed[0][0]
    failed = next(a for a in edition.articles if a.id == failed_id)
    assert failed.summary_bullets == [] and failed.ai_status == "pending"
    assert any(e["scope"] == f"article {failed_id}" for e in edition.ai_errors)


def test_not_relevant_is_flagged_not_excluded(session, cfg, edition):
    draft_summaries(session, cfg, edition, client=FakeOllama(relevant=False).client(cfg))
    for a in ordered_included(edition):
        assert a.included and a.ai_status == "not_relevant" and len(a.summary_bullets) == 2


def test_handwritten_summaries_are_never_overwritten(session, cfg, edition):
    st = ordered_included(edition)[0]
    save_summary(session, st, "PR wrote this.\nAnd this.")
    run = draft_summaries(session, cfg, edition, client=FakeOllama().client(cfg))
    assert run.drafted == 1 and st.summary_bullets == ["PR wrote this.", "And this."]


def test_think_flag_dropped_when_unsupported(session, cfg, edition):
    fake = FakeOllama(think_unsupported=True)
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg))
    assert run.drafted == 2 and "think" not in fake.chat_payloads[-1]


def test_ollama_not_running_is_explained(session, cfg, edition):
    run = draft_summaries(session, cfg, edition, client=FakeOllama(down=True).client(cfg))
    assert run.drafted == 0 and "isn't running" in run.stopped
    assert edition.ai_errors[0]["scope"] == "Local AI"


def test_generation_works_from_local_drafts(session, cfg, edition):
    from app.services.documents import generate_outputs
    from app.services.editions import include_remaining

    include_remaining(session, edition)
    draft_summaries(session, cfg, edition, client=FakeOllama().client(cfg))
    gen = generate_outputs(session, cfg, edition)
    assert gen.ok, gen.errors
    report = next(p for p in gen.paths.values() if p.name.startswith("Processing")).read_text(encoding="utf-8")
    assert "Local AI drafts: 2 by qwen3:4b" in report


def test_summaries_page_in_local_mode(client, session, cfg, monkeypatch):
    e = reviewed_edition(session, cfg)
    fake = FakeOllama()
    monkeypatch.setattr("app.routes.summaries.OllamaClient", lambda c, model=None: fake.client(cfg, model))
    page = client.get(f"/e/{e.id}/summaries")
    assert "Local AI drafts" in page.text and "Start generating summaries" in page.text
    assert "2 included articles with <b>qwen3:4b</b>" in page.text and "Finish reviewing first" not in page.text
    assert "Or use ChatGPT / Copilot instead" in page.text

    started = []
    monkeypatch.setattr("app.services.runner.start_summaries",
                        lambda eid, model=None, redraft=False, article_ids=None:
                        started.append((eid, model, redraft, article_ids)) or True)
    r = client.post(f"/e/{e.id}/summaries/draft", data={"model": "qwen3:4b", "mode": "missing"},
                    follow_redirects=False)
    assert r.status_code == 303 and started == [(e.id, "qwen3:4b", False, None)]

    fake.down = True
    assert "isn&#39;t running" in client.get(f"/e/{e.id}/summaries").text or \
           "isn't running" in client.get(f"/e/{e.id}/summaries").text


def test_quote_cleanup_and_garbled_bullet_guard():
    from app.services.ai.local import _looks_complete, extract_quotes

    body = ('Intro paragraph.\n\n"… Man, to win 14 games in the NFL and not know if you\'re good enough?" Mullens said.\n\n'
            'He added, "We just keep working every single day and the results will come." Then he left.\n\n'
            '"He said "fine" to me and then walked off the practice field quickly" was the story.')
    quotes = extract_quotes(body)
    assert "We just keep working every single day and the results will come." in quotes
    assert not any(q.startswith("…") for q in quotes)
    assert all('"' not in q for q in quotes)
    assert _looks_complete("Seahawks signed Nick Mullens to add depth at quarterback.")
    assert not _looks_complete("Seahawks coach Mike Macdon: Seattle's QB situation remains a key focus.")
    assert not _looks_complete("seahawks signed a player")


def test_unknown_names_detects_garbled_words():
    from app.services.ai.local import unknown_names

    article = "Seattle Seahawks coach Mike Macdonald isn't blind as to why analysts want a change. Darnold's play"
    assert unknown_names("Coach Mike Macdon't see blind to analysts' calls.", article) == ["Macdon't"]
    assert unknown_names("The Seahawks' coach Mike Macdonald backed Darnold's play.", article) == []
    assert unknown_names("The Seattle-Seahawks matchup drew analysts.", article) == []
    assert unknown_names("Love was nominated by Seattle in December.", "The Seahawks named Love on Dec. 3.") == []


def test_retry_tells_the_model_what_was_wrong(session, cfg, edition):
    st = ordered_included(edition)[0]
    risky = ["Rookie Malik Ostrander suffered a season-ending ankle injury.", "The Seahawks host a division rival on Sunday."]
    safe = ["Rookie Malik Ostrander has six sacks this season for Seattle.", "The Seahawks host a division rival on Sunday."]
    fake = FakeOllama(replies=[risky, safe])
    draft_summaries(session, cfg, edition, client=fake.client(cfg), article_ids={st.id})
    first, second = (p["messages"][1]["content"] for p in fake.chat_payloads[-2:])
    assert "previous answer had these problems" not in first
    assert "previous answer had these problems" in second and "ends the season" in second


def test_suspicious_draft_retried_once_then_kept(session, cfg, edition):
    st = ordered_included(edition)[0]
    garbled = ["Coach Zorblax said the pass rush keeps improving.", "The Seahawks host a division rival on Sunday."]
    clean = ["Rookie Malik Ostrander has become a key pass rusher.", "The Seahawks host a division rival on Sunday."]
    fake = FakeOllama(replies=[garbled, clean])
    draft_summaries(session, cfg, edition, client=fake.client(cfg), article_ids={st.id})
    assert st.summary_bullets == clean and len(fake.chat_payloads) == 2
    st2 = ordered_included(edition)[1]
    fake2 = FakeOllama(replies=[garbled, garbled])
    draft_summaries(session, cfg, edition, client=fake2.client(cfg), article_ids={st2.id})
    assert st2.summary_bullets == garbled  # kept after one retry; PR reviews it


def test_garbled_reply_is_retried(session, cfg, edition):
    fake = FakeOllama(replies=[["Coach Mike Macdon: the QB plan stays put.", "Second point is fine here."],
                               ["Coach Mike Macdonald kept the QB plan in place.", "Second point is fine here."]])
    draft_summaries(session, cfg, edition, client=fake.client(cfg), article_ids={ordered_included(edition)[0].id})
    assert ordered_included(edition)[0].summary_bullets[0].startswith("Coach Mike Macdonald kept")


# ---------------------------------------------------------------- model picker / comparison

BULLETS_8B = ["The 8B model wrote this first bullet about the Seahawks.", "The 8B model wrote this second bullet too."]


def test_redraft_with_second_model_keeps_both_and_respects_edits(session, cfg, edition):
    from app.services.ai.local import drafts_of, model_stats, use_draft

    fake = FakeOllama(models=["qwen3:4b", "qwen3:8b"])
    draft_summaries(session, cfg, edition, client=fake.client(cfg))  # default model drafts both
    edited, untouched = ordered_included(edition)
    save_summary(session, edited, "PR wrote this bullet by hand today.\nAnd a second handwritten bullet here.")

    fake.replies = [list(BULLETS_8B), list(BULLETS_8B)]
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg, "qwen3:8b"), model="qwen3:8b",
                          redraft=True)
    assert run.drafted == 1  # only the unedited article is re-drafted
    assert fake.chat_payloads[-1]["model"] == "qwen3:8b"
    assert untouched.summary_bullets == BULLETS_8B and untouched.ai_model == "qwen3:8b"
    assert set(drafts_of(untouched)) == {"qwen3:4b", "qwen3:8b"}  # both versions kept
    assert edited.summary_bullets[0].startswith("PR wrote this")  # never replaced automatically

    # Per-model stats: 4B still "in use" on the edited article (rewritten), 8B in use on the other.
    stats = {s.model: s for s in model_stats(edition)}
    assert (stats["qwen3:4b"].drafts, stats["qwen3:4b"].active, stats["qwen3:4b"].rewritten) == (2, 1, 1)
    assert (stats["qwen3:8b"].drafts, stats["qwen3:8b"].active, stats["qwen3:8b"].rewritten) == (1, 1, 0)

    # Switching back is an explicit choice.
    assert use_draft(session, untouched, "qwen3:4b")
    assert untouched.summary_bullets == DEFAULT_BULLETS and untouched.ai_model == "qwen3:4b"


def test_redraft_skips_articles_already_on_that_model(session, cfg, edition):
    fake = FakeOllama(models=["qwen3:4b", "qwen3:8b"])
    draft_summaries(session, cfg, edition, client=fake.client(cfg))
    calls = len(fake.chat_payloads)
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg), redraft=True)  # same model again
    assert run.drafted == 0 and len(fake.chat_payloads) == calls


def test_draft_with_model_not_installed_is_explained(session, cfg, edition):
    fake = FakeOllama(models=["qwen3:4b"])
    run = draft_summaries(session, cfg, edition, client=fake.client(cfg, "qwen3:8b"), model="qwen3:8b")
    assert run.drafted == 0 and "ollama pull qwen3:8b" in run.stopped


def test_picker_and_compare_ui(client, session, cfg, monkeypatch):
    from app.services.ai.local import draft_summaries as draft

    e = reviewed_edition(session, cfg)
    fake = FakeOllama(models=["qwen3:4b", "qwen3:8b"])
    monkeypatch.setattr("app.routes.summaries.OllamaClient", lambda c, model=None: fake.client(cfg, model))
    draft(session, cfg, e, client=fake.client(cfg))
    fake.replies = [list(BULLETS_8B)]
    a = ordered_included(e)[0]
    draft(session, cfg, e, client=fake.client(cfg, "qwen3:8b"), model="qwen3:8b", redraft=True, article_ids={a.id})

    page = client.get(f"/e/{e.id}/summaries?model=qwen3:8b")
    assert '<option value="qwen3:8b" selected>' in page.text and "(default)" in page.text
    assert "Re-draft 1 unedited with qwen3:8b" in page.text and "Rewritten by you" in page.text

    art = client.get(f"/e/{e.id}/article/{a.id}")
    assert "AI drafts by model" in art.text and "qwen3:4b" in art.text and "In use" in art.text
    r = client.post(f"/e/{e.id}/article/{a.id}/use-draft", data={"model": "qwen3:4b"}, follow_redirects=False)
    assert r.status_code == 303
    session.expire_all()
    assert session.get(type(a), a.id).ai_model == "qwen3:4b"

    started = []
    monkeypatch.setattr("app.services.runner.start_summaries",
                        lambda eid, model=None, redraft=False, article_ids=None:
                        started.append((model, redraft, article_ids)) or True)
    client.post(f"/e/{e.id}/article/{a.id}/draft", data={"model": "qwen3:8b"})
    assert started == [("qwen3:8b", True, {a.id})]


def test_unsupported_risky_claims():
    from app.services.ai.local import unsupported_claims

    text = "Lock must now miss at least the next four games after being placed on injured reserve."
    assert unsupported_claims("Lock's injury is season-ending for Seattle.", text) == ["says the injury ends the season"]
    assert unsupported_claims("Lock was placed on IR, ending his season after three starts.", text)
    assert unsupported_claims("Lock will miss at least four games on injured reserve.", text) == []
    supported = text + " He could miss the remainder of the season."
    assert unsupported_claims("Lock may miss the rest of the season.", supported) == []
    assert unsupported_claims("The Seahawks traded Lock to Dallas.", text) == ["mentions a trade"]


def test_risky_claim_retried_then_flagged(session, cfg, edition):
    st = ordered_included(edition)[0]
    risky = ["Rookie Malik Ostrander suffered a season-ending ankle injury.", "The Seahawks host a division rival on Sunday."]
    safe = ["Rookie Malik Ostrander has six sacks this season for Seattle.", "The Seahawks host a division rival on Sunday."]
    fake = FakeOllama(replies=[risky, safe])
    draft_summaries(session, cfg, edition, client=fake.client(cfg), article_ids={st.id})
    assert st.summary_bullets == safe and not any(w.startswith("AI draft") for w in st.warnings)

    st2 = ordered_included(edition)[1]
    fake2 = FakeOllama(replies=[risky, risky])
    draft_summaries(session, cfg, edition, client=fake2.client(cfg), article_ids={st2.id})
    assert st2.summary_bullets == risky
    assert any("ends the season" in w and "please check" in w for w in st2.warnings)


def test_unknown_numbers():
    from app.services.ai.local import unknown_numbers

    text = "Lock is 3-0 as the starter, threw for 1,345 yards (53%) and posted a 125.6 rating in 2026."
    assert unknown_numbers("Lock went 4-0 as the starter.", text) == ["4-0"]
    assert unknown_numbers("Lock is 3-0 with 1345 yards, 53% of the total and a 125.6 rating in 2026.", text) == []
    assert unknown_numbers("He threw 2 touchdowns.", text) == []  # single digits ignored
    assert unknown_numbers("He has a 99.9 rating.", text) == ["99.9"]


def test_bulk_redraft_respects_an_explicit_draft_choice(session, cfg, edition):
    from app.services.ai.local import can_redraft, use_draft

    fake = FakeOllama(models=["qwen3:4b", "qwen3:8b"])
    a = ordered_included(edition)[0]
    draft_summaries(session, cfg, edition, client=fake.client(cfg), article_ids={a.id})
    fake.replies = [list(BULLETS_8B)]
    draft_summaries(session, cfg, edition, client=fake.client(cfg, "qwen3:8b"), model="qwen3:8b",
                    redraft=True, article_ids={a.id})
    use_draft(session, a, "qwen3:4b")  # PR deliberately prefers the 4B version
    assert not can_redraft(a, "qwen3:8b")  # bulk re-draft with 8B leaves that choice alone


def test_drafting_waits_until_every_article_is_reviewed(session, cfg):
    """Nothing is drafted while articles await a decision; afterwards only included ones are drafted."""
    cfg.file.ai.mode = "local"
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    fake = FakeOllama()
    run = draft_summaries(session, cfg, e, client=fake.client(cfg))
    assert run.drafted == 0 and "still need" in run.stopped and not fake.chat_payloads

    first, *rest = [a for a in e.articles if a.review_status == "pending"]
    decide_article(session, first, include=False, reason="Not about the Seahawks")
    include_remaining(session, e)
    run = draft_summaries(session, cfg, e, client=fake.client(cfg))
    assert run.drafted == len([a for a in rest if a.has_body]) and not run.stopped
    assert not first.summary_bullets and not first.ai_drafts  # the excluded article cost no model time


def test_summaries_page_gates_on_review(client, session, cfg, monkeypatch):
    cfg.file.ai.mode = "local"
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    fake = FakeOllama()
    monkeypatch.setattr("app.routes.summaries.OllamaClient", lambda c, model=None: fake.client(cfg, model))
    page = client.get(f"/e/{e.id}/summaries").text
    assert "Start generating summaries" in page and "Finish reviewing first" in page
    assert 'type="button" disabled>Start generating summaries' in page

    started = []
    monkeypatch.setattr("app.services.runner.start_summaries", lambda *a, **k: started.append(a) or True)
    r = client.post(f"/e/{e.id}/summaries/draft", data={"model": "qwen3:4b", "mode": "missing"},
                    follow_redirects=False)
    assert r.status_code == 303 and "Review+the+remaining" in r.headers["location"].replace("%20", "+")
    assert started == []


def test_collection_does_not_start_drafting(monkeypatch, cfg):
    """Even with the old auto_after_collection: true in config, collecting never starts the model."""
    import threading

    from app.services import runner

    cfg.file.ai.mode = "local"
    cfg.file.ai.local.auto_after_collection = True
    calls, done = [], threading.Event()
    from types import SimpleNamespace

    result = SimpleNamespace(edition=SimpleNamespace(status="ready", id=1))
    monkeypatch.setattr("app.services.collection.collect_live", lambda *a, **k: done.set() or result)
    monkeypatch.setattr(runner, "_draft", lambda *a, **k: calls.append(a))
    assert runner.start_collection(RUN_DATE)
    assert done.wait(5)
    for _ in range(50):
        if not runner.is_running():
            break
        threading.Event().wait(0.05)
    assert calls == []
