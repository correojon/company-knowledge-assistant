"""``GET /api/documents`` (openapi-documents.yaml ``listDocuments``, FR-013)."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.documents import service
from app.documents.models import Document

AppFactory = Callable[..., FastAPI]

DOCUMENT_FIELDS = {
    "id",
    "filename",
    "file_type",
    "size_bytes",
    "status",
    "failure_code",
    "failure_message",
    "chunk_count",
    "page_count",
    "uploaded_at",
    "processed_at",
}


@pytest.fixture
def client(
    app_factory: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """An app whose uploads stay ``pending``, so the listed rows are predictable."""
    monkeypatch.setattr(service, "process_document", lambda *_args, **_kw: None)
    with TestClient(app_factory()) as test_client:
        yield test_client


def _upload(client: TestClient, filename: str, content: bytes) -> dict:
    response = client.post("/api/documents", files={"file": (filename, content)})
    assert response.status_code == 202, response.text
    return response.json()


def _set_uploaded_at(client: TestClient, document_id: int, when: datetime) -> None:
    app: FastAPI = client.app  # type: ignore[assignment]
    table = Document.__table__
    with app.state.app_state.engine.begin() as connection:
        connection.execute(
            update(table).where(table.c.id == document_id).values(uploaded_at=when)
        )


def test_list_newest_first_with_fields(client: TestClient) -> None:
    first = _upload(client, "a.txt", b"First document.")
    second = _upload(client, "b.md", b"# Second\n\nSecond document.")
    third = _upload(client, "c.txt", b"Third document.")
    # The first two share an upload time, so only the id can order them.
    tied = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    _set_uploaded_at(client, first["id"], tied)
    _set_uploaded_at(client, second["id"], tied)
    _set_uploaded_at(client, third["id"], datetime(2026, 11, 28, 11, 0, tzinfo=UTC))

    response = client.get("/api/documents")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == [third["id"], second["id"], first["id"]]
    for item in items:
        assert set(item) == DOCUMENT_FIELDS
    listed_second = items[1]
    assert listed_second == {
        **second,
        "uploaded_at": "2026-11-28T10:00:00Z",
    }
    assert listed_second["file_type"] == "markdown"
    assert listed_second["status"] == "pending"


def test_list_empty(client: TestClient) -> None:
    response = client.get("/api/documents")

    assert response.status_code == 200
    assert response.json() == {"items": []}
