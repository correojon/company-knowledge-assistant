"""Citation spike for ADR-001: which local model cites numbered sources reliably?

Usage, from backend/, with Ollama running and the models pulled:
``uv run python scripts/citation_spike.py llama3.2:3b qwen2.5:3b gemma3:4b``

Each of 5 fixed prompts gives 3 numbered source passages and a question. A reply is
compliant when it has at least one ``[n]`` marker and every marker names an existing
source (FR-019, research.md R13). ``OLLAMA_BASE_URL`` and ``LLM_TIMEOUT_SECONDS`` come
from the usual settings; the models come from the command line. Prints a Markdown table.
"""

import asyncio
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Running a file puts its own folder on sys.path, not backend/, where ``app`` lives.
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pydantic import ValidationError  # noqa: E402

from app.config import format_settings_errors, load_settings  # noqa: E402
from app.llm.base import LLMProvider  # noqa: E402
from app.llm.ollama import OllamaProvider  # noqa: E402
from app.llm.types import ChatMessage, LLMProviderError  # noqa: E402

_MARKER = re.compile(r"\[(\d+)\]")

SYSTEM_PROMPT = (
    "Answer the question using only the numbered sources. After each claim, cite the "
    "source it comes from as [n], for example [2]. Keep the answer short."
)


@dataclass(frozen=True)
class Prompt:
    question: str
    sources: tuple[str, str, str]


PROMPTS: tuple[Prompt, ...] = (
    Prompt(
        question="How many days of paid leave do full-time employees get per year?",
        sources=(
            "Full-time employees get 25 days of paid annual leave per calendar year.",
            "Part-time employees get paid leave in proportion to their hours.",
            "Unused leave of up to 5 days may be carried over to the next year.",
        ),
    ),
    Prompt(
        question="Who must approve a purchase above 10,000 euros?",
        sources=(
            "Team leads may approve purchases up to 2,000 euros.",
            "Purchases of 2,000 to 10,000 euros need a department head's approval.",
            "Any purchase above 10,000 euros must be approved by the finance director.",
        ),
    ),
    Prompt(
        question="What should I do if I lose my laptop?",
        sources=(
            "Report a lost or stolen device to the IT service desk within 24 hours.",
            "IT will remotely lock and wipe the device once the loss is reported.",
            "Replacement laptops are usually issued within three working days.",
        ),
    ),
    Prompt(
        question="When are expense reports due?",
        sources=(
            "Expense reports are due by the fifth working day of the next month.",
            "Receipts must be attached for every item above 25 euros.",
            "Late reports are reimbursed in the following payroll cycle.",
        ),
    ),
    Prompt(
        question="How often must passwords be changed, and how long must they be?",
        sources=(
            "Passwords must be at least 14 characters long.",
            "Passwords only need to be changed when a compromise is suspected.",
            "Multi-factor authentication is mandatory for all remote access.",
        ),
    ),
)


def build_messages(prompt: Prompt) -> list[ChatMessage]:
    numbered = "\n".join(f"[{n}] {text}" for n, text in enumerate(prompt.sources, 1))
    return [
        ChatMessage(role="system", content=SYSTEM_PROMPT),
        ChatMessage(
            role="user", content=f"Sources:\n{numbered}\n\nQuestion: {prompt.question}"
        ),
    ]


def is_compliant(reply: str, n_sources: int = 3) -> bool:
    """True when ``reply`` cites at least one source and only sources 1..n_sources."""
    markers = [int(n) for n in _MARKER.findall(reply)]
    return bool(markers) and all(1 <= n <= n_sources for n in markers)


async def run_spike(
    provider_for_model: Callable[[str], LLMProvider], models: Sequence[str]
) -> dict[str, list[bool]]:
    """Run every prompt against every model; ``results[model][i]`` is prompt i's result.

    A failed request counts as not compliant; its reason goes to stderr.
    """
    results: dict[str, list[bool]] = {}
    for model in models:
        provider = provider_for_model(model)
        row: list[bool] = []
        for i, prompt in enumerate(PROMPTS, 1):
            try:
                reply = await provider.complete(build_messages(prompt), temperature=0.0)
            except LLMProviderError as exc:
                print(f"{model} prompt {i}: {exc.reason}", file=sys.stderr, flush=True)
                row.append(False)
                continue
            row.append(is_compliant(reply.text, n_sources=len(prompt.sources)))
        results[model] = row
    return results


def format_table(results: Mapping[str, Sequence[bool]]) -> str:
    models = list(results)
    lines = [
        "| Prompt | " + " | ".join(models) + " |",
        "|---" * (len(models) + 1) + "|",
    ]
    for i in range(len(PROMPTS)):
        cells = ("yes" if results[m][i] else "no" for m in models)
        lines.append(f"| {i + 1} | " + " | ".join(cells) + " |")
    totals = (f"{sum(results[m])}/{len(results[m])}" for m in models)
    lines.append("| **Compliant** | " + " | ".join(totals) + " |")
    return "\n".join(lines)


async def main(argv: Sequence[str]) -> int:
    if not argv:
        print("usage: citation_spike.py MODEL [MODEL ...]", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except ValidationError as exc:
        for line in format_settings_errors(exc):
            print(line, file=sys.stderr)
        return 2

    def provider_for_model(model: str) -> OllamaProvider:
        return OllamaProvider(
            base_url=settings.ollama_base_url,
            model=model,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    results = await run_spike(provider_for_model, argv)
    print(format_table(results))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
