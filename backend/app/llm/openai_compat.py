"""A provider backed by a hosted, OpenAI-compatible chat-completion API.

See contracts/llm-provider.md and research.md R7. The API key is held as a
``SecretStr`` and only unwrapped into the ``Authorization`` header; no reason or log
line ever carries it.
"""

from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal

import httpx
from pydantic import SecretStr

from app.llm.types import Availability, ChatMessage, Completion

CHECK_TIMEOUT_SECONDS = 3.0
MODELS_PREFIX = "models/"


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
        raise NotImplementedError("OpenAICompatProvider.complete arrives in T031")

    def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> AsyncIterator[str]:
        raise NotImplementedError("OpenAICompatProvider.stream arrives in T031")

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
