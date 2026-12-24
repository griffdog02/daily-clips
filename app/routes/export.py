"""Step 2: export the reviewed edition as a JSON handoff file."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.handoff import (
    export_blockers,
    export_handoff,
    latest_handoff_artifact,
    oversized_included,
    reviewed_included,
)
from app.settings import get_config
from app.web import edition_or_404, progress_for, templates

router = APIRouter()


def _missing_text(edition):
    return [a for a in reviewed_included(edition) if not a.has_body]


def _render(request, e, *, errors=None, msg=None, status_code=200):
    p = progress_for(e)
    blockers = export_blockers(e)
    artifact = latest_handoff_artifact(e)
    if artifact and not Path(artifact.path).exists():
        artifact = None
    return templates.TemplateResponse(request, "export.html", {
        "edition": e, "p": p, "step": "export",
        "errors": errors or [], "msg": msg,
        "missing_text": _missing_text(e),
        "oversized": [(a, len((a.body_text or "").encode("utf-8"))) for a in oversized_included(e)],
        "can_export": not blockers,
        "artifact": artifact,
    }, status_code=status_code)


@router.get("/e/{edition_id}/export")
def export_page(request: Request, edition_id: int, msg: str | None = None, db: Session = Depends(get_db)):
    return _render(request, edition_or_404(db, edition_id), msg=msg)


@router.post("/e/{edition_id}/export")
def export_edition(request: Request, edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    result = export_handoff(db, get_config(), e)
    if not result.ok:
        return _render(request, e, errors=result.errors, status_code=422)
    return RedirectResponse(f"/e/{edition_id}/export?msg={quote('Handoff file exported.')}", status_code=303)


@router.get("/e/{edition_id}/export/download")
def download_handoff(edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    art = latest_handoff_artifact(e)
    if art is None:
        raise HTTPException(404, "File not found")
    path = Path(art.path).resolve()
    if not path.is_relative_to(get_config().output_dir.resolve()) or not path.exists():
        raise HTTPException(404, "File is missing on disk")
    return FileResponse(path, filename=art.filename, media_type="application/json")
