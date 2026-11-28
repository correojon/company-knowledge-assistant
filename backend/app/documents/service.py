"""Document records and background processing (contracts/ingestion.md, R5, R6)."""

from sqlalchemy import Engine
from sqlmodel import Session

from app.config import Settings
from app.documents.models import Document, DocumentStatus, FileType
from app.documents.storage import Received


def create_document(
    session: Session, received: Received, filename: str, file_type: FileType
) -> Document:
    """Insert a ``pending`` row for a stored upload and return it, refreshed."""
    document = Document(
        filename=filename,
        file_type=file_type,
        size_bytes=received.size_bytes,
        sha256=received.sha256,
        status=DocumentStatus.PENDING,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def process_document(
    engine: Engine, settings: Settings, document_id: int, attempt: int
) -> None:
    """Background entry point. Never raises: every outcome is written as a status.

    Parsing, chunking and the guarded commit arrive with T020; until then an
    accepted upload stays ``pending``.
    """
