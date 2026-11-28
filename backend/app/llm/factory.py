"""Pick the configured provider (contracts/llm-provider.md, rule 5)."""

from app.config import Settings
from app.llm.base import LLMProvider
from app.llm.fake import FakeProvider
from app.llm.ollama import OllamaProvider
from app.llm.openai_compat import OpenAICompatProvider


def build_provider(settings: Settings) -> LLMProvider:
    """Map an already-validated ``llm_provider`` to its class.

    Performs no I/O: reachability is reported later by ``check()``.
    """
    match settings.llm_provider:
        case "fake":
            return FakeProvider()
        case "ollama":
            return OllamaProvider(
                base_url=settings.ollama_base_url,
                model=settings.ollama_model,
                timeout_seconds=settings.llm_timeout_seconds,
            )
        case "openai_compat":
            return OpenAICompatProvider(
                base_url=settings.openai_compat_base_url,
                api_key=settings.openai_compat_api_key,
                model=settings.openai_compat_model,
                timeout_seconds=settings.llm_timeout_seconds,
            )
