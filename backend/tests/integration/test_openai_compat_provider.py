"""OpenAICompatProvider talks to an OpenAI-compatible HTTP API.

See contracts/llm-provider.md and research.md R7.

Every test drives the provider through ``httpx.MockTransport``: nothing leaves the
process.
"""

import json
import logging
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from app.llm.openai_compat import OpenAICompatProvider, redact
from app.llm.types import ChatMessage, Completion, LLMProviderError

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


# complete and stream (T031)

MESSAGES = [
    ChatMessage(role="system", content="Be brief."),
    ChatMessage(role="user", content="Say hello"),
]


def chat_reply(text: object) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    return respond


def delta(text: str | None, finish: str | None = None) -> dict[str, object]:
    choice: dict[str, object] = {"index": 0, "delta": {}, "finish_reason": finish}
    if text is not None:
        choice["delta"] = {"content": text}
    return {"choices": [choice]}


def sse(*events: object, done: bool = True) -> Handler:
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    if done:
        body += "data: [DONE]\n\n"

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}
        )

    return respond


def raw_sse(body: str) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    return respond


def error_body(code: int, body: object) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(code, json=body)

    return respond


async def collect(provider: OpenAICompatProvider, **kwargs: object) -> list[str]:
    return [part async for part in provider.stream(MESSAGES, **kwargs)]


async def test_complete_posts_to_chat_completions_with_the_key() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    await make(recorder).complete(MESSAGES, max_tokens=64, temperature=0.7)

    [request] = recorder.requests
    assert request.method == "POST"
    assert str(request.url) == f"{BASE_URL}/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Say hello"},
        ],
        "temperature": 0.7,
        "max_tokens": 64,
    }


async def test_complete_omits_max_tokens_when_unset() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    await make(recorder).complete(MESSAGES)

    body = json.loads(recorder.requests[0].content)
    assert body["temperature"] == 0.0
    assert "max_tokens" not in body
    assert "stream" not in body


async def test_complete_handles_a_trailing_slash_on_the_base_url() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    await make(recorder, base_url=BASE_URL + "/").complete(MESSAGES)

    assert str(recorder.requests[0].url) == f"{BASE_URL}/chat/completions"


async def test_complete_returns_the_first_choice() -> None:
    result = await make(chat_reply("Hello there!")).complete(MESSAGES)

    assert result == Completion(
        text="Hello there!", model=MODEL, provider="openai_compat"
    )


async def test_complete_uses_the_generation_timeout() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    provider = OpenAICompatProvider(
        base_url=BASE_URL,
        api_key=SecretStr(KEY),
        model=MODEL,
        timeout_seconds=42,
        transport=httpx.MockTransport(recorder),
    )
    await provider.complete(MESSAGES)

    timeout = recorder.requests[0].extensions["timeout"]
    assert timeout == {"connect": 42, "read": 42, "write": 42, "pool": 42}


async def test_stream_posts_with_stream_true() -> None:
    recorder = Recorder(sse(delta("Hi")))
    await collect(make(recorder), max_tokens=8, temperature=0.2)

    [request] = recorder.requests
    assert str(request.url) == f"{BASE_URL}/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["stream"] is True
    assert body["model"] == MODEL
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 8


async def test_stream_yields_each_delta_in_order() -> None:
    handler = sse(delta("Hel"), delta("lo"), delta(" there"), delta(None, "stop"))

    assert await collect(make(handler)) == ["Hel", "lo", " there"]


async def test_stream_skips_empty_deltas() -> None:
    role_only = {"choices": [{"index": 0, "delta": {"role": "assistant"}}]}
    no_choices = {"choices": [], "usage": {"total_tokens": 3}}
    null_content = {"choices": [{"index": 0, "delta": {"content": None}}]}
    handler = sse(role_only, delta(""), delta("a"), no_choices, null_content)

    assert await collect(make(handler)) == ["a"]


async def test_stream_stops_at_done() -> None:
    body = f"data: {json.dumps(delta('Hi'))}\n\ndata: [DONE]\n\n"
    body += f"data: {json.dumps(delta('ignored'))}\n\n"

    assert await collect(make(raw_sse(body))) == ["Hi"]


async def test_stream_ignores_comments_and_other_fields() -> None:
    body = ": keep-alive\n\nevent: message\nid: 1\n"
    body += f"data:{json.dumps(delta('a'))}\n\n"
    body += "data: [DONE]\n\n"

    assert await collect(make(raw_sse(body))) == ["a"]


async def test_stream_accepts_a_finish_reason_without_done() -> None:
    handler = sse(delta("Hi"), delta(None, "stop"), done=False)

    assert await collect(make(handler)) == ["Hi"]


async def test_stream_that_ends_early_raises() -> None:
    handler = sse(delta("Hi"), done=False)

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "unexpected response (stream ended before [DONE])"


async def test_stream_makes_no_request_until_iterated() -> None:
    recorder = Recorder(sse())
    make(recorder).stream(MESSAGES)

    assert recorder.requests == []


# generation errors


def _error_cases() -> list[object]:
    return [
        pytest.param(
            error_body(401, {"error": {"message": "Invalid API Key"}}),
            "provider rejected the API key (HTTP 401): Invalid API Key",
            id="401-with-message",
        ),
        pytest.param(
            lambda _: httpx.Response(403, text="Forbidden"),
            "provider rejected the API key (HTTP 403)",
            id="403-plain-text",
        ),
        pytest.param(
            error_body(
                429,
                {"error": {"message": "Rate limit reached. Try again in 2s."}},
            ),
            "provider rate limit reached (HTTP 429): "
            "Rate limit reached. Try again in 2s.",
            id="429-with-message",
        ),
        pytest.param(
            # Google's OpenAI-compatible endpoint wraps the error in a list.
            error_body(429, [{"error": {"message": "Quota exceeded"}}]),
            "provider rate limit reached (HTTP 429): Quota exceeded",
            id="429-list-body",
        ),
        pytest.param(
            error_body(400, {"error": "model is required"}),
            "unexpected response (HTTP 400): model is required",
            id="400-string-error",
        ),
        pytest.param(
            lambda _: httpx.Response(503, text="<html>down</html>"),
            "unexpected response (HTTP 503)",
            id="503-html",
        ),
        pytest.param(
            raising(httpx.ConnectError("[Errno 111] Connection refused")),
            f"cannot reach {BASE_URL}",
            id="refused",
        ),
        pytest.param(
            raising(httpx.ReadTimeout("timed out")),
            "no response from provider within 120 seconds",
            id="read-timeout",
        ),
        pytest.param(
            raising(httpx.ConnectTimeout("timed out")),
            "no response from provider within 120 seconds",
            id="connect-timeout",
        ),
        pytest.param(
            raising(httpx.ReadError("connection reset")),
            "request to provider failed (ReadError)",
            id="read-error",
        ),
    ]


@pytest.mark.parametrize(("respond", "reason"), _error_cases())
async def test_complete_errors(respond: Handler, reason: str) -> None:
    with pytest.raises(LLMProviderError) as excinfo:
        await make(respond).complete(MESSAGES)

    assert excinfo.value.reason == reason


@pytest.mark.parametrize(("respond", "reason"), _error_cases())
async def test_stream_errors(respond: Handler, reason: str) -> None:
    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(respond))

    assert excinfo.value.reason == reason


@pytest.mark.parametrize(
    "respond",
    [
        lambda _: httpx.Response(200, text="not json"),
        lambda _: httpx.Response(200, json=["a list"]),
        lambda _: httpx.Response(200, json={"choices": []}),
        lambda _: httpx.Response(200, json={"choices": [{"message": "nope"}]}),
        chat_reply(42),
        chat_reply(None),
    ],
    ids=["not-json", "not-object", "no-choices", "bad-message", "int", "null"],
)
async def test_complete_malformed_body(respond: Handler) -> None:
    with pytest.raises(LLMProviderError) as excinfo:
        await make(respond).complete(MESSAGES)

    assert excinfo.value.reason == (
        "unexpected response (malformed /chat/completions body)"
    )


@pytest.mark.parametrize(
    "data",
    ["not json", json.dumps(["a list"]), json.dumps({"choices": [{"delta": 1}]})],
    ids=["not-json", "not-object", "bad-delta"],
)
async def test_stream_malformed_event(data: str) -> None:
    body = f"data: {json.dumps(delta('ok'))}\n\ndata: {data}\n\n"

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(raw_sse(body)))

    assert excinfo.value.reason == (
        "unexpected response (malformed /chat/completions body)"
    )


async def test_stream_error_event_raises() -> None:
    handler = sse(delta("Hi"), {"error": {"message": "upstream overloaded"}})

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "provider reported an error: upstream overloaded"


async def test_provider_message_is_one_short_line() -> None:
    message = "line one\nline two " + "x" * 500
    handler = error_body(500, {"error": {"message": message}})

    with pytest.raises(LLMProviderError) as excinfo:
        await make(handler).complete(MESSAGES)

    reason = excinfo.value.reason
    assert "\n" not in reason
    assert reason.startswith("unexpected response (HTTP 500): line one line two x")
    assert len(reason) <= 240


# redaction


MASKED_ECHO = "sk-test-****T123"


@pytest.mark.parametrize(
    "message",
    [
        f"Incorrect API key provided: {KEY}.",
        f"Incorrect API key provided: {MASKED_ECHO}.",
        f"key={KEY[:8]}...",
        f"Authorization: Bearer {KEY}",
        "Authorization: Bearer some-other-token",
    ],
    ids=["full", "masked", "prefix", "bearer", "other-bearer"],
)
async def test_provider_message_is_redacted(message: str) -> None:
    handler = error_body(401, {"error": {"message": message}})

    with pytest.raises(LLMProviderError) as excinfo:
        await make(handler).complete(MESSAGES)

    reason = excinfo.value.reason
    assert reason.startswith("provider rejected the API key (HTTP 401): ")
    assert "[redacted]" in reason
    assert KEY not in reason
    assert KEY[:8] not in reason
    assert "some-other-token" not in reason


async def test_stream_error_event_is_redacted() -> None:
    handler = sse({"error": {"message": f"bad key {KEY}"}})

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "provider reported an error: bad key [redacted]"


def test_redact_keeps_unrelated_text() -> None:
    text = "Rate limit reached for model llama-3.1-8b-instant in org org-123."

    assert redact(text, SecretStr(KEY)) == text


def test_redact_with_an_empty_key_changes_nothing() -> None:
    assert redact("nothing secret here", SecretStr("")) == "nothing secret here"


@pytest.mark.parametrize(
    "respond",
    [
        chat_reply("Hello!"),
        error_body(401, {"error": {"message": f"bad key {KEY}"}}),
        error_body(429, {"error": {"message": f"slow down {MASKED_ECHO}"}}),
        error_body(500, {"error": f"oops {KEY}"}),
        raising(httpx.ConnectError(f"refused, Authorization: Bearer {KEY}")),
        raising(httpx.ReadTimeout(f"timed out {KEY}")),
        raising(httpx.RemoteProtocolError(f"garbled {KEY}")),
    ],
    ids=["ok", "401", "429-masked", "500", "connect", "timeout", "protocol"],
)
@pytest.mark.parametrize("method", ["complete", "stream"])
async def test_key_never_appears_in_generation_errors_or_logs(
    respond: Handler, method: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    provider = make(respond)

    try:
        if method == "complete":
            await provider.complete(MESSAGES)
        else:
            await collect(provider)
    except LLMProviderError as exc:
        assert KEY not in exc.reason
        assert KEY[:8] not in exc.reason
        assert KEY not in str(exc)
        # A chained httpx error would put its own message into tracebacks.
        assert exc.__cause__ is None
        assert exc.__context__ is None or exc.__suppress_context__

    assert KEY not in caplog.text
