"""Strict validation of AI responses (manual paste or API), reported per article.

A response is applied all-or-nothing: if any issue is found nothing is written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.services.cleanup import plain_text
from app.services.normalize import normalize_quotes

MAX_BULLET_CHARS = 400
MAX_THEME_CHARS = 200
MAX_REASON_CHARS = 500
MAX_EXCERPT_CHARS = 600


class ArticleSummaryIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    articleId: int
    relevant: bool
    reason: str = Field(min_length=1, max_length=MAX_REASON_CHARS)
    bullets: list[str]
    excerptCandidates: list[str] = Field(default_factory=list)


class ThemeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    theme: str = Field(min_length=1, max_length=MAX_THEME_CHARS)
    bullets: list[str]


class AIResponse(BaseModel):
    articleSummaries: list[ArticleSummaryIn]
    primaryThemes: list[ThemeIn] = Field(default_factory=list)


@dataclass
class Issue:
    scope: str  # "response", "article 12", "theme 2"
    message: str

    def as_dict(self) -> dict:
        return {"scope": self.scope, "message": self.message}


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list)
    response: AIResponse | None = None
    themes_provided: bool = False  # absent key = keep existing themes (partial re-runs)
    missing: list[int] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues and self.response is not None


@dataclass
class ArticleRef:
    article_id: int
    title: str
    body: str
    required: bool  # included and not yet summarized


def _strip_code_fence(raw: str) -> str:
    raw = raw.strip().lstrip("﻿")
    m = re.match(r"^```[a-zA-Z]*\s*\n(.*)\n```\s*$", raw, re.DOTALL)
    return m.group(1) if m else raw


def _fmt(err: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'value'}: {e['msg']}" for e in err.errors()
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_quotes(text)).strip()


def validate_response(
    raw: str,
    articles: dict[int, ArticleRef],
    *,
    bullets_per_article: int,
    max_themes: int,
    max_bullets_per_theme: int,
    require_all: bool = False,
) -> ValidationResult:
    """require_all=False accepts partial answers (one part of a split prompt). Missing articles are
    then reported in ``result.missing`` rather than as errors; generation still blocks on them."""
    result = ValidationResult()
    issues = result.issues

    try:
        data = json.loads(_strip_code_fence(raw))
    except json.JSONDecodeError as exc:
        issues.append(Issue("response", f"Not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"))
        return result
    if not isinstance(data, dict):
        issues.append(Issue("response", "Top level must be a JSON object"))
        return result
    unknown_keys = set(data) - {"articleSummaries", "primaryThemes"}
    if unknown_keys:
        issues.append(Issue("response", f"Unknown top-level keys: {', '.join(sorted(unknown_keys))}"))
    if "articleSummaries" not in data and "primaryThemes" in data:
        data["articleSummaries"] = []
    if not isinstance(data.get("articleSummaries"), list):
        issues.append(Issue("response", "'articleSummaries' must be a list"))
        return result
    result.themes_provided = "primaryThemes" in data
    themes_raw = data.get("primaryThemes", [])
    if not isinstance(themes_raw, list):
        issues.append(Issue("response", "'primaryThemes' must be a list"))
        themes_raw = []

    summaries: list[ArticleSummaryIn] = []
    seen: set[int] = set()
    for idx, item in enumerate(data["articleSummaries"]):
        label = f"article {item.get('articleId')}" if isinstance(item, dict) and "articleId" in item else f"articleSummaries[{idx}]"
        try:
            s = ArticleSummaryIn.model_validate(item)
        except ValidationError as exc:
            issues.append(Issue(label, _fmt(exc)))
            continue
        ref = articles.get(s.articleId)
        if ref is None:
            issues.append(Issue(label, "Unknown article ID (not an included article in this edition)"))
            continue
        if s.articleId in seen:
            issues.append(Issue(label, "Duplicate article ID"))
            continue
        seen.add(s.articleId)
        if s.relevant and len(s.bullets) != bullets_per_article:
            issues.append(Issue(label, f"Expected exactly {bullets_per_article} bullets, got {len(s.bullets)}"))
        if not s.relevant and s.bullets and len(s.bullets) != bullets_per_article:
            issues.append(Issue(label, f"Irrelevant articles need 0 or {bullets_per_article} bullets"))
        for b_i, b in enumerate(s.bullets, 1):
            if not b.strip():
                issues.append(Issue(label, f"Bullet {b_i} is empty"))
            elif len(b) > MAX_BULLET_CHARS:
                issues.append(Issue(label, f"Bullet {b_i} exceeds {MAX_BULLET_CHARS} characters"))
        body_norm = _norm(plain_text(ref.body))
        for e_i, ex in enumerate(s.excerptCandidates, 1):
            if len(ex) > MAX_EXCERPT_CHARS:
                issues.append(Issue(label, f"Excerpt {e_i} exceeds {MAX_EXCERPT_CHARS} characters"))
            elif not ex.strip() or _norm(ex) not in body_norm:
                issues.append(Issue(label, f"Excerpt {e_i} is not a verbatim quote from the article body: \"{ex[:80]}\""))
        summaries.append(s)

    for ref in articles.values():
        if ref.required and ref.article_id not in seen and not any(
            i.scope == f"article {ref.article_id}" for i in issues
        ):
            if require_all:
                issues.append(Issue(f"article {ref.article_id}", f"Missing from response ('{ref.title}')"))
            else:
                result.missing.append(ref.article_id)

    themes: list[ThemeIn] = []
    if len(themes_raw) > max_themes:
        issues.append(Issue("response", f"{len(themes_raw)} primary themes; maximum is {max_themes}"))
    for t_i, item in enumerate(themes_raw, 1):
        try:
            t = ThemeIn.model_validate(item)
        except ValidationError as exc:
            issues.append(Issue(f"theme {t_i}", _fmt(exc)))
            continue
        if not t.bullets or len(t.bullets) > max_bullets_per_theme:
            issues.append(Issue(f"theme {t_i}", f"Needs 1-{max_bullets_per_theme} bullets, got {len(t.bullets)}"))
        for b in t.bullets:
            if not b.strip() or len(b) > MAX_BULLET_CHARS:
                issues.append(Issue(f"theme {t_i}", f"Bullets must be 1-{MAX_BULLET_CHARS} characters"))
        themes.append(t)

    if not issues and not summaries and not result.themes_provided:
        issues.append(Issue("response", "The answer didn't contain any article summaries or themes"))
    if not issues:
        result.response = AIResponse(articleSummaries=summaries, primaryThemes=themes)
    return result
