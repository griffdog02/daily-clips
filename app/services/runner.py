"""Runs live collection in a background thread so the browser stays responsive.
A process-wide lock prevents overlapping runs; the CLI uses the same lock via the DB status."""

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
STALE_AFTER = timedelta(minutes=30)


def is_running() -> bool:
    return _lock.locked()


def start_collection(run_date: date, lookback_hours: int | None = None) -> bool:
    if not _lock.acquire(blocking=False):
        return False

    def work() -> None:
        from app.services.collection import collect_live

        try:
            with session_factory()() as session:
                collect_live(session, get_config(), run_date, lookback_hours=lookback_hours)
        except Exception as exc:  # noqa: BLE001 - surface every failure in the UI
            log.exception("collection_crashed date=%s", run_date)
            with session_factory()() as session:
                e = session.scalar(select(Edition).where(Edition.run_date == run_date))
                if e:
                    e.status = EditionStatus.FAILED
                    e.status_detail = f"Collection stopped unexpectedly ({type(exc).__name__}). See the log; you can run it again."
                    session.commit()
        finally:
            _lock.release()

    threading.Thread(target=work, name=f"collector-{run_date}", daemon=True).start()
    return True


def recover_interrupted() -> None:
    """On startup, an edition stuck in 'collecting' was interrupted (app restart/crash)."""
    with session_factory()() as session:
        for e in session.scalars(select(Edition).where(Edition.status == EditionStatus.COLLECTING)):
            if not is_running() and (utcnow() - (e.started_at or utcnow())) >= timedelta(0):
                e.status = EditionStatus.NEEDS_ATTENTION
                e.status_detail = "Collection was interrupted. Run it again - articles already found are kept."
        session.commit()
