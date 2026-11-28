"""Dev check: send one prompt through the active provider and stream the reply.

Usage: ``uv run python -m app.llm.check "Say hello"`` (FR-010, research.md R12).
Exit codes: 0 on success, 1 if the provider fails, 2 if the configuration is invalid
(the same code the backend uses, contracts/configuration.md).
"""

import asyncio
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from app.config import format_settings_errors, load_settings
from app.llm.factory import build_provider
from app.llm.types import ChatMessage, LLMProviderError

DEFAULT_PROMPT = "Say hello in one sentence."


async def main(argv: Sequence[str]) -> int:
    try:
        settings = load_settings()
    except ValidationError as exc:
        for line in format_settings_errors(exc):
            print(line, file=sys.stderr)
        return 2

    provider = build_provider(settings)
    prompt = " ".join(argv) or DEFAULT_PROMPT
    print(f"provider={provider.name} model={provider.model}", flush=True)

    wrote_reply = False
    try:
        async for chunk in provider.stream([ChatMessage(role="user", content=prompt)]):
            print(chunk, end="", flush=True)
            wrote_reply = True
    except LLMProviderError as exc:
        if wrote_reply:
            print(flush=True)  # End the partial reply before the error.
        print(f"LLM check failed: {exc.reason}", file=sys.stderr)
        return 1
    print(flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
