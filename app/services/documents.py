"""Output generation: DOCX, Constant Contact HTML, plain text, and the processing report.

DOCX layout (handoff section 16):
  * Section 1: one column, "CLIPS SUMMARY - <date>", every included article with bullets.
  * Then, per included article: a NEW-PAGE section break and a two-column section with
    outlet/date, title, byline, and the cleaned body (subheads, quotes, and lists preserved).

python-docx has no high-level API for columns, so ``set_columns`` writes ``w:cols`` directly.
Word does not need to be installed.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, date
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from app import __version__
from app.models import Article, ArtifactType, Edition, EditionStatus, utcnow
from app.services.artifacts import edition_dir, record_artifact, write_text_artifact
from app.services.cleanup import iter_blocks
from app.services.editions import excluded, ordered_included, required_bullet_problems
from app.settings import Config

log = logging.getLogger(__name__)
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "exports"

STYLE_SUMMARY_HEADING = "Clips Summary Heading"
STYLE_SUMMARY_TITLE = "Clips Summary Title"
STYLE_SUMMARY_META = "Clips Summary Meta"
STYLE_ARTICLE_META = "Clips Article Meta"
STYLE_ARTICLE_TITLE = "Clips Article Title"
STYLE_ARTICLE_BYLINE = "Clips Article Byline"
STYLE_ARTICLE_SUBHEAD = "Clips Article Subhead"
STYLE_ARTICLE_QUOTE = "Clips Article Quote"
BULLET_STYLE = "List Bullet"


# ---------------------------------------------------------------- naming

def long_date(d: date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def output_filenames(run_date: date, title: str = "Daily Clips") -> dict[str, str]:
    iso = run_date.isoformat()
    return {
        ArtifactType.DOCX: f"{title} - {iso}.docx",
        ArtifactType.HTML: f"{title} - {iso}.html",
        ArtifactType.TXT: f"{title} - {iso}.txt",
        ArtifactType.REPORT: f"Processing Report - {iso}.txt",
    }


def byline(a: Article) -> str:
    return f"By {a.author}" if a.author else "Byline unavailable"


# ---------------------------------------------------------------- DOCX helpers

def set_columns(section, num: int, space_twips: int = 432) -> None:
    sectPr = section._sectPr
    cols = sectPr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        # Schema order: cols must precede these siblings.
        successor = next(
            (sectPr.find(qn(t)) for t in ("w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg",
                                           "w:textDirection", "w:bidi", "w:rtlGutter", "w:docGrid",
                                           "w:printerSettings") if sectPr.find(qn(t)) is not None),
            None,
        )
        if successor is not None:
            successor.addprevious(cols)
        else:
            sectPr.append(cols)
    cols.set(qn("w:num"), str(num))
    cols.set(qn("w:space"), str(space_twips))
    cols.set(qn("w:equalWidth"), "1")


def get_columns(section) -> int:
    cols = section._sectPr.find(qn("w:cols"))
    if cols is None or cols.get(qn("w:num")) is None:
        return 1
    return int(cols.get(qn("w:num")))


def _style(doc: DocxDocument, name: str, *, size: float, bold=False, italic=False,
           space_after: float = 4, space_before: float = 0, color: RGBColor | None = None,
           left_indent: float | None = None, keep_with_next=False) -> None:
    st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.base_style = doc.styles["Normal"]
    st.font.size = Pt(size)
    st.font.bold = bold
    st.font.italic = italic
    if color is not None:
        st.font.color.rgb = color
    pf = st.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(space_before)
    pf.keep_with_next = keep_with_next
    if left_indent is not None:
        pf.left_indent = Inches(left_indent)


def _new_document() -> DocxDocument:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(6)
    grey = RGBColor(0x55, 0x55, 0x55)
    _style(doc, STYLE_SUMMARY_HEADING, size=16, bold=True, space_after=12, keep_with_next=True)
    _style(doc, STYLE_SUMMARY_TITLE, size=11.5, bold=True, space_before=10, space_after=1, keep_with_next=True)
    _style(doc, STYLE_SUMMARY_META, size=9.5, italic=True, color=grey, space_after=3, keep_with_next=True)
    _style(doc, STYLE_ARTICLE_META, size=9, color=grey, space_after=2, keep_with_next=True)
    _style(doc, STYLE_ARTICLE_TITLE, size=15, bold=True, space_after=4, keep_with_next=True)
    _style(doc, STYLE_ARTICLE_BYLINE, size=9.5, italic=True, space_after=10, keep_with_next=True)
    _style(doc, STYLE_ARTICLE_SUBHEAD, size=11, bold=True, space_before=6, space_after=3, keep_with_next=True)
    _style(doc, STYLE_ARTICLE_QUOTE, size=10.5, italic=True, left_indent=0.25)
    sec = doc.sections[0]
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(0.75))
    return doc


# ---------------------------------------------------------------- DOCX build

def build_docx(edition: Edition, articles: list[Article], cfg: Config) -> DocxDocument:
    doc = _new_document()
    set_columns(doc.sections[0], 1)
    doc.add_paragraph(f"CLIPS SUMMARY – {long_date(edition.run_date)}", style=STYLE_SUMMARY_HEADING)

    for a in articles:
        doc.add_paragraph(a.title, style=STYLE_SUMMARY_TITLE)
        doc.add_paragraph(f"{a.outlet} – {a.author or 'Byline unavailable'}", style=STYLE_SUMMARY_META)
        for b in a.summary_bullets:
            doc.add_paragraph(b, style=BULLET_STYLE)

    for a in articles:
        section = doc.add_section(WD_SECTION.NEW_PAGE)
        set_columns(section, 2)
        pub = long_date(a.published_at.date()) if a.published_at else "Date unavailable"
        doc.add_paragraph(f"{a.outlet} – {pub}", style=STYLE_ARTICLE_META)
        doc.add_paragraph(a.title, style=STYLE_ARTICLE_TITLE)
        doc.add_paragraph(byline(a), style=STYLE_ARTICLE_BYLINE)
        for kind, payload in iter_blocks(a.body_text or ""):
            if kind == "heading":
                doc.add_paragraph(payload, style=STYLE_ARTICLE_SUBHEAD)
            elif kind == "quote":
                doc.add_paragraph(payload, style=STYLE_ARTICLE_QUOTE)
            elif kind == "list":
                for item in payload:
                    doc.add_paragraph(item, style=BULLET_STYLE)
            else:
                doc.add_paragraph(payload)
        if not a.body_text:
            doc.add_paragraph("[Article body unavailable - see processing report]")
    return doc


def paragraphs_by_section(doc: DocxDocument) -> list[list[Paragraph]]:
    """Group body paragraphs by section (a paragraph holding w:sectPr ends its section)."""
    groups: list[list[Paragraph]] = [[]]
    for child in doc.element.body.iterchildren():
        if child.tag != qn("w:p"):
            continue
        groups[-1].append(Paragraph(child, doc))
        pPr = child.pPr
        if pPr is not None and pPr.find(qn("w:sectPr")) is not None:
            groups.append([])
    return groups


def validate_docx(path: Path, articles: list[Article], bullets_per_article: int,
                  excluded_titles: list[str] | None = None) -> list[str]:
    """Programmatic checks from handoff section 16. Returns a list of problems (empty = valid)."""
    problems: list[str] = []
    try:
        doc = Document(str(path))
    except Exception as exc:  # noqa: BLE001
        return [f"DOCX could not be opened: {exc}"]

    sections = list(doc.sections)
    groups = paragraphs_by_section(doc)
    expected_sections = 1 + len(articles)
    if len(sections) != expected_sections:
        problems.append(f"Expected {expected_sections} sections, found {len(sections)}")
        return problems

    if get_columns(sections[0]) != 1:
        problems.append("Summary section is not one column")
    summary = groups[0]
    summary_titles = [p.text for p in summary if p.style.name == STYLE_SUMMARY_TITLE]
    if not any(p.style.name == STYLE_SUMMARY_HEADING and p.text.startswith("CLIPS SUMMARY") for p in summary):
        problems.append("Missing 'CLIPS SUMMARY' heading")
    expected_titles = [a.title for a in articles]
    if summary_titles != expected_titles:
        problems.append(f"Summary titles/order mismatch: {summary_titles} != {expected_titles}")

    # Bullet counts per summary entry.
    counts: list[int] = []
    for p in summary:
        if p.style.name == STYLE_SUMMARY_TITLE:
            counts.append(0)
        elif p.style.name == BULLET_STYLE and counts:
            counts[-1] += 1
    for a, n in zip(articles, counts, strict=False):
        if n != bullets_per_article:
            problems.append(f"Summary for '{a.title}' has {n} bullets; expected {bullets_per_article}")

    full_titles: list[str] = []
    for i, a in enumerate(articles, start=1):
        sec, paras = sections[i], groups[i]
        if sec.start_type != WD_SECTION.NEW_PAGE:
            problems.append(f"Article '{a.title}' section does not start on a new page")
        if get_columns(sec) != 2:
            problems.append(f"Article '{a.title}' section is not two columns")
        titles = [p.text for p in paras if p.style.name == STYLE_ARTICLE_TITLE]
        full_titles.extend(titles)
        if titles != [a.title]:
            problems.append(f"Section {i + 1} should contain exactly the article '{a.title}', found {titles}")
        styles = {p.style.name for p in paras}
        for required in (STYLE_ARTICLE_META, STYLE_ARTICLE_BYLINE):
            if required not in styles:
                problems.append(f"Article '{a.title}' is missing {required}")
    if full_titles != expected_titles:
        problems.append("Full-text article order differs from summary order")

    for t in excluded_titles or []:
        if t in summary_titles or t in full_titles:
            problems.append(f"Excluded article appears in document: '{t}'")
    return problems


# ---------------------------------------------------------------- HTML / TXT / report

def _jinja() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def group_by_outlet(articles: list[Article]) -> OrderedDict[str, list[Article]]:
    groups: OrderedDict[str, list[Article]] = OrderedDict()
    for a in articles:
        groups.setdefault(a.outlet, []).append(a)
    return groups


def excerpts_for(articles: list[Article]) -> list[tuple[str, Article]]:
    return [(a.excerpt_candidates[0], a) for a in articles if a.excerpt_candidates]


def render_html(edition: Edition, articles: list[Article], cfg: Config) -> str:
    return _jinja().get_template("clips_email.html").render(
        title=cfg.outputs.title,
        date_long=long_date(edition.run_date),
        themes=edition.themes,
        excerpts=excerpts_for(articles) if cfg.outputs.include_excerpts else [],
        groups=group_by_outlet(articles),
    )


def render_txt(edition: Edition, articles: list[Article], cfg: Config) -> str:
    out = [f"{cfg.outputs.title.upper()} – {long_date(edition.run_date)}", ""]
    if edition.themes:
        out += ["PRIMARY THEMES", ""]
        for t in edition.themes:
            out.append(t.theme)
            out += [f"  - {b}" for b in t.bullets]
            out.append("")
    if cfg.outputs.include_excerpts:
        ex = excerpts_for(articles)
        if ex:
            out += ["NOTABLE EXCERPTS", ""]
            for quote, a in ex:
                out += [f"“{quote}”", f"  – {a.outlet}", ""]
    out += ["ARTICLES", ""]
    for outlet, arts in group_by_outlet(articles).items():
        out += [outlet.upper(), ""]
        for a in arts:
            out.append(a.title)
            out.append(a.canonical_url)
            if a.author:
                out.append(f"By {a.author}")
            out += [f"  - {b}" for b in a.summary_bullets]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def _fmt_dt(dt, cfg: Config) -> str:
    if dt is None:
        return "-"
    return dt.replace(tzinfo=UTC).astimezone(cfg.tz).strftime("%Y-%m-%d %H:%M %Z")


def render_report(edition: Edition, articles: list[Article], cfg: Config,
                  artifact_lines: list[str], docx_problems: list[str]) -> str:
    L: list[str] = []
    add = L.append
    add(f"PROCESSING REPORT – {long_date(edition.run_date)}")
    add(f"Generated {_fmt_dt(utcnow(), cfg)} by Daily Clips {__version__}")
    add(f"Collection mode: {edition.collection_mode}")
    if edition.collection_mode == "fixture":
        add("NOTE: fixture data - no live sources were contacted.")
    add("")
    add("COVERAGE")
    add(f"  Window: {_fmt_dt(edition.coverage_start, cfg)} -> {_fmt_dt(edition.coverage_end, cfg)}")
    if edition.collected_at and edition.started_at:
        secs = (edition.collected_at - edition.started_at).total_seconds()
        add(f"  Collection duration: {secs:.1f}s")
    add("")

    add("SOURCES")
    if edition.source_checks:
        label = {"ok": "OK", "no_new": "OK - no new items", "failed": "FAILED", "blocked": "BLOCKED"}
        checks = sorted(edition.source_checks, key=lambda c: c.source.priority)
        add(f"  Checked {len(checks)}; OK {sum(c.status in ('ok', 'no_new') for c in checks)}; "
            f"no new items {sum(c.status == 'no_new' for c in checks)}; "
            f"failed/blocked {sum(c.status in ('failed', 'blocked') for c in checks)}")
        for c in checks:
            add(f"  {c.source.name}: {label.get(c.status, c.status)} - seen {c.items_seen}, relevant "
                f"{c.items_matched}, new this edition {c.items_in_window}")
            if c.status in ("failed", "blocked") and c.detail:
                add(f"    {c.detail}")
    else:
        add("  Fixture/demo edition - no live sources were checked.")
    retrieval_failed = [a for a in articles if a.retrieval_status == "failed"]
    if retrieval_failed:
        add("  Articles whose text could not be loaded:")
        for a in retrieval_failed:
            add(f"    - [{a.outlet}] {a.title}: {a.retrieval_error}")
    add("")

    add("COUNTS")
    add(f"  Discovered: {edition.discovered_count}")
    add(f"  Included:   {len(articles)}")
    add(f"  Excluded:   {edition.discovered_count - len(articles)}")
    add("")

    add("EXCLUSIONS")
    exc = excluded(edition)
    if not exc:
        add("  None")
    for a in exc:
        add(f"  - [{a.outlet}] {a.title}")
        add(f"    Reason: {a.exclusion_reason or 'unspecified'}")
    overridden = [a for a in edition.articles if a.include_overridden]
    if overridden:
        add("")
        add("REVIEWER OVERRIDES")
        for a in overridden:
            add(f"  - {'Included' if a.included else 'Excluded'}: [{a.outlet}] {a.title}")
    add("")

    add("DUPLICATES")
    add("  Duplicate detection arrives in Milestone 3; no groups evaluated.")
    add("")

    add("EXTRACTION / AUTHENTICATION WARNINGS")
    warned = [a for a in articles if a.warnings]
    if not warned:
        add("  None")
    for a in warned:
        add(f"  - [{a.outlet}] {a.title}")
        for w in a.warnings:
            add(f"    * {w}")
    add("")

    add("AI")
    add(f"  Mode: {cfg.ai.mode} / prompt {cfg.ai.prompt_version}")
    edited = [a for a in articles if a.summary_edited_at]
    add(f"  Summaries edited by reviewer: {len(edited)}")
    from app.services.ai.local import draft_stats

    ds = draft_stats(edition)
    if ds.drafted:
        avg = f", avg {ds.avg_seconds:.0f}s per article" if ds.avg_seconds else ""
        add(f"  Local AI drafts: {ds.drafted} by {ds.model}{avg}; rewritten by reviewer: "
            f"{ds.rewritten} ({ds.rewrite_pct}%)")
    if edition.ai_errors:
        add("  AI problems:")
        for e in edition.ai_errors:
            add(f"    * {e['scope']}: {e['message']}")
    else:
        add("  No outstanding validation errors")
    add("")

    add("DOCUMENT VALIDATION")
    if docx_problems:
        for p in docx_problems:
            add(f"  FAIL: {p}")
    else:
        add("  PASS: summary/full-text counts, order, bullet counts, new-page two-column sections")
    add("")

    add("ARTIFACTS")
    L.extend(f"  {line}" for line in artifact_lines)
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- orchestration

@dataclass
class GenerationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    paths: dict[str, Path] = field(default_factory=dict)


def generate_outputs(session: Session, cfg: Config, edition: Edition) -> GenerationResult:
    articles = ordered_included(edition)
    errors: list[str] = []
    if not articles:
        errors.append("No included articles - nothing to generate")
    errors += required_bullet_problems(edition, cfg.bullets_per_article)
    if errors:
        return GenerationResult(ok=False, errors=errors)

    out_dir = edition_dir(cfg, edition)
    names = output_filenames(edition.run_date, cfg.outputs.title)
    paths = {k: out_dir / v for k, v in names.items()}

    docx_path = paths[ArtifactType.DOCX]
    try:
        build_docx(edition, articles, cfg).save(str(docx_path))
    except PermissionError:
        return GenerationResult(ok=False, errors=[f"Could not write {docx_path.name} - is it open in Word?"])
    docx_problems = validate_docx(docx_path, articles, cfg.bullets_per_article,
                                  [a.title for a in excluded(edition)])
    arts = [record_artifact(session, edition, ArtifactType.DOCX, docx_path)]
    arts.append(write_text_artifact(session, edition, ArtifactType.HTML, paths[ArtifactType.HTML],
                                    render_html(edition, articles, cfg)))
    arts.append(write_text_artifact(session, edition, ArtifactType.TXT, paths[ArtifactType.TXT],
                                    render_txt(edition, articles, cfg)))
    artifact_lines = [f"{a.filename}  sha256={a.checksum}" for a in arts]
    write_text_artifact(session, edition, ArtifactType.REPORT, paths[ArtifactType.REPORT],
                        render_report(edition, articles, cfg, artifact_lines, docx_problems))

    if docx_problems:
        edition.status_detail = "Document validation failed: " + "; ".join(docx_problems)
        session.commit()
        return GenerationResult(ok=False, errors=docx_problems, paths=paths)

    edition.generated_at = utcnow()
    edition.generated_version = edition.edit_version or 0
    edition.status = EditionStatus.GENERATED
    edition.status_detail = None
    session.commit()
    log.info("outputs_generated edition=%s articles=%s", edition.id, len(articles))
    return GenerationResult(ok=True, paths=paths)
