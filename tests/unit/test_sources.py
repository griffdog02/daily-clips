import pytest

from app.models import Source
from app.services.relevance import deterministic_exclusion
from app.services.sources import load_source_entries, match_source
from app.settings import REPO_ROOT, EnvSettings, ProcessingSection, load_config

EXAMPLE = REPO_ROOT / "config" / "sources.example.yaml"


def _sources():
    out = []
    for e in load_source_entries(EXAMPLE):
        out.append(Source(key=e.key, name=e.name, canonical_domains=e.canonical_domains, priority=e.priority,
                          active=e.active, republisher_hint=e.republisher_hint,
                          excluded_title_patterns=e.excluded_title_patterns))
    return out


def test_all_17_approved_sources_configured():
    entries = load_source_entries(EXAMPLE)
    assert len(entries) == 17
    hints = {e.name for e in entries if e.republisher_hint}
    assert hints == {"Seattle Sports Station", "USA Today", "KING 5"}


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("seattletimes.com", "Seattle Times"),
        ("seahawkswire.usatoday.com", "Seahawks Wire"),  # longest match beats usatoday.com
        ("usatoday.com", "USA Today"),
        ("sports.mynorthwest.com", "Seattle Sports Station"),
        ("randomfanblog.example", None),
    ],
)
def test_match_source(host, expected):
    src = match_source(host, _sources())
    assert (src.name if src else None) == expected


@pytest.fixture
def processing():
    # Always the committed example config - never the developer's own config.yaml.
    return load_config(EnvSettings(config_file=REPO_ROOT / "config" / "config.example.yaml", _env_file=None)).processing


def _seahawks_com():
    return next(s for s in _sources() if s.key == "seahawks_com")


@pytest.mark.parametrize("title", ["MAILBAG: playoff questions", "Monday Round Up", "Weekly roundup"])
def test_seahawks_com_title_exclusions_case_insensitive(title, processing):
    reason = deterministic_exclusion(title=title, canonical_url="https://seahawks.com/news/x",
                                     host="seahawks.com", source=_seahawks_com(), processing=processing)
    assert reason and "Seahawks.com exclusion" in reason


def test_mailbag_rule_only_applies_to_seahawks_com(processing):
    st = next(s for s in _sources() if s.key == "seattle_times")
    assert deterministic_exclusion(title="Mailbag: answers", canonical_url="https://seattletimes.com/x",
                                   host="seattletimes.com", source=st, processing=processing) is None


@pytest.mark.parametrize(
    ("url", "title"),
    [
        ("https://seahawks.com/video/x", "Highlights"),
        ("https://seahawks.com/podcasts/x", "Episode 12"),
        ("https://seahawks.com/photos/x", "Practice"),
        ("https://seahawks.com/news/x", "WATCH: Practice highlights"),
        ("https://seahawks.com/news/x", "Live stream: press conference"),
    ],
)
def test_media_exclusions(url, title, processing):
    assert "Media item" in deterministic_exclusion(title=title, canonical_url=url, host="seahawks.com",
                                                   source=_seahawks_com(), processing=processing)


def test_unapproved_and_previously_processed(processing):
    assert "Unapproved" in deterministic_exclusion(title="x", canonical_url="https://a.example/x",
                                                   host="a.example", source=None, processing=processing)
    reason = deterministic_exclusion(title="Normal story", canonical_url="https://seahawks.com/news/x",
                                     host="seahawks.com", source=_seahawks_com(), processing=processing,
                                     previously_processed_on="2026-11-30")
    assert "2026-11-30" in reason


def test_inactive_source(processing):
    s = _seahawks_com()
    s.active = False
    assert "inactive" in deterministic_exclusion(title="x", canonical_url="https://seahawks.com/news/x",
                                                 host="seahawks.com", source=s, processing=ProcessingSection())
