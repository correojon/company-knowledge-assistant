"""Application factory and startup sequence (data-model.md "Startup")."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy import Engine

from app.api.documents import ApiError
from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.config import Settings
from app.db import create_db_engine, migrate, prepare_data_dir, vector_smoke_check
from app.documents.errors import ApiErrorException, ErrorCode
from app.documents.service import RecoveryReport, recover_interrupted
from app.llm.base import AvailabilityCache, LLMProvider
from app.llm.factory import build_provider


@dataclass(frozen=True)
class AppState:
    """What a successful startup produced; held on ``app.state.app_state``."""

    engine: Engine
    schema_revision: str
    migration_summary: str
    vec_version: str
    recovery: RecoveryReport
    provider: LLMProvider
    availability: AvailabilityCache


def startup(settings: Settings, provider: LLMProvider | None = None) -> AppState:
    """Prepare the store and the provider, or raise ``StartupError``.

    The provider is not contacted here: availability is checked lazily (FR-012).
    """
    prepare_data_dir(settings.data_dir, settings.files_dir, settings.tmp_dir)
    engine = create_db_engine(settings.database_path)
    try:
        migration = migrate(engine)
        vec_version = vector_smoke_check(engine)
        recovery = recover_interrupted(engine, settings)
    except BaseException:
        engine.dispose()
        raise
    if provider is None:
        provider = build_provider(settings)
    return AppState(
        engine=engine,
        schema_revision=migration.revision,
        migration_summary=migration.summary,
        vec_version=vec_version,
        recovery=recovery,
        provider=provider,
        availability=AvailabilityCache(provider),
    )


def create_app(
    settings: Settings,
    *,
    state: AppState | None = None,
    provider: LLMProvider | None = None,
) -> FastAPI:
    """Build the app. Without ``state``, startup runs in the lifespan with ``provider``.

    A ``state`` from an earlier ``startup`` call is used as is, and its owner disposes
    of its engine.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = state is None
        app_state = startup(settings, provider) if state is None else state
        app.state.app_state = app_state
        try:
            yield
        finally:
            if owned:
                app_state.engine.dispose()

    app = FastAPI(title="Knowledge Assistant", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(health_router)
    app.include_router(documents_router)
    app.add_exception_handler(ApiErrorException, _api_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    return app


DOCUMENTS_PATH = "/api/documents"
_LOCATIONS = {"body", "query", "path", "header", "cookie"}


def _api_error_response(
    status_code: int, code: ErrorCode, message: str, existing_document: object = None
) -> JSONResponse:
    body = ApiError.model_validate(
        {"code": code, "message": message, "existing_document": existing_document}
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


async def _api_error_handler(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiErrorException)
    return _api_error_response(
        exc.status_code, exc.code, exc.message, exc.existing_document
    )


def _validation_message(exc: RequestValidationError) -> str:
    """``field: reason`` per error, joined with ``; ``."""
    parts = []
    for error in exc.errors():
        loc = [str(part) for part in error.get("loc", ())]
        if loc and loc[0] in _LOCATIONS:
            loc = loc[1:]
        field = ".".join(loc)
        parts.append(f"{field}: {error['msg']}" if field else error["msg"])
    return "; ".join(parts)


async def _validation_error_handler(request: Request, exc: Exception) -> Response:
    """Only document routes use ``ApiError``; other routes keep FastAPI's shape."""
    assert isinstance(exc, RequestValidationError)
    path = request.url.path
    if path != DOCUMENTS_PATH and not path.startswith(DOCUMENTS_PATH + "/"):
        return await request_validation_exception_handler(request, exc)
    return _api_error_response(
        422, ErrorCode.VALIDATION_ERROR, _validation_message(exc)
    )
