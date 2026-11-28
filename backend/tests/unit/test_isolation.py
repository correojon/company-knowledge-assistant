"""Tests never see the developer's environment (US3-1, US3-2, FR-014).

The autouse fixture in conftest.py must hide both a repository-root ``.env`` and LLM
settings exported in the shell that started pytest.
"""

from pathlib import Path

import pytest

from app import config

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"
BACKEND_DIR = CONFTEST.parents[1]


def test_settings_ignore_developer_env_file(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    developer_env = repo_root / ".env"
    developer_env.write_text(
        "CONFIG_FILE_LOADED=true\nLLM_PROVIDER=ollama\nOLLAMA_MODEL=developer-model\n"
    )

    assert config.ENV_FILE != developer_env
    assert config.ENV_FILE.is_relative_to(tmp_path)
    assert not config.ENV_FILE.exists()

    settings = config.load_settings()

    assert settings.llm_provider == "fake"
    assert settings.ollama_model == "llama3.2:3b"
    assert settings.config_file_loaded is False


def test_shell_llm_vars_are_cleared(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The variables must exist before the child session's fixture runs, as they would
    # when exported in the developer's shell.
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "sk-test-from-developer-shell")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("PYTHONPATH", str(BACKEND_DIR))

    pytester.makeconftest(CONFTEST.read_text())
    pytester.makepyfile(
        test_child="""
        import os

        def test_child_sees_clean_environment():
            assert "OPENAI_COMPAT_API_KEY" not in {k.upper() for k in os.environ}
            assert os.environ["LLM_PROVIDER"] == "fake"
        """
    )

    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=1)
