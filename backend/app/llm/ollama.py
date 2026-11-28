"""A provider backed by a local Ollama server.

See contracts/llm-provider.md and research.md R7.
"""

import json
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import httpx

from app.llm.types import Availability, ChatMessage, Completion, LLMProviderError

CHECK_TIMEOUT_SECONDS = 3.0
CHAT_PATH = "/api/chat"
MALFORMED = "unexpected response (malformed /api/chat body)"
MAX_DETAIL_CHARS = 200


class OllamaProvider:
    name: Literal["ollama"] = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, timeout=timeout, transport=self._transport
        )

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> Completion:
        body = self._chat_body(messages, max_tokens, temperature, stream=False)
        with self._translate_errors():
            async with self._client(self.timeout_seconds) as client:
                response = await client.post(CHAT_PATH, json=body)
                _raise_for_status(response)
        text = _content(_parse(response.text))
        if text is None:
            raise LLMProviderError(MALFORMED)
        return Completion(text=text, model=self.model, provider=self.name)

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> AsyncIterator[str]:
        body = self._chat_body(messages, max_tokens, temperature, stream=True)
        with self._translate_errors():
            async with (
                self._client(self.timeout_seconds) as client,
                client.stream("POST", CHAT_PATH, json=body) as response,
            ):
                if not response.is_success:
                    await response.aread()
                    _raise_for_status(response)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    event = _parse(line)
                    if isinstance(event, dict) and isinstance(event.get("error"), str):
                        detail = _one_line(event["error"])
                        raise LLMProviderError(f"Ollama reported an error: {detail}")
                    text = _content(event)
                    if text is None:
                        raise LLMProviderError(MALFORMED)
                    if text:
                        yield text
                    if event.get("done") is True:
                        return
        raise LLMProviderError("unexpected response (stream ended before done)")

    def _chat_body(
        self,
        messages: Sequence[ChatMessage],
        max_tokens: int | None,
        temperature: float,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        return {
            "model": self.model,
            "messages": [message.model_dump() for message in messages],
            "stream": stream,
            "options": options,
        }

    @contextmanager
    def _translate_errors(self) -> Iterator[None]:
        """Turn httpx failures into ``LLMProviderError`` with a one-line reason."""
        try:
            yield
        except httpx.TimeoutException:
            raise LLMProviderError(
                f"no response from Ollama within {self.timeout_seconds:g} seconds"
            ) from None
        except httpx.ConnectError:
            raise LLMProviderError(
                f"cannot reach {self.base_url} (is Ollama running?)"
            ) from None
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"request to Ollama failed ({type(exc).__name__})"
            ) from None

    async def check(self) -> Availability:
        """List local models with ``GET /api/tags``. Never generates, never raises."""
        try:
            async with self._client(CHECK_TIMEOUT_SECONDS) as client:
                response = await client.get("/api/tags")
        except httpx.TransportError:
            return _unavailable(f"cannot reach {self.base_url} (is Ollama running?)")
        except Exception as exc:  # check() must never raise (contract rule 3).
            return _unavailable(f"availability check failed ({type(exc).__name__})")

        if not response.is_success:
            return _unavailable(f"unexpected response (HTTP {response.status_code})")

        names = _model_names(response)
        if names is None:
            return _unavailable("unexpected response (malformed /api/tags body)")
        if self.model in names or f"{self.model}:latest" in names:
            return Availability(status="available")
        return _unavailable(
            f"model '{self.model}' not found; run: ollama pull {self.model}"
        )


def _unavailable(reason: str) -> Availability:
    return Availability(status="unavailable", reason=reason)


def _model_names(response: httpx.Response) -> set[str] | None:
    """Every listed model's ``name``, or ``None`` if the body has the wrong shape."""
    try:
        body: Any = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or not isinstance(body.get("models"), list):
        return None
    return {
        entry["name"]
        for entry in body["models"]
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    }


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        raise LLMProviderError(MALFORMED) from None


def _content(body: Any) -> str | None:
    """``message.content`` of a chat response or stream line, if it has that shape."""
    if not isinstance(body, dict) or not isinstance(body.get("message"), dict):
        return None
    content = body["message"].get("content")
    return content if isinstance(content, str) else None


def _raise_for_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    detail = _error_detail(response)
    if detail:
        raise LLMProviderError(f"Ollama returned HTTP {response.status_code}: {detail}")
    raise LLMProviderError(f"unexpected response (HTTP {response.status_code})")


def _error_detail(response: httpx.Response) -> str | None:
    """Ollama's own ``{"error": "..."}`` text, when the body carries one."""
    try:
        body: Any = response.json()
    except ValueError:
        return None
    if isinstance(body, dict) and isinstance(body.get("error"), str):
        return _one_line(body["error"]) or None
    return None


def _one_line(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > MAX_DETAIL_CHARS:
        return collapsed[: MAX_DETAIL_CHARS - 1] + "…"
    return collapsed
