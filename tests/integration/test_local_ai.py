"""Local AI drafting against a fake Ollama server (no model or install needed)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.models import Edition
from app.services.ai.local import OllamaClient, draft_stats, draft_summaries, extract_quotes
from app.services.cleanup import plain_text
from app.services.collection import collect_from_fixture
from app.services.editions import ordered_included, save_summary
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

    def client(self, cfg) -> OllamaClient:
        return OllamaClient(cfg.ai.local, client=httpx.Client(transport=httpx.MockTransport(self.handler)))


@pytest.fixture
def edition(session, cfg) -> Edition:
    cfg.file.ai.mode = "local"
    return collect_from_fixture(session, cfg, RUN_DATE).edition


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
    cfg.file.ai.mode = "local"
    e = collect_from_fixture(session, cfg, RUN_DATE).edition
    fake = FakeOllama()
    monkeypatch.setattr("app.routes.summaries.OllamaClient", lambda c: fake.client(cfg))
    page = client.get(f"/e/{e.id}/summaries")
    assert "Local AI drafts" in page.text and "Draft 2 summaries now" in page.text
    assert "Or use ChatGPT / Copilot instead" in page.text

    started = []
    monkeypatch.setattr("app.services.runner.start_summaries", lambda eid: started.append(eid) or True)
    r = client.post(f"/e/{e.id}/summaries/draft", follow_redirects=False)
    assert r.status_code == 303 and started == [e.id]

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
