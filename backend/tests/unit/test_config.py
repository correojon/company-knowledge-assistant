"""Settings defaults, field validation, secret redaction and .env loading (R4, R5)."""

import importlib.util
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import config
from app.config import Settings, format_settings_errors, load_settings


@pytest.fixture
def no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the conftest overrides so every field falls back to its default."""
    monkeypatch.delenv("LLM_PROVIDER")
    monkeypatch.delenv("DATA_DIR")


@pytest.mark.usefixtures("no_overrides")
def test_defaults_match_data_model() -> None:
    settings = Settings()

    assert settings.llm_provider == "ollama"
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.ollama_model == "llama3.2:3b"
    assert settings.openai_compat_base_url == ""
    assert settings.openai_compat_api_key.get_secret_value() == ""
    assert settings.openai_compat_model == ""
    assert settings.llm_timeout_seconds == 120
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert settings.data_dir == Path("./data")
    assert settings.config_file_loaded is False


def test_document_settings_defaults() -> None:
    settings = Settings()

    assert settings.max_upload_mb == 25
    assert settings.chunk_target_tokens == 500
    assert settings.chunk_overlap_tokens == 50


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_upload_mb", 0),
        ("max_upload_mb", 1025),
        ("max_upload_mb", "lots"),
        ("chunk_target_tokens", 49),
        ("chunk_target_tokens", 8193),
        ("chunk_overlap_tokens", -1),
    ],
)
def test_document_settings_ranges(field: str, value: object) -> None:
    lines = format_settings_errors(_errors(**{field: value}))

    assert len(lines) == 1
    assert lines[0].startswith(f"Invalid configuration: {field.upper()}: ")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_upload_mb", 1),
        ("max_upload_mb", 1024),
        ("chunk_target_tokens", 50),
        ("chunk_target_tokens", 8192),
        ("chunk_overlap_tokens", 0),
    ],
)
def test_document_settings_range_bounds_are_valid(field: str, value: int) -> None:
    # Overlap 0 keeps the overlap rule out of the way of the target's lower bound.
    fields = {"chunk_overlap_tokens": 0, field: value}

    assert getattr(Settings(**fields), field) == value


def test_overlap_must_be_below_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_OVERLAP_TOKENS", "500")

    lines = format_settings_errors(_errors())

    assert lines == [
        "Invalid configuration: CHUNK_OVERLAP_TOKENS must be less than "
        "CHUNK_TARGET_TOKENS."
    ]


def test_overlap_just_below_target_is_valid() -> None:
    settings = Settings(chunk_target_tokens=100, chunk_overlap_tokens=99)

    assert settings.chunk_overlap_tokens == 99


def test_files_and_tmp_dirs_derive_from_data_dir(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "store")

    assert settings.files_dir == settings.data_dir / "files"
    assert settings.tmp_dir == settings.data_dir / "tmp"


def test_database_path_is_inside_data_dir(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "store")

    assert settings.database_path == tmp_path / "store" / "knowledge.sqlite3"


def test_environment_variables_override_defaults(tmp_path: Path) -> None:
    settings = Settings()

    assert settings.llm_provider == "fake"
    assert settings.data_dir == tmp_path / "data"


@pytest.mark.parametrize("value", ["", "banana"])
def test_llm_provider_rejects_unknown_values(value: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(llm_provider=value)

    assert excinfo.value.errors()[0]["loc"] == ("llm_provider",)


@pytest.mark.parametrize("field", ["ollama_base_url", "openai_compat_base_url"])
@pytest.mark.parametrize("value", ["ftp://x", "not a url"])
def test_base_urls_reject_non_http_values(field: str, value: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(**{field: value})

    assert excinfo.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize("field", ["ollama_base_url", "openai_compat_base_url"])
def test_base_urls_are_kept_as_written(field: str) -> None:
    settings = Settings(**{field: "https://api.example.com/openai/v1"})

    assert getattr(settings, field) == "https://api.example.com/openai/v1"


def test_ollama_base_url_rejects_empty() -> None:
    with pytest.raises(ValidationError):
        Settings(ollama_base_url="")


@pytest.mark.parametrize("value", [0, -1])
def test_llm_timeout_must_be_positive(value: float) -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(llm_timeout_seconds=value)

    assert excinfo.value.errors()[0]["loc"] == ("llm_timeout_seconds",)


def test_api_key_is_never_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "sk-test-SECRET123")
    settings = Settings()

    assert settings.openai_compat_api_key.get_secret_value() == "sk-test-SECRET123"
    assert "SECRET123" not in repr(settings)
    assert "SECRET123" not in str(settings)
    assert "SECRET123" not in settings.model_dump_json()


def test_load_settings_reads_env_file_when_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "CONFIG_FILE_LOADED=true\n"
        "OLLAMA_MODEL=model-from-dotenv\n"
        # Compose-only keys live in the same file and must not be rejected.
        "BACKEND_PORT=8000\n"
    )
    monkeypatch.setattr(config, "ENV_FILE", env_file)

    settings = load_settings()

    assert settings.config_file_loaded is True
    assert settings.ollama_model == "model-from-dotenv"


def test_environment_wins_over_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_PROVIDER=ollama\n")
    monkeypatch.setattr(config, "ENV_FILE", env_file)

    assert load_settings().llm_provider == "fake"


def test_load_settings_ignores_missing_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "absent" / ".env")

    settings = load_settings()

    assert settings.config_file_loaded is False
    assert settings.ollama_model == "llama3.2:3b"


def test_plain_settings_never_read_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("OLLAMA_MODEL=model-from-dotenv\n")
    monkeypatch.setattr(config, "ENV_FILE", env_file)

    assert Settings().ollama_model == "llama3.2:3b"


def test_env_file_is_the_repository_root_dotenv() -> None:
    # conftest.py patches app.config.ENV_FILE, so load an unpatched copy of the module.
    spec = importlib.util.spec_from_file_location("_config_copy", config.__file__)
    assert spec is not None and spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    backend_dir = Path(__file__).resolve().parents[2]

    assert backend_dir.name == "backend"
    assert fresh.ENV_FILE == backend_dir.parent / ".env"


def test_tests_never_see_the_real_env_file() -> None:
    assert not config.ENV_FILE.exists()


NO_CONFIG_NOTICE = (
    "Notice: no .env file found; using built-in defaults "
    "(copy .env.example to .env to customise)."
)


def test_notice_when_config_file_absent() -> None:
    from app.config import startup_notice

    assert startup_notice(Settings(config_file_loaded=False)) == NO_CONFIG_NOTICE
    assert startup_notice(Settings(config_file_loaded=True)) is None


OPENAI_COMPAT_FIELDS = {
    "openai_compat_base_url": "https://api.example.com/openai/v1",
    "openai_compat_api_key": "sk-test-SECRET123",
    "openai_compat_model": "some-model",
}


def _errors(**fields: object) -> ValidationError:
    with pytest.raises(ValidationError) as excinfo:
        Settings(**fields)
    return excinfo.value


def test_openai_compat_with_every_field_is_valid() -> None:
    settings = Settings(llm_provider="openai_compat", **OPENAI_COMPAT_FIELDS)

    assert settings.llm_provider == "openai_compat"


def test_openai_compat_reports_every_missing_field_separately() -> None:
    errors = _errors(llm_provider="openai_compat").errors()

    assert [error["loc"] for error in errors] == [
        ("openai_compat_base_url",),
        ("openai_compat_api_key",),
        ("openai_compat_model",),
    ]


@pytest.mark.parametrize("missing", sorted(OPENAI_COMPAT_FIELDS))
def test_openai_compat_reports_one_missing_field(missing: str) -> None:
    fields = {**OPENAI_COMPAT_FIELDS, missing: ""}

    errors = _errors(llm_provider="openai_compat", **fields).errors()

    assert [error["loc"] for error in errors] == [(missing,)]


def test_ollama_requires_a_model() -> None:
    errors = _errors(llm_provider="ollama", ollama_model="").errors()

    assert [error["loc"] for error in errors] == [("ollama_model",)]


@pytest.mark.parametrize("provider", ["fake", "ollama"])
def test_openai_compat_fields_are_optional_for_other_providers(provider: str) -> None:
    assert Settings(llm_provider=provider).openai_compat_model == ""


def test_fake_does_not_need_an_ollama_model() -> None:
    assert Settings(llm_provider="fake", ollama_model="").ollama_model == ""


def test_format_unknown_provider() -> None:
    lines = format_settings_errors(_errors(llm_provider="banana"))

    assert lines == [
        "Invalid configuration: LLM_PROVIDER='banana' is not allowed. "
        "Allowed values: fake, ollama, openai_compat."
    ]


def test_format_empty_provider() -> None:
    lines = format_settings_errors(_errors(llm_provider=""))

    assert lines == [
        "Invalid configuration: LLM_PROVIDER='' is not allowed. "
        "Allowed values: fake, ollama, openai_compat."
    ]


def test_format_missing_openai_compat_fields() -> None:
    lines = format_settings_errors(_errors(llm_provider="openai_compat"))

    assert lines == [
        f"Invalid configuration: {name} is required when LLM_PROVIDER=openai_compat."
        for name in (
            "OPENAI_COMPAT_BASE_URL",
            "OPENAI_COMPAT_API_KEY",
            "OPENAI_COMPAT_MODEL",
        )
    ]


def test_format_missing_ollama_model() -> None:
    lines = format_settings_errors(_errors(llm_provider="ollama", ollama_model=""))

    assert lines == [
        "Invalid configuration: OLLAMA_MODEL is required when LLM_PROVIDER=ollama."
    ]


@pytest.mark.parametrize("value", ["ftp://x", "not a url"])
@pytest.mark.parametrize("field", ["ollama_base_url", "openai_compat_base_url"])
def test_format_invalid_url(field: str, value: str) -> None:
    lines = format_settings_errors(_errors(**{field: value}))

    assert lines == [
        f"Invalid configuration: {field.upper()}='{value}' is not a valid http(s) URL."
    ]


def test_format_lists_every_problem() -> None:
    lines = format_settings_errors(
        _errors(llm_provider="banana", ollama_base_url="ftp://x")
    )

    assert lines == [
        "Invalid configuration: LLM_PROVIDER='banana' is not allowed. "
        "Allowed values: fake, ollama, openai_compat.",
        "Invalid configuration: OLLAMA_BASE_URL='ftp://x' is not a valid http(s) URL.",
    ]


def test_format_other_errors_name_the_env_variable() -> None:
    lines = format_settings_errors(_errors(llm_timeout_seconds=0))

    assert len(lines) == 1
    assert lines[0].startswith("Invalid configuration: LLM_TIMEOUT_SECONDS")


def test_formatted_errors_never_contain_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "sk-test-SECRET123")
    monkeypatch.setenv("OPENAI_COMPAT_BASE_URL", "ftp://x")

    exc = _errors(llm_provider="openai_compat")
    lines = format_settings_errors(exc)

    assert lines  # base URL and model are reported
    assert all("SECRET123" not in line for line in lines)
