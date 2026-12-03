"""Application settings.

Two layers, deliberately separate:

* YAML (``config/config.yaml``, falling back to ``config/config.example.yaml``) holds
  non-secret operational configuration. Unknown keys are rejected so typos fail loudly.
* Environment variables / ``.env`` (prefix ``DAILYCLIPS_``) hold secrets and per-machine
  path overrides. Secrets never live in YAML.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger(__name__)

AIMode = Literal["manual", "local", "openai", "azure_openai"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AppSection(_Section):
    timezone: str = "America/Los_Angeles"
    bind_host: str = "127.0.0.1"
    bind_port: int = Field(8501, ge=1, le=65535)
    data_dir: Path = Path(".runtime/data")
    output_dir: Path = Path(".runtime/output")
    log_dir: Path = Path(".runtime/logs")
    browser_profile_dir: Path = Path(".runtime/browser-profile")

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        ZoneInfo(v)  # raises if unknown
        return v


class ScheduleSection(_Section):
    weekdays_only: bool = True
    run_time: str = Field("06:00", pattern=r"^\d{2}:\d{2}$")


class ProcessingSection(_Section):
    max_articles_per_run: int = Field(75, ge=1)
    summary_bullets_per_article: int = Field(2, ge=1, le=10)
    max_themes: int = Field(5, ge=0, le=10)
    max_bullets_per_theme: int = Field(2, ge=1, le=5)
    suspicious_short_body_words: int = Field(250, ge=0)
    duplicate_body_review_threshold: float = Field(0.85, ge=0, le=1)
    article_body_retention_days: int = Field(30, ge=1)
    log_retention_days: int = Field(90, ge=1)
    excluded_url_patterns: list[str] = Field(default_factory=list)
    excluded_title_patterns: list[str] = Field(default_factory=list)


class LocalAISection(_Section):
    """An open-source model served by Ollama on this machine. Nothing leaves the computer."""

    endpoint: str = "http://127.0.0.1:11434"
    model: str = "qwen3:4b"
    # No longer used: summaries start from the Summaries page once PR has reviewed every article.
    # Still accepted so existing config.yaml files keep loading.
    auto_after_collection: bool = False
    max_body_chars: int = Field(12000, ge=2000, le=100000)  # longer articles are trimmed for the model only
    num_ctx: int = Field(8192, ge=2048, le=131072)  # model context window (tokens)
    temperature: float = Field(0.2, ge=0, le=1)
    timeout_seconds: int = Field(240, ge=10, le=1800)  # per article; CPU-only machines are slow
    keep_alive: str = "15m"  # keep the model loaded between articles
    disable_thinking: bool = True  # ask "thinking" models (e.g. Qwen3) to answer directly


class AISection(_Section):
    mode: AIMode = "manual"
    local: LocalAISection = Field(default_factory=LocalAISection)
    prompt_version: str = "v1"
    request_timeout_seconds: int = Field(120, ge=1)
    # Prompts longer than this are split into parts (chat tools reject very long pastes).
    max_prompt_chars: int = Field(30000, ge=4000, le=500000)
    chatgpt_url: str = "https://chatgpt.com/"
    copilot_url: str = "https://copilot.microsoft.com/"


class RSSSection(_Section):
    # custom  = discover from the configured sources and build our own RSS bundle (default)
    # rss_app = ingest the RSS.app bundle at bundle_url (same ingest path as custom)
    mode: Literal["custom", "rss_app"] = "custom"
    bundle_url: str = ""
    bundle_window_days: int = Field(7, ge=1, le=60)
    fixture_path: Path = Path("fixtures/sample_feed.xml")
    fixture_articles_index: Path = Path("fixtures/articles/index.yaml")


class CollectionSection(_Section):
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DailyClips/0.2 (internal media monitoring)"
    )
    request_timeout_seconds: int = Field(25, ge=5, le=120)
    max_items_per_source: int = Field(30, ge=1, le=200)
    max_workers: int = Field(6, ge=1, le=16)
    respect_robots_txt: bool = True
    first_run_lookback_hours: int = Field(24, ge=1, le=168)
    # Signed-in Edge profile (Playwright) for paywalled/blocked publishers. PR signs in once;
    # no passwords are stored by the app - only the browser profile's own cookies.
    browser_fallback: bool = True
    browser_headless: bool = True
    browser_timeout_seconds: int = Field(45, ge=10, le=180)


class OutputsSection(_Section):
    title: str = "Daily Clips"
    include_excerpts: bool = True


class FileConfig(_Section):
    app: AppSection = Field(default_factory=AppSection)
    schedule: ScheduleSection = Field(default_factory=ScheduleSection)
    processing: ProcessingSection = Field(default_factory=ProcessingSection)
    ai: AISection = Field(default_factory=AISection)
    rss: RSSSection = Field(default_factory=RSSSection)
    collection: CollectionSection = Field(default_factory=CollectionSection)
    outputs: OutputsSection = Field(default_factory=OutputsSection)
    sources_file: Path = Path("config/sources.yaml")


class EnvSettings(BaseSettings):
    """Secrets and machine-specific overrides from the environment / .env."""

    model_config = SettingsConfigDict(
        env_prefix="DAILYCLIPS_",
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    config_file: Path = Path("config/config.yaml")
    data_dir: Path | None = None
    output_dir: Path | None = None
    log_dir: Path | None = None
    database_url: str | None = None
    ai_mode: AIMode | None = None
    openai_api_key: SecretStr | None = None
    azure_openai_api_key: SecretStr | None = None
    azure_openai_endpoint: str | None = None


@dataclass(frozen=True)
class Config:
    file: FileConfig
    env: EnvSettings
    config_path: Path
    using_example_config: bool
    sources_path: Path
    using_example_sources: bool
    data_dir: Path
    output_dir: Path
    log_dir: Path
    database_url: str

    @property
    def app(self) -> AppSection:
        return self.file.app

    @property
    def processing(self) -> ProcessingSection:
        return self.file.processing

    @property
    def ai(self) -> AISection:
        return self.file.ai

    @property
    def rss(self) -> RSSSection:
        return self.file.rss

    @property
    def collection(self) -> CollectionSection:
        return self.file.collection

    @property
    def browser_profile_dir(self) -> Path:
        return resolve_path(self.file.app.browser_profile_dir)

    @property
    def outputs(self) -> OutputsSection:
        return self.file.outputs

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.file.app.timezone)

    @property
    def bullets_per_article(self) -> int:
        return self.file.processing.summary_bullets_per_article

    def resolve(self, p: Path) -> Path:
        return resolve_path(p)


def resolve_path(p: Path) -> Path:
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def _with_example_fallback(path: Path) -> tuple[Path, bool]:
    if path.exists():
        return path, False
    example = path.with_name(f"{path.stem}.example{path.suffix}")
    if example.exists():
        return example, True
    raise FileNotFoundError(f"Configuration file not found: {path} (and no {example.name})")


def load_config(env: EnvSettings | None = None) -> Config:
    env = env or EnvSettings()
    config_path, using_example = _with_example_fallback(resolve_path(env.config_file))
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    file_cfg = FileConfig.model_validate(raw)
    if env.ai_mode:
        file_cfg.ai.mode = env.ai_mode

    sources_path, using_example_sources = _with_example_fallback(resolve_path(file_cfg.sources_file))
    data_dir = resolve_path(env.data_dir or file_cfg.app.data_dir)
    output_dir = resolve_path(env.output_dir or file_cfg.app.output_dir)
    log_dir = resolve_path(env.log_dir or file_cfg.app.log_dir)
    database_url = env.database_url or f"sqlite:///{(data_dir / 'dailyclips.db').as_posix()}"

    if using_example:
        log.warning("Using example configuration %s; copy it to config/config.yaml", config_path)

    return Config(
        file=file_cfg,
        env=env,
        config_path=config_path,
        using_example_config=using_example,
        sources_path=sources_path,
        using_example_sources=using_example_sources,
        data_dir=data_dir,
        output_dir=output_dir,
        log_dir=log_dir,
        database_url=database_url,
    )


@lru_cache(maxsize=1)
def get_config() -> Config:
    return load_config()
