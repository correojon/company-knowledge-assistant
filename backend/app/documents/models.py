"""SQLModel tables ``documents`` and ``chunks`` and their enums (data-model.md).

The schema is created by the migration ``0002_documents``; these models mirror it.
"""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlmodel import Field, SQLModel


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    MARKDOWN = "markdown"
    TEXT = "text"


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class FailureCode(StrEnum):
    NO_EXTRACTABLE_TEXT = "no_extractable_text"
    PASSWORD_PROTECTED = "password_protected"
    UNREADABLE = "unreadable"
    INTERRUPTED = "interrupted"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Document(SQLModel, table=True):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')",
            name="ck_documents_status",
        ),
        CheckConstraint(
            "(status = 'failed') = (failure_code IS NOT NULL)",
            name="ck_documents_failure_code",
        ),
        CheckConstraint(
            "(status = 'failed') = (failure_message IS NOT NULL)",
            name="ck_documents_failure_message",
        ),
        UniqueConstraint("sha256", name="uq_documents_sha256"),
        # Never reuse ids of deleted rows (data-model.md).
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    filename: str
    file_type: FileType = Field(sa_type=String)
    size_bytes: int
    sha256: str = Field(sa_type=String(64))
    status: DocumentStatus = Field(default=DocumentStatus.PENDING, sa_type=String)
    failure_code: FailureCode | None = Field(default=None, sa_type=String)
    failure_message: str | None = None
    chunk_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    page_count: int | None = None
    attempt: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    uploaded_at: datetime = Field(default_factory=_utcnow)
    processed_at: datetime | None = None


class Chunk(SQLModel, table=True):
    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint(
            "(page_start IS NULL) = (page_end IS NULL)", name="ck_chunks_page_pair"
        ),
        UniqueConstraint("document_id", "ordinal", name="uq_chunks_document_ordinal"),
        # Feature 003's index rows key on chunk ids, so they are never reused.
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    document_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey(
                "documents.id",
                name="fk_chunks_document_id_documents",
                ondelete="CASCADE",
            ),
            nullable=False,
        )
    )
    ordinal: int
    text: str
    token_count: int
    heading: str | None = None
    page_start: int | None = None
    page_end: int | None = None


# Library order (FR-013): newest first, id breaks ties.
Index(
    "ix_documents_uploaded_at_id",
    Document.__table__.c.uploaded_at.desc(),
    Document.__table__.c.id.desc(),
)
