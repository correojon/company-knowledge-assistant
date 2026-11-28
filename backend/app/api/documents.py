"""Document library routes and their wire models (data-model.md "Wire models").

The models mirror contracts/openapi-documents.yaml. They never carry the file's
``sha256``, the ``attempt`` counter or a stored path.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter
from pydantic import AfterValidator, BaseModel, ConfigDict

from app.documents.errors import ErrorCode
from app.documents.models import DocumentStatus, FailureCode, FileType


def _as_utc(value: datetime) -> datetime:
    """The store keeps UTC without an offset; the wire always says UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class Document(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_type: FileType
    size_bytes: int
    status: DocumentStatus
    failure_code: FailureCode | None
    failure_message: str | None
    chunk_count: int
    page_count: int | None
    uploaded_at: UtcDatetime
    processed_at: UtcDatetime | None


class DocumentList(BaseModel):
    items: list[Document]


class DocumentRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    status: DocumentStatus


class Chunk(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ordinal: int
    text: str
    token_count: int
    heading: str | None
    page_start: int | None
    page_end: int | None


class ChunkPage(BaseModel):
    items: list[Chunk]
    total: int
    offset: int
    limit: int


class ApiError(BaseModel):
    code: ErrorCode
    message: str
    existing_document: DocumentRef | None


router = APIRouter(prefix="/api")
