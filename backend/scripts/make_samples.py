"""Write the quickstart's demo documents to samples/ (quickstart.md prerequisites).

Usage, from backend/: ``uv run python scripts/make_samples.py [OUTPUT_DIR]``. The
default output is the repository's samples/ folder. All text is original, written for
this project. Dates, document ids and archive timestamps are fixed, so running the
script again writes the same bytes.
"""

import io
import sys
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import docx
import pymupdf

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = BACKEND_DIR.parent / "samples"

FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
PDF_DATE = "D:20260101000000Z"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
AUTHOR = "Company Knowledge Assistant"

PAGE_WIDTH, PAGE_HEIGHT = 595, 842  # A4 in points
MARGIN = 56
BODY_FONT = "helv"
BODY_SIZE = 10
HEADING_SIZE = 16
LINE_SPACING = 1.4
HEADING = "# "  # block prefix: draw the block as a heading
SCAN_DPI = 60

# The sentence that runs from page 3 onto page 4 (quickstart Q2, US1-5).
CROSSING_START = (
    "After the pipes are connected, open the suction valve fully, fill the pump "
    "housing with clean water through the priming plug, and turn the shaft by hand"
)
CROSSING_END = (
    "a few times to release trapped air before the motor is switched on for the "
    "first time."
)

PUMP_TITLE = "AquaFlow CP-40 Circulation Pump: Operator Manual"
PUMP_PAGES: list[list[str]] = [
    [
        HEADING + "1 Introduction",
        "This manual describes the AquaFlow CP-40, a fictional centrifugal "
        "circulation pump used in this project's demonstrations. The CP-40 moves "
        "water through heating and cooling loops in small commercial buildings.",
        "Read the whole manual before installing or operating the pump. Keep it "
        "near the pump room so that operators and service staff can consult it "
        "during routine checks.",
        "The pump has a cast iron housing, a bronze impeller, a mechanical shaft "
        "seal and a 0.75 kW motor. A small controller on the motor housing shows "
        "the running state and any fault codes on a two-line display.",
    ],
    [
        HEADING + "2 Safety",
        "Always switch off and lock the electrical supply before opening the "
        "terminal box or removing the pump from the pipework. Wait at least five "
        "minutes after switching off, because the controller holds a charge.",
        "The housing can reach 90 degrees Celsius during operation. Let the pump "
        "cool down before touching it, and wear heat-resistant gloves when you "
        "drain hot water from the system.",
        "Never run the pump dry. Running without water destroys the shaft seal "
        "within minutes and voids the service agreement.",
    ],
    [
        HEADING + "3 Installation",
        "Mount the pump with the motor shaft horizontal and the terminal box "
        "facing upwards or sideways, never downwards. Leave at least 30 cm of free "
        "space around the motor for cooling air and later service work.",
        "Fit isolation valves on both sides of the pump so that it can be removed "
        "without draining the whole system. Support the pipes independently; the "
        "pump housing must not carry their weight.",
        "Connect the supply cable through the gland on the terminal box and "
        "tighten the gland so that no water can enter. The controller needs a "
        "protective earth connection.",
        CROSSING_START,
    ],
    [
        CROSSING_END,
        "Check every joint for leaks while the system is filled and pressurised.",
        HEADING + "4 Operation",
        "Switch the pump on with the main switch. The display shows RUN and the "
        "selected speed step. Use the arrow keys to choose one of three speed "
        "steps; step two suits most installations.",
        "In automatic mode the controller lowers the speed at night when the "
        "return temperature stays steady. Hold both arrow keys for three seconds "
        "to switch between automatic and manual mode.",
    ],
    [
        HEADING + "5 Maintenance",
        "Inspect the pump once a month. Listen for unusual noise, look for drops "
        "of water under the shaft seal and check that the display shows no fault "
        "code.",
        "Clean the strainer in front of the suction valve every six months, or "
        "sooner if the flow drops. Close both isolation valves first and catch "
        "the water that runs out.",
        "Replace the shaft seal every three years or after 20,000 running hours, "
        "whichever comes first. The seal kit is part number SK-40.",
    ],
    [
        HEADING + "6 Troubleshooting",
        "Fault code E-4021 means the controller measured too little current "
        "while the motor was running, which usually points to dry running or a "
        "blocked impeller. Switch the pump off, check that the system is filled "
        "and that both isolation valves are open, then restart it. If E-4021 "
        "returns within an hour, call service.",
        "Fault code E-1100 means the supply voltage is too low. Ask an "
        "electrician to measure the voltage at the terminal box.",
        "If the pump is noisy but shows no fault code, air is probably trapped "
        "in the housing. Open the priming plug briefly while the pump runs at "
        "the lowest speed step.",
    ],
]

ONBOARDING_INTRO = (
    "Welcome to the team. This guide lists what happens in your first week and "
    "who can help you with each part of it."
)
ONBOARDING_CONTACTS = [
    ("Topic", "Contact", "When"),
    ("Laptop and accounts", "IT desk", "Day 1, 9:00"),
    ("Payroll and benefits", "People team", "Day 1, 14:00"),
    ("Building access card", "Reception", "Day 1, on arrival"),
    ("Product overview", "Your team lead", "Day 2"),
]

RELEASE_NOTES = """\
# Release notes

## Version 2.3

### New

- Reports can be exported as CSV files from the report menu.
- The dashboard remembers the last filter you used.

### Fixed

- Dates in the weekly summary now use the reader's time zone.
- Long customer names no longer overflow the invoice header.

## Version 2.2

### New

- A dark theme, chosen from the settings page.

### Changed

- Search results are sorted by relevance instead of by date.
"""

GLOSSARY = """\
Glossary

Circulation pump: a pump that moves water around a closed loop, such as a heating
system, instead of lifting it from one level to another.

Impeller: the rotating part of a pump that pushes the water outwards and so
creates the flow.

Isolation valve: a valve that shuts off one part of a system so that it can be
serviced without draining the rest.

Priming: filling a pump with water before starting it, so that it does not run dry.

Shaft seal: the part that stops water from leaking along the motor shaft.
"""

SCANNED_LINES = [
    "Service visit report",
    "Pump checked, strainer cleaned, no faults found.",
    "Next visit in six months.",
]


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    output.mkdir(parents=True, exist_ok=True)
    pump_manual(output / "pump-manual.pdf")
    onboarding(output / "onboarding.docx")
    (output / "release-notes.md").write_text(RELEASE_NOTES, encoding="utf-8")
    (output / "glossary.txt").write_text(GLOSSARY, encoding="utf-8")
    scanned_page(output / "scanned-page.pdf")


def pump_manual(path: Path) -> None:
    doc = pymupdf.open()
    toc: list[list[object]] = []
    for number, blocks in enumerate(PUMP_PAGES, 1):
        page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        _draw_blocks(page, blocks)
        toc += [
            [1, block.removeprefix(HEADING), number]
            for block in blocks
            if block.startswith(HEADING)
        ]
    doc.set_toc(toc)
    _save_pdf(doc, path, PUMP_TITLE)


def scanned_page(path: Path) -> None:
    """One page holding only a picture of text, like a scan without OCR."""
    source = pymupdf.open()
    page = source.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _draw_blocks(page, SCANNED_LINES)
    pixmap = page.get_pixmap(dpi=SCAN_DPI, colorspace=pymupdf.csGRAY)
    source.close()
    doc = pymupdf.open()
    doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT).insert_image(
        pymupdf.Rect(0, 0, PAGE_WIDTH, PAGE_HEIGHT), pixmap=pixmap
    )
    _save_pdf(doc, path, "Service visit report (scanned)")


def onboarding(path: Path) -> None:
    document = docx.Document()
    properties = document.core_properties
    properties.author = properties.last_modified_by = AUTHOR
    properties.title = "New starter guide"
    properties.created = properties.modified = FIXED_DATE.replace(tzinfo=None)
    properties.revision = 1
    document.add_heading("New starter guide", 0)
    document.add_paragraph(ONBOARDING_INTRO)
    document.add_heading("Your first day", 1)
    document.add_paragraph(
        "Come to reception at 9:00. Bring an identity document so that your "
        "access card can be printed while you wait."
    )
    document.add_heading("Who to ask", 2)
    table = document.add_table(rows=len(ONBOARDING_CONTACTS), cols=3)
    for row, values in zip(table.rows, ONBOARDING_CONTACTS, strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    document.add_heading("Your first week", 1)
    document.add_paragraph(
        "Spend the rest of the week with your team. Your team lead plans a short "
        "meeting on Friday to answer questions and agree goals for the first month."
    )
    buffer = io.BytesIO()
    document.save(buffer)
    path.write_bytes(_fixed_zip_dates(buffer.getvalue()))


def _draw_blocks(page: pymupdf.Page, blocks: Sequence[str]) -> None:
    """Draw each block as wrapped lines with a blank line after it."""
    y = MARGIN
    for block in blocks:
        size = BODY_SIZE
        text = block
        if block.startswith(HEADING):
            size, text = HEADING_SIZE, block.removeprefix(HEADING)
        for line in _wrap(text, size):
            y += size * LINE_SPACING
            if y > PAGE_HEIGHT - MARGIN:
                raise ValueError("the blocks do not fit on one page")
            page.insert_text((MARGIN, y), line, fontname=BODY_FONT, fontsize=size)
        y += BODY_SIZE * LINE_SPACING


def _wrap(text: str, size: float) -> list[str]:
    width = PAGE_WIDTH - 2 * MARGIN
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and pymupdf.get_text_length(candidate, BODY_FONT, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return lines


def _save_pdf(doc: pymupdf.Document, path: Path, title: str) -> None:
    doc.set_metadata(
        {
            "title": title,
            "author": AUTHOR,
            "creator": AUTHOR,
            "producer": AUTHOR,
            "creationDate": PDF_DATE,
            "modDate": PDF_DATE,
        }
    )
    doc.save(path, garbage=3, deflate=True, no_new_id=True)
    doc.close()


def _fixed_zip_dates(data: bytes) -> bytes:
    """Rewrite a ZIP archive with fixed entry dates, so the bytes are repeatable."""
    output = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for entry in source.infolist():
            info = zipfile.ZipInfo(entry.filename, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, source.read(entry))
    return output.getvalue()


if __name__ == "__main__":
    main()
