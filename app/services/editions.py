"""Edition lifecycle: collection (fixture mode in M1), review edits, counts, and status."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Article, Edition, EditionStatus, EditionTheme, utcnow
from app.settings import Config

log = logging.getLogger(__name__)


@dataclass
class CollectionResult:
    edition: Edition
    new_articles: int = 0
    already_present: int = 0
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- queries

def get_edition(session: Session, edition_id: int) -> Edition | None:
    return session.get(Edition, edition_id)


def get_edition_by_date(session: Session, run_date: date) -> Edition | None:
    return session.scalar(select(Edition).where(Edition.run_date == run_date))


def recent_editions(session: Session, limit: int = 10) -> list[Edition]:
    return list(session.scalars(select(Edition).order_by(Edition.run_date.desc()).limit(limit)))


def ordered_included(edition: Edition) -> list[Article]:
    """The single source of truth for output order: source priority, then publish time, then id."""
    arts = [a for a in edition.articles if a.included]
    return sorted(
        arts,
        key=lambda a: (
            a.source.priority if a.source else 999,
            a.published_at or datetime.max,
            a.id,
        ),
    )


def excluded(edition: Edition) -> list[Article]:
    return [a for a in edition.articles if not a.included]


def required_bullet_problems(edition: Edition, bullets: int) -> list[str]:
    problems = []
    for a in ordered_included(edition):
        n = len(a.summary_bullets or [])
        if n != bullets:
            problems.append(f"Article {a.id} '{a.title}' has {n} summary bullets; {bullets} required")
    return problems


# ---------------------------------------------------------------- collection

def _coverage_window(session: Session, cfg: Config, run_date: date) -> tuple[datetime, datetime]:
    """Previous successful collection -> this run. First run: previous weekday's run time."""
    hh, mm = (int(x) for x in cfg.file.schedule.run_time.split(":"))
    end_local = datetime.combine(run_date, time(hh, mm), tzinfo=cfg.tz)
    end = _to_utc_naive(end_local)
    prev = session.scalar(
        select(Edition)
        .where(Edition.run_date < run_date, Edition.collected_at.is_not(None))
        .order_by(Edition.run_date.desc())
    )
    if prev and prev.coverage_end:
        return prev.coverage_end, end
    override = consume_lookback_override(cfg)  # set by "reset data" for demos
    if override:
        start_local = (datetime.now(cfg.tz) if run_date == datetime.now(cfg.tz).date() else end_local)
        return _to_utc_naive(start_local - timedelta(hours=override)), end
    if run_date.weekday() == 0 and cfg.file.schedule.weekdays_only:
        return _to_utc_naive(end_local - timedelta(days=3)), end  # Monday covers the weekend
    return _to_utc_naive(end_local - timedelta(hours=cfg.collection.first_run_lookback_hours)), end


LOOKBACK_FILE = "next-first-run-lookback-hours.txt"


def set_lookback_override(cfg: Config, hours: int) -> None:
    """One-time: the next first collection (after a reset) looks back this many hours from now."""
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    (cfg.data_dir / LOOKBACK_FILE).write_text(str(int(hours)), encoding="utf-8")


def consume_lookback_override(cfg: Config) -> int | None:
    path = cfg.data_dir / LOOKBACK_FILE
    if not path.exists():
        return None
    try:
        hours = int(path.read_text(encoding="utf-8").strip())
    except ValueError:
        hours = None
    path.unlink(missing_ok=True)
    return hours if hours and 1 <= hours <= 24 * 14 else None


def _to_utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


def get_or_create_edition(session: Session, cfg: Config, run_date: date, mode: str) -> Edition:
    edition = get_edition_by_date(session, run_date)
    if edition is None:
        start, end = _coverage_window(session, cfg, run_date)
        edition = Edition(
            run_date=run_date,
            collection_mode=mode,
            coverage_start=start,
            coverage_end=end,
            status=EditionStatus.CREATED,
            ai_errors=[],
        )
        session.add(edition)
        session.flush()
    return edition


def _previously_processed(session: Session, canonical: str, run_date: date) -> str | None:
    """Any URL already handled in an earlier edition (included OR excluded by PR) is not new coverage,
    even if the outlet later bumps its publish time. It stays visible under "Filtered out"."""
    row = session.execute(
        select(Edition.run_date)
        .join(Article, Article.edition_id == Edition.id)
        .where(Article.canonical_url == canonical, Edition.run_date < run_date)
        .order_by(Edition.run_date.desc())
    ).first()
    return row[0].isoformat() if row else None


def collect_from_fixture(*args, **kwargs):
    """Back-compat shim; the implementation lives in services.collection."""
    from app.services.collection import collect_from_fixture as impl

    return impl(*args, **kwargs)


def retry_article(*args, **kwargs):
    from app.services.collection import retry_article as impl

    return impl(*args, **kwargs)


# ---------------------------------------------------------------- status & counts

def recount(edition: Edition) -> None:
    edition.discovered_count = len(edition.articles)
    edition.included_count = sum(1 for a in edition.articles if a.included)
    edition.excluded_count = edition.discovered_count - edition.included_count
    edition.warning_count = sum(len(a.warnings or []) for a in edition.articles if a.included)


def refresh_status(edition: Edition) -> None:
    """Derive status after collection/AI/edit events. Never downgrades a completed edition silently."""
    recount(edition)
    if edition.status in (EditionStatus.FAILED,) and edition.collected_at is None:
        return
    included = [a for a in edition.articles if a.included]
    failures = [a for a in included if a.retrieval_status == "failed"]
    if failures:
        edition.status = EditionStatus.NEEDS_ATTENTION
        edition.status_detail = f"{len(failures)} included article(s) failed retrieval"
        return
    edition.status_detail = None
    pending_ai = [a for a in included if a.ai_status != "imported"]
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE) and not edition.outputs_stale:
        return
    edition.status = EditionStatus.READY_FOR_AI if pending_ai else EditionStatus.READY_FOR_REVIEW


def mark_edited(edition: Edition) -> None:
    edition.last_edited_at = utcnow()
    edition.edit_version = (edition.edit_version or 0) + 1
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE):
        edition.status = EditionStatus.READY_FOR_REVIEW
        edition.completed_at = None


# ---------------------------------------------------------------- review edits

def parse_bullets(text: str) -> list[str]:
    out = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-*•").strip()
        if line:
            out.append(line)
    return out


def update_article_review(
    session: Session,
    article: Article,
    *,
    included: bool,
    exclusion_reason: str | None,
    bullets_text: str | None,
) -> list[str]:
    errors: list[str] = []
    edition = article.edition
    # include_overridden = the reviewer's decision differs from what automation proposed.
    # The automated reason is kept (prefixed) so the override stays explainable in the report.
    if included != article.included:
        article.include_overridden = not article.include_overridden
        article.included = included
    auto_reason = (article.exclusion_reason or "").removeprefix("[overridden] ")
    if not included:
        article.exclusion_reason = (exclusion_reason or "").strip() or auto_reason or "Excluded by reviewer"
    elif article.include_overridden and auto_reason:
        article.exclusion_reason = f"[overridden] {auto_reason}"
    else:
        article.exclusion_reason = None

    if bullets_text is not None:
        bullets = parse_bullets(bullets_text)
        if any(len(b) > 400 for b in bullets):
            errors.append("Each bullet must be 400 characters or fewer")
        elif bullets != (article.summary_bullets or []):
            article.summary_bullets = bullets
            article.summary_edited_at = utcnow()
            if bullets and article.ai_status in ("pending", "not_relevant"):
                article.ai_status = "imported"  # reviewer supplied the summary by hand
    if errors:
        session.rollback()
        return errors
    mark_edited(edition)
    refresh_status(edition)
    session.commit()
    return []


def save_themes(session: Session, cfg: Config, edition: Edition, rows: list[tuple[str, str]]) -> list[str]:
    errors: list[str] = []
    themes: list[tuple[str, list[str]]] = []
    for title, bullets_text in rows:
        title = (title or "").strip()
        bullets = parse_bullets(bullets_text)
        if not title and not bullets:
            continue
        if not title:
            errors.append("A theme with bullets needs a title")
        if len(title) > 200:
            errors.append(f"Theme '{title[:40]}...' is longer than 200 characters")
        if len(bullets) > cfg.processing.max_bullets_per_theme:
            errors.append(
                f"Theme '{title}' has {len(bullets)} bullets; max {cfg.processing.max_bullets_per_theme}"
            )
        themes.append((title, bullets))
    if len(themes) > cfg.processing.max_themes:
        errors.append(f"{len(themes)} themes; max {cfg.processing.max_themes}")
    if errors:
        return errors
    replace_themes(edition, themes, reviewed=True)
    mark_edited(edition)
    session.commit()
    return []


def replace_themes(edition: Edition, themes: list[tuple[str, list[str]]], reviewed: bool) -> None:
    edition.themes.clear()
    for i, (title, bullets) in enumerate(themes):
        edition.themes.append(EditionTheme(position=i, theme=title, bullets=list(bullets), reviewed=reviewed))


def mark_complete(session: Session, edition: Edition, reviewed_by: str | None) -> str | None:
    if edition.status != EditionStatus.GENERATED or edition.outputs_stale:
        return "Generate (or regenerate) outputs before marking the edition complete"
    edition.status = EditionStatus.COMPLETE
    edition.completed_at = utcnow()
    edition.reviewed_by = (reviewed_by or "").strip() or None
    session.commit()
    return None


# ---------------------------------------------------------------- review workflow (UI)

EXCLUDE_REASONS = [
    "Not about the Seahawks",
    "Only a passing mention",
    "Duplicate of another story",
    "Video, podcast, or photo gallery",
    "Not substantive enough",
]


def decide_many(session: Session, edition: Edition, article_ids: list[int], include: bool,
                reason: str | None = None) -> list[Article]:
    """Bulk include/exclude (same rules as one-at-a-time). Returns the articles that were changed;
    rule-filtered articles that are now included still need their text fetched by the caller."""
    wanted = set(article_ids)
    changed = [a for a in edition.articles if a.id in wanted]
    for a in changed:
        _apply_decision(a, include, reason)
    if changed:
        mark_edited(edition)
        refresh_status(edition)
        session.commit()
    return changed


def decide_article(session: Session, article: Article, include: bool, reason: str | None = None) -> None:
    """PR's include/exclude decision. Overrides of an automated filter are recorded."""
    _apply_decision(article, include, reason)
    mark_edited(article.edition)
    refresh_status(article.edition)
    session.commit()


def _apply_decision(article: Article, include: bool, reason: str | None) -> None:
    was_auto = article.review_status == "auto"
    auto_reason = (article.exclusion_reason or "").removeprefix("[overridden] ")
    article.included = include
    article.review_status = "reviewed"
    article.reviewed_at = utcnow()
    article.include_overridden = (was_auto and include) or (article.include_overridden and include)
    if include:
        article.exclusion_reason = f"[overridden] {auto_reason}" if article.include_overridden and auto_reason else None
        if article.retrieval_status == "skipped":
            article.retrieval_status = "pending"  # rule-filtered items were never fetched
    else:
        article.exclusion_reason = (reason or "").strip() or "Excluded by reviewer"


def include_remaining(session: Session, edition: Edition) -> int:
    pending = [a for a in edition.articles if a.review_status == "pending"]
    now = utcnow()
    for a in pending:
        a.review_status = "reviewed"
        a.reviewed_at = now
        a.included = True
    if pending:
        mark_edited(edition)
        refresh_status(edition)
        session.commit()
    return len(pending)


def save_summary(session: Session, article: Article, bullets_text: str) -> list[str]:
    bullets = parse_bullets(bullets_text)
    if any(len(b) > 400 for b in bullets):
        return ["Each bullet must be 400 characters or fewer"]
    if bullets != (article.summary_bullets or []):
        article.summary_bullets = bullets
        article.summary_edited_at = utcnow()
        if bullets:
            article.ai_status = "imported"
        mark_edited(article.edition)
        refresh_status(article.edition)
        session.commit()
    return []


@dataclass
class Progress:
    total: int
    pending: int
    included: int
    excluded: int
    filtered: int
    summarized: int
    missing_summary: int
    themes: int
    generated: bool
    stale: bool
    complete: bool
    collecting: bool

    @property
    def reviewed(self) -> int:
        return self.included + self.excluded

    @property
    def review_done(self) -> bool:
        return self.pending == 0 and self.total > 0

    @property
    def summaries_done(self) -> bool:
        return self.included > 0 and self.missing_summary == 0

    @property
    def current_step(self) -> str:
        if self.collecting:
            return "collect"
        if not self.review_done:
            return "review"
        if not self.summaries_done:
            return "summaries"
        return "finish"


def edition_progress(edition: Edition, bullets_per_article: int) -> Progress:
    arts = edition.articles
    included = [a for a in arts if a.included and a.review_status != "pending"]
    proposed = [a for a in arts if a.included]
    summarized = [a for a in proposed if len(a.summary_bullets or []) == bullets_per_article]
    return Progress(
        total=sum(1 for a in arts if a.review_status != "auto"),
        pending=sum(1 for a in arts if a.review_status == "pending"),
        included=len(included),
        excluded=sum(1 for a in arts if not a.included and a.review_status == "reviewed"),
        filtered=sum(1 for a in arts if a.review_status == "auto" and not a.included),
        summarized=len(summarized),
        missing_summary=len(proposed) - len(summarized),
        themes=len(edition.themes),
        generated=edition.generated_at is not None,
        stale=edition.outputs_stale,
        complete=edition.status == EditionStatus.COMPLETE,
        collecting=edition.status == EditionStatus.COLLECTING,
    )
