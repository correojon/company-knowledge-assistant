"""``POST /api/documents`` (contracts/openapi-documents.yaml ``uploadDocument``)."""

import hashlib
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.documents import service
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
