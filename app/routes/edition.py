"""Step 1: review articles (card grid + article page)."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import runner
from app.services.ai.local import drafts_of, pr_edited, use_draft
from app.services.collection import retry_article
from app.services.editions import decide_article, decide_many, include_remaining, save_summary
from app.settings import get_config
from app.web import article_or_404, edition_or_404, progress_for, templates

router = APIRouter()
TABS = ("todo", "included", "excluded", "filtered", "all")


def ordered(edition):
    """Review order: newest first, so the morning's freshest coverage is on top."""
    from datetime import datetime

    return sorted(edition.articles, key=lambda a: (a.published_at or datetime.min, a.id), reverse=True)


def tab_filter(articles, tab):
    return {
        "todo": [a for a in articles if a.card_state == "pending"],
        "included": [a for a in articles if a.card_state == "included"],
        "excluded": [a for a in articles if a.card_state == "excluded"],
        "filtered": [a for a in articles if a.card_state == "filtered"],
        "all": [a for a in articles if a.card_state != "filtered"],
    }[tab]


@router.get("/e/{edition_id}/review")
def review(request: Request, edition_id: int, tab: str | None = None, msg: str | None = None,
           db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    p = progress_for(e)
    tab = tab if tab in TABS else ("todo" if p.pending else "all")
    arts = ordered(e)
    return templates.TemplateResponse(request, "review.html", {
        "edition": e, "p": p, "tab": tab, "articles": tab_filter(arts, tab),
        "counts": {t: len(tab_filter(arts, t)) for t in TABS}, "msg": msg, "step": "review",
    })


def _neighbours(edition, article, tab):
    arts = tab_filter(ordered(edition), tab) if tab in TABS else ordered(edition)
    if article not in arts:
        arts = ordered(edition)
    i = arts.index(article)
    prev_a = arts[i - 1] if i > 0 else None
    next_a = arts[i + 1] if i + 1 < len(arts) else None
    return i + 1, len(arts), prev_a, next_a


def _next_pending(edition, after):
    arts = ordered(edition)
    start = arts.index(after) + 1 if after in arts else 0
    for a in arts[start:] + arts[:start]:
        if a.card_state == "pending" and a.id != after.id:
            return a
    return None


@router.get("/e/{edition_id}/article/{article_id}")
def article_page(request: Request, edition_id: int, article_id: int, tab: str = "all", msg: str | None = None,
                 error: str | None = None, model: str | None = None, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    pos, count, prev_a, next_a = _neighbours(e, a, tab)
    from app.routes.summaries import local_context

    local = local_context(e, model) if a.included and a.has_body else None
    drafting = bool(local and local["job"] and a.id in local["job"].get("article_ids", []))
    return templates.TemplateResponse(request, "article.html", {
        "edition": e, "a": a, "p": progress_for(e), "tab": tab, "pos": pos, "count": count,
        "prev_a": prev_a, "next_a": next_a, "msg": msg, "error": error, "step": "review",
        "cfg": get_config(), "local": local, "drafts": drafts_of(a), "pr_edited": pr_edited(a),
        "drafting": drafting,
    })


@router.post("/e/{edition_id}/article/{article_id}/draft")
def draft_one(edition_id: int, article_id: int, model: str = Form(""), tab: str = Form("all"),
              db: Session = Depends(get_db)):
    """Draft (or re-draft for comparison) this one article with the chosen local model."""
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    back = f"/e/{edition_id}/article/{article_id}?tab={tab}&model={quote(model)}"
    if not runner.start_summaries(e.id, model=model or None, redraft=True, article_ids={a.id}):
        return RedirectResponse(back + "&error=" + quote("Another job is running - try again when it finishes."),
                                status_code=303)
    return RedirectResponse(back + "#summary", status_code=303)


@router.post("/e/{edition_id}/article/{article_id}/use-draft")
def use_model_draft(edition_id: int, article_id: int, model: str = Form(...), tab: str = Form("all"),
                    db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    ok = use_draft(db, a, model)
    msg = f"Now using the {model} draft." if ok else "That draft no longer exists."
    return RedirectResponse(f"/e/{edition_id}/article/{article_id}?tab={tab}&msg={quote(msg)}#summary",
                            status_code=303)


@router.post("/e/{edition_id}/article/{article_id}/decide")
def decide(edition_id: int, article_id: int, decision: str = Form(...), reason: str = Form(""),
           other_reason: str = Form(""), back: str = Form("next"), tab: str = Form("todo"),
           db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    include = decision == "include"
    decide_article(db, a, include, other_reason.strip() or reason)
    if include and a.retrieval_status == "pending":
        retry_article(db, get_config(), a)  # rule-filtered item PR chose to include: fetch it now
    if back == "grid":
        return RedirectResponse(f"/e/{edition_id}/review?tab={tab}#card-{a.id}", status_code=303)
    nxt = _next_pending(e, a)
    word = "Included" if include else "Excluded"
    if nxt:
        return RedirectResponse(f"/e/{edition_id}/article/{nxt.id}?tab=todo&msg={quote(word + ' - here is the next one.')}",
                                status_code=303)
    return RedirectResponse(f"/e/{edition_id}/review?tab=all&msg={quote('All articles reviewed. Nice work!')}",
                            status_code=303)


@router.post("/e/{edition_id}/review/bulk")
def bulk_decide(edition_id: int, ids: list[int] = Form([]), action: str = Form(...), reason: str = Form(""),
                tab: str = Form("todo"), db: Session = Depends(get_db)):
    """Include or exclude several selected cards at once."""
    e = edition_or_404(db, edition_id)
    back = f"/e/{edition_id}/review?tab={tab}"
    if not ids:
        return RedirectResponse(f"{back}&msg={quote('Select one or more articles first.')}", status_code=303)
    if action not in ("include", "exclude"):
        return RedirectResponse(back, status_code=303)
    include = action == "include"
    changed = decide_many(db, e, ids, include, reason)
    for a in changed:
        if include and a.retrieval_status == "pending":
            retry_article(db, get_config(), a)  # rule-filtered items PR chose to include: fetch them now
    word = "Included" if include else "Excluded"
    detail = "" if include or not reason else f' ("{reason}")'
    return RedirectResponse(f"{back}&msg={quote(f'{word} {len(changed)} article(s){detail}.')}", status_code=303)


@router.post("/e/{edition_id}/review/include-rest")
def include_rest(edition_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    n = include_remaining(db, e)
    return RedirectResponse(f"/e/{edition_id}/review?tab=all&msg={quote(f'Included the remaining {n} article(s).')}",
                            status_code=303)


@router.post("/e/{edition_id}/article/{article_id}/summary")
def summary(edition_id: int, article_id: int, bullets: str = Form(""), back: str = Form(""),
            db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    errors = save_summary(db, a, bullets)
    if errors:
        return RedirectResponse(f"/e/{edition_id}/article/{article_id}?error={quote(errors[0])}#summary",
                                status_code=303)
    if back == "summaries":
        return RedirectResponse(f"/e/{edition_id}/summaries?msg={quote('Summary saved.')}#a-{article_id}",
                                status_code=303)
    return RedirectResponse(f"/e/{edition_id}/article/{article_id}?msg={quote('Summary saved.')}#summary",
                            status_code=303)


@router.post("/e/{edition_id}/article/{article_id}/retry")
def retry(edition_id: int, article_id: int, db: Session = Depends(get_db)):
    e = edition_or_404(db, edition_id)
    a = article_or_404(db, e, article_id)
    retry_article(db, get_config(), a)
    msg = "Loaded the article." if a.retrieval_status == "succeeded" else "Still couldn't load it."
    return RedirectResponse(f"/e/{edition_id}/article/{article_id}?msg={quote(msg)}", status_code=303)
