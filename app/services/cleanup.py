"""Body cleanup and extraction warnings.

Cleaned bodies use a tiny block format that survives into every output:
  blocks separated by blank lines; ``## `` = subhead, ``> `` = quote, ``- `` lines = list items.
"""

from __future__ import annotations

import hashlib
import re

from app.services.normalize import normalize_quotes, normalize_title

BOILERPLATE_LINE_PATTERNS = [
    r"^advertisement$",
    r"^(sign up|subscribe) (for|to) (our|the) .*newsletter.*$",
    r"^(share|tweet|email) (this|on)\b.*$",
    r"^(related|recommended|more from|read more)( stories| coverage)?:?.*$",
    r"^(click|tap) here to .*$",
    r"^we use cookies\b.*$",
    r"^this video player.*$",
    r"^follow (us|@).*$",
    r"^download the .{0,60}\bapp\b.*$",
    r"^(subscribe|sign up) (to|for) .{0,60}(youtube|newsletter|podcast).*$",
    r"^(listen|watch)( live)?:? .{0,80}$",
    r"^(get|stay) (the latest|up to date).{0,120}$",
    r"^copyright \d{4}.*$",
    r"^this story (was|has been) (updated|corrected).{0,40}$",
]
_BOILERPLATE = [re.compile(p, re.IGNORECASE) for p in BOILERPLATE_LINE_PATTERNS]

LOGIN_MARKERS = [
    "subscribe to continue",
    "sign in to continue",
    "log in to continue",
    "log in to read",
    "already a subscriber",
    "this article is for subscribers",
    "create a free account to continue",
]
RESIDUAL_MARKETING = ["newsletter", "subscribe now", "start your free trial"]


def clean_body(raw: str) -> str:
    """Drop boilerplate lines, normalize whitespace, keep block structure."""
    blocks: list[str] = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n")):
        lines = []
        for line in block.split("\n"):
            line = re.sub(r"[ \t]+", " ", line).strip()
            if not line or any(p.match(line) for p in _BOILERPLATE):
                continue
            lines.append(line)
        if lines:
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def plain_text(body: str) -> str:
    """Body without block markers, whitespace collapsed (for word counts and excerpt matching)."""
    lines = [re.sub(r"^(## |> |- )", "", ln) for ln in body.split("\n")]
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def word_count(body: str) -> int:
    return len(plain_text(body).split())


def body_hash(body: str) -> str:
    return hashlib.sha256(normalize_title(plain_text(body)).encode("utf-8")).hexdigest()


def iter_blocks(body: str):
    """Yield (kind, payload) with kind in heading|quote|list|paragraph."""
    for block in body.split("\n\n"):
        lines = block.split("\n")
        if len(lines) == 1 and lines[0].startswith("## "):
            yield "heading", lines[0][3:]
        elif all(ln.startswith("> ") for ln in lines):
            yield "quote", " ".join(ln[2:] for ln in lines)
        elif all(ln.startswith("- ") for ln in lines):
            yield "list", [ln[2:] for ln in lines]
        else:
            yield "paragraph", " ".join(lines)


def extraction_warnings(
    *, raw: str, body: str, feed_title: str, page_title: str | None, author: str | None,
    published_present: bool, short_threshold: int,
) -> list[str]:
    warnings: list[str] = []
    lowered = normalize_quotes(raw).lower()
    if any(m in lowered for m in LOGIN_MARKERS):
        warnings.append("Login/subscription page detected - session may have expired")
    words = word_count(body)
    if words == 0:
        warnings.append("No article body extracted")
    elif words < short_threshold:
        warnings.append(f"Short article ({words} words) - quick check that it's complete")
    if page_title and normalize_title(page_title) != normalize_title(feed_title):
        warnings.append(f"Title mismatch between feed and page: '{page_title}'")
    if not author:
        warnings.append("No byline found")
    if not published_present:
        warnings.append("No publication date found")
    body_lower = body.lower()
    if any(m in body_lower for m in RESIDUAL_MARKETING):
        warnings.append("Newsletter/subscription text may remain in body")
    if words and not re.search(r"[.!?\"'”)]\s*$", plain_text(body)):
        warnings.append("Body may be truncated (does not end with sentence punctuation)")
    return warnings
