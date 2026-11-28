"""Citation spike for ADR-001: does a model cite numbered sources? (FR-019, R13)."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

from app.llm.fake import FakeProvider
from app.llm.ollama import OllamaProvider

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "citation_spike.py"


@pytest.fixture(scope="module")
def spike() -> ModuleType:
    spec = importlib.util.spec_from_file_location("citation_spike", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("reply", ["Blue sky [1].", "[1][3]", "See [2] and [3]."])
def test_replies_citing_existing_sources_are_compliant(
    spike: ModuleType, reply: str
) -> None:
    assert spike.is_compliant(reply, n_sources=3)


@pytest.mark.parametrize("reply", ["No citation.", "[0]", "[4]", "[1] and [4]", ""])
def test_replies_without_valid_markers_are_not_compliant(
    spike: ModuleType, reply: str
) -> None:
    assert not spike.is_compliant(reply, n_sources=3)


def test_n_sources_defaults_to_3(spike: ModuleType) -> None:
    assert spike.is_compliant("[3]")
    assert not spike.is_compliant("[4]")


def test_prompts_have_five_entries_with_three_numbered_sources(
    spike: ModuleType,
) -> None:
    assert len(spike.PROMPTS) == 5
    for prompt in spike.PROMPTS:
        assert len(prompt.sources) == 3
        text = spike.build_messages(prompt)[-1].content
        for n in (1, 2, 3):
            assert f"[{n}]" in text
        assert prompt.question in text


async def test_run_spike_returns_one_result_per_prompt_and_model(
    spike: ModuleType,
) -> None:
    replies = {"good": ["Answer [1]."], "bad": ["Answer without sources."]}
    built: list[str] = []

    def provider_for_model(model: str) -> FakeProvider:
        built.append(model)
        return FakeProvider(replies[model])

    results = await spike.run_spike(provider_for_model, ["good", "bad"])

    assert built == ["good", "bad"]
    assert list(results) == ["good", "bad"]
    assert results["good"] == [True] * 5
    assert results["bad"] == [False] * 5


async def test_run_spike_sends_every_prompt_once(spike: ModuleType) -> None:
    fake = FakeProvider(["[1]"])

    await spike.run_spike(lambda _model: fake, ["m"])

    assert fake.calls == [spike.build_messages(p) for p in spike.PROMPTS]


async def test_a_provider_error_counts_as_not_compliant(
    spike: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.llm.types import LLMProviderError

    class Failing(FakeProvider):
        async def complete(self, messages, **kwargs):  # type: ignore[no-untyped-def]
            raise LLMProviderError("model 'x' not found")

    results = await spike.run_spike(lambda _model: Failing(), ["x"])

    assert results == {"x": [False] * 5}
    assert "model 'x' not found" in capsys.readouterr().err


def test_format_table_is_markdown_with_a_totals_row(spike: ModuleType) -> None:
    table = spike.format_table({"a": [True, False, True, True, True], "b": [False] * 5})

    lines = table.splitlines()
    assert lines[0] == "| Prompt | a | b |"
    assert re.fullmatch(r"\|[ -|]+\|", lines[1])
    assert len(lines) == 2 + 5 + 1
    assert lines[-1] == "| **Compliant** | 4/5 | 0/5 |"


async def test_main_builds_an_ollama_provider_per_model_from_settings(
    spike: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test:11434")
    built: list[OllamaProvider] = []

    async def fake_run_spike(provider_for_model, models):  # type: ignore[no-untyped-def]
        built.extend(provider_for_model(m) for m in models)
        return {m: [True] * 5 for m in models}

    monkeypatch.setattr(spike, "run_spike", fake_run_spike)

    assert await spike.main(["llama3.2:3b", "qwen2.5:3b"]) == 0

    assert [p.model for p in built] == ["llama3.2:3b", "qwen2.5:3b"]
    assert all(isinstance(p, OllamaProvider) for p in built)
    assert {p.base_url for p in built} == {"http://ollama.test:11434"}
    out = capsys.readouterr().out
    assert "| Prompt | llama3.2:3b | qwen2.5:3b |" in out
    assert "| **Compliant** | 5/5 | 5/5 |" in out


async def test_main_without_models_prints_usage_and_returns_2(
    spike: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await spike.main([]) == 2

    assert "usage" in capsys.readouterr().err.lower()
