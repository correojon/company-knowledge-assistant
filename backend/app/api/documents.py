"""Document library routes and their wire models (data-model.md "Wire models").

The models mirror contracts/openapi-documents.yaml. They never carry the file's
``sha256``, the ``attempt`` counter or a stored path.
"""

import unicodedata
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import AfterValidator, BaseModel, ConfigDict

from app.api.deps import EngineDep, SessionDep, SettingsDep
from app.config import Settings
from app.documents import models, service
from app.documents.errors import (
    ALREADY_PROCESSING_MESSAGE,
    EMPTY_FILE_MESSAGE,
    NOT_FOUND_MESSAGE,
    UNSUPPORTED_TYPE_MESSAGE,
    ApiErrorException,
    ErrorCode,
    duplicate_message,
    too_large_message,
)
from app.documents.models import DocumentStatus, FailureCode, FileType
from app.documents.sniff import sniff
from app.documents.storage import (
    FileTooLargeError,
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

MIB = 1024 * 1024
# Allowance for the multipart framing around the file part (research.md R2).
MULTIPART_ALLOWANCE_BYTES = MIB


def _too_large(settings: Settings) -> ApiErrorException:
    return ApiErrorException(
        status.HTTP_413_CONTENT_TOO_LARGE,
        ErrorCode.TOO_LARGE,
        too_large_message(settings.max_upload_mb),
    )


def _reject_oversized_request(request: Request) -> None:
    """Refuse a declared ``Content-Length`` over the limit plus the allowance."""
    settings: Settings = request.app.state.settings
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        return  # Not trustworthy; the streamed count in receive_upload decides.
    if declared > settings.max_upload_mb * MIB + MULTIPART_ALLOWANCE_BYTES:
        raise _too_large(settings)


def _duplicate(existing: models.Document) -> ApiErrorException:
    return ApiErrorException(
        status.HTTP_409_CONFLICT,
        ErrorCode.DUPLICATE,
        duplicate_message(existing.filename, existing.status),
        DocumentRef.model_validate(existing),
    )


class _SizeCheckedRoute(APIRoute):
    """Checks ``Content-Length`` before FastAPI reads and parses the body."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def checked(request: Request) -> Response:
            _reject_oversized_request(request)
            return await handler(request)

        return checked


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


_NOT_FOUND_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ApiError,
        "description": "No document with this id (code not_found)",
    }
}


def _require_document(session: SessionDep, document_id: int) -> models.Document:
    document = service.get_document(session, document_id)
    if document is None:
        raise ApiErrorException(
            status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE
        )
    return document


@router.get(
    "/documents/{document_id}",
    operation_id="getDocument",
    summary="One document's details",
    responses=_NOT_FOUND_RESPONSES,
)
def get_document(document_id: int, session: SessionDep) -> Document:
    return Document.model_validate(_require_document(session, document_id))


@router.get(
    "/documents/{document_id}/chunks",
    operation_id="listDocumentChunks",
    summary="The document's pieces in document order, paged",
    responses=_NOT_FOUND_RESPONSES,
)
def list_document_chunks(
    document_id: int,
    session: SessionDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ChunkPage:
    _require_document(session, document_id)
    chunks, total = service.list_chunks(session, document_id, offset, limit)
    return ChunkPage(
        items=[Chunk.model_validate(c) for c in chunks],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/documents/{document_id}/reprocess",
    operation_id="reprocessDocument",
    summary="Process the stored file again, replacing its pieces",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        **_NOT_FOUND_RESPONSES,
        status.HTTP_409_CONFLICT: {
            "model": ApiError,
            "description": "Already pending or processing (code already_processing)",
        },
    },
)
def reprocess_document(
    document_id: int,
    background: BackgroundTasks,
    session: SessionDep,
    engine: EngineDep,
    settings: SettingsDep,
) -> Document:
    """Re-queue a ``ready`` or ``failed`` document from its stored file (FR-016)."""
    try:
        document = service.reprocess(session, document_id)
    except service.AlreadyProcessingError:
        raise ApiErrorException(
            status.HTTP_409_CONFLICT,
            ErrorCode.ALREADY_PROCESSING,
            ALREADY_PROCESSING_MESSAGE,
        ) from None
    if document is None:
        raise ApiErrorException(
            status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE
        )
    background.add_task(
        service.run_processing,
        engine,
        settings,
        document_id,
        attempt=document.attempt,
    )
    return Document.model_validate(document)


@router.delete(
    "/documents/{document_id}",
    operation_id="deleteDocument",
    summary="Remove the document, its stored file and all of its pieces",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=_NOT_FOUND_RESPONSES,
)
def delete_document(
    document_id: int, session: SessionDep, settings: SettingsDep
) -> Response:
    """Allowed in any status; a run in progress is discarded (FR-017)."""
    if not service.delete_document(session, document_id, settings.files_dir):
        raise ApiErrorException(
            status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


MEDIA_TYPES: dict[FileType, str] = {
    FileType.PDF: "application/pdf",
    FileType.DOCX: (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ),
    FileType.MARKDOWN: "text/markdown",
    FileType.TEXT: "text/plain",
}


def _ascii_fallback(filename: str) -> str:
    """The name with accents stripped and anything else unsafe in quotes as ``_``."""
    decomposed = unicodedata.normalize("NFKD", filename)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(
        ch if ch.isascii() and ch.isprintable() and ch not in '"\\' else "_"
        for ch in stripped
    )


def _content_disposition(filename: str) -> str:
    """``attachment`` with a quoted ASCII fallback and the RFC 5987 UTF-8 form."""
    return (
        f'attachment; filename="{_ascii_fallback(filename)}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


@router.get(
    "/documents/{document_id}/file",
    operation_id="downloadDocumentFile",
    summary="The original uploaded file, byte-identical, as an attachment",
    response_class=FileResponse,
    responses={
        status.HTTP_200_OK: {
            "description": "The file bytes, as an attachment",
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        },
        **_NOT_FOUND_RESPONSES,
    },
)
def download_document_file(
    document_id: int, session: SessionDep, settings: SettingsDep
) -> FileResponse:
    """Any status may be downloaded, ``failed`` included (research.md R15)."""
    document = _require_document(session, document_id)
    path = settings.files_dir / document.sha256
    if not path.is_file():
        # Deleted between reading the row and answering; a 500 would also log the path.
        raise ApiErrorException(
            status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE
        )
    return FileResponse(
        path,
        media_type=MEDIA_TYPES[document.file_type],
        headers={"Content-Disposition": _content_disposition(document.filename)},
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
    try:
        received = receive_upload(
            file.file, settings.tmp_dir, max_bytes=settings.max_upload_mb * MIB
        )
    except FileTooLargeError:
        raise _too_large(settings) from None
    if received.size_bytes == 0:
        discard(received)
        raise ApiErrorException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.EMPTY_FILE,
            EMPTY_FILE_MESSAGE,
        )
    try:
        file_type = sniff(received.path, filename)
    except BaseException:
        discard(received)
        raise
    if file_type is None:
        discard(received)
        raise ApiErrorException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            ErrorCode.UNSUPPORTED_TYPE,
            UNSUPPORTED_TYPE_MESSAGE,
        )
    existing = service.find_by_sha256(session, received.sha256)
    if existing is not None:
        discard(received)
        raise _duplicate(existing)
    # A concurrent upload of the same bytes may commit the same ``files/<sha256>``;
    # the bytes are identical, so the winner's file stays valid either way.
    try:
        document = service.add_document(
            session, received, filename, file_type, settings.files_dir
        )
    except service.DuplicateDocumentError as clash:
        raise _duplicate(clash.existing) from None
    assert document.id is not None
    background.add_task(
        service.run_processing, engine, settings, document.id, attempt=0
    )
    return Document.model_validate(document)


router.add_api_route(
    "/documents",
    upload_document,
    methods=["POST"],
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="uploadDocument",
    summary="Upload one file; processing continues in the background",
    responses={
        status.HTTP_409_CONFLICT: {"model": ApiError},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ApiError},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"model": ApiError},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiError},
    },
    route_class_override=_SizeCheckedRoute,
)
