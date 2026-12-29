"""Edition lifecycle: collection (fixture mode in M1), review edits, counts, and status."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Article, Edition, EditionStatus, utcnow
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


# ---------------------------------------------------------------- collection

LOOKBACK_CHOICES = (24, 48, 72, 168)
LOOKBACK_FILE = "next-first-run-lookback-hours.txt"


def lookback_start(cfg: Config, run_date: date, hours: int) -> datetime:
    """Start of the timeframe (naive UTC). It is counted in whole mornings, not elapsed hours:
    24 hours = the run time (6 AM) on the previous day, 48 = two days before, and so on."""
    hh, mm = (int(x) for x in cfg.file.schedule.run_time.split(":"))
    first_day = run_date - timedelta(days=max(1, -(-hours // 24)))
    return _to_utc_naive(datetime.combine(first_day, time(hh, mm), tzinfo=cfg.tz))


def _scheduled_end(cfg: Config, run_date: date) -> datetime:
    hh, mm = (int(x) for x in cfg.file.schedule.run_time.split(":"))
    return _to_utc_naive(datetime.combine(run_date, time(hh, mm), tzinfo=cfg.tz))


def default_lookback(cfg: Config, run_date: date, edition: Edition | None = None) -> int:
    """The timeframe to use (and preselect) when nobody has picked one: what this edition already
    covers, else the choice made on the Start fresh page, else 72 on Mondays, else the config value."""
    if edition is not None and edition.coverage_start:
        first_day = edition.coverage_start.replace(tzinfo=UTC).astimezone(cfg.tz).date()
        hours = (run_date - first_day).days * 24
    else:
        hours = _read_lookback_override(cfg)
        if hours is None and run_date.weekday() == 0 and cfg.file.schedule.weekdays_only:
            hours = 72  # Monday covers the weekend
        hours = hours or cfg.collection.first_run_lookback_hours
    return next((c for c in LOOKBACK_CHOICES if c >= hours), LOOKBACK_CHOICES[-1])


def set_lookback_override(cfg: Config, hours: int) -> None:
    """One-time: the next first collection (after a reset) uses this timeframe unless PR picks another."""
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    (cfg.data_dir / LOOKBACK_FILE).write_text(str(int(hours)), encoding="utf-8")


def _read_lookback_override(cfg: Config) -> int | None:
    path = cfg.data_dir / LOOKBACK_FILE
    if not path.exists():
        return None
    try:
        hours = int(path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None
    return hours if 1 <= hours <= 24 * 14 else None


def consume_lookback_override(cfg: Config) -> int | None:
    hours = _read_lookback_override(cfg)
    (cfg.data_dir / LOOKBACK_FILE).unlink(missing_ok=True)
    return hours


def _to_utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


def get_or_create_edition(session: Session, cfg: Config, run_date: date, mode: str,
                          lookback_hours: int | None = None) -> Edition:
    edition = get_edition_by_date(session, run_date)
    if edition is None:
        hours = lookback_hours or default_lookback(cfg, run_date)
        consume_lookback_override(cfg)
        start, end = lookback_start(cfg, run_date, hours), _scheduled_end(cfg, run_date)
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
    """Timeframes of consecutive editions overlap, so anything PR already decided (either way) is not
    asked again. Articles left undecided in an earlier edition do come back."""
    row = session.execute(
        select(Edition.run_date)
        .join(Article, Article.edition_id == Edition.id)
        .where(Article.canonical_url == canonical, Edition.run_date < run_date,
               Article.review_status == "reviewed")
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
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE, EditionStatus.EXPORTED) and not edition.outputs_stale:
        return
    edition.status = EditionStatus.READY_FOR_REVIEW


def mark_edited(edition: Edition) -> None:
    edition.last_edited_at = utcnow()
    edition.edit_version = (edition.edit_version or 0) + 1
    if edition.status in (EditionStatus.GENERATED, EditionStatus.COMPLETE, EditionStatus.EXPORTED):
        edition.status = EditionStatus.READY_FOR_REVIEW
        edition.completed_at = None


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


@dataclass
class Progress:
    total: int
    pending: int
    included: int
    excluded: int
    filtered: int
    generated: bool
    stale: bool
    complete: bool
    collecting: bool
    exported: bool = False

    @property
    def reviewed(self) -> int:
        return self.included + self.excluded

    @property
    def review_done(self) -> bool:
        return self.pending == 0 and self.total > 0

    @property
    def export_done(self) -> bool:
        return self.exported and not self.stale

    @property
    def current_step(self) -> str:
        if self.collecting:
            return "collect"
        if not self.review_done:
            return "review"
        return "export"


def edition_progress(edition: Edition) -> Progress:
    arts = edition.articles
    included = [a for a in arts if a.included and a.review_status != "pending"]
    return Progress(
        total=sum(1 for a in arts if a.review_status != "auto"),
        pending=sum(1 for a in arts if a.review_status == "pending"),
        included=len(included),
        excluded=sum(1 for a in arts if not a.included and a.review_status == "reviewed"),
        filtered=sum(1 for a in arts if a.review_status == "auto" and not a.included),
        generated=edition.generated_at is not None,
        stale=edition.outputs_stale,
        complete=edition.status == EditionStatus.COMPLETE,
        collecting=edition.status == EditionStatus.COLLECTING,
        exported=edition.generated_at is not None,
    )
