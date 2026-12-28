"""Child process for PDF text extraction: PDF bytes on stdin, JSON on stdout."""

from __future__ import annotations

import io
import json
import sys

MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024


def _limit_memory() -> None:
    if sys.platform.startswith("linux"):  # RLIMIT_AS is not enforced on macOS
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))


def main() -> int:
    _limit_memory()
    max_pages = int(sys.argv[1])
    import pdfplumber

    data = sys.stdin.buffer.read()
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            page_count = len(pdf.pages)
            pages = [page.extract_text() or "" for page in pdf.pages[:max_pages]]
    except Exception as exc:  # pdfminer raises many unrelated types for malformed input
        print(json.dumps({"error": f"unreadable PDF: {type(exc).__name__}"}))
        return 0
    print(json.dumps({"pages": pages, "page_count": page_count}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
