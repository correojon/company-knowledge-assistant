"""Demo samples for the quickstart (quickstart.md prerequisites)."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from app.documents import parsers
from app.documents.models import FailureCode, FileType
from app.documents.parsers import ParseError
from app.documents.sniff import sniff

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "make_samples.py"
EXPECTED_TYPES = {
    "pump-manual.pdf": FileType.PDF,
    "onboarding.docx": FileType.DOCX,
    "release-notes.md": FileType.MARKDOWN,
    "glossary.txt": FileType.TEXT,
    "scanned-page.pdf": FileType.PDF,
}


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_samples", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def samples(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("samples")
    _load_script().main([str(output)])
    return output


def test_writes_all_five_files_with_the_expected_types(samples: Path) -> None:
    assert sorted(path.name for path in samples.iterdir()) == sorted(EXPECTED_TYPES)
    for name, file_type in EXPECTED_TYPES.items():
        assert sniff(samples / name, name) is file_type, name


def test_pump_manual_has_pages_bookmarks_and_a_sentence_across_pages(
    samples: Path,
) -> None:
    script = _load_script()
    result = parsers.parse(samples / "pump-manual.pdf", FileType.PDF)

    assert 5 <= (result.page_count or 0) <= 7
    headings = [section.heading for section in result.sections]
    assert headings[0] == "1 Introduction"
    assert "4 Operation" in headings
    text = " ".join(section.text for section in result.sections)
    assert "E-4021" in text
    crossing = f"{script.CROSSING_START} {script.CROSSING_END}"
    installation = next(s for s in result.sections if s.heading == "3 Installation")
    assert crossing in installation.text
    assert [page for _, page in installation.page_marks] == [3, 4]


def test_onboarding_has_headings_and_a_table(samples: Path) -> None:
    result = parsers.parse(samples / "onboarding.docx", FileType.DOCX)

    headings = {section.heading for section in result.sections}
    assert {"Your first day", "Who to ask", "Your first week"} <= headings
    who_to_ask = next(s for s in result.sections if s.heading == "Who to ask")
    assert "Building access card" in who_to_ask.text


def test_scanned_page_has_no_extractable_text(samples: Path) -> None:
    with pytest.raises(ParseError) as caught:
        parsers.parse(samples / "scanned-page.pdf", FileType.PDF)
    assert caught.value.code is FailureCode.NO_EXTRACTABLE_TEXT


def test_output_is_repeatable(samples: Path, tmp_path: Path) -> None:
    _load_script().main([str(tmp_path)])

    for name in EXPECTED_TYPES:
        assert (tmp_path / name).read_bytes() == (samples / name).read_bytes(), name


def test_default_output_is_the_repository_samples_folder() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    assert _load_script().DEFAULT_OUTPUT == repo_root / "samples"
