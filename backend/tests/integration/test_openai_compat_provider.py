"""OpenAICompatProvider talks to an OpenAI-compatible HTTP API.

See contracts/llm-provider.md and research.md R7.

Every test drives the provider through ``httpx.MockTransport``: nothing leaves the
process.
"""

import logging
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from app.llm.openai_compat import OpenAICompatProvider

BASE_URL = "https://api.example.test/openai/v1"
MODEL = "llama-3.1-8b-instant"
KEY = "sk-test-SECRET123"

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """A MockTransport handler that records every request it receives."""

    def __init__(self, respond: Handler) -> None:
        self._respond = respond
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)


def models(*ids: str) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"object": "list", "data": [{"id": i} for i in ids]}
        )

    return respond


def status(code: int) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        # Some providers echo request details back; the key must still not leak.
        return httpx.Response(code, json={"error": {"message": f"bad key {KEY}"}})

    return respond


def raising(exc: Exception) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        raise exc

    return respond


def make(
    handler: Handler, *, model: str = MODEL, base_url: str = BASE_URL
) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        base_url=base_url,
        api_key=SecretStr(KEY),
        model=model,
        timeout_seconds=120,
        transport=httpx.MockTransport(handler),
    )


def test_identifies_itself() -> None:
    provider = make(models())

    assert provider.name == "openai_compat"
    assert provider.model == MODEL
    assert provider.base_url == BASE_URL
    assert provider.timeout_seconds == 120


def test_repr_does_not_contain_the_key() -> None:
    assert KEY not in repr(make(models()))
    assert KEY not in str(vars(make(models())))


async def test_check_sends_only_get_models_with_the_key() -> None:
    recorder = Recorder(models(MODEL))
    await make(recorder).check()

    [request] = recorder.requests
    assert request.method == "GET"
    assert str(request.url) == f"{BASE_URL}/models"
    assert request.headers["Authorization"] == f"Bearer {KEY}"


async def test_check_handles_a_trailing_slash_on_the_base_url() -> None:
    recorder = Recorder(models(MODEL))
    result = await make(recorder, base_url=BASE_URL + "/").check()

    assert result.status == "available"
    assert str(recorder.requests[0].url) == f"{BASE_URL}/models"


async def test_exact_model_id_is_available() -> None:
    result = await make(models("other-model", MODEL)).check()

    assert result.status == "available"
    assert result.reason is None


async def test_model_id_with_models_prefix_matches() -> None:
    result = await make(
        models("models/gemini-2.0-flash"), model="gemini-2.0-flash"
    ).check()

    assert result.status == "available"


async def test_configured_model_with_models_prefix_matches() -> None:
    result = await make(
        models("models/gemini-2.0-flash"), model="models/gemini-2.0-flash"
    ).check()

    assert result.status == "available"


async def test_a_similar_id_does_not_match() -> None:
    result = await make(models("llama-3.1-8b-instant-v2", "x/" + MODEL)).check()

    assert result.status == "unavailable"


async def test_missing_model_names_the_model() -> None:
    result = await make(models("other-model")).check()

    assert result.status == "unavailable"
    assert result.reason == f"model '{MODEL}' not found at {BASE_URL}"


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (401, "provider rejected the API key (HTTP 401)"),
        (403, "provider rejected the API key (HTTP 403)"),
        (429, "provider rate limit reached (HTTP 429)"),
        (500, "unexpected response (HTTP 500)"),
        (503, "unexpected response (HTTP 503)"),
        (404, "unexpected response (HTTP 404)"),
    ],
)
async def test_http_errors_map_to_reasons(code: int, reason: str) -> None:
    result = await make(status(code)).check()

    assert result.status == "unavailable"
    assert result.reason == reason


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("[Errno 111] Connection refused"),
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
    ],
    ids=["refused", "connect-timeout", "read-timeout"],
)
async def test_unreachable_provider(exc: Exception) -> None:
    result = await make(raising(exc)).check()

    assert result.status == "unavailable"
    assert result.reason == f"cannot reach {BASE_URL}"


async def test_unreachable_reason_omits_a_trailing_slash() -> None:
    provider = make(raising(httpx.ConnectError("refused")), base_url=BASE_URL + "/")
    result = await provider.check()

    assert result.reason == f"cannot reach {BASE_URL}"


@pytest.mark.parametrize(
    "respond",
    [
        lambda _: httpx.Response(200, text="not json"),
        lambda _: httpx.Response(200, json=["a list"]),
        lambda _: httpx.Response(200, json={"data": "nope"}),
        lambda _: httpx.Response(200, json={"data": [{"no_id": 1}, 42]}),
        raising(httpx.RemoteProtocolError("garbled")),
        raising(RuntimeError("anything at all")),
    ],
    ids=["not-json", "not-object", "data-not-list", "bad-entries", "protocol", "other"],
)
async def test_check_never_raises(respond: Handler) -> None:
    result = await make(respond).check()

    assert result.status == "unavailable"
    assert result.reason
    assert "\n" not in result.reason


async def test_probe_timeout_is_three_seconds() -> None:
    recorder = Recorder(models(MODEL))
    await make(recorder).check()

    timeout = recorder.requests[0].extensions["timeout"]
    assert timeout == {"connect": 3.0, "read": 3.0, "write": 3.0, "pool": 3.0}


@pytest.mark.parametrize(
    "respond",
    [
        models(MODEL),
        models("other-model"),
        status(401),
        status(429),
        status(500),
        raising(httpx.ConnectError(f"refused, Authorization: Bearer {KEY}")),
        raising(RuntimeError(f"boom {KEY}")),
    ],
    ids=["available", "missing", "401", "429", "500", "connect", "other"],
)
async def test_key_never_appears_in_reason_or_logs(
    respond: Handler, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    result = await make(respond).check()

    assert KEY not in (result.reason or "")
    assert KEY not in result.model_dump_json()
    assert KEY not in caplog.text
