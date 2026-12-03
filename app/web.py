"""Shared web helpers: templates, filters, and 'load or 404' helpers."""

from __future__ import annotations

import colorsys
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app import __version__
from app.models import Article, Edition
from app.services.cleanup import iter_blocks
from app.services.editions import EXCLUDE_REASONS, edition_progress
from app.settings import get_config

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def _local(dt: datetime | None, fmt: str = "%b %-d, %-I:%M %p") -> str:
    if dt is None:
        return "—"
    local = dt.replace(tzinfo=UTC).astimezone(get_config().tz)
    return local.strftime(fmt.replace("%-", "%#") if _windows() else fmt)


def _windows() -> bool:
    import os

    return os.name == "nt"


def _ago(dt: datetime | None) -> str:
    if dt is None:
        return "date unknown"
    secs = (datetime.now(UTC).replace(tzinfo=None) - dt).total_seconds()
    if secs < 0:
        return "just now"
    if secs < 3600:
        return f"{max(1, int(secs // 60))} min ago"
    if secs < 86400:
        h = int(secs // 3600)
        return f"{h} hr ago"
    d = int(secs // 86400)
    return "yesterday" if d == 1 else f"{d} days ago"


def _long_date(d) -> str:
    return f"{d.strftime('%A, %B')} {d.day}"


def _initials(name: str) -> str:
    words = [w for w in name.replace("/", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _hue(name: str) -> str:
    h = (sum(ord(c) * (i + 7) for i, c in enumerate(name)) % 360) / 360
    r, g, b = colorsys.hls_to_rgb(h, 0.38, 0.45)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def _snippet(a: Article, n: int = 190) -> str:
    text = a.subtitle or ""
    if len(text) < 40 and a.body_text:
        text = next((p for k, p in iter_blocks(a.body_text) if k == "paragraph"), "")
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def _asset_version() -> str:
    """Changes whenever a static file changes, so browsers never keep a stale stylesheet or script."""
    static = Path(__file__).resolve().parent / "static"
    newest = max((p.stat().st_mtime for p in static.glob("*") if p.is_file()), default=0)
    return f"{__version__}-{int(newest)}"


templates.env.globals["asset_version"] = _asset_version()
templates.env.filters.update(local=_local, ago=_ago, long_date=_long_date, initials=_initials, hue=_hue,
                             snippet=_snippet)
templates.env.globals.update(app_version=__version__, get_config=get_config, plural=_plural,
                             exclude_reasons=EXCLUDE_REASONS, iter_blocks=iter_blocks)


def check_message(check) -> str:
    """Plain-language explanation of a source check for the PR team."""
    detail = check.detail or ""
    if check.status == "blocked":
        code = next((c for c in ("402", "403", "401", "429") if f"HTTP {c}" in detail), None)
        why = {"402": "shows a paywall to automated requests", "401": "requires a sign-in",
               "429": "is rate-limiting us"}.get(code, "blocks automated requests")
        return f"This outlet {why}. Use Publisher sign-in with the team's subscription, or cover it with RSS.app."
    if check.status == "failed":
        if "robots.txt" in detail:
            return "The outlet asks automated tools not to read this page (robots.txt)."
        if "Timed out" in detail:
            return "The outlet didn't respond in time. It will be retried on the next run."
        if "No feeds or section pages" in detail:
            return "No feed or page is configured for this outlet."
        return "Couldn't read this outlet's feed or page. It will be retried on the next run."
    if check.status == "no_new":
        return "Checked - nothing new since the last edition."
    return f"{check.items_in_window} new"


templates.env.globals["check_message"] = check_message


def progress_for(edition: Edition):
    return edition_progress(edition, get_config().bullets_per_article)


def edition_or_404(session: Session, edition_id: int) -> Edition:
    edition = session.get(Edition, edition_id)
    if edition is None:
        raise HTTPException(404, "Edition not found")
    return edition


def article_or_404(session: Session, edition: Edition, article_id: int) -> Article:
    article = session.get(Article, article_id)
    if article is None or article.edition_id != edition.id:
        raise HTTPException(404, "Article not found")
    return article
