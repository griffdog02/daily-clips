from __future__ import annotations

from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import __version__
from app.db import get_db
from app.models import Edition, Source
from app.services import runner
from app.services.editions import get_edition_by_date, recent_editions
from app.settings import get_config
from app.web import progress_for, templates

router = APIRouter()


def today() -> date:
    return datetime.now(get_config().tz).date()


def source_summary(db: Session, edition: Edition | None) -> dict:
    checks = list(edition.source_checks) if edition else []
    from app.services.sources import load_source_entries

    total = sum(1 for e in load_source_entries(get_config().sources_path) if e.active)
    return {
        "total": total,
        "checked": len(checks),
        "problems": [c for c in checks if c.status in ("failed", "blocked")],
        "ok": sum(1 for c in checks if c.status in ("ok", "no_new")),
    }


@router.get("/")
def home(request: Request, msg: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    t = today()
    edition = get_edition_by_date(db, t)
    return templates.TemplateResponse(request, "home.html", {
        "today": t,
        "edition": edition,
        "p": progress_for(edition) if edition else None,
        "running": runner.is_running(),
        "job": runner.current(),
        "sources": source_summary(db, edition),
        "recent": [e for e in recent_editions(db, 6) if e.run_date != t][:5],
        "msg": msg, "error": error, "nav": "today",
    })


@router.post("/collect")
def collect(run_date: date | None = Form(None)):
    d = run_date or today()
    if not runner.start_collection(d):
        return RedirectResponse("/?error=" + quote("A collection is already running. Please wait for it to finish."),
                                status_code=303)
    return RedirectResponse("/", status_code=303)


@router.get("/api/collection-status")
def collection_status(db: Session = Depends(get_db)):
    e = get_edition_by_date(db, today())
    job = runner.current()
    if job and job.get("kind") == "summaries":
        return {"running": True, "kind": "summaries", "status": e.status if e else None,
                "detail": job.get("text"), "done": job.get("done", 0), "total": job.get("total", 0)}
    return {
        "running": runner.is_running(),
        "kind": job.get("kind") if job else None,
        "status": e.status if e else None,
        "detail": e.status_detail if e else None,
        "done": e.progress_done if e else 0,
        "total": e.progress_total if e else 0,
    }


@router.get("/editions")
def editions(request: Request, db: Session = Depends(get_db)):
    eds = recent_editions(db, 60)
    return templates.TemplateResponse(request, "editions.html", {
        "editions": [(e, progress_for(e)) for e in eds], "nav": "editions"})


@router.get("/reset")
def reset_page(request: Request, error: str | None = None, db: Session = Depends(get_db)):
    from app.services.reset import LOOKBACK_CHOICES, data_counts

    editions_n, articles_n = data_counts(db)
    return templates.TemplateResponse(request, "reset.html", {
        "editions_n": editions_n, "articles_n": articles_n, "choices": LOOKBACK_CHOICES,
        "running": runner.is_running(), "error": error, "nav": "editions",
        "archive_dir": get_config().data_dir / "archive",
    })


@router.post("/reset")
def reset_data(lookback_hours: int = Form(48), confirm: str = Form(""), db: Session = Depends(get_db)):
    from app.services.reset import ResetRefused, archive_and_reset

    if confirm.strip().upper() != "RESET":
        return RedirectResponse("/reset?error=" + quote('Type RESET in the box to confirm.'), status_code=303)
    try:
        r = archive_and_reset(db, get_config(), lookback_hours)
    except ResetRefused as exc:
        return RedirectResponse("/reset?error=" + quote(str(exc)), status_code=303)
    msg = (f"Started fresh. {r.editions} edition(s) and {r.articles} article(s) were archived. "
           f"The next collection looks back {r.lookback_hours} hours.")
    return RedirectResponse("/?msg=" + quote(msg), status_code=303)


@router.get("/e/{edition_id}")
def edition_entry(edition_id: int, db: Session = Depends(get_db)):
    e = db.get(Edition, edition_id)
    if e is None:
        return RedirectResponse("/", status_code=303)
    step = progress_for(e).current_step
    target = {"collect": "/", "review": "review", "summaries": "summaries", "finish": "finish"}[step]
    return RedirectResponse(target if target == "/" else f"/e/{edition_id}/{target}", status_code=303)


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Status only - never secrets or article content."""
    cfg = get_config()
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    return JSONResponse({
        "status": "ok" if db_ok else "degraded", "version": __version__,
        "database": "ok" if db_ok else "error", "ai_mode": cfg.ai.mode, "feed_mode": cfg.rss.mode,
        "collecting": runner.is_running(), "using_example_config": cfg.using_example_config,
    }, status_code=200 if db_ok else 503)


__all__ = ["router", "select"]
