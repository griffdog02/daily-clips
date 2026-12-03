"""Step 2: AI summaries (manual copy/paste hand-off) and edition themes."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.ai.manual import (
    build_fixture_response,
    build_package,
    build_parts,
    build_themes_prompt,
    eligible_articles,
    import_response,
    package_filename,
    save_package,
)
from app.services import runner
from app.services.ai.local import (
    OllamaClient,
    awaiting_review,
    can_redraft,
    draftable_articles,
    draft_stats,
    model_key,
    model_stats,
    needs_draft,
)
from app.services.editions import ordered_included, save_themes
from app.settings import REPO_ROOT, get_config
from app.web import edition_or_404, progress_for, templates

router = APIRouter()
FIXTURE_RESPONSE = REPO_ROOT / "fixtures" / "sample_ai_response.yaml"

FRIENDLY = {
    "Not valid JSON": "The pasted text isn't the expected format. Make sure you copied the AI's whole answer "
                      "(it starts with { and ends with }).",
}


def _friendly(issue: dict) -> dict:
    msg = issue["message"]
    for k, v in FRIENDLY.items():
        if msg.startswith(k):
            msg = f"{v} ({issue['message']})"
    return {"scope": issue["scope"], "message": msg}


def local_context(e, model: str | None = None) -> dict | None:
    """Local-AI panel data: chosen model (picker), installed models, progress, per-model stats."""
    cfg = get_config()
    if cfg.ai.mode != "local":
        return None
    probe = OllamaClient(cfg.ai.local)
    try:
        installed = probe.status().installed_models
    finally:
        probe.close()
    chosen = model if model and model_key(model) in installed else cfg.ai.local.model
    client = OllamaClient(cfg.ai.local, model=chosen)
    try:
        status = client.status()
    finally:
        client.close()
    job = runner.current()
    eligible = draftable_articles(e)
    return {
        "status": status,
        "model": chosen,
        "default_model": cfg.ai.local.model,
        "installed": installed,
        "stats": draft_stats(e),
        "per_model": model_stats(e),
        "todo": sum(1 for a in eligible if needs_draft(a)),
        "redraftable": sum(1 for a in eligible if can_redraft(a, chosen)),
        "awaiting_review": awaiting_review(e),
        "job": job if job and job.get("kind") == "summaries" and job.get("edition_id") == e.id else None,
        "busy": runner.is_running(),
    }


def _render(request, e, *, ids=None, issues=None, pasted="", msg=None, error=None, theme_rows=None,
            status_code=200, model=None):
    cfg = get_config()
    selected = set(ids) if ids else None
    rows = theme_rows if theme_rows is not None else [(t.theme, "\n".join(t.bullets)) for t in e.themes]
    rows = rows + [("", "")] * max(0, cfg.processing.max_themes - len(rows))
    parts = build_parts(e, cfg, selected)
    has_summaries = any(a.summary_bullets for a in ordered_included(e))
    local = local_context(e, model)
    return templates.TemplateResponse(request, "summaries.html", {
        "edition": e, "p": progress_for(e), "cfg": cfg, "step": "summaries", "local": local,
        "articles": ordered_included(e), "eligible": eligible_articles(e), "selected": selected,
        "parts": parts, "themes_prompt": build_themes_prompt(e, cfg) if has_summaries else "",
        "ids_query": "&".join(f"ids={i}" for i in sorted(selected or [])),
        "issues": [_friendly(i) for i in (issues or [])], "pasted": pasted, "theme_rows": rows,
        "msg": msg, "error": error,
        "fixture_available": e.collection_mode == "fixture" and FIXTURE_RESPONSE.exists(),
    }, status_code=status_code)


@router.get("/e/{edition_id}/summaries")
def summaries(request: Request, edition_id: int, ids: list[int] | None = None, msg: str | None = None,
              model: str | None = None, db: Session = Depends(get_db)):
    return _render(request, edition_or_404(db, edition_id), ids=ids, msg=msg, model=model)


@router.post("/e/{edition_id}/summaries/draft")
def draft_now(edition_id: int, model: str = Form(""), mode: str = Form("missing"), db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    if get_config().ai.mode != "local":
        return RedirectResponse(f"/e/{edition_id}/summaries", status_code=303)
    back = f"/e/{edition_id}/summaries?model={quote(model)}" if model else f"/e/{edition_id}/summaries"
    sep = "&" if "?" in back else "?"
    if awaiting_review(e):
        n = awaiting_review(e)
        return RedirectResponse(f"{back}{sep}msg={quote(f'Review the remaining {n} article(s) first - summaries start once every article has a decision.')}",
                                status_code=303)
    if not runner.start_summaries(e.id, model=model or None, redraft=mode == "redraft"):
        return RedirectResponse(f"{back}{sep}msg={quote('Another job is running - try again when it finishes.')}",
                                status_code=303)
    return RedirectResponse(back, status_code=303)


@router.get("/api/e/{edition_id}/draft-status")
def draft_status(edition_id: int):
    job = runner.current()
    if job and job.get("kind") == "summaries" and job.get("edition_id") == edition_id:
        return {"running": True, "status": "drafting", "detail": job.get("text"), "model": job.get("model"),
                "article_ids": job.get("article_ids", []),
                "done": job.get("done", 0), "total": job.get("total", 0)}
    return {"running": False, "status": "idle", "detail": None, "done": 0, "total": 0}


@router.get("/e/{edition_id}/summaries/prompt.txt")
def download_prompt(edition_id: int, ids: list[int] | None = None, part: int | None = None,
                    db: Session = Depends(get_db)):
    cfg = get_config()
    e = edition_or_404(db, edition_id)
    selected = set(ids) if ids else None
    if part:
        parts = build_parts(e, cfg, selected)
        text = parts[part - 1].text if 0 < part <= len(parts) else ""
    else:
        text = build_package(e, cfg, selected)
    save_package(db, cfg, e, build_package(e, cfg, selected))
    return PlainTextResponse(text, headers={
        "Content-Disposition": f'attachment; filename="{package_filename(e, part)}"'})


@router.get("/e/{edition_id}/summaries/themes-prompt.txt")
def download_themes_prompt(edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    return PlainTextResponse(build_themes_prompt(e, get_config()), headers={
        "Content-Disposition": f'attachment; filename="AI Themes Prompt - {e.run_date.isoformat()}.txt"'})


@router.post("/e/{edition_id}/summaries/import")
async def import_ai(request: Request, edition_id: int, response_text: str = Form(""),
                    response_file: UploadFile | None = File(None), db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    raw = response_text
    if response_file is not None and response_file.filename:
        raw = (await response_file.read()).decode("utf-8-sig", errors="replace")
    if not raw.strip():
        return _render(request, e, issues=[{"scope": "Answer", "message": "Paste the AI's answer into the box first."}],
                       status_code=422)
    result = import_response(db, get_config(), e, raw)
    if not result.ok:
        return _render(request, e, issues=[i.as_dict() for i in result.issues], pasted=raw, status_code=422)
    n = len(result.response.articleSummaries)
    bits = []
    if n:
        bits.append(f"Imported summaries for {n} article(s).")
    if result.themes_provided:
        bits.append(f"Imported {len(result.response.primaryThemes)} key theme(s).")
    if result.missing:
        bits.append(f"{len(result.missing)} article(s) still need summaries - copy the next part.")
    return RedirectResponse(f"/e/{edition_id}/summaries?msg={quote(' '.join(bits))}#import", status_code=303)


@router.post("/e/{edition_id}/summaries/load-sample")
def load_sample(request: Request, edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    if e.collection_mode != "fixture":
        return RedirectResponse(f"/e/{edition_id}/summaries", status_code=303)
    return _render(request, e, pasted=build_fixture_response(e, FIXTURE_RESPONSE),
                   msg="Sample answer loaded below. Click Check & import.")


@router.post("/e/{edition_id}/themes")
async def themes(request: Request, edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    form = await request.form()
    rows, i = [], 0
    while f"theme_{i}" in form:
        rows.append((str(form.get(f"theme_{i}", "")), str(form.get(f"bullets_{i}", ""))))
        i += 1
    errors = save_themes(db, get_config(), e, rows)
    if errors:
        return _render(request, e, error=" ".join(errors), theme_rows=[r for r in rows if r[0] or r[1]],
                       status_code=422)
    return RedirectResponse(f"/e/{edition_id}/summaries?msg={quote('Themes saved.')}#themes", status_code=303)
