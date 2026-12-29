"""HTML -> cleaned article body (the app's block format) + page metadata, via trafilatura."""

from __future__ import annotations

import html as htmlmod
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import trafilatura
from lxml import html as lxml_html

from app.services.cleanup import clean_body, word_count


@dataclass
class Extracted:
    body: str
    title: str | None
    author: str | None
    published_at: datetime | None
    description: str | None


def _parse_date(value: str | None) -> datetime | None:
    """ISO-8601-ish -> naive UTC. Date-only values become midnight UTC."""
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    v = re.sub(r"(\.\d+)(?=[+-]\d{2}:?\d{2}$|$)", "", v)  # drop fractional seconds
    v = re.sub(r"(T[\d:]+[+-]\d{2})(\d{2})$", r"\1:\2", v)  # +0000 -> +00:00
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        try:
            dt = datetime.fromisoformat(v[:10])
        except ValueError:
            return None
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt


META_DATE_SELECTORS = [
    "//meta[@property='article:published_time']/@content",
    "//meta[@name='article:published_time']/@content",
    "//meta[@itemprop='datePublished']/@content",
    "//meta[@name='parsely-pub-date']/@content",
    "//meta[@name='pubdate']/@content",
    "//meta[@name='publish-date']/@content",
    "//meta[@name='sailthru.date']/@content",
    "//meta[@name='date']/@content",
]


def _json_ld_strings(doc, key: str) -> list[str]:
    found: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get(key), str):
                found.append(node[key])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for script in doc.xpath("//script[@type='application/ld+json']/text()"):
        try:
            walk(json.loads(script))
        except ValueError:
            continue
    return found


def precise_published(html: str) -> datetime | None:
    """Publication timestamp with time of day and timezone, from the page's own metadata.
    (trafilatura/htmldate return dates only and reject dates later than *local* today, which
    misdates fresh articles every evening in Pacific time.)"""
    try:
        doc = lxml_html.fromstring(html)
    except (ValueError, lxml_html.etree.ParserError):
        return None
    candidates = [v for sel in META_DATE_SELECTORS for v in doc.xpath(sel)]
    candidates += _json_ld_strings(doc, "datePublished")
    candidates += doc.xpath("//article//time/@datetime") + doc.xpath("//time/@datetime")
    for c in candidates:
        dt = _parse_date(c)
        if dt and ("T" in c or len(c.strip()) > 10):  # prefer values that carry a time of day
            return dt
    for c in candidates:
        dt = _parse_date(c)
        if dt:
            return dt
    return None


def markdown_to_blocks(md: str, title: str | None) -> str:
    """trafilatura markdown -> '## ' subheads, '> ' quotes, '- ' lists, plain paragraphs."""
    out: list[str] = []
    for line in md.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        s = re.sub(r"</?u>|\*\*|__", "", s)          # bold/underline markup
        s = re.sub(r"(?<!\w)\*(?!\s)([^*]+)\*(?!\w)", r"\1", s)  # *italics*
        s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)      # images
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)  # links -> text
        s = s.replace("\xa0", " ").strip()
        if not s:
            out.append("")
            continue
        m = re.match(r"^#{1,6}\s+(.*)$", s)
        if m:
            heading = m.group(1).strip()
            if title and heading.lower() == title.strip().lower():
                continue  # page H1 duplicates the title
            out += ["", f"## {heading}", ""]
        elif re.match(r"^[-*+]\s+", s):
            out.append("- " + re.sub(r"^[-*+]\s+", "", s))
        elif re.match(r"^\d+[.)]\s+", s):
            out.append("- " + s)
        elif s.startswith(">"):
            out += ["", "> " + s.lstrip("> ").strip(), ""]
        else:
            out += ["", s, ""]
    return clean_body("\n".join(out))


THIN_BODY_WORDS = 80


def _extract_body(html: str, url: str, title: str | None) -> str:
    """Strict extraction first. Some station sites (KING 5) wrap every paragraph in its own block, which
    the strict pass can discard, so a thin result falls back to a looser pass and then to the
    article text the publisher puts in the page's own structured data."""
    def run(**mode) -> str:
        md = trafilatura.extract(html, url=url, output_format="markdown", include_formatting=True,
                                 include_comments=False, include_tables=False, **mode) or ""
        return markdown_to_blocks(md, title)

    body = run(favor_precision=True)
    if word_count(body) >= THIN_BODY_WORDS and "\n\n" in body:
        return body
    candidates = [body, run(favor_recall=True), _structured_body(html)]
    most = max(word_count(c) for c in candidates)
    # Among versions that are equally complete, keep the one that still has its paragraphs.
    return max((c for c in candidates if word_count(c) >= 0.9 * most), key=lambda c: c.count("\n\n"))


def _structured_body(html: str) -> str:
    try:
        doc = lxml_html.fromstring(html)
    except (ValueError, lxml_html.etree.ParserError):
        return ""
    texts = _json_ld_strings(doc, "articleBody")
    if not texts:
        return ""
    text = htmlmod.unescape(max(texts, key=len))
    text = re.sub(r"</p>|<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return clean_body(re.sub(r"\s*\n\s*", "\n\n", text.strip()))


def feed_article_body(fragment: str) -> str:
    """Article text from the HTML an outlet puts in its own feed (WordPress content:encoded)."""
    try:
        doc = lxml_html.fromstring(f"<div>{fragment}</div>")
    except (ValueError, lxml_html.etree.ParserError):
        return ""
    for junk in doc.xpath(".//script|.//style|.//figure|.//iframe"):
        junk.drop_tree()
    out: list[str] = []
    for el in doc.iter("p", "h2", "h3", "h4", "li"):
        text = re.sub(r"\s+", " ", el.text_content()).strip()
        if not text or re.match(r"^The post .+ appeared first on .+$", text):
            continue
        quoted = any(a.tag == "blockquote" for a in el.iterancestors())
        prefix = {"h2": "## ", "h3": "## ", "h4": "## ", "li": "- "}.get(el.tag, "> " if quoted else "")
        joined = el.tag == "li" and out and out[-1].startswith("- ")
        if joined:
            out[-1] += "\n- " + text
        else:
            out.append(prefix + text)
    return clean_body("\n\n".join(out))


def extract_article(html: str, url: str) -> Extracted:
    meta = trafilatura.extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    body = _extract_body(html, url, title)
    return Extracted(
        body=body,
        title=title,
        author=(meta.author if meta else None) or None,
        published_at=precise_published(html) or _parse_date(meta.date if meta else None),
        description=meta.description if meta else None,
    )


def extract_metadata_only(html: str, url: str) -> Extracted:
    meta = trafilatura.extract_metadata(html, default_url=url)
    return Extracted(body="", title=meta.title if meta else None, author=meta.author if meta else None,
                     published_at=precise_published(html) or _parse_date(meta.date if meta else None),
                     description=meta.description if meta else None)
