"""Manual AI mode: build a copy/paste prompt package, and import a pasted JSON response."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml
from sqlalchemy.orm import Session

from app.models import Article, ArtifactType, Edition, utcnow
from app.services.ai.base import ArticleInput
from app.services.ai.validation import ArticleRef, Issue, ValidationResult, validate_response
from app.services.artifacts import edition_dir, write_text_artifact
from app.services.normalize import canonicalize_url
from app.services.editions import mark_edited, ordered_included, refresh_status, replace_themes
from app.settings import REPO_ROOT, Config

log = logging.getLogger(__name__)
PROMPTS_DIR = REPO_ROOT / "prompts"


def eligible_articles(edition: Edition) -> list[Article]:
    """Included articles with a retrieved body: the only ones AI can summarize."""
    return [a for a in ordered_included(edition) if a.has_body]


def to_input(a: Article) -> ArticleInput:
    return ArticleInput(
        article_id=a.id,
        title=a.title,
        outlet=a.outlet,
        author=a.author,
        published=a.published_at.isoformat() + "Z" if a.published_at else None,
        url=a.canonical_url,
        body=a.body_text or "",
    )


def _load_prompt(name: str, cfg: Config, **values) -> str:
    path = PROMPTS_DIR / f"{name}_{cfg.ai.prompt_version}.txt"
    return Template(path.read_text(encoding="utf-8")).substitute(**values).strip()


def _values(cfg: Config) -> dict:
    p = cfg.processing
    return dict(bullet_count=p.summary_bullets_per_article, max_themes=p.max_themes,
                max_bullets_per_theme=p.max_bullets_per_theme)


def summaries_schema_example(cfg: Config, first_id: int = 1047) -> str:
    n = cfg.bullets_per_article
    return json.dumps({"articleSummaries": [{
        "articleId": first_id, "relevant": True, "reason": "Substantive Seahawks reporting",
        "bullets": [f"Concise key point {i}." for i in range(1, n + 1)],
        "excerptCandidates": ["An exact sentence copied verbatim from the article body."],
    }]}, indent=2)


def themes_schema_example() -> str:
    return json.dumps({"primaryThemes": [
        {"theme": "Short theme title", "bullets": ["Cross-article point one.", "Cross-article point two."]}
    ]}, indent=2)


@dataclass
class PromptPart:
    number: int
    total: int
    articles: list[Article]
    text: str

    @property
    def done(self) -> bool:
        return all(a.ai_status in ("imported", "not_relevant") for a in self.articles)


TRIM_NOTE = "[Article trimmed for length - summarize the portion above.]"


def trim_body(body: str, max_chars: int) -> str:
    """Cut at a paragraph boundary so one very long article still fits in a chat message.
    Only the prompt is trimmed; the stored body (and excerpt verification) stay complete."""
    if len(body) <= max_chars:
        return body
    cut = body.rfind("\n\n", 0, max_chars)
    return body[: cut if cut > max_chars // 2 else max_chars].rstrip() + "\n\n" + TRIM_NOTE


def _article_payload(a: Article, max_body_chars: int | None = None) -> dict:
    i = to_input(a)
    body = trim_body(i.body, max_body_chars) if max_body_chars else i.body
    return {"articleId": i.article_id, "title": i.title, "outlet": i.outlet, "author": i.author,
            "published": i.published, "url": i.url, "body": body}


def _body_cap(cfg: Config) -> int:
    # Leave room for instructions, schema, and JSON escaping in a single-article part.
    return max(2000, int((cfg.ai.max_prompt_chars - 4500) * 0.85))


def _summary_prompt(edition: Edition, cfg: Config, arts: list[Article], number: int, total: int) -> str:
    label = f" - part {number} of {total}" if total > 1 else ""
    return "\n".join([
        f"DAILY CLIPS - {edition.run_date.isoformat()}{label} - prompt {cfg.ai.prompt_version}",
        f"Articles in this {'part' if total > 1 else 'prompt'}: {len(arts)}",
        "",
        _load_prompt("article_summary", cfg, **_values(cfg)),
        "",
        "## Required response format",
        "Reply with ONLY one JSON object (no prose, no markdown) shaped exactly like this example:",
        summaries_schema_example(cfg, arts[0].id if arts else 1047),
        "",
        "## Articles",
        json.dumps([_article_payload(a, _body_cap(cfg)) for a in arts], indent=2, ensure_ascii=False),
    ]) + "\n"


def build_parts(edition: Edition, cfg: Config, article_ids: set[int] | None = None) -> list[PromptPart]:
    """Stage A prompts, split so each fits in a chat message (ai.max_prompt_chars)."""
    arts = eligible_articles(edition)
    if article_ids:
        arts = [a for a in arts if a.id in article_ids]
    budget = cfg.ai.max_prompt_chars - len(_summary_prompt(edition, cfg, [], 99, 99))
    groups: list[list[Article]] = []
    size = 0
    for a in arts:
        cost = len(json.dumps(_article_payload(a, _body_cap(cfg)), indent=2, ensure_ascii=False)) + 4
        if groups and size + cost <= budget:
            groups[-1].append(a)
            size += cost
        else:
            groups.append([a])
            size = cost
    total = len(groups)
    return [PromptPart(i, total, g, _summary_prompt(edition, cfg, g, i, total)) for i, g in enumerate(groups, 1)]


def build_package(edition: Edition, cfg: Config, article_ids: set[int] | None = None) -> str:
    """All Stage A parts in one text (for download/archive)."""
    return "\n\n".join(p.text for p in build_parts(edition, cfg, article_ids))


def build_themes_prompt(edition: Edition, cfg: Config) -> str:
    """Stage B: themes from approved titles + summary bullets only - never the full articles again."""
    arts = [a for a in ordered_included(edition) if a.summary_bullets]
    payload = [{"title": a.title, "outlet": a.outlet, "bullets": a.summary_bullets,
                "excerpts": a.excerpt_candidates[:1]} for a in arts]
    return "\n".join([
        f"DAILY CLIPS - {edition.run_date.isoformat()} - key themes - prompt {cfg.ai.prompt_version}",
        "",
        _load_prompt("edition_themes", cfg, **_values(cfg)),
        "",
        "## Required response format",
        "Reply with ONLY one JSON object (no prose, no markdown) shaped exactly like this example:",
        themes_schema_example(),
        "",
        "## Approved articles",
        json.dumps(payload, indent=2, ensure_ascii=False),
    ]) + "\n"


def package_filename(edition: Edition, part: int | None = None) -> str:
    suffix = f" - part {part}" if part else ""
    return f"AI Prompt - {edition.run_date.isoformat()}{suffix}.txt"


def save_package(session: Session, cfg: Config, edition: Edition, text: str) -> Path:
    path = edition_dir(cfg, edition) / "ai" / package_filename(edition)
    write_text_artifact(session, edition, ArtifactType.AI_PROMPT, path, text)
    session.commit()
    return path


def _refs(edition: Edition) -> dict[int, ArticleRef]:
    return {
        a.id: ArticleRef(a.id, a.title, a.body_text or "", required=a.ai_status != "imported")
        for a in eligible_articles(edition)
    }


def import_response(session: Session, cfg: Config, edition: Edition, raw: str) -> ValidationResult:
    """Validate and, only if fully valid, apply. Errors are stored on the edition for the report."""
    p = cfg.processing
    result = validate_response(
        raw,
        _refs(edition),
        bullets_per_article=p.summary_bullets_per_article,
        max_themes=p.max_themes,
        max_bullets_per_theme=p.max_bullets_per_theme,
    )
    if not result.ok:
        edition.ai_errors = [i.as_dict() for i in result.issues]
        session.commit()
        log.info("ai_import_rejected edition=%s issues=%s", edition.id, len(result.issues))
        return result

    by_id = {a.id: a for a in edition.articles}
    for s in result.response.articleSummaries:
        a = by_id[s.articleId]
        a.relevance_reason = s.reason
        a.excerpt_candidates = list(s.excerptCandidates)
        a.summary_bullets = list(s.bullets)
        a.summary_edited_at = None
        if s.relevant:
            a.ai_status = "imported"
        else:
            # AI proposes; PR decides. Flagged on the Summaries page with a one-click Exclude.
            a.ai_status = "not_relevant"
    if result.themes_provided:
        replace_themes(edition, [(t.theme, t.bullets) for t in result.response.primaryThemes], reviewed=False)

    stamp = utcnow().strftime("%H%M%S")
    path = edition_dir(cfg, edition) / "ai" / f"AI Response - {edition.run_date.isoformat()} {stamp}.json"
    write_text_artifact(session, edition, ArtifactType.AI_RESPONSE, path, raw)
    edition.ai_errors = []
    mark_edited(edition)
    refresh_status(edition)
    session.commit()
    log.info("ai_import_applied edition=%s articles=%s", edition.id, len(result.response.articleSummaries))
    return result


def build_fixture_response(edition: Edition, fixture_path: Path) -> str:
    """Demo helper: the fixture response is keyed by URL; map URLs to this edition's article IDs."""
    data = yaml.safe_load(fixture_path.read_text(encoding="utf-8"))
    by_url = {a.canonical_url: a.id for a in edition.articles}
    summaries = []
    for item in data["articleSummaries"]:
        article_id = by_url.get(canonicalize_url(item.pop("url")))
        if article_id is not None:
            summaries.append({"articleId": article_id, **item})
    return json.dumps({"articleSummaries": summaries, "primaryThemes": data.get("primaryThemes", [])}, indent=2)


__all__ = ["Issue", "build_fixture_response", "build_package", "import_response", "save_package"]
