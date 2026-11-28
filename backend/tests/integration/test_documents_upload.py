"""``POST /api/documents`` (contracts/openapi-documents.yaml ``uploadDocument``)."""

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.documents import service
from app.documents.models import Document
from tests.fixtures.builders import (
    Heading,
    Paragraph,
    docx_file,
    markdown_file,
    text_file,
    text_pdf,
)

AppFactory = Callable[..., FastAPI]
Calls = list[tuple[Any, ...]]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    """Replace background processing with a recorder, so uploads stay ``pending``."""
    recorded: Calls = []

    def record(
        _engine: object, _settings: object, document_id: int, attempt: int
    ) -> None:
        recorded.append(("process", document_id, attempt))

    monkeypatch.setattr(service, "process_document", record)
    return recorded


def _files_dir(tmp_path: Path) -> Path:
    return tmp_path / "data" / "files"


def _tmp_dir(tmp_path: Path) -> Path:
    return tmp_path / "data" / "tmp"


def test_accepts_pdf_returns_202_pending(
    app_factory: AppFactory, tmp_path: Path, calls: Calls
) -> None:
    source = tmp_path / "manual.pdf"
    text_pdf(source, pages=["The pump runs at 3 bar."])
    content = source.read_bytes()
    before = datetime.now(UTC)

    with TestClient(app_factory()) as client:
        response = client.post(
            "/api/documents",
            files={
                "file": ("../../secret/Pump Manual.pdf", content, "application/pdf")
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["chunk_count"] == 0
    assert body["filename"] == "Pump Manual.pdf"
    assert body["file_type"] == "pdf"
    assert body["size_bytes"] == len(content)
    assert body["failure_code"] is None
    assert body["failure_message"] is None
    assert body["page_count"] is None
    assert body["processed_at"] is None
    assert "sha256" not in body
    assert "attempt" not in body
    uploaded_at = datetime.fromisoformat(body["uploaded_at"])
    assert uploaded_at.utcoffset() == timedelta(0)
    assert before - timedelta(seconds=1) <= uploaded_at <= datetime.now(UTC)

    stored = _files_dir(tmp_path) / hashlib.sha256(content).hexdigest()
    assert stored.read_bytes() == content
    assert list(_tmp_dir(tmp_path).iterdir()) == []


@pytest.mark.parametrize(
    ("filename", "expected_type"),
    [
        ("report.docx", "docx"),
        ("notes.md", "markdown"),
        ("notes.markdown", "markdown"),
        ("readme.txt", "text"),
    ],
)
def test_accepts_each_supported_type(
    app_factory: AppFactory,
    tmp_path: Path,
    calls: Calls,
    filename: str,
    expected_type: str,
) -> None:
    source = tmp_path / filename
    if expected_type == "docx":
        docx_file(source, [Heading("Intro"), Paragraph("Hello there.")])
    elif expected_type == "markdown":
        markdown_file(source, f"# {filename}\n\nSome text.\n")
    else:
        text_file(source, b"Plain words.\n")
    content = source.read_bytes()

    with TestClient(app_factory()) as client:
        response = client.post("/api/documents", files={"file": (filename, content)})

    assert response.status_code == 202
    assert response.json()["file_type"] == expected_type
    assert response.json()["filename"] == filename
    assert (_files_dir(tmp_path) / hashlib.sha256(content).hexdigest()).exists()


class _ResponseOrder:
    """ASGI wrapper that notes when the last response body chunk is sent."""

    def __init__(self, app: FastAPI, events: Calls) -> None:
        self.app = app
        self.events = events

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def noting_send(message: dict[str, Any]) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                self.events.append(("response_sent",))

        await self.app(scope, receive, noting_send)


def test_upload_acknowledged_before_processing(
    app_factory: AppFactory, calls: Calls
) -> None:
    app = app_factory()

    with TestClient(_ResponseOrder(app, calls)) as client:  # type: ignore[arg-type]
        response = client.post(
            "/api/documents", files={"file": ("a.txt", b"Some words.\n")}
        )

    assert response.status_code == 202
    assert calls == [("response_sent",), ("process", response.json()["id"], 0)]


def test_upload_acknowledged_within_2s(app_factory: AppFactory, calls: Calls) -> None:
    line = b"The quick brown fox jumps over the lazy dog.\n"
    size = 25 * 1024 * 1024
    content = (line * (size // len(line) + 1))[:size]

    with TestClient(app_factory()) as client:
        started = time.perf_counter()
        response = client.post(
            "/api/documents", files={"file": ("big.txt", content, "text/plain")}
        )
        elapsed = time.perf_counter() - started

    assert response.status_code == 202
    assert response.json()["size_bytes"] == size
    assert elapsed < 2.0, f"upload took {elapsed:.2f} s"


MIB = 1024 * 1024
TOO_LARGE_BODY = {
    "code": "too_large",
    "message": "The file is larger than the 1 MB limit.",
    "existing_document": None,
}


def assert_nothing_stored(client: TestClient, tmp_path: Path) -> None:
    """No document rows, and both ``files/`` and ``tmp/`` are empty."""
    with Session(client.app.state.app_state.engine) as session:  # type: ignore[attr-defined]
        assert session.exec(select(Document)).all() == []
    assert list(_files_dir(tmp_path).iterdir()) == []
    assert list(_tmp_dir(tmp_path).iterdir()) == []


def _multipart(filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "upload-boundary-7f3a"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + content + tail, f"multipart/form-data; boundary={boundary}"


def test_too_large_by_content_length_413(
    app_factory: AppFactory, tmp_path: Path, calls: Calls
) -> None:
    body, content_type = _multipart("big.txt", b"x" * (2 * MIB + 1))
    app = app_factory(max_upload_mb=1)
    receive_calls = 0
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal receive_calls
        receive_calls += 1
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/documents",
        "raw_path": b"/api/documents",
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", content_type.encode()),
            (b"content-length", str(len(body)).encode()),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    with TestClient(app) as client:
        asyncio.run(app(scope, receive, send))
        assert_nothing_stored(client, tmp_path)

    assert receive_calls == 0
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413
    payload = b"".join(
        m.get("body", b"") for m in sent if m["type"] == "http.response.body"
    )
    assert json.loads(payload) == TOO_LARGE_BODY
    assert calls == []


def test_too_large_streamed_413(
    app_factory: AppFactory, tmp_path: Path, calls: Calls
) -> None:
    body, content_type = _multipart("big.txt", b"x" * (MIB + 1))

    def chunks() -> Any:
        for start in range(0, len(body), 64 * 1024):
            yield body[start : start + 64 * 1024]

    with TestClient(app_factory(max_upload_mb=1)) as client:
        response = client.post(
            "/api/documents",
            content=chunks(),
            headers={"Content-Type": content_type},
        )
        assert "content-length" not in {k.lower() for k in response.request.headers}
        assert response.status_code == 413
        assert response.json() == TOO_LARGE_BODY
        assert_nothing_stored(client, tmp_path)
    assert calls == []


def test_exactly_at_limit_accepted(
    app_factory: AppFactory, tmp_path: Path, calls: Calls
) -> None:
    content = b"x" * (MIB - 1) + b"\n"

    with TestClient(app_factory(max_upload_mb=1)) as client:
        response = client.post(
            "/api/documents", files={"file": ("limit.txt", content, "text/plain")}
        )

    assert response.status_code == 202
    assert response.json()["size_bytes"] == MIB
    assert (_files_dir(tmp_path) / hashlib.sha256(content).hexdigest()).exists()
    assert list(_tmp_dir(tmp_path).iterdir()) == []
