"""A provider backed by a hosted, OpenAI-compatible chat-completion API.

See contracts/llm-provider.md and research.md R7. The API key is held as a
``SecretStr`` and only unwrapped into the ``Authorization`` header; no reason or log
line ever carries it.
"""

import json
import re
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import httpx
from pydantic import SecretStr

from app.llm.types import Availability, ChatMessage, Completion, LLMProviderError

CHECK_TIMEOUT_SECONDS = 3.0
MODELS_PREFIX = "models/"
CHAT_PATH = "/chat/completions"
MALFORMED = "unexpected response (malformed /chat/completions body)"
SSE_DONE = "[DONE]"
MAX_DETAIL_CHARS = 200
REDACTED = "[redacted]"
# A word sharing this many consecutive characters with the key counts as the key:
# providers often echo a masked key such as ``sk-abcd****wxyz``.
KEY_FRAGMENT_CHARS = 8
_BEARER = re.compile(r"(?i)\bBearer\s+\S+")


class OpenAICompatProvider:
    name: Literal["openai_compat"] = "openai_compat"

    def __init__(
        self,
        base_url: str,
        api_key: SecretStr,
        model: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._api_key = api_key
        self._transport = transport

    def __repr__(self) -> str:
        return f"OpenAICompatProvider(base_url={self.base_url!r}, model={self.model!r})"

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            transport=self._transport,
            headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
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
                self._raise_for_status(response)
        text = _message_content(_parse(response.text))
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
        finished = False
        with self._translate_errors():
            async with (
                self._client(self.timeout_seconds) as client,
                client.stream("POST", CHAT_PATH, json=body) as response,
            ):
                if not response.is_success:
                    await response.aread()
                    self._raise_for_status(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue  # Blank separators, comments, event/id fields.
                    data = line.removeprefix("data:").strip()
                    if data == SSE_DONE:
                        return
                    event = _parse(data)
                    detail = _error_message(event)
                    if detail is not None:
                        raise LLMProviderError(
                            f"provider reported an error: {self._clean(detail)}"
                        )
                    text, finish_reason = _delta(event)
                    if text:
                        yield text
                    finished = finished or finish_reason is not None
        if not finished:
            raise LLMProviderError("unexpected response (stream ended before [DONE])")

    def _chat_body(
        self,
        messages: Sequence[ChatMessage],
        max_tokens: int | None,
        temperature: float,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [message.model_dump() for message in messages],
            "temperature": temperature,
        }
        # Some providers reject an explicit null, so leave the field out instead.
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if stream:
            body["stream"] = True
        return body

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        reason = _status_reason(response.status_code)
        detail = _error_message(_json_or_none(response))
        if detail is not None and (cleaned := self._clean(detail)):
            reason = f"{reason}: {cleaned}"
        raise LLMProviderError(reason)

    def _clean(self, text: str) -> str:
        """Provider text made safe for a reason: redacted, one line, bounded."""
        return _one_line(redact(text, self._api_key))

    @contextmanager
    def _translate_errors(self) -> Iterator[None]:
        """Turn httpx failures into ``LLMProviderError``, quoting only the type name.

        ``from None`` keeps the original exception, whose message may quote the
        request, out of tracebacks.
        """
        try:
            yield
        except httpx.TimeoutException:
            raise LLMProviderError(
                f"no response from provider within {self.timeout_seconds:g} seconds"
            ) from None
        except httpx.ConnectError:
            raise LLMProviderError(f"cannot reach {self.base_url}") from None
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"request to provider failed ({type(exc).__name__})"
            ) from None

    async def check(self) -> Availability:
        """List models with ``GET {base}/models``. Never generates, never raises."""
        try:
            async with self._client(CHECK_TIMEOUT_SECONDS) as client:
                response = await client.get("/models")
        except httpx.TransportError:
            return _unavailable(f"cannot reach {self.base_url}")
        except Exception as exc:  # check() must never raise (contract rule 3).
            # The type name only: an exception message could quote the request.
            return _unavailable(f"availability check failed ({type(exc).__name__})")

        if not response.is_success:
            return _unavailable(_status_reason(response.status_code))

        ids = _model_ids(response)
        if ids is None:
            return _unavailable("unexpected response (malformed /models body)")
        if _strip_prefix(self.model) in {_strip_prefix(i) for i in ids}:
            return Availability(status="available")
        return _unavailable(f"model '{self.model}' not found at {self.base_url}")


def _status_reason(code: int) -> str:
    """R7's readable text for an error status. The response body is never quoted."""
    if code in (401, 403):
        return f"provider rejected the API key (HTTP {code})"
    if code == 429:
        return f"provider rate limit reached (HTTP {code})"
    return f"unexpected response (HTTP {code})"


def _unavailable(reason: str) -> Availability:
    return Availability(status="unavailable", reason=reason)


def _strip_prefix(model_id: str) -> str:
    """Google's endpoint lists ``models/<id>``; compare without that prefix."""
    return model_id.removeprefix(MODELS_PREFIX)


def _model_ids(response: httpx.Response) -> set[str] | None:
    """Every listed model's ``id``, or ``None`` if the body has the wrong shape."""
    try:
        body: Any = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        return None
    return {
        entry["id"]
        for entry in body["data"]
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }


def redact(text: str, secret: SecretStr) -> str:
    """Remove the key, masked echoes of it and any bearer token from ``text``."""
    key = secret.get_secret_value()
    if key:
        text = text.replace(key, REDACTED)
        size = min(KEY_FRAGMENT_CHARS, len(key))
        fragments = {key[i : i + size] for i in range(len(key) - size + 1)}
        text = re.sub(
            r"\S+",
            lambda word: (
                REDACTED
                if any(fragment in word.group() for fragment in fragments)
                else word.group()
            ),
            text,
        )
    return _BEARER.sub(f"Bearer {REDACTED}", text)


def _one_line(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > MAX_DETAIL_CHARS:
        return collapsed[: MAX_DETAIL_CHARS - 1] + "…"
    return collapsed


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        raise LLMProviderError(MALFORMED) from None


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _error_message(body: Any) -> str | None:
    """The provider's own error text, from the shapes OpenAI-compatible APIs use.

    ``{"error": {"message": ...}}``, ``{"error": "..."}``, or either wrapped in a
    one-element list (Google's endpoint).
    """
    if isinstance(body, list) and body:
        body = body[0]
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, dict):
        error = error.get("message")
    return error if isinstance(error, str) else None


def _first_choice(body: Any) -> dict[str, Any] | None:
    if not isinstance(body, dict) or not isinstance(body.get("choices"), list):
        return None
    choices = body["choices"]
    if not choices or not isinstance(choices[0], dict):
        return None
    return choices[0]


def _message_content(body: Any) -> str | None:
    """``choices[0].message.content``, if the body has that shape."""
    choice = _first_choice(body)
    if choice is None or not isinstance(choice.get("message"), dict):
        return None
    content = choice["message"].get("content")
    return content if isinstance(content, str) else None


def _delta(event: Any) -> tuple[str, str | None]:
    """``choices[0].delta.content`` (``""`` when absent) and the finish reason.

    An event without choices (a usage-only chunk) is allowed; one with a malformed
    choice is not.
    """
    if not isinstance(event, dict) or not isinstance(event.get("choices"), list):
        raise LLMProviderError(MALFORMED)
    choice = _first_choice(event)
    if choice is None:
        return "", None
    delta = choice.get("delta", {})
    if not isinstance(delta, dict):
        raise LLMProviderError(MALFORMED)
    content = delta.get("content")
    if content is not None and not isinstance(content, str):
        raise LLMProviderError(MALFORMED)
    finish_reason = choice.get("finish_reason")
    return content or "", finish_reason if isinstance(finish_reason, str) else None
