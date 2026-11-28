"""Startup recovery after a restart (FR-011, SC-007, research.md R7).

Each test starts the app once to create the store, plants rows and files as an
earlier run would have left them, then starts the app again and checks the result.
"""

import hashlib
import logging
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, col, func, select

from app.config import Settings
from app.documents.models import (
    Chunk,
    Document,
    DocumentStatus,
    FailureCode,
    FileType,
)

AppFactory = Callable[..., FastAPI]

SECRET_NAME = "board-minutes-confidential.txt"


def _engine(client: TestClient) -> Engine:
    app: FastAPI = client.app  # type: ignore[assignment]
    return app.state.app_state.engine


def _settings(client: TestClient) -> Settings:
    app: FastAPI = client.app  # type: ignore[assignment]
    return app.state.settings


def _add_document(
    engine: Engine,
    files_dir: Path,
    status: DocumentStatus,
    *,
    content: bytes,
    chunks: int = 0,
    filename: str = "notes.txt",
) -> tuple[int, str]:
    """Insert a row with its stored file and ``chunks`` pieces; return (id, sha256)."""
    sha256 = hashlib.sha256(content).hexdigest()
    (files_dir / sha256).write_bytes(content)
    with Session(engine) as session:
        document = Document(
            filename=filename,
            file_type=FileType.TEXT,
            size_bytes=len(content),
            sha256=sha256,
            status=status,
            chunk_count=chunks,
        )
        if status == DocumentStatus.FAILED:
            document.failure_code = FailureCode.UNREADABLE
            document.failure_message = "the file could not be read"
        session.add(document)
        session.commit()
        session.refresh(document)
        assert document.id is not None
        for ordinal in range(chunks):
            session.add(
                Chunk(
                    document_id=document.id,
                    ordinal=ordinal,
                    text=f"piece {ordinal}",
                    token_count=2,
                )
            )
        session.commit()
        return document.id, sha256


def _document(engine: Engine, document_id: int) -> Document:
    with Session(engine) as session:
        document = session.get(Document, document_id)
        assert document is not None
        return document


def _chunk_rows(engine: Engine, document_id: int) -> int:
    with Session(engine) as session:
        return session.exec(
            select(func.count())
            .select_from(Chunk)
            .where(col(Chunk.document_id) == document_id)
        ).one()


def _restart(app_factory: AppFactory) -> TestClient:
    return TestClient(app_factory())


def test_interrupted_documents_marked_failed(app_factory: AppFactory) -> None:
    with TestClient(app_factory()) as client:
        engine, files_dir = _engine(client), _settings(client).files_dir
        pending, _ = _add_document(
            engine, files_dir, DocumentStatus.PENDING, content=b"one"
        )
        processing, _ = _add_document(
            engine, files_dir, DocumentStatus.PROCESSING, content=b"two"
        )
        ready, _ = _add_document(
            engine, files_dir, DocumentStatus.READY, content=b"three", chunks=2
        )
        ready_before = _document(engine, ready)

    with _restart(app_factory) as client:
        engine = _engine(client)
        for document_id in (pending, processing):
            document = _document(engine, document_id)
            assert document.status == DocumentStatus.FAILED
            assert document.failure_code == "interrupted"
            assert document.failure_message == "processing was interrupted"
            assert document.chunk_count == 0
        assert _document(engine, ready) == ready_before
        assert _chunk_rows(engine, ready) == 2

        items = client.get("/api/documents").json()["items"]
        listed = {item["id"]: item for item in items}
        assert listed[pending]["status"] == "failed"
        assert listed[ready]["status"] == "ready"


def test_interrupted_reprocess_drops_old_chunks(app_factory: AppFactory) -> None:
    with TestClient(app_factory()) as client:
        engine, files_dir = _engine(client), _settings(client).files_dir
        document_id, _ = _add_document(
            engine, files_dir, DocumentStatus.PROCESSING, content=b"old", chunks=3
        )
        assert _chunk_rows(engine, document_id) == 3

    with _restart(app_factory) as client:
        engine = _engine(client)
        document = _document(engine, document_id)
        assert document.status == DocumentStatus.FAILED
        assert document.failure_code == "interrupted"
        assert document.chunk_count == 0
        assert _chunk_rows(engine, document_id) == 0


def test_tmp_emptied(app_factory: AppFactory) -> None:
    with TestClient(app_factory()) as client:
        tmp_dir = _settings(client).tmp_dir
    (tmp_dir / "abandoned-upload").write_bytes(b"partial")
    (tmp_dir / "nested").mkdir()
    (tmp_dir / "nested" / "part").write_bytes(b"partial")

    with _restart(app_factory):
        assert tmp_dir.is_dir()
        assert list(tmp_dir.iterdir()) == []


def test_orphan_files_removed_known_files_kept(app_factory: AppFactory) -> None:
    with TestClient(app_factory()) as client:
        engine, files_dir = _engine(client), _settings(client).files_dir
        ready, ready_sha = _add_document(
            engine, files_dir, DocumentStatus.READY, content=b"kept ready"
        )
        _, failed_sha = _add_document(
            engine, files_dir, DocumentStatus.FAILED, content=b"kept failed"
        )
        orphan = files_dir / hashlib.sha256(b"deleted").hexdigest()
        orphan.write_bytes(b"deleted")

    with _restart(app_factory) as client:
        assert not orphan.exists()
        assert (files_dir / ready_sha).read_bytes() == b"kept ready"
        assert (files_dir / failed_sha).read_bytes() == b"kept failed"
        response = client.get(f"/api/documents/{ready}/file")
        assert response.status_code == 200
        assert response.content == b"kept ready"


def test_recovery_logs_counts_only(
    app_factory: AppFactory, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(app_factory()) as client:
        engine, settings = _engine(client), _settings(client)
        _, interrupted_sha = _add_document(
            engine,
            settings.files_dir,
            DocumentStatus.PROCESSING,
            content=b"confidential minutes",
            filename=SECRET_NAME,
        )
        orphan_sha = hashlib.sha256(b"orphan").hexdigest()
        (settings.files_dir / orphan_sha).write_bytes(b"orphan")
        (settings.tmp_dir / "upload-in-flight").write_bytes(b"partial")

    caplog.set_level(logging.DEBUG)
    with _restart(app_factory) as client:
        report = client.app.state.app_state.recovery  # type: ignore[attr-defined]

    assert (report.interrupted, report.tmp_removed, report.orphans_removed) == (
        1,
        1,
        1,
    )
    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.documents.service"
    ]
    assert any("1 interrupted" in message for message in messages)
    logged = "\n".join(messages) + caplog.text
    for secret in (
        SECRET_NAME,
        "confidential",
        interrupted_sha,
        orphan_sha,
        "upload-in-flight",
        str(settings.data_dir),
    ):
        assert secret not in logged
