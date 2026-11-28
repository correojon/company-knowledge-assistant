"""Library routes: ``listDocuments`` (FR-013), ``getDocument`` and
``listDocumentChunks`` (FR-015, research.md R14) in openapi-documents.yaml."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert, update

from app.documents import service
from app.documents.models import Chunk, Document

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


CHUNK_FIELDS = {
    "id",
    "ordinal",
    "text",
    "token_count",
    "heading",
    "page_start",
    "page_end",
}


def _add_chunks(client: TestClient, document_id: int, count: int) -> None:
    """Store ``count`` pieces, inserted out of order so the route must sort them."""
    app: FastAPI = client.app  # type: ignore[assignment]
    rows = [
        {
            "document_id": document_id,
            "ordinal": ordinal,
            "text": f"Piece {ordinal}.",
            "token_count": 3,
            "heading": "Setup" if ordinal % 2 else None,
            "page_start": ordinal + 1 if ordinal % 3 else None,
            "page_end": ordinal + 2 if ordinal % 3 else None,
        }
        for ordinal in reversed(range(count))
    ]
    with app.state.app_state.engine.begin() as connection:
        connection.execute(insert(Chunk.__table__), rows)


def test_get_document(client: TestClient) -> None:
    uploaded = _upload(client, "a.txt", b"First document.")

    response = client.get(f"/api/documents/{uploaded['id']}")

    assert response.status_code == 200
    assert response.json() == uploaded


def test_get_unknown_404_not_found(client: TestClient) -> None:
    response = client.get("/api/documents/999")

    assert response.status_code == 404
    assert response.json() == {
        "code": "not_found",
        "message": "No such document.",
        "existing_document": None,
    }


def test_chunks_in_order_paged(client: TestClient) -> None:
    document = _upload(client, "a.txt", b"First document.")
    other = _upload(client, "b.txt", b"Second document.")
    _add_chunks(client, document["id"], 7)
    _add_chunks(client, other["id"], 3)

    first = client.get(f"/api/documents/{document['id']}/chunks")
    page = client.get(
        f"/api/documents/{document['id']}/chunks", params={"offset": 2, "limit": 3}
    )
    past_end = client.get(
        f"/api/documents/{document['id']}/chunks", params={"offset": 10}
    )

    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 7
    assert body["offset"] == 0
    assert body["limit"] == 50
    assert [c["ordinal"] for c in body["items"]] == list(range(7))
    for item in body["items"]:
        assert set(item) == CHUNK_FIELDS
    assert body["items"][1] == {
        "id": body["items"][1]["id"],
        "ordinal": 1,
        "text": "Piece 1.",
        "token_count": 3,
        "heading": "Setup",
        "page_start": 2,
        "page_end": 3,
    }
    assert body["items"][0]["page_start"] is None
    assert body["items"][0]["heading"] is None

    assert page.status_code == 200
    assert page.json()["total"] == 7
    assert page.json()["offset"] == 2
    assert page.json()["limit"] == 3
    assert [c["ordinal"] for c in page.json()["items"]] == [2, 3, 4]

    assert past_end.status_code == 200
    assert past_end.json()["items"] == []
    assert past_end.json()["total"] == 7


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 201}, {"offset": -1}], ids=str
)
def test_chunks_limit_bounds(client: TestClient, params: dict[str, int]) -> None:
    document = _upload(client, "a.txt", b"First document.")

    response = client.get(f"/api/documents/{document['id']}/chunks", params=params)

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["existing_document"] is None
    assert body["message"].startswith(f"{next(iter(params))}: ")


def test_chunks_limit_200_allowed(client: TestClient) -> None:
    document = _upload(client, "a.txt", b"First document.")

    response = client.get(
        f"/api/documents/{document['id']}/chunks", params={"limit": 200}
    )

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "offset": 0, "limit": 200}


def test_chunks_of_unknown_document_404(client: TestClient) -> None:
    response = client.get("/api/documents/999/chunks")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert response.json()["existing_document"] is None
