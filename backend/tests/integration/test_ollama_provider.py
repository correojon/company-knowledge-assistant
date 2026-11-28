"""OllamaProvider talks to Ollama's HTTP API (contracts/llm-provider.md, R7).

Every test drives the provider through ``httpx.MockTransport``: nothing leaves
the process.
"""

import json
from collections.abc import Callable

import httpx
import pytest

from app.llm.ollama import OllamaProvider
from app.llm.types import ChatMessage, Completion, LLMProviderError

BASE_URL = "http://ollama.test:11434"
MODEL = "llama3.2:3b"

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """A MockTransport handler that records every request it receives."""

    def __init__(self, respond: Handler) -> None:
        self._respond = respond
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)


def tags(*names: str) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": n} for n in names]})

    return respond


def raising(exc: Exception) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        raise exc

    return respond


def make(
    handler: Handler, *, model: str = MODEL, base_url: str = BASE_URL
) -> OllamaProvider:
    return OllamaProvider(
        base_url=base_url,
        model=model,
        timeout_seconds=120,
        transport=httpx.MockTransport(handler),
    )


def test_identifies_itself() -> None:
    provider = make(tags())
    assert provider.name == "ollama"
    assert provider.model == MODEL


async def test_check_sends_only_get_api_tags() -> None:
    recorder = Recorder(tags(MODEL))
    await make(recorder).check()

    assert [(r.method, r.url.path) for r in recorder.requests] == [("GET", "/api/tags")]
    assert all(r.method != "POST" for r in recorder.requests)
    assert recorder.requests[0].url.host == "ollama.test"


async def test_check_handles_a_trailing_slash_on_the_base_url() -> None:
    recorder = Recorder(tags(MODEL))
    result = await make(recorder, base_url=BASE_URL + "/").check()

    assert result.status == "available"
    assert recorder.requests[0].url.path == "/api/tags"


async def test_exact_model_name_is_available() -> None:
    result = await make(tags("other:1b", MODEL)).check()
    assert result.status == "available"
    assert result.reason is None


async def test_model_without_tag_matches_name_plus_latest() -> None:
    result = await make(tags("mistral:latest"), model="mistral").check()
    assert result.status == "available"


async def test_a_different_tag_does_not_match() -> None:
    provider = make(tags("llama3.2:1b", "llama3.2:latest"), model="llama3.2:3b")
    result = await provider.check()
    assert result.status == "unavailable"


async def test_missing_model_says_how_to_pull_it() -> None:
    result = await make(tags("other:1b")).check()
    assert result.status == "unavailable"
    assert result.reason == f"model '{MODEL}' not found; run: ollama pull {MODEL}"


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("[Errno 111] Connection refused"),
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
    ],
    ids=["refused", "connect-timeout", "read-timeout"],
)
async def test_unreachable_server(exc: Exception) -> None:
    result = await make(raising(exc)).check()
    assert result.status == "unavailable"
    assert result.reason == f"cannot reach {BASE_URL} (is Ollama running?)"


async def test_unreachable_reason_omits_a_trailing_slash() -> None:
    provider = make(raising(httpx.ConnectError("refused")), base_url=BASE_URL + "/")
    result = await provider.check()
    assert result.reason == f"cannot reach {BASE_URL} (is Ollama running?)"


async def test_http_503_is_an_unexpected_response() -> None:
    result = await make(lambda _: httpx.Response(503, text="loading")).check()
    assert result.status == "unavailable"
    assert result.reason == "unexpected response (HTTP 503)"


@pytest.mark.parametrize(
    "respond",
    [
        lambda _: httpx.Response(200, text="not json"),
        lambda _: httpx.Response(200, json=["a list"]),
        lambda _: httpx.Response(200, json={"models": "nope"}),
        lambda _: httpx.Response(200, json={"models": [{"no_name": 1}, 42]}),
        lambda _: httpx.Response(404),
        raising(httpx.RemoteProtocolError("garbled")),
        raising(RuntimeError("anything at all")),
    ],
    ids=[
        "not-json",
        "not-object",
        "models-not-list",
        "bad-entries",
        "404",
        "protocol",
        "other",
    ],
)
async def test_check_never_raises(respond: Handler) -> None:
    result = await make(respond).check()
    assert result.status == "unavailable"
    assert result.reason
    assert "\n" not in result.reason


async def test_probe_timeout_is_three_seconds() -> None:
    recorder = Recorder(tags(MODEL))
    await make(recorder).check()

    timeout = recorder.requests[0].extensions["timeout"]
    assert timeout == {"connect": 3.0, "read": 3.0, "write": 3.0, "pool": 3.0}


MESSAGES = [
    ChatMessage(role="system", content="Be brief."),
    ChatMessage(role="user", content="Say hello"),
]


def chat_reply(text: str) -> Handler:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": MODEL, "message": {"role": "assistant", "content": text}},
        )

    return respond


def ndjson(*lines: object) -> Handler:
    body = "".join(json.dumps(line) + "\n" for line in lines)

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    return respond


def chunk(text: str) -> dict[str, object]:
    return {"message": {"role": "assistant", "content": text}, "done": False}


DONE = {"message": {"role": "assistant", "content": ""}, "done": True}


async def collect(provider: OllamaProvider, **kwargs: object) -> list[str]:
    return [part async for part in provider.stream(MESSAGES, **kwargs)]


# complete


async def test_complete_posts_to_api_chat() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    await make(recorder).complete(MESSAGES)

    [request] = recorder.requests
    assert (request.method, request.url.host, request.url.path) == (
        "POST",
        "ollama.test",
        "/api/chat",
    )
    assert json.loads(request.content) == {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Say hello"},
        ],
        "stream": False,
        "options": {"temperature": 0.0},
    }


async def test_complete_sends_temperature_and_num_predict() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    await make(recorder).complete(MESSAGES, max_tokens=64, temperature=0.7)

    body = json.loads(recorder.requests[0].content)
    assert body["options"] == {"temperature": 0.7, "num_predict": 64}


async def test_complete_returns_the_message_content() -> None:
    result = await make(chat_reply("Hello there!")).complete(MESSAGES)

    assert result == Completion(text="Hello there!", model=MODEL, provider="ollama")


async def test_complete_uses_the_generation_timeout() -> None:
    recorder = Recorder(chat_reply("Hello!"))
    provider = OllamaProvider(
        base_url=BASE_URL,
        model=MODEL,
        timeout_seconds=42,
        transport=httpx.MockTransport(recorder),
    )
    await provider.complete(MESSAGES)

    timeout = recorder.requests[0].extensions["timeout"]
    assert timeout == {"connect": 42, "read": 42, "write": 42, "pool": 42}


# stream


async def test_stream_posts_with_stream_true() -> None:
    recorder = Recorder(ndjson(chunk("Hi"), DONE))
    await collect(make(recorder), max_tokens=8, temperature=0.2)

    [request] = recorder.requests
    assert (request.method, request.url.path) == ("POST", "/api/chat")
    body = json.loads(request.content)
    assert body["stream"] is True
    assert body["model"] == MODEL
    assert body["options"] == {"temperature": 0.2, "num_predict": 8}


async def test_stream_yields_each_chunk_in_order() -> None:
    handler = ndjson(chunk("Hel"), chunk("lo"), chunk(" there"), DONE)

    assert await collect(make(handler)) == ["Hel", "lo", " there"]


async def test_stream_stops_at_done() -> None:
    handler = ndjson(chunk("Hi"), DONE, chunk("ignored"))

    assert await collect(make(handler)) == ["Hi"]


async def test_stream_skips_empty_chunks_and_blank_lines() -> None:
    body = json.dumps(chunk("a")) + "\n\n" + json.dumps(chunk("")) + "\n"
    body += json.dumps({**DONE, "message": {"role": "assistant", "content": "b"}})

    handler: Handler = lambda _: httpx.Response(200, text=body)  # noqa: E731
    assert await collect(make(handler)) == ["a", "b"]


async def test_stream_makes_no_request_until_iterated() -> None:
    recorder = Recorder(ndjson(DONE))
    make(recorder).stream(MESSAGES)

    assert recorder.requests == []


# errors


def _error_cases() -> list[object]:
    return [
        pytest.param(
            raising(httpx.ConnectError("[Errno 111] Connection refused")),
            f"cannot reach {BASE_URL} (is Ollama running?)",
            id="refused",
        ),
        pytest.param(
            raising(httpx.ReadTimeout("timed out")),
            "no response from Ollama within 120 seconds",
            id="read-timeout",
        ),
        pytest.param(
            raising(httpx.ConnectTimeout("timed out")),
            "no response from Ollama within 120 seconds",
            id="connect-timeout",
        ),
        pytest.param(
            lambda _: httpx.Response(503, text="loading"),
            "unexpected response (HTTP 503)",
            id="503",
        ),
        pytest.param(
            lambda _: httpx.Response(
                404, json={"error": "model 'llama3.2:3b' not found"}
            ),
            "Ollama returned HTTP 404: model 'llama3.2:3b' not found",
            id="404-with-error",
        ),
        pytest.param(
            raising(httpx.ReadError("connection reset")),
            "request to Ollama failed (ReadError)",
            id="read-error",
        ),
        pytest.param(
            raising(httpx.RemoteProtocolError("garbled")),
            "request to Ollama failed (RemoteProtocolError)",
            id="protocol",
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
        lambda _: httpx.Response(200, json={"message": "nope"}),
        lambda _: httpx.Response(200, json={"message": {"content": 42}}),
    ],
    ids=["not-json", "not-object", "message-not-object", "content-not-text"],
)
async def test_complete_malformed_body(respond: Handler) -> None:
    with pytest.raises(LLMProviderError) as excinfo:
        await make(respond).complete(MESSAGES)

    assert excinfo.value.reason == "unexpected response (malformed /api/chat body)"


@pytest.mark.parametrize(
    "lines",
    [
        ["not json"],
        [json.dumps(["a list"])],
        [json.dumps({"message": {"content": 42}, "done": False})],
    ],
    ids=["not-json", "not-object", "content-not-text"],
)
async def test_stream_malformed_line(lines: list[str]) -> None:
    body = json.dumps(chunk("ok")) + "\n" + "\n".join(lines) + "\n"
    handler: Handler = lambda _: httpx.Response(200, text=body)  # noqa: E731

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "unexpected response (malformed /api/chat body)"


async def test_stream_error_line_raises() -> None:
    handler = ndjson(chunk("Hi"), {"error": "model runner crashed"})

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "Ollama reported an error: model runner crashed"


async def test_stream_that_ends_without_done_raises() -> None:
    handler = ndjson(chunk("Hi"))

    with pytest.raises(LLMProviderError) as excinfo:
        await collect(make(handler))

    assert excinfo.value.reason == "unexpected response (stream ended before done)"


async def test_error_reasons_are_one_short_line() -> None:
    long_error = "line one\nline two " + "x" * 500
    handler: Handler = lambda _: httpx.Response(  # noqa: E731
        500, json={"error": long_error}
    )

    with pytest.raises(LLMProviderError) as excinfo:
        await make(handler).complete(MESSAGES)

    reason = excinfo.value.reason
    assert "\n" not in reason
    assert reason.startswith("Ollama returned HTTP 500: line one line two x")
    assert len(reason) <= 240
