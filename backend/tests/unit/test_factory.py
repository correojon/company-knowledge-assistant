"""build_provider maps validated settings to a provider class (contract rule 5)."""

import httpx

from app.config import Settings
from app.llm.factory import build_provider
from app.llm.fake import FakeProvider
from app.llm.ollama import OllamaProvider
from app.llm.openai_compat import OpenAICompatProvider


def test_fake_gives_a_fake_provider() -> None:
    provider = build_provider(Settings(llm_provider="fake"))

    assert isinstance(provider, FakeProvider)
    assert provider.model == "fake"


def test_ollama_gives_an_ollama_provider_from_settings() -> None:
    settings = Settings(
        llm_provider="ollama",
        ollama_base_url="http://ollama.test:11434",
        ollama_model="mistral:7b",
        llm_timeout_seconds=42,
    )

    provider = build_provider(settings)

    assert isinstance(provider, OllamaProvider)
    assert provider.base_url == "http://ollama.test:11434"
    assert provider.model == "mistral:7b"
    assert provider.timeout_seconds == 42


def test_ollama_is_built_without_contacting_the_server() -> None:
    # The network guard turns any connection attempt into a test failure.
    build_provider(Settings(llm_provider="ollama", ollama_base_url="http://nowhere:1"))


OPENAI_COMPAT = {
    "llm_provider": "openai_compat",
    "openai_compat_base_url": "https://api.example.com/openai/v1",
    "openai_compat_api_key": "sk-test-SECRET123",
    "openai_compat_model": "llama-3.1-8b-instant",
    "llm_timeout_seconds": 42,
}


def test_openai_compat_gives_an_openai_compat_provider_from_settings() -> None:
    provider = build_provider(Settings(**OPENAI_COMPAT))

    assert isinstance(provider, OpenAICompatProvider)
    assert provider.name == "openai_compat"
    assert provider.base_url == "https://api.example.com/openai/v1"
    assert provider.model == "llama-3.1-8b-instant"
    assert provider.timeout_seconds == 42


async def test_openai_compat_provider_sends_the_configured_key() -> None:
    seen: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}]})

    provider = build_provider(Settings(**OPENAI_COMPAT))
    assert isinstance(provider, OpenAICompatProvider)
    provider._transport = httpx.MockTransport(respond)

    assert (await provider.check()).status == "available"
    assert seen == ["Bearer sk-test-SECRET123"]


def test_openai_compat_provider_repr_hides_the_key() -> None:
    provider = build_provider(Settings(**OPENAI_COMPAT))

    assert "SECRET123" not in repr(provider)
    assert "SECRET123" not in str(provider)


def test_openai_compat_is_built_without_contacting_the_server() -> None:
    # The network guard turns any connection attempt into a test failure.
    build_provider(Settings(**OPENAI_COMPAT))
