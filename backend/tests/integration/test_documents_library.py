"""Library routes: ``listDocuments`` (FR-013), ``getDocument`` and
``listDocumentChunks`` (FR-015, research.md R14) in openapi-documents.yaml."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, update

from app.documents import service
from app.documents.errors import FAILURE_MESSAGES
from app.documents.models import Chunk, Document, DocumentStatus, FailureCode
from tests.fixtures.builders import Paragraph, docx_file, text_pdf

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


# --- downloadDocumentFile (FR-015a, research.md R15) ---


def test_download_byte_identical_with_safe_filename(
    client: TestClient, tmp_path: Path
) -> None:
    source = text_pdf(tmp_path / "source.pdf", ["Pump maintenance plan."])
    content = source.read_bytes()
    uploaded = _upload(client, "Größe – plan.pdf", content)
    assert uploaded["filename"] == "Größe – plan.pdf"

    response = client.get(f"/api/documents/{uploaded['id']}/file")

    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == "application/pdf"
    disposition = response.headers["content-disposition"]
    assert disposition.isascii()
    assert disposition == (
        'attachment; filename="Gro_e _ plan.pdf"; '
        "filename*=UTF-8''Gr%C3%B6%C3%9Fe%20%E2%80%93%20plan.pdf"
    )


@pytest.mark.parametrize(
    ("filename", "content", "content_type"),
    [
        (
            "notes.docx",
            None,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("notes.md", b"# Notes\n\nSome notes.", "text/markdown"),
        ("notes.txt", b"Some notes.", "text/plain"),
    ],
)
def test_download_content_type_follows_file_type(
    client: TestClient,
    tmp_path: Path,
    filename: str,
    content: bytes | None,
    content_type: str,
) -> None:
    if content is None:
        content = docx_file(
            tmp_path / "source.docx", [Paragraph("Some notes.")]
        ).read_bytes()
    uploaded = _upload(client, filename, content)

    response = client.get(f"/api/documents/{uploaded['id']}/file")

    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"].split(";")[0] == content_type
    assert response.headers["content-disposition"] == (
        f"attachment; filename=\"{filename}\"; filename*=UTF-8''{filename}"
    )


def test_download_quotes_in_name_stay_inside_the_fallback(
    client: TestClient,
) -> None:
    # The test client percent-encodes quotes in the multipart name, so set it here.
    uploaded = _upload(client, "quoted.txt", b"Hello.")
    _set_filename(client, uploaded["id"], 'say "hi".txt')

    response = client.get(f"/api/documents/{uploaded['id']}/file")

    assert response.headers["content-disposition"] == (
        "attachment; filename=\"say _hi_.txt\"; filename*=UTF-8''say%20%22hi%22.txt"
    )


def _set_filename(client: TestClient, document_id: int, filename: str) -> None:
    app: FastAPI = client.app  # type: ignore[assignment]
    table = Document.__table__
    with app.state.app_state.engine.begin() as connection:
        connection.execute(
            update(table).where(table.c.id == document_id).values(filename=filename)
        )


def test_download_failed_document_allowed(client: TestClient) -> None:
    content = b"Plain text that failed for the test."
    uploaded = _upload(client, "failed.txt", content)
    app: FastAPI = client.app  # type: ignore[assignment]
    table = Document.__table__
    with app.state.app_state.engine.begin() as connection:
        connection.execute(
            update(table)
            .where(table.c.id == uploaded["id"])
            .values(
                status=DocumentStatus.FAILED,
                failure_code=FailureCode.NO_EXTRACTABLE_TEXT,
                failure_message=FAILURE_MESSAGES[FailureCode.NO_EXTRACTABLE_TEXT],
            )
        )
    assert client.get(f"/api/documents/{uploaded['id']}").json()["status"] == "failed"

    response = client.get(f"/api/documents/{uploaded['id']}/file")

    assert response.status_code == 200
    assert response.content == content


def test_download_unknown_404(client: TestClient) -> None:
    response = client.get("/api/documents/999/file")

    assert response.status_code == 404
    assert response.json() == {
        "code": "not_found",
        "message": "No such document.",
        "existing_document": None,
    }


def test_download_whose_file_is_gone_404(client: TestClient) -> None:
    """A delete can unlink the file between the row read and the response."""
    uploaded = _upload(client, "gone.txt", b"Removed under the download.")
    app: FastAPI = client.app  # type: ignore[assignment]
    with app.state.app_state.engine.connect() as connection:
        sha256 = connection.scalar(
            select(Document.__table__.c.sha256).where(
                Document.__table__.c.id == uploaded["id"]
            )
        )
    (app.state.settings.files_dir / sha256).unlink()

    response = client.get(f"/api/documents/{uploaded['id']}/file")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
