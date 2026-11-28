"""Errors under /api/documents use the ``ApiError`` body (openapi-documents.yaml).

The routes are added by the tests, so these checks do not depend on the real endpoints.
"""

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import SessionDep
from app.api.documents import DocumentRef
from app.documents.errors import ApiErrorException, ErrorCode
from app.documents.models import DocumentStatus

AppFactory = Callable[..., FastAPI]


def _app_with_probes(app_factory: AppFactory) -> FastAPI:
    app = app_factory()

    def missing() -> None:
        raise ApiErrorException(404, ErrorCode.NOT_FOUND, "No such document.")

    def duplicate() -> None:
        raise ApiErrorException(
            409,
            ErrorCode.DUPLICATE,
            'This file is already in the library as "a.pdf".',
            existing_document=DocumentRef(
                id=3, filename="a.pdf", status=DocumentStatus.READY
            ),
        )

    def needs_int(document_id: int, limit: int = 50) -> dict[str, int]:
        return {"document_id": document_id, "limit": limit}

    def session_probe(session: SessionDep) -> dict[str, int]:
        return {"one": session.execute(text("SELECT 1")).scalar_one()}

    app.add_api_route("/api/documents/_missing", missing)
    app.add_api_route("/api/documents/_duplicate", duplicate)
    app.add_api_route("/api/documents/_int/{document_id}", needs_int)
    app.add_api_route("/api/_elsewhere/{document_id}", needs_int)
    app.add_api_route("/api/documents/_session", session_probe)
    # Match the probes before the real ``/api/documents/{document_id}`` routes.
    probes = app.router.routes[-5:]
    del app.router.routes[-5:]
    app.router.routes[:0] = probes
    return app


def test_api_error_exception_returns_its_status_and_body(
    app_factory: AppFactory,
) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/documents/_missing")

    assert response.status_code == 404
    assert response.json() == {
        "code": "not_found",
        "message": "No such document.",
        "existing_document": None,
    }


def test_api_error_exception_carries_the_existing_document(
    app_factory: AppFactory,
) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/documents/_duplicate")

    assert response.status_code == 409
    assert response.json() == {
        "code": "duplicate",
        "message": 'This file is already in the library as "a.pdf".',
        "existing_document": {"id": 3, "filename": "a.pdf", "status": "ready"},
    }


def test_validation_error_under_documents_is_reshaped(
    app_factory: AppFactory,
) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/documents/_int/abc", params={"limit": "x"})

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"code", "message", "existing_document"}
    assert body["code"] == "validation_error"
    assert body["existing_document"] is None
    assert body["message"] == (
        "document_id: Input should be a valid integer, unable to parse string as an "
        "integer; limit: Input should be a valid integer, unable to parse string as "
        "an integer"
    )


def test_validation_error_elsewhere_keeps_the_default_shape(
    app_factory: AppFactory,
) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/_elsewhere/abc")

    assert response.status_code == 422
    assert set(response.json()) == {"detail"}


def test_health_is_unchanged(app_factory: AppFactory) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert set(response.json()) == {"status", "version", "database", "llm"}


def test_session_dependency_uses_the_app_engine(app_factory: AppFactory) -> None:
    with TestClient(_app_with_probes(app_factory)) as client:
        response = client.get("/api/documents/_session")

    assert response.status_code == 200
    assert response.json() == {"one": 1}
