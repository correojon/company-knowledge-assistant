"""Failure codes, upload rejection codes and their fixed messages (data-model.md)."""

import pytest

from app.documents.errors import (
    EMPTY_FILE_MESSAGE,
    FAILURE_MESSAGES,
    UNSUPPORTED_TYPE_MESSAGE,
    ApiErrorException,
    ErrorCode,
    duplicate_message,
    too_large_message,
)
from app.documents.models import DocumentStatus, FailureCode


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (FailureCode.NO_EXTRACTABLE_TEXT, "no extractable text"),
        (FailureCode.PASSWORD_PROTECTED, "the file is password-protected"),
        (FailureCode.UNREADABLE, "the file could not be read"),
        (FailureCode.INTERRUPTED, "processing was interrupted"),
    ],
)
def test_failure_code_maps_to_fixed_message(code: FailureCode, message: str) -> None:
    assert FAILURE_MESSAGES[code] == message


def test_every_failure_code_has_a_message() -> None:
    assert set(FAILURE_MESSAGES) == set(FailureCode)


def test_error_code_values() -> None:
    assert [c.value for c in ErrorCode] == [
        "duplicate",
        "too_large",
        "unsupported_type",
        "empty_file",
        "already_processing",
        "not_found",
        "validation_error",
    ]


@pytest.mark.parametrize(
    "status",
    [DocumentStatus.PENDING, DocumentStatus.PROCESSING, DocumentStatus.READY],
)
def test_duplicate_message_without_reprocess_hint(status: DocumentStatus) -> None:
    assert (
        duplicate_message("pump-manual.pdf", status)
        == 'This file is already in the library as "pump-manual.pdf".'
    )


def test_duplicate_message_for_failed_document_suggests_reprocess() -> None:
    assert (
        duplicate_message("pump-manual.pdf", DocumentStatus.FAILED)
        == 'This file is already in the library as "pump-manual.pdf".'
        " Re-process it instead."
    )


def test_too_large_message() -> None:
    assert too_large_message(25) == "The file is larger than the 25 MB limit."


def test_unsupported_type_message() -> None:
    assert UNSUPPORTED_TYPE_MESSAGE == (
        "This file type is not supported. Supported types: PDF, DOCX, "
        "Markdown (.md, .markdown), plain text (.txt)."
    )


def test_empty_file_message() -> None:
    assert EMPTY_FILE_MESSAGE == "The file is empty."


def test_api_error_exception_carries_its_fields() -> None:
    exc = ApiErrorException(404, ErrorCode.NOT_FOUND, "No such document.")
    assert exc.status_code == 404
    assert exc.code is ErrorCode.NOT_FOUND
    assert exc.message == "No such document."
    assert exc.existing_document is None
    assert isinstance(exc, Exception)

    ref = object()
    exc = ApiErrorException(409, ErrorCode.DUPLICATE, "dup", existing_document=ref)
    assert exc.existing_document is ref
