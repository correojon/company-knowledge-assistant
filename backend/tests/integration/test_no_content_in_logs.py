"""Document content and file names stay out of logs (FR-019, Constitution X, R18).

Every document goes through the whole life cycle the API offers (upload, processing,
re-processing, a failed parse and deletion) while ``caplog`` records everything at
DEBUG. No captured record may contain a file name or any of the body text.
"""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.fixtures.builders import Paragraph, docx_file, text_pdf

AppFactory = Callable[..., FastAPI]

SECRET_NAMES = (
    "quokka-merger-plan",
    "zephyr-salary-review",
    "obsidian-board-minutes",
    "marmalade-layoff-list",
)
SECRET_TEXT = (
    "Xylophone tangerine budget figures",
    "Periwinkle acquisition codename",
    "Gossamer quarterly forecast",
    "Saffron restructuring memo",
)


@pytest.fixture
def client(app_factory: AppFactory) -> Iterator[TestClient]:
    with TestClient(app_factory()) as test_client:
        yield test_client


def _upload(client: TestClient, path: Path) -> int:
    response = client.post(
        "/api/documents", files={"file": (path.name, path.read_bytes())}
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


def _status(client: TestClient, document_id: int) -> str:
    response = client.get(f"/api/documents/{document_id}")
    assert response.status_code == 200, response.text
    return response.json()["status"]


def _sources(tmp_path: Path) -> list[Path]:
    sources = tmp_path / "sources"
    sources.mkdir()
    markdown = sources / f"{SECRET_NAMES[0]}.md"
    markdown.write_text(f"# {SECRET_TEXT[0]}\n\n{SECRET_TEXT[0]} in detail.\n")
    pdf = text_pdf(
        sources / f"{SECRET_NAMES[1]}.pdf", [f"{SECRET_TEXT[1]} on page one."]
    )
    docx = docx_file(
        sources / f"{SECRET_NAMES[2]}.docx", [Paragraph(f"{SECRET_TEXT[2]} here.")]
    )
    # A PDF cut in half: its body text is still in the bytes, but it cannot be parsed.
    corrupt = sources / f"{SECRET_NAMES[3]}.pdf"
    data = text_pdf(sources / "whole.pdf", [f"{SECRET_TEXT[3]} inside."]).read_bytes()
    corrupt.write_bytes(data[: len(data) // 2])
    return [markdown, pdf, docx, corrupt]


def _leaks(records: list[logging.LogRecord]) -> list[str]:
    secrets = [*SECRET_NAMES, *SECRET_TEXT]
    leaks = []
    for record in records:
        rendered = " ".join(
            filter(None, [record.getMessage(), record.exc_text, record.stack_info])
        )
        if record.exc_info:
            rendered += logging.Formatter().formatException(record.exc_info)
        leaks.extend(
            f"{record.name}: {secret}"
            for secret in secrets
            if secret.lower() in rendered.lower()
        )
    return leaks


def test_document_life_cycle_logs_no_names_or_content(
    client: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    sources = _sources(tmp_path)
    caplog.set_level(logging.DEBUG)

    ids = [_upload(client, path) for path in sources]
    assert [_status(client, i) for i in ids] == ["ready", "ready", "ready", "failed"]

    for document_id in ids:
        response = client.post(f"/api/documents/{document_id}/reprocess")
        assert response.status_code == 202, response.text
    assert [_status(client, i) for i in ids] == ["ready", "ready", "ready", "failed"]

    for document_id in ids:
        assert client.get(f"/api/documents/{document_id}/chunks").status_code == 200
        assert client.get(f"/api/documents/{document_id}/file").status_code == 200
        assert client.delete(f"/api/documents/{document_id}").status_code == 204
    assert client.get("/api/documents").json()["items"] == []

    assert caplog.records, "expected processing and deletion to log something"
    assert _leaks(caplog.records) == []
