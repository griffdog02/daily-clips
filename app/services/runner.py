"""Background jobs (collection, local-AI drafting) so the browser stays responsive.

One process-wide lock means only one heavy job runs at a time. ``current()`` describes the running
job for the progress bars on the Today and Summaries pages.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, timedelta

from sqlalchemy import select

from app.db import session_factory
from app.models import Edition, EditionStatus, utcnow
from app.settings import get_config

log = logging.getLogger(__name__)
_lock = threading.Lock()
_state: dict = {}
STALE_AFTER = timedelta(minutes=30)


def is_running() -> bool:
    return _lock.locked()


def current() -> dict | None:
    """{'kind': 'collect'|'summaries', 'edition_id', 'text', 'done', 'total'} while a job runs."""
    return dict(_state) if _lock.locked() and _state else None


def _set(**kw) -> None:
    _state.update(kw)


def _draft(session, edition: Edition, model: str | None = None, redraft: bool = False,
           article_ids: set[int] | None = None) -> None:
    from app.services.ai.local import draft_summaries

    chosen = model or get_config().ai.local.model
    _set(kind="summaries", edition_id=edition.id, model=chosen, article_ids=sorted(article_ids or []),
         text=f"Starting {chosen}", done=0, total=0)
    draft_summaries(session, get_config(), edition, model=chosen, redraft=redraft, article_ids=article_ids,
                    progress=lambda text, done, total: _set(text=text, done=done, total=total))


def _run(name: str, target) -> bool:
    if not _lock.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            target()
        finally:
            _state.clear()
            _lock.release()

    threading.Thread(target=work, name=name, daemon=True).start()
    return True


def start_collection(run_date: date) -> bool:
    def job() -> None:
        from app.services.collection import collect_live

        cfg = get_config()
        _set(kind="collect", edition_id=None, text="Starting collection", done=0, total=0)
        try:
            with session_factory()() as session:
                result = collect_live(session, cfg, run_date)
                local = cfg.ai.local
                if cfg.ai.mode == "local" and local.auto_after_collection and result.edition.status != "failed":
                    _draft(session, result.edition)
        except Exception as exc:  # noqa: BLE001 - surface every failure in the UI
            log.exception("collection_crashed date=%s", run_date)
            with session_factory()() as session:
                e = session.scalar(select(Edition).where(Edition.run_date == run_date))
                if e and e.status == EditionStatus.COLLECTING:
                    e.status = EditionStatus.FAILED
                    e.status_detail = (f"Collection stopped unexpectedly ({type(exc).__name__}). "
                                       "See the log; you can run it again.")
                    session.commit()

    return _run(f"collector-{run_date}", job)


def start_summaries(edition_id: int, model: str | None = None, redraft: bool = False,
                    article_ids: set[int] | None = None) -> bool:
    def job() -> None:
        try:
            with session_factory()() as session:
                edition = session.get(Edition, edition_id)
                if edition is not None:
                    _draft(session, edition, model=model, redraft=redraft, article_ids=article_ids)
        except Exception:  # noqa: BLE001
            log.exception("local_ai_crashed edition=%s", edition_id)

    return _run(f"local-ai-{edition_id}", job)


def recover_interrupted() -> None:
    """On startup, an edition stuck in 'collecting' was interrupted (app restart/crash)."""
    with session_factory()() as session:
        for e in session.scalars(select(Edition).where(Edition.status == EditionStatus.COLLECTING)):
            if not is_running() and (utcnow() - (e.started_at or utcnow())) >= timedelta(0):
                e.status = EditionStatus.NEEDS_ATTENTION
                e.status_detail = "Collection was interrupted. Run it again - articles already found are kept."
        session.commit()
