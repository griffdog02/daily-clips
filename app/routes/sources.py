from __future__ import annotations

import threading
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Source, SourceCheck
from app.services.browser import open_signin_window, playwright_installed, signin_info
from app.services.discovery import parse_feed_bytes
from app.services.fetch import Fetcher
from app.services.relevance import deterministic_exclusion
from app.services.sources import load_source_entries, match_source, sync_sources
from app.services.normalize import host_of
from app.settings import get_config
from app.web import templates

router = APIRouter()
_signin_lock = threading.Lock()


def _latest_checks(db: Session) -> dict[int, SourceCheck]:
    latest: dict[int, SourceCheck] = {}
    for c in db.scalars(select(SourceCheck).order_by(SourceCheck.checked_at)):
        latest[c.source_id] = c
    return latest


def _render(request, db, *, test=None, msg=None, error=None):
    cfg = get_config()
    entries = {e.key: e for e in load_source_entries(cfg.sources_path)}
    sources = sync_sources(db, list(entries.values()))
    db.commit()
    checks = _latest_checks(db)
    return templates.TemplateResponse(request, "sources.html", {
        "rows": [(s, entries.get(s.key), checks.get(s.id)) for s in sources if s.active],
        "cfg": cfg, "signin": signin_info(cfg), "playwright": playwright_installed(),
        "signin_running": _signin_lock.locked(), "test": test, "msg": msg, "error": error, "nav": "sources",
        "bundle_exists": (cfg.data_dir / "bundle.xml").exists(),
    })


@router.get("/sources")
def sources_page(request: Request, msg: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    return _render(request, db, msg=msg, error=error)


@router.post("/sources/signin")
def start_signin(db: Session = Depends(get_db)):
    cfg = get_config()
    if not playwright_installed():
        return RedirectResponse("/sources?error=" + quote("Browser support isn't installed. Run scripts\\install.ps1."),
                                status_code=303)
    if not _signin_lock.acquire(blocking=False):
        return RedirectResponse("/sources?error=" + quote("The sign-in window is already open."), status_code=303)
    entries = load_source_entries(cfg.sources_path)
    urls = [e.homepage_url for e in entries if e.homepage_url and (e.requires_auth or e.retrieval == "browser")]
    urls += [e.homepage_url for e in entries if e.homepage_url and e.homepage_url not in urls]

    def work():
        try:
            open_signin_window(cfg, urls)
        finally:
            _signin_lock.release()

    threading.Thread(target=work, name="publisher-signin", daemon=True).start()
    return RedirectResponse("/sources?msg=" + quote(
        "An Edge window opened on this computer with a tab for each publisher. Sign in where needed, "
        "then close the window."), status_code=303)


@router.post("/sources/test-feed")
def test_feed(request: Request, feed_url: str = Form(...), db: Session = Depends(get_db)):
    """Preview how an RSS.app (or any) feed would be ingested. Changes nothing."""
    cfg = get_config()
    feed_url = feed_url.strip()
    if not feed_url.lower().startswith(("http://", "https://")):
        return _render(request, db, error="Enter a full feed URL starting with https://")
    fetcher = Fetcher(cfg.collection)
    try:
        r = fetcher.get(feed_url)
    finally:
        fetcher.close()
    if not r.ok:
        return _render(request, db, test={"url": feed_url, "error": r.error})
    try:
        items = parse_feed_bytes(r.content)
    except ValueError as exc:
        return _render(request, db, test={"url": feed_url, "error": f"That URL isn't a valid RSS/Atom feed: {exc}"})
    sources = db.scalars(select(Source)).all()
    rows = []
    for it in items[:100]:
        host = host_of(it.canonical_url)
        src = match_source(host, sources)
        rule = deterministic_exclusion(title=it.title, canonical_url=it.canonical_url, host=host, source=src,
                                       processing=cfg.processing)
        rows.append({"item": it, "source": src, "rule": rule})
    return _render(request, db, test={"url": feed_url, "rows": rows, "count": len(items)})


@router.get("/feeds/bundle.xml")
def bundle():
    path = get_config().data_dir / "bundle.xml"
    if not path.exists():
        return Response("<rss version=\"2.0\"><channel><title>Not built yet</title></channel></rss>",
                        media_type="application/rss+xml", status_code=404)
    return FileResponse(path, media_type="application/rss+xml; charset=utf-8")
