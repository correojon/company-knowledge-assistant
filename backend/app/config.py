"""Backend settings: environment variables, plus the repository-root ``.env``.

Defaults here are the single source of truth; ``.env.example`` must match them (R4).
"""

from pathlib import Path
from typing import Annotated, Literal, Self, get_args

from pydantic import (
    AfterValidator,
    Field,
    HttpUrl,
    SecretStr,
    ValidationError,
    model_validator,
)
from pydantic_core import ErrorDetails, InitErrorDetails, PydanticCustomError
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> repository root.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

DATABASE_FILENAME = "knowledge.sqlite3"


LLMProviderName = Literal["fake", "ollama", "openai_compat"]

# Fields each provider needs, in the order their errors are reported.
REQUIRED_FOR_PROVIDER: dict[str, tuple[str, ...]] = {
    "fake": (),
    "ollama": ("ollama_model",),
    "openai_compat": (
        "openai_compat_base_url",
        "openai_compat_api_key",
        "openai_compat_model",
    ),
}


def _http_url(value: str) -> str:
    """Accept only http(s) URLs, but keep the text as written (no trailing slash)."""
    try:
        HttpUrl(value)
    except ValidationError:
        raise PydanticCustomError(
            "http_url", "value is not a valid http(s) URL"
        ) from None
    return value


def _optional_http_url(value: str) -> str:
    return value if value == "" else _http_url(value)


class Settings(BaseSettings):
    # Reads no .env by itself; load_settings() passes the file explicitly. Compose-only
    # keys (BACKEND_PORT, ...) share the file, so unknown keys are ignored.
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    llm_provider: LLMProviderName = "ollama"
    ollama_base_url: Annotated[str, AfterValidator(_http_url)] = (
        "http://localhost:11434"
    )
    ollama_model: str = "llama3.2:3b"
    openai_compat_base_url: Annotated[str, AfterValidator(_optional_http_url)] = ""
    openai_compat_api_key: SecretStr = SecretStr("")
    openai_compat_model: str = ""
    llm_timeout_seconds: float = Field(default=120, gt=0)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    data_dir: Path = Path("./data")
    max_upload_mb: int = Field(default=25, ge=1, le=1024)
    chunk_target_tokens: int = Field(default=500, ge=50, le=8192)
    chunk_overlap_tokens: int = Field(default=50, ge=0)
    config_file_loaded: bool = False

    @model_validator(mode="after")
    def _require_provider_fields(self) -> Self:
        missing = [
            name
            for name in REQUIRED_FOR_PROVIDER[self.llm_provider]
            if not _field_text(getattr(self, name))
        ]
        if missing:
            # One error per field, so the startup message lists each of them.
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "required_for_provider",
                            "required when LLM_PROVIDER={provider}",
                            {"provider": self.llm_provider},
                        ),
                        loc=(name,),
                        input="",
                    )
                    for name in missing
                ],
            )
        return self

    @model_validator(mode="after")
    def _overlap_below_target(self) -> Self:
        if self.chunk_overlap_tokens >= self.chunk_target_tokens:
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "overlap_not_below_target",
                            "must be less than CHUNK_TARGET_TOKENS",
                        ),
                        loc=("chunk_overlap_tokens",),
                        input=self.chunk_overlap_tokens,
                    )
                ],
            )
        return self

    @property
    def database_path(self) -> Path:
        return self.data_dir / DATABASE_FILENAME

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"


def _field_text(value: object) -> str:
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    return str(value).strip()


def load_settings() -> Settings:
    """Build settings, reading ``ENV_FILE`` only if it exists when called."""
    env_file = ENV_FILE if ENV_FILE.exists() else None
    return Settings(_env_file=env_file)


NO_CONFIG_NOTICE = (
    "Notice: no .env file found; using built-in defaults "
    "(copy .env.example to .env to customise)."
)


def startup_notice(settings: Settings) -> str | None:
    """The notice to print when no ``.env`` set the ``CONFIG_FILE_LOADED`` sentinel."""
    return None if settings.config_file_loaded else NO_CONFIG_NOTICE


_ALLOWED_PROVIDERS = ", ".join(get_args(LLMProviderName))


def format_settings_errors(exc: ValidationError) -> list[str]:
    """One readable line per problem, naming environment variables, never secrets."""
    return [_format_error(error) for error in exc.errors(include_url=False)]


def _format_error(error: ErrorDetails) -> str:
    env_name = "_".join(str(part) for part in error["loc"]).upper() or "settings"
    prefix = "Invalid configuration:"
    match error["type"]:
        case "literal_error" if error["loc"] == ("llm_provider",):
            return (
                f"{prefix} {env_name}={error['input']!r} is not allowed. "
                f"Allowed values: {_ALLOWED_PROVIDERS}."
            )
        case "required_for_provider":
            provider = error["ctx"]["provider"]
            return f"{prefix} {env_name} is required when LLM_PROVIDER={provider}."
        case "overlap_not_below_target":
            return f"{prefix} {env_name} {error['msg']}."
        case "http_url":
            return f"{prefix} {env_name}={error['input']!r} is not a valid http(s) URL."
        case _:
            # The message only, never the input: it could be a secret.
            return f"{prefix} {env_name}: {error['msg']}."
