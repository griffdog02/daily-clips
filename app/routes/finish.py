"""Step 3: create the Daily Clips files, copy for Constant Contact, mark done."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Artifact, ArtifactType
from app.services.documents import generate_outputs
from app.services.editions import mark_complete
from app.settings import get_config
from app.web import edition_or_404, progress_for, templates

router = APIRouter()
MEDIA = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".json": "application/json"}
TILES = [
    (ArtifactType.DOCX, "Word document", "The full Daily Clips with summaries and articles."),
    (ArtifactType.HTML, "Email (HTML)", "For Constant Contact. Or use Copy below."),
    (ArtifactType.TXT, "Plain text", "Fallback if the HTML paste misbehaves."),
    (ArtifactType.REPORT, "Processing report", "What was found, filtered, and any problems."),
]


def _render(request, e, *, errors=None, msg=None, status_code=200):
    latest: dict[str, Artifact] = {}
    for art in e.artifacts:
        latest[art.type] = art
    html_body = ""
    html_art = latest.get(ArtifactType.HTML)
    if html_art and Path(html_art.path).exists():
        html_body = Path(html_art.path).read_text(encoding="utf-8")
        start, end = html_body.find('<div id="clips-content">'), html_body.rfind("</div>")
        html_body = html_body[start:end + 6] if start >= 0 else ""
    return templates.TemplateResponse(request, "finish.html", {
        "edition": e, "p": progress_for(e), "step": "finish", "cfg": get_config(),
        "tiles": [(t, label, desc, latest.get(t)) for t, label, desc in TILES],
        "html_body": html_body, "errors": errors or [], "msg": msg,
    }, status_code=status_code)


@router.get("/e/{edition_id}/finish")
def finish(request: Request, edition_id: int, msg: str | None = None, db: Session = Depends(get_db)):
    return _render(request, edition_or_404(db, edition_id), msg=msg)


@router.post("/e/{edition_id}/finish/generate")
def generate(request: Request, edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    p = progress_for(e)
    if p.pending:
        return _render(request, e, errors=[f"{p.pending} article(s) still need a decision on the Review step."],
                       status_code=422)
    result = generate_outputs(db, get_config(), e)
    if not result.ok:
        return _render(request, e, errors=result.errors, status_code=422)
    return RedirectResponse(f"/e/{edition_id}/finish?msg={quote('Daily Clips created.')}", status_code=303)


@router.get("/e/{edition_id}/files/{artifact_id}")
def download(edition_id: int, artifact_id: int, db: Session = Depends(get_db)):
    art = db.get(Artifact, artifact_id)
    if art is None or art.edition_id != edition_id:
        raise HTTPException(404, "File not found")
    path = Path(art.path).resolve()
    if not path.is_relative_to(get_config().output_dir.resolve()) or not path.exists():
        raise HTTPException(404, "File is missing on disk")
    return FileResponse(path, filename=art.filename, media_type=MEDIA.get(path.suffix, "application/octet-stream"))


@router.post("/e/{edition_id}/finish/complete")
def complete(request: Request, edition_id: int, reviewed_by: str = Form(""), db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    error = mark_complete(db, e, reviewed_by)
    if error:
        return _render(request, e, errors=[error], status_code=409)
    return RedirectResponse(f"/e/{edition_id}/finish?msg={quote('Marked as done. See you tomorrow!')}",
                            status_code=303)
