"""``python -m app.llm.check``: one prompt through the active provider (FR-010, R12)."""

import subprocess
import sys
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest

from app.config import Settings
from app.llm import check
from app.llm.fake import FakeProvider
from app.llm.types import Availability, ChatMessage, Completion, LLMProviderError

CANNED = "This is a canned reply from the fake provider."


class FailingProvider:
    name = "ollama"
    model = "llama3.2:3b"

    def __init__(self, after: Sequence[str] = ()) -> None:
        self._after = after

    async def complete(
        self, messages: Sequence[ChatMessage], **_: object
    ) -> Completion:
        raise LLMProviderError("cannot reach http://localhost:11434")

    async def stream(
        self, messages: Sequence[ChatMessage], **_: object
    ) -> AsyncIterator[str]:
        for chunk in self._after:
            yield chunk
        raise LLMProviderError("cannot reach http://localhost:11434")

    async def check(self) -> Availability:
        return Availability(status="available")


def use_provider(monkeypatch: pytest.MonkeyPatch, provider: object) -> list[object]:
    """Make ``build_provider`` return ``provider``; record the settings it got."""
    seen: list[object] = []

    def build(settings: object) -> object:
        seen.append(settings)
        return provider

    monkeypatch.setattr(check, "build_provider", build)
    return seen


async def test_prints_provider_then_streamed_reply(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = await check.main(["Say hello"])

    assert code == 0
    captured = capsys.readouterr()
    assert captured.out == f"provider=fake model=fake\n{CANNED}\n"
    assert captured.err == ""


async def test_sends_the_prompt_as_one_user_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeProvider()
    use_provider(monkeypatch, fake)

    await check.main(["Say", "hello"])

    assert fake.calls == [[ChatMessage(role="user", content="Say hello")]]


async def test_streams_chunk_by_chunk(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_provider(monkeypatch, FakeProvider(["one two three"]))
    writes: list[tuple[str, bool]] = []
    real_print = print

    def spy(*args: object, **kwargs: object) -> None:
        writes.append((str(args[0]) if args else "", bool(kwargs.get("flush"))))
        real_print(*args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr("builtins.print", spy)

    await check.main(["hi"])

    chunks = writes[1:-1]  # Between the header and the final newline.
    expected = [c async for c in FakeProvider(["one two three"]).stream([])]
    assert len(expected) == 3
    assert [text for text, _ in chunks] == expected
    assert all(flushed for _, flushed in chunks)


async def test_without_arguments_uses_the_default_prompt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeProvider()
    use_provider(monkeypatch, fake)

    assert await check.main([]) == 0

    assert fake.calls == [[ChatMessage(role="user", content=check.DEFAULT_PROMPT)]]
    assert check.DEFAULT_PROMPT == "Say hello in one sentence."
    assert capsys.readouterr().out.startswith("provider=fake model=fake\n")


async def test_builds_the_provider_from_load_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = use_provider(monkeypatch, FakeProvider())

    await check.main(["hi"])

    [settings] = seen
    assert isinstance(settings, Settings)
    assert settings.llm_provider == "fake"


async def test_provider_error_returns_1_with_the_reason_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_provider(monkeypatch, FailingProvider())

    assert await check.main(["Say hello"]) == 1

    captured = capsys.readouterr()
    assert captured.out == "provider=ollama model=llama3.2:3b\n"
    assert captured.err == "LLM check failed: cannot reach http://localhost:11434\n"


async def test_error_after_partial_reply_ends_the_line_first(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_provider(monkeypatch, FailingProvider(after=["Hel", "lo"]))

    assert await check.main(["Say hello"]) == 1

    captured = capsys.readouterr()
    assert captured.out == "provider=ollama model=llama3.2:3b\nHello\n"
    assert captured.err.startswith("LLM check failed: ")


async def test_invalid_configuration_returns_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "banana")

    assert await check.main(["Say hello"]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "Invalid configuration: LLM_PROVIDER='banana' is not allowed. "
        "Allowed values: fake, ollama, openai_compat."
    ]


def test_runs_as_a_module(tmp_path: Path) -> None:
    backend = Path(check.__file__).resolve().parents[2]
    # Checks the ``__main__`` guard end to end. Environment variables win over a
    # developer's .env, so the fake provider is used whatever that file says.
    env = {"PATH": "", "LLM_PROVIDER": "fake", "DATA_DIR": str(tmp_path / "data")}

    result = subprocess.run(
        [sys.executable, "-m", "app.llm.check", "Say hello"],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"provider=fake model=fake\n{CANNED}\n"
