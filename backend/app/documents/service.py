"""Document records and background processing (contracts/ingestion.md, R5, R6)."""

import asyncio
import functools
import logging
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, Update, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col

from app.config import Settings
from app.documents.chunking import ChunkDraft, chunk
from app.documents.errors import FAILURE_MESSAGES
from app.documents.models import (
    Chunk,
    Document,
    DocumentStatus,
    FailureCode,
    FileType,
)
from app.documents.parsers import ParseError, parse
from app.documents.storage import Received, commit_file

logger = logging.getLogger(__name__)

# PyMuPDF is not thread-safe, so documents are processed one at a time (R5).
_processing_lock = threading.Lock()

# Queued jobs wait on this single worker, not in the shared request threadpool, so a
# large batch of uploads never starves the API's own sync routes of threads.
_processing_executor = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="document-processing"
)

# Serialises writing ``files/<sha256>`` plus its row (upload) against removing the
# row plus the file (delete), so a delete never unlinks a file a new upload just
# committed for the same bytes.
_stored_file_lock = threading.Lock()

_documents = Document.__table__
_chunks = Chunk.__table__


class AlreadyProcessingError(Exception):
    """The document is ``pending`` or ``processing``, so it cannot be re-queued."""


class DuplicateDocumentError(Exception):
    """An upload's bytes match ``existing``, a document already in the library."""

    def __init__(self, existing: Document) -> None:
        super().__init__(existing.id)
        self.existing = existing


def find_by_sha256(session: Session, sha256: str) -> Document | None:
    """The document with exactly these bytes, if the library has one (R4)."""
    return session.scalars(select(Document).where(Document.sha256 == sha256)).first()


def create_document(
    session: Session, received: Received, filename: str, file_type: FileType
) -> Document:
    """Insert a ``pending`` row for a stored upload and return it, refreshed.

    Raises ``DuplicateDocumentError`` naming the winner when a concurrent upload
    of the same bytes inserted first (the unique index on ``sha256`` decides).
    """
    document = Document(
        filename=filename,
        file_type=file_type,
        size_bytes=received.size_bytes,
        sha256=received.sha256,
        status=DocumentStatus.PENDING,
    )
    session.add(document)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = find_by_sha256(session, received.sha256)
        if existing is None:
            raise
        raise DuplicateDocumentError(existing) from None
    session.refresh(document)
    return document


def add_document(
    session: Session,
    received: Received,
    filename: str,
    file_type: FileType,
    files_dir: Path,
) -> Document:
    """Commit the upload's file to ``files/<sha256>`` and insert its ``pending`` row.

    Both happen under the stored-file lock that ``delete_document`` also takes, so
    the two never interleave. Raises ``DuplicateDocumentError`` like
    ``create_document``; the committed bytes are identical then, so the file stays.
    """
    with _stored_file_lock:
        commit_file(received, files_dir)
        return create_document(session, received, filename, file_type)


def list_documents(session: Session) -> list[Document]:
    """Every document in library order: newest upload first, then highest id."""
    statement = select(Document).order_by(
        col(Document.uploaded_at).desc(), col(Document.id).desc()
    )
    return list(session.scalars(statement))


def get_document(session: Session, document_id: int) -> Document | None:
    return session.get(Document, document_id)


def list_chunks(
    session: Session, document_id: int, offset: int, limit: int
) -> tuple[list[Chunk], int]:
    """One page of the document's pieces in document order, and their total (R14)."""
    total = session.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.document_id == document_id)
    )
    statement = (
        select(Chunk)
        .where(Chunk.document_id == document_id)
        .order_by(col(Chunk.ordinal))
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement)), total or 0


def reprocess(session: Session, document_id: int) -> Document | None:
    """Re-queue a ``ready`` or ``failed`` document: ``pending``, ``attempt`` + 1.

    Returns None for an unknown id and raises ``AlreadyProcessingError`` while it is
    ``pending`` or ``processing`` (FR-016). The previous chunks and ``chunk_count``
    stay until the new run commits (data-model.md documents.chunk_count). The
    status check and the update are one statement, so two requests cannot both
    re-queue it.
    """
    result = session.execute(
        update(_documents)
        .where(
            _documents.c.id == document_id,
            _documents.c.status.in_([DocumentStatus.READY, DocumentStatus.FAILED]),
        )
        .values(
            status=DocumentStatus.PENDING,
            attempt=_documents.c.attempt + 1,
            failure_code=None,
            failure_message=None,
        )
    )
    session.commit()
    document = session.get(Document, document_id, populate_existing=True)
    if document is None:
        return None
    if result.rowcount == 0:
        raise AlreadyProcessingError
    return document


def delete_document(session: Session, document_id: int, files_dir: Path) -> bool:
    """Delete the row, its chunks (by cascade), then the stored file (FR-017, R6).

    Returns False for an unknown id. The row goes first, so a run in progress
    finds nothing to write and a download never meets a row without its file. A
    failed unlink is logged without the name or path; the startup sweep (R7)
    removes the file later.
    """
    sha256 = session.scalar(
        select(_documents.c.sha256).where(_documents.c.id == document_id)
    )
    if sha256 is None:
        return False
    with _stored_file_lock:
        session.execute(delete(_documents).where(_documents.c.id == document_id))
        session.commit()
        if find_by_sha256(session, sha256) is not None:
            return True  # The same bytes were uploaded again; keep the file.
        try:
            (files_dir / sha256).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "document %d: stored file not removed (%s)",
                document_id,
                type(exc).__name__,
            )
    logger.info("document %d: deleted", document_id)
    return True


@dataclass(frozen=True)
class RecoveryReport:
    """What ``recover_interrupted`` changed: counts only (R7, R18)."""

    interrupted: int
    tmp_removed: int
    orphans_removed: int

    @property
    def summary(self) -> str:
        """One line for the startup log."""
        return (
            f"Recovery: {self.interrupted} interrupted documents marked failed, "
            f"{self.tmp_removed} temporary and {self.orphans_removed} orphaned "
            "files removed."
        )


def recover_interrupted(engine: Engine, settings: Settings) -> RecoveryReport:
    """Undo what an earlier run left behind (FR-011, SC-007, R7).

    Every ``pending`` or ``processing`` document becomes ``failed / interrupted``
    and loses its chunks in the same transaction. Then ``tmp/`` is emptied, and
    any file in ``files/`` that no document row names is removed.
    """
    interrupted_ids = select(_documents.c.id).where(
        _documents.c.status.in_([DocumentStatus.PENDING, DocumentStatus.PROCESSING])
    )
    with engine.begin() as connection:
        connection.execute(
            delete(_chunks).where(_chunks.c.document_id.in_(interrupted_ids))
        )
        interrupted = connection.execute(
            update(_documents)
            .where(_documents.c.id.in_(interrupted_ids))
            .values(
                status=DocumentStatus.FAILED,
                failure_code=FailureCode.INTERRUPTED,
                failure_message=FAILURE_MESSAGES[FailureCode.INTERRUPTED],
                chunk_count=0,
                page_count=None,
                processed_at=datetime.now(UTC),
            )
        ).rowcount
        known = set(connection.scalars(select(_documents.c.sha256)))

    tmp_removed = sum(_remove(entry) for entry in settings.tmp_dir.iterdir())
    orphans_removed = sum(
        _remove(entry)
        for entry in settings.files_dir.iterdir()
        if entry.name not in known and not entry.is_dir()
    )
    report = RecoveryReport(interrupted, tmp_removed, orphans_removed)
    logger.info(report.summary)
    return report


def _remove(path: Path) -> bool:
    """Remove a file or folder; a failure is logged with its type only (R18)."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("startup sweep: entry not removed (%s)", type(exc).__name__)
        return False
    return True


@dataclass(frozen=True)
class _Claimed:
    file_type: FileType
    sha256: str


async def run_processing(
    engine: Engine, settings: Settings, document_id: int, attempt: int
) -> None:
    """Background task: run ``process_document`` on the single processing worker.

    Awaiting the worker holds no request-threadpool thread, so routes keep answering
    however many documents are queued. ``process_document`` is looked up at call
    time, so tests can still monkeypatch it.
    """
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        _processing_executor,
        functools.partial(process_document, engine, settings, document_id, attempt),
    )


def process_document(
    engine: Engine, settings: Settings, document_id: int, attempt: int
) -> None:
    """Background entry point. Never raises: every outcome is written as a status.

    Logs hold only the id, type, status, piece count, duration and failure code
    (R18): never file names, text or exception messages.
    """
    try:
        with _processing_lock:
            _process(engine, settings, document_id, attempt)
    except Exception as exc:
        logger.error(
            "document %d: processing error (%s)", document_id, type(exc).__name__
        )


def _process(
    engine: Engine, settings: Settings, document_id: int, attempt: int
) -> None:
    started = time.monotonic()
    claimed = _claim(engine, document_id, attempt)
    if claimed is None:
        logger.info("document %d: attempt %d discarded", document_id, attempt)
        return

    try:
        result = parse(settings.files_dir / claimed.sha256, claimed.file_type)
        drafts = chunk(
            result.sections,
            target_tokens=settings.chunk_target_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        )
        if not drafts:
            raise ParseError(FailureCode.NO_EXTRACTABLE_TEXT)
    except ParseError as exc:
        _finish_failed(engine, document_id, attempt, claimed, exc.code, started)
        return
    except Exception:
        _finish_failed(
            engine, document_id, attempt, claimed, FailureCode.UNREADABLE, started
        )
        return

    try:
        written = _commit_ready(engine, document_id, attempt, drafts, result.page_count)
    except Exception as exc:
        logger.error("document %d: commit failed (%s)", document_id, type(exc).__name__)
        _finish_failed(
            engine, document_id, attempt, claimed, FailureCode.UNREADABLE, started
        )
        return
    if not written:
        logger.info("document %d: attempt %d discarded", document_id, attempt)
        return
    logger.info(
        "document %d (%s): %s, %d pieces, %.2f s",
        document_id,
        claimed.file_type,
        DocumentStatus.READY,
        len(drafts),
        time.monotonic() - started,
    )


def _claim(engine: Engine, document_id: int, attempt: int) -> _Claimed | None:
    """``pending → processing`` for this attempt, or None if it is no longer current."""
    with engine.begin() as connection:
        result = connection.execute(
            update(_documents)
            .where(
                _documents.c.id == document_id,
                _documents.c.attempt == attempt,
                _documents.c.status == DocumentStatus.PENDING,
            )
            .values(status=DocumentStatus.PROCESSING)
        )
        if result.rowcount == 0:
            return None
        row = connection.execute(
            select(_documents.c.file_type, _documents.c.sha256).where(
                _documents.c.id == document_id
            )
        ).one()
    return _Claimed(file_type=FileType(row.file_type), sha256=row.sha256)


def _guarded(document_id: int, attempt: int) -> Update:
    return update(_documents).where(
        _documents.c.id == document_id, _documents.c.attempt == attempt
    )


def _commit_ready(
    engine: Engine,
    document_id: int,
    attempt: int,
    drafts: list[ChunkDraft],
    page_count: int | None,
) -> bool:
    """Replace the chunks and set ``ready`` in one transaction, guarded by attempt."""
    with engine.begin() as connection:
        result = connection.execute(
            _guarded(document_id, attempt).values(
                status=DocumentStatus.READY,
                failure_code=None,
                failure_message=None,
                chunk_count=len(drafts),
                page_count=page_count,
                processed_at=datetime.now(UTC),
            )
        )
        if result.rowcount == 0:
            return False
        connection.execute(delete(_chunks).where(_chunks.c.document_id == document_id))
        connection.execute(
            insert(_chunks),
            [
                {
                    "document_id": document_id,
                    "ordinal": draft.ordinal,
                    "text": draft.text,
                    "token_count": draft.token_count,
                    "heading": draft.heading,
                    "page_start": draft.page_start,
                    "page_end": draft.page_end,
                }
                for draft in drafts
            ],
        )
    return True


def _finish_failed(
    engine: Engine,
    document_id: int,
    attempt: int,
    claimed: _Claimed,
    code: FailureCode,
    started: float,
) -> None:
    """Set ``failed`` with the fixed message and no chunks, guarded by attempt."""
    with engine.begin() as connection:
        result = connection.execute(
            _guarded(document_id, attempt).values(
                status=DocumentStatus.FAILED,
                failure_code=code,
                failure_message=FAILURE_MESSAGES[code],
                chunk_count=0,
                page_count=None,
                processed_at=datetime.now(UTC),
            )
        )
        if result.rowcount == 0:
            logger.info("document %d: attempt %d discarded", document_id, attempt)
            return
        connection.execute(delete(_chunks).where(_chunks.c.document_id == document_id))
    logger.info(
        "document %d (%s): %s (%s), %.2f s",
        document_id,
        claimed.file_type,
        DocumentStatus.FAILED,
        code,
        time.monotonic() - started,
    )
