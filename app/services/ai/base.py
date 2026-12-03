"""AI provider contract. Manual, OpenAI and Azure OpenAI modes all produce the same
``AIResponse`` (see validation.py), so switching mode changes only the provider."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.settings import Config


@dataclass
class ArticleInput:
    article_id: int
    title: str
    outlet: str
    author: str | None
    published: str | None
    url: str
    body: str


class ManualActionRequired(Exception):
    """Manual mode: a person must export the package and import the response."""


class ProviderNotConfigured(Exception):
    pass


class AIProvider(ABC):
    mode: str

    @abstractmethod
    def generate(self, articles: list[ArticleInput], cfg: Config) -> str:
        """Return raw JSON text matching the response schema. Validation happens centrally."""


class ManualAIProvider(AIProvider):
    mode = "manual"

    def generate(self, articles: list[ArticleInput], cfg: Config) -> str:
        raise ManualActionRequired("Export the AI package, run it in ChatGPT/Copilot, and import the JSON")


class _NotYetAvailable(AIProvider):
    def generate(self, articles: list[ArticleInput], cfg: Config) -> str:
        raise ProviderNotConfigured(f"AI mode '{self.mode}' arrives in Milestone 5; use 'manual'")


class OpenAIProvider(_NotYetAvailable):
    mode = "openai"


class AzureOpenAIProvider(_NotYetAvailable):
    mode = "azure_openai"


class LocalModelProvider(AIProvider):
    """Drafting runs per article in services.ai.local (draft_summaries); this marker keeps the mode map whole."""

    mode = "local"

    def generate(self, articles: list[ArticleInput], cfg: Config) -> str:
        raise ManualActionRequired("Local mode drafts in the background; use services.ai.local.draft_summaries")


def get_provider(cfg: Config) -> AIProvider:
    return {"manual": ManualAIProvider, "local": LocalModelProvider, "openai": OpenAIProvider,
            "azure_openai": AzureOpenAIProvider}[
        cfg.ai.mode
    ]()
