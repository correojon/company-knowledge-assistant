"""Failure codes, upload rejection codes and their fixed messages (data-model.md).

Messages are fixed strings so that no document content reaches the UI or the logs
(research.md R18).
"""

from enum import StrEnum
from typing import TYPE_CHECKING

from app.documents.models import DocumentStatus, FailureCode

if TYPE_CHECKING:
    from app.api.documents import DocumentRef

FAILURE_MESSAGES: dict[FailureCode, str] = {
    FailureCode.NO_EXTRACTABLE_TEXT: "no extractable text",
    FailureCode.PASSWORD_PROTECTED: "the file is password-protected",
    FailureCode.UNREADABLE: "the file could not be read",
    FailureCode.INTERRUPTED: "processing was interrupted",
}


class ErrorCode(StrEnum):
    DUPLICATE = "duplicate"
    TOO_LARGE = "too_large"
    UNSUPPORTED_TYPE = "unsupported_type"
    EMPTY_FILE = "empty_file"
    ALREADY_PROCESSING = "already_processing"
    NOT_FOUND = "not_found"
    VALIDATION_ERROR = "validation_error"


UNSUPPORTED_TYPE_MESSAGE = (
    "This file type is not supported. Supported types: PDF, DOCX, "
    "Markdown (.md, .markdown), plain text (.txt)."
)
EMPTY_FILE_MESSAGE = "The file is empty."
NOT_FOUND_MESSAGE = "No such document."
ALREADY_PROCESSING_MESSAGE = "This document is already being processed."


def duplicate_message(filename: str, status: DocumentStatus) -> str:
    message = f'This file is already in the library as "{filename}".'
    if status == DocumentStatus.FAILED:
        message += " Re-process it instead."
    return message


def too_large_message(max_upload_mb: int) -> str:
    return f"The file is larger than the {max_upload_mb} MB limit."


class ApiErrorException(Exception):
    """An error sent as the ``ApiError`` body (contracts/openapi-documents.yaml).

    ``existing_document`` is the ``DocumentRef`` of the clashing document, for
    ``duplicate`` only.
    """

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        existing_document: "DocumentRef | None" = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.existing_document = existing_document
