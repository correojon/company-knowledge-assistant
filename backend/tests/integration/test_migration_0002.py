"""Migration 0002_documents: the documents and chunks tables (data-model.md)."""

from collections.abc import Iterator
from pathlib import Path

import alembic.command
import pytest
from alembic.config import Config
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from app.db import ALEMBIC_INI, MIGRATIONS_DIR, create_db_engine, migrate

_DOCUMENT_COLUMNS = (
    "filename, file_type, size_bytes, sha256, status, failure_code, failure_message, "
    "uploaded_at"
)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(tmp_path / "knowledge.sqlite3")
    yield engine
    engine.dispose()


@pytest.fixture
def migrated(engine: Engine) -> Engine:
    migrate(engine)
    return engine


def _upgrade_to(engine: Engine, revision: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        alembic.command.upgrade(cfg, revision)


def _insert_document(
    conn: Connection,
    *,
    sha256: str = "a" * 64,
    status: str = "pending",
    failure_code: str | None = None,
    failure_message: str | None = None,
) -> int:
    result = conn.execute(
        text(
            f"INSERT INTO documents ({_DOCUMENT_COLUMNS}) VALUES "
            "('notes.txt', 'text', 10, :sha256, :status, :failure_code, "
            ":failure_message, '2026-11-28 10:00:00')"
        ),
        {
            "sha256": sha256,
            "status": status,
            "failure_code": failure_code,
            "failure_message": failure_message,
        },
    )
    assert result.lastrowid is not None
    return result.lastrowid


def _insert_chunk(
    conn: Connection,
    document_id: int,
    *,
    ordinal: int = 0,
    page_start: int | None = None,
    page_end: int | None = None,
) -> int:
    result = conn.execute(
        text(
            "INSERT INTO chunks (document_id, ordinal, text, token_count, heading, "
            "page_start, page_end) VALUES (:document_id, :ordinal, 'Some text.', 3, "
            "NULL, :page_start, :page_end)"
        ),
        {
            "document_id": document_id,
            "ordinal": ordinal,
            "page_start": page_start,
            "page_end": page_end,
        },
    )
    assert result.lastrowid is not None
    return result.lastrowid


def test_upgrade_from_baseline_keeps_existing_db(engine: Engine) -> None:
    _upgrade_to(engine, "0001_baseline")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE sentinel (value TEXT)"))
        conn.execute(text("INSERT INTO sentinel VALUES ('kept')"))

    migration = migrate(engine)

    assert migration.before == "0001_baseline"
    assert migration.revision == "0002_documents"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM sentinel")).all() == [("kept",)]
        tables = set(
            conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            ).scalars()
        )
    assert {"documents", "chunks", "sentinel"} <= tables


def test_documents_columns(migrated: Engine) -> None:
    with migrated.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(documents)")).all()
    not_null = {row[1]: bool(row[3]) for row in rows}

    assert not_null == {
        "id": True,
        "filename": True,
        "file_type": True,
        "size_bytes": True,
        "sha256": True,
        "status": True,
        "failure_code": False,
        "failure_message": False,
        "chunk_count": True,
        "page_count": False,
        "attempt": True,
        "uploaded_at": True,
        "processed_at": False,
    }


def test_documents_defaults(migrated: Engine) -> None:
    with migrated.begin() as conn:
        document_id = _insert_document(conn)
        row = conn.execute(
            text("SELECT chunk_count, attempt FROM documents WHERE id = :id"),
            {"id": document_id},
        ).one()

    assert tuple(row) == (0, 0)


@pytest.mark.parametrize(
    ("status", "failure_code", "failure_message"),
    [
        ("failed", None, None),
        ("failed", None, "the file could not be read"),
        ("failed", "unreadable", None),
        ("ready", "unreadable", None),
        ("ready", None, "the file could not be read"),
        ("ready", "unreadable", "the file could not be read"),
        ("bogus", None, None),
    ],
)
def test_documents_checks(
    migrated: Engine,
    status: str,
    failure_code: str | None,
    failure_message: str | None,
) -> None:
    with pytest.raises(IntegrityError), migrated.begin() as conn:
        _insert_document(
            conn,
            status=status,
            failure_code=failure_code,
            failure_message=failure_message,
        )


def test_documents_failed_with_code_and_message_is_accepted(migrated: Engine) -> None:
    with migrated.begin() as conn:
        _insert_document(
            conn,
            status="failed",
            failure_code="unreadable",
            failure_message="the file could not be read",
        )


def test_documents_sha256_is_unique(migrated: Engine) -> None:
    with migrated.begin() as conn:
        _insert_document(conn)

    with pytest.raises(IntegrityError), migrated.begin() as conn:
        _insert_document(conn)


def test_chunks_cascade_on_document_delete(migrated: Engine) -> None:
    with migrated.begin() as conn:
        document_id = _insert_document(conn)
        _insert_chunk(conn, document_id, ordinal=0)
        _insert_chunk(conn, document_id, ordinal=1)

    with migrated.begin() as conn:
        conn.execute(text("DELETE FROM documents WHERE id = :id"), {"id": document_id})

    with migrated.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM chunks")).scalar_one() == 0


def test_ids_not_reused_after_delete(migrated: Engine) -> None:
    """AUTOINCREMENT: Feature 003's index rows key on chunk ids (data-model.md)."""
    with migrated.begin() as conn:
        first = _insert_document(conn)
        first_chunk = _insert_chunk(conn, first)
        conn.execute(text("DELETE FROM documents WHERE id = :id"), {"id": first})
        second = _insert_document(conn)
        second_chunk = _insert_chunk(conn, second)

    assert second > first
    assert second_chunk > first_chunk


def test_models_declare_autoincrement() -> None:
    from sqlalchemy.dialects import sqlite
    from sqlalchemy.schema import CreateTable

    from app.documents.models import Chunk, Document

    for table in (Document.__table__, Chunk.__table__):
        ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))  # type: ignore[arg-type]
        assert "AUTOINCREMENT" in ddl, table.name


def test_chunk_ordinal_unique_per_document(migrated: Engine) -> None:
    with migrated.begin() as conn:
        first = _insert_document(conn, sha256="a" * 64)
        second = _insert_document(conn, sha256="b" * 64)
        _insert_chunk(conn, first, ordinal=0)
        _insert_chunk(conn, second, ordinal=0)

    with pytest.raises(IntegrityError), migrated.begin() as conn:
        _insert_chunk(conn, first, ordinal=0)


def test_chunk_requires_existing_document(migrated: Engine) -> None:
    with pytest.raises(IntegrityError), migrated.begin() as conn:
        _insert_chunk(conn, 999)


@pytest.mark.parametrize(("page_start", "page_end"), [(1, None), (None, 1)])
def test_chunk_page_pair_check(
    migrated: Engine, page_start: int | None, page_end: int | None
) -> None:
    with migrated.begin() as conn:
        document_id = _insert_document(conn)

    with pytest.raises(IntegrityError), migrated.begin() as conn:
        _insert_chunk(conn, document_id, page_start=page_start, page_end=page_end)


def test_chunk_page_pair_accepted(migrated: Engine) -> None:
    with migrated.begin() as conn:
        document_id = _insert_document(conn)
        _insert_chunk(conn, document_id, ordinal=0, page_start=1, page_end=2)
        _insert_chunk(conn, document_id, ordinal=1)


def test_list_order_index_exists(migrated: Engine) -> None:
    with migrated.connect() as conn:
        indexes = conn.execute(text("PRAGMA index_list(documents)")).all()
        names = [row[1] for row in indexes]
        ordered = [
            name
            for name in names
            if [
                (row[2], row[3])
                for row in conn.execute(text(f"PRAGMA index_xinfo('{name}')")).all()
                if row[5]  # key columns only
            ]
            == [("uploaded_at", 1), ("id", 1)]
        ]

    assert ordered, f"no (uploaded_at DESC, id DESC) index among {names}"


def test_downgrade_drops_tables(migrated: Engine) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    with migrated.begin() as conn:
        cfg.attributes["connection"] = conn
        alembic.command.downgrade(cfg, "0001_baseline")

    with migrated.connect() as conn:
        tables = set(
            conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            ).scalars()
        )
    assert not {"documents", "chunks"} & tables


def test_models_match_migration(migrated: Engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlmodel import SQLModel

    from app.documents import models  # noqa: F401

    with migrated.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), SQLModel.metadata)

    assert diff == []
