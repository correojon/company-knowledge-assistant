"""Document library routes and their wire models (data-model.md "Wire models").

The models mirror contracts/openapi-documents.yaml. They never carry the file's
``sha256``, the ``attempt`` counter or a stored path.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile, status
from pydantic import AfterValidator, BaseModel, ConfigDict

from app.api.deps import EngineDep, SessionDep, SettingsDep
from app.documents import service
from app.documents.errors import ErrorCode
from app.documents.models import DocumentStatus, FailureCode, FileType
from app.documents.sniff import sniff
from app.documents.storage import (
    commit_file,
    discard,
    receive_upload,
    sanitize_filename,
)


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


@router.get(
    "/documents",
    operation_id="listDocuments",
    summary="Every document in the library, newest first",
)
def list_documents(session: SessionDep) -> DocumentList:
    """Every document, newest upload first; the id breaks ties (FR-013)."""
    return DocumentList(
        items=[Document.model_validate(d) for d in service.list_documents(session)]
    )


@router.post(
    "/documents",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="uploadDocument",
    summary="Upload one file; processing continues in the background",
    responses={
        status.HTTP_409_CONFLICT: {"model": ApiError},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ApiError},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"model": ApiError},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiError},
    },
)
def upload_document(
    file: UploadFile,
    background: BackgroundTasks,
    session: SessionDep,
    engine: EngineDep,
    settings: SettingsDep,
) -> Document:
    """Store the file, insert a ``pending`` row, and schedule its processing."""
    filename = sanitize_filename(file.filename or "")
    received = receive_upload(file.file, settings.tmp_dir)
    try:
        file_type = sniff(received.path, filename)
    except BaseException:
        discard(received)
        raise
    if file_type is None:
        discard(received)
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE)
    commit_file(received, settings.files_dir)
    document = service.create_document(session, received, filename, file_type)
    assert document.id is not None
    background.add_task(
        service.process_document, engine, settings, document.id, attempt=0
    )
    return Document.model_validate(document)
