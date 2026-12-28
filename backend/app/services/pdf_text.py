"""Text of a PDF attachment. Scans without a text layer give an empty string; there is no OCR."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from app.services.text_hygiene import normalise_text

MAX_PAGES = 80
MAX_BYTES = 20 * 1024 * 1024
TIMEOUT_S = 60.0
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_PAGE_NUMBER = re.compile(r"^(sayfa\s*)?\d{1,4}(\s*/\s*\d{1,4})?$", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?:;]$")


def extract_pdf_text(data: bytes) -> tuple[str, int]:
    """(cleaned text, page count). Parsed in a child process with a time and memory limit, because a
    malformed file can make the parser loop. Raises ValueError when unreadable."""
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "app.services.pdf_worker", str(MAX_PAGES)],
            input=data,
            capture_output=True,
            timeout=TIMEOUT_S,
            cwd=_BACKEND_ROOT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"PDF extraction timed out after {TIMEOUT_S:.0f}s") from exc
    if completed.returncode != 0:
        raise ValueError(f"PDF extractor failed (exit {completed.returncode})")
    result = json.loads(completed.stdout)
    if "error" in result:
        raise ValueError(str(result["error"]))
    return clean_pdf_pages(result["pages"]), int(result["page_count"])


def _is_number_row(line: str) -> bool:
    visible = [c for c in line if not c.isspace()]
    return bool(visible) and sum(c.isalpha() for c in visible) < 0.4 * len(visible)


def clean_pdf_pages(pages: Sequence[str]) -> str:
    """Drop running headers, page numbers and rows of figures, and rejoin wrapped lines and
    hyphenated words into paragraphs, one per line."""
    page_lines = [[line.strip() for line in page.splitlines() if line.strip()] for page in pages]
    repeated: set[str] = set()
    if len(page_lines) >= 2:
        counts = Counter(line for lines in page_lines for line in set(lines))
        repeated = {line for line, n in counts.items() if n >= max(2, len(page_lines) / 2)}

    paragraphs: list[str] = []
    current = ""
    for lines in page_lines:
        for line in lines:
            if line in repeated or _PAGE_NUMBER.match(line) or _is_number_row(line):
                continue
            if not current:
                current = line
            elif current.endswith("-") and current[-2:-1].isalpha() and line[:1].islower():
                current = current[:-1] + line
            else:
                current = f"{current} {line}"
            if _SENTENCE_END.search(current):
                paragraphs.append(current)
                current = ""
    if current:
        paragraphs.append(current)
    return normalise_text("\n".join(paragraphs))
