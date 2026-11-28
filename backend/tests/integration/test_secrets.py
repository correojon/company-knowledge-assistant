"""The hosted API key never leaks: not in health, logs, output or reprs (US2-6, FR-013).

Startup and ``GET /api/health`` run in-process on ``openai_compat`` settings. The
provider's ``MockTransport`` answers 401 and echoes the key back, as a careless
provider might, so every redaction path is exercised.
"""

import json
import logging
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.llm.openai_compat import OpenAICompatProvider
from app.llm.types import ChatMessage, LLMProviderError
from app.main import create_app

KEY = "sk-test-SECRET123"
BASE_URL = "https://api.example.test/openai/v1"
MODEL = "llama-3.1-8b-instant"
# The secret itself, and the first 8 characters, which a masked echo would show.
FORBIDDEN = (KEY, KEY[:8])


def reject_with_echo(request: httpx.Request) -> httpx.Response:
    echoed = request.headers.get("Authorization", "")
    return httpx.Response(
        401,
        json={"error": {"message": f"Invalid API key provided: {echoed}"}},
    )


def assert_clean(text: str, where: str) -> None:
    for secret in FORBIDDEN:
        assert secret not in text, f"{secret!r} leaked into {where}"


def formatted(record: logging.LogRecord) -> str:
    """Everything a log handler could print, traceback and stack included."""
    full = logging.Formatter("%(name)s %(levelname)s %(message)s").format(record)
    return f"{full} {record.args!r} {vars(record)!r}"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    monkeypatch.setenv("LLM_PROVIDER", "openai_compat")
    monkeypatch.setenv("OPENAI_COMPAT_BASE_URL", BASE_URL)
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", KEY)
    monkeypatch.setenv("OPENAI_COMPAT_MODEL", MODEL)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    return Settings()


@pytest.fixture
def provider(settings: Settings) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        base_url=settings.openai_compat_base_url,
        api_key=settings.openai_compat_api_key,
        model=settings.openai_compat_model,
        timeout_seconds=settings.llm_timeout_seconds,
        transport=httpx.MockTransport(reject_with_echo),
    )


def test_key_never_leaks_through_startup_health_or_logs(
    settings: Settings,
    provider: OpenAICompatProvider,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    assert settings.openai_compat_api_key.get_secret_value() == KEY

    with TestClient(create_app(settings, provider=provider)) as client:
        response = client.get("/api/health")
        state = client.app.state.app_state  # type: ignore[attr-defined]

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["llm"]["provider"] == "openai_compat"
    assert body["llm"]["status"] == "unavailable"
    assert body["llm"]["reason"] == "provider rejected the API key (HTTP 401)"

    assert_clean(response.text, "the health JSON")
    assert_clean(json.dumps(dict(response.headers)), "the health response headers")
    assert_clean(repr(settings), "repr(settings)")
    assert_clean(str(settings), "str(settings)")
    assert_clean(settings.model_dump_json(), "settings.model_dump_json()")
    assert_clean(repr(state), "repr(app state)")
    assert caplog.records, "expected some log records to inspect"
    for record in caplog.records:
        assert_clean(formatted(record), f"log record from {record.name}")
    captured = capsys.readouterr()
    assert_clean(captured.out + captured.err, "stdout/stderr")


@pytest.mark.parametrize("method", ["complete", "stream"])
async def test_key_never_leaks_through_generation_errors(
    provider: OpenAICompatProvider, method: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    messages = [ChatMessage(role="user", content="Say hello")]

    with pytest.raises(LLMProviderError) as excinfo:
        if method == "complete":
            await provider.complete(messages)
        else:
            async for _ in provider.stream(messages):
                pass

    assert excinfo.value.reason.startswith("provider rejected the API key (HTTP 401)")
    assert_clean(excinfo.value.reason, "LLMProviderError.reason")
    assert_clean(repr(excinfo.value), "repr(LLMProviderError)")
    for record in caplog.records:
        assert_clean(formatted(record), f"log record from {record.name}")


def test_redaction_also_covers_a_key_held_elsewhere() -> None:
    """A provider built straight from a ``SecretStr`` hides it from its own repr."""
    provider = OpenAICompatProvider(
        base_url=BASE_URL, api_key=SecretStr(KEY), model=MODEL, timeout_seconds=1
    )

    assert_clean(repr(provider), "repr(provider)")
    assert_clean(str(vars(provider)), "vars(provider)")
