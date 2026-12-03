"""Deterministic (non-AI) exclusion rules. Every exclusion carries a human-readable reason
and remains visible/overridable in the review UI."""

from __future__ import annotations

import re

from app.models import Source
from app.settings import ProcessingSection


def deterministic_exclusion(
    *,
    title: str,
    canonical_url: str,
    host: str,
    source: Source | None,
    processing: ProcessingSection,
    previously_processed_on: str | None = None,
) -> str | None:
    if source is None:
        return f"Unapproved outlet ({host or 'unknown host'})"
    if not source.active:
        return f"Source is inactive in configuration ({source.name})"
    for pattern in source.excluded_title_patterns:
        if re.search(pattern, title, re.IGNORECASE):
            return f"Title matches {source.name} exclusion '{pattern}'"
    for pattern in processing.excluded_url_patterns:
        if re.search(pattern, canonical_url, re.IGNORECASE):
            return f"Media item: URL matches '{pattern}' (video/podcast/gallery/live stream)"
    for pattern in processing.excluded_title_patterns:
        if re.search(pattern, title, re.IGNORECASE):
            return f"Media item: title matches '{pattern}'"
    if previously_processed_on:
        return f"Previously processed in the {previously_processed_on} edition"
    return None
